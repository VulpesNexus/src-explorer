"""EXPLORE surface. Diagnostics: the log, the refusals this session made, and the bundle.

BRIEF 55 asks Settings to hold real preferences; BRIEF 76 asks the product to
compose itself under failure; BRIEF 82 says status builds trust. This tab is
where those three meet, and it is built on three facts the backend already
keeps and the current Explorer hides behind a separate window:

* **The developer log** (``core.devlog``) — every identification, diagnosis,
  and refusal, already written, already categorized. Here it is a filterable
  table, and live records arrive through the worker's queue (a subscriber is
  called on the logging thread, so the adapter marshals it — ADAPTER_NOTES 1).
* **The refusals this session made** (``viewmodels/refusals.py``). A refusal in
  the current Explorer is a dialog, and a dialog that has been acknowledged is
  gone. Keeping them is the smallest possible repair.
* **The diagnostic bundle** (``core.support.collect`` / ``write``). Its member
  list is shown *before* anything is written, because a person about to send a
  file to a stranger is entitled to know what is in it (BRIEF 26's shape, and
  MTF's "irreversible actions" failure applied to privacy). The census is read
  off ``collect()`` itself rather than typed here, so a member added to the
  bundle appears on this page by construction — ``stalls.json`` (D-4) did, and
  a list spelled twice is a list that eventually lies.

Nothing here writes without an explicit action, and the only path that writes
at all is *Save bundle…*.
"""
from __future__ import annotations

import os
from typing import Any

from shiboken6 import isValid
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
                               QLineEdit, QTableView, QVBoxLayout, QWidget)

from ..viewmodels import refusals as refusal_ledger
from ..viewmodels.log_model import ALL_CATEGORIES, LogTableModel
from ..widgets.room import fit_to_room, rows_height
from ..widgets import (banner, body, button, caption, error_banner, kv_table,
                       open_folder,
                       secondary, section_heading, separator)

#: Height of the log table. The log is a supporting fact on this page, not the
#: page; a table that grows without bound would push the bundle off screen.
LOG_HEIGHT = 260

#: What the log's three text-less controls are announced as (register row
#: **C-5**). A ``QTableView``, a ``QComboBox`` and a placeholder-carrying
#: ``QLineEdit`` all report ``accessibleName() == ""`` on construction --
#: measured -- and this page draws all three in one row, so without names a
#: person hears "combo box, edit, table" and is told nothing about which log
#: they are in or what the combo chooses.
LOG_TABLE_NAME = "The developer log"
LOG_CHOOSER_NAME = "Log category"
LOG_SEARCH_NAME = "Search the log"

#: One subscription per process. ``log_subscribe`` returns its unsubscribe;
#: keeping it means a rebuilt document does not stack subscribers.
_UNSUBSCRIBE: Any = None

WHAT_IT_HOLDS = (
    "A diagnostic bundle holds SRC's own log, what it refused and why, the "
    "Windows version and the graphics driver, and your settings. It never "
    "holds a copy of your game, the contents of a file you opened, your name, "
    "or the folders above your files.")

NO_REFUSALS = ("Nothing has been refused in this session. When something is, "
               "it stays here with the reason SRC gave at the time.")


def build(ctx, page_add, request: str = "") -> None:
    """Fill the Diagnostics tab. ``page_add`` appends one widget.

    ``request`` is the error walkthrough's hook (BRIEF 76): ``write-failure``
    performs the real write to a drive that does not exist, so the capture is
    of the real refusal rather than of a page with a dialog over it.
    """
    page_add(secondary(WHAT_IT_HOLDS))
    page_add(section_heading("Diagnostic bundle"))
    bundle_box = _bundle(ctx)
    page_add(bundle_box)
    # **The menu face of this page's two verbs, declared here rather than in
    # `settings._declare_verbs`.** It used to declare an *Export diagnostic
    # bundle…* that only switched to this tab, under a docstring saying the
    # menu and the buttons were "the same callables". They were not, and the
    # face nobody tested was the one that lied — the same shape as the two
    # dead authoring buttons, one layer along. Declared where the callable
    # lives, so there is nothing to keep in step.
    ctx.verb("Export diagnostic bundle…",
             lambda: _save_bundle(ctx, bundle_box, bundle_box.outcome_layout),
             icon="diagnostics")
    ctx.verb("Save the log…",
             lambda: _save_log(ctx, bundle_box, bundle_box.outcome_layout),
             icon="log")
    if request == "write-failure":
        from ..viewmodels import error_walk                     # noqa: PLC0415
        _save_bundle(ctx, bundle_box, bundle_box.outcome_layout,
                     error_walk.prepare()["dead_path"])
    page_add(separator())
    page_add(section_heading("Refusals in this session"))
    page_add(_refusals(ctx))
    page_add(separator())
    page_add(section_heading("Developer log"))
    page_add(_log(ctx))


# --- the bundle -------------------------------------------------------------

def _facts(ctx) -> dict:
    """What only the window knows: the choices on the Settings page, the
    graphics driver, and what was refused, newest last."""
    from .. import graphics                                     # noqa: PLC0415
    from ..viewmodels import settings_catalog                   # noqa: PLC0415
    config: dict = {"graphics": graphics.facts()}
    if ctx.prefs is not None:
        config["settings"] = {
            row.key: row.value for row in settings_catalog.catalog(
                ctx.prefs, ctx.tokens.density.value, ctx.tokens)
            if row.kind == settings_catalog.CHOICE}
    rows = refusal_ledger.LEDGER.rows
    return {"config": config,
            "error": rows[-1].error if rows else None,
            "operations": tuple(
                {"when": row.when, "where": row.where, "doing": row.doing,
                 "title": row.title, "cause": row.cause,
                 "details": getattr(row.error, "details", "") or ""}
                for row in rows)}


def _bundle(ctx) -> QWidget:
    """What the bundle would contain, then the button that writes it."""
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)
    from .. import stallprobe                                   # noqa: PLC0415
    try:
        parts = tasks_inspect.diagnostics_preview(
            tool="SRCExplorer", operation="reviewing the bundle",
            stalls=stallprobe.samples(), **_facts(ctx))
    except Exception:                                           # noqa: BLE001
        parts = {}
    if parts:
        rows = [(name, "%s bytes" % f"{len(text.encode('utf-8')):,}")
                for name, text in sorted(parts.items())]
        lay.addWidget(caption("What would be in it — %d files, read now, "
                              "nothing written:" % len(rows)))
        lay.addWidget(kv_table(rows, ctx.tokens))
    row = QWidget()
    rlay = QHBoxLayout(row)
    rlay.setContentsMargins(0, 0, 0, 0)
    rlay.setSpacing(ctx.tokens.spacing.sm)
    rlay.addWidget(button("Export diagnostic bundle…",
                          lambda: _save_bundle(ctx, box, lay),
                          variant="primary", icon_role="diagnostics",
                          tokens=ctx.tokens))
    rlay.addWidget(button("Save the log…", lambda: _save_log(ctx, box, lay),
                          variant="quiet", icon_role="log", tokens=ctx.tokens))
    rlay.addStretch(1)
    lay.addWidget(row)
    #: Where an outcome — success line or inline error — is put.
    box.outcome_layout = lay
    return box


def _show_tab_holding(widget: QWidget) -> None:
    """Bring the tab that contains ``widget`` to the front.

    The bundle reports **inline**, so a verb run from the *Edit* menu while
    another tab is showing would write a file and put its outcome somewhere
    nobody is looking. Walking up to the ``QTabWidget`` costs four lines and
    needs no global; ``settings.show_tab`` is about which tab the *next* build
    opens on and cannot move the one already on screen.
    """
    from PySide6.QtWidgets import QTabWidget                    # noqa: PLC0415
    child, parent = widget, widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QTabWidget):
            index = parent.indexOf(child)
            if index >= 0:
                parent.setCurrentIndex(index)
            return
        child, parent = parent, parent.parentWidget()


def _save_bundle(ctx, box: QWidget, lay: QVBoxLayout,
                 path: str = "") -> None:
    """Write the bundle, and say inline what happened either way."""
    from ...adapter import AdapterError, tasks_inspect          # noqa: PLC0415
    from .. import stallprobe                                   # noqa: PLC0415
    _show_tab_holding(box)
    if not path:
        start = ""
        if ctx.prefs is not None:
            start = ctx.prefs.directory("export.diagnostics") or ""
        suggested = os.path.join(
            start, tasks_inspect.diagnostics_default_name("SRCExplorer"))
        path, _f = QFileDialog.getSaveFileName(
            box, "Save a diagnostic bundle", suggested,
            "Zip archives (*.zip);;All files (*)")
        if not path:
            return
    try:
        bundle = tasks_inspect.diagnostics_write(
            path, tool="SRCExplorer",
            operation="saving a diagnostic bundle",
            stalls=stallprobe.samples(), **_facts(ctx))
    except Exception as exc:                                    # noqa: BLE001
        err = exc if isinstance(exc, AdapterError) else \
            AdapterError.from_exception(exc, "saving the diagnostic bundle",
                                        primary_action="Choose another folder")
        # No explicit ledger entry: ``error_banner`` records every refusal it
        # draws, so recording here would enter this one twice.
        lay.addWidget(error_banner(
            err, ctx.tokens,
            on_primary=lambda: _save_bundle(ctx, box, lay)))
        return
    if ctx.prefs is not None:
        ctx.prefs.remember_directory("export.diagnostics",
                                     os.path.dirname(path))
    lay.addWidget(banner(
        "information", "Bundle written",
        "%s — %s bytes, %d files." % (bundle.path, f"{bundle.bytes:,}",
                                      len(bundle.files)),
        ctx.tokens,
        primary=("Open folder", lambda p=bundle.path: open_folder(p)),
        details="\n".join(bundle.files)))


def _save_log(ctx, box: QWidget, lay: QVBoxLayout) -> None:
    from ...adapter import AdapterError, tasks_inspect          # noqa: PLC0415
    _show_tab_holding(box)
    start = ""
    if ctx.prefs is not None:
        start = ctx.prefs.directory("export.log") or ""
    path, _f = QFileDialog.getSaveFileName(
        box, "Save the developer log", os.path.join(start, "srcdevlog.txt"),
        "Text files (*.txt);;All files (*)")
    if not path:
        return
    try:
        count = tasks_inspect.log_write(path)
    except Exception as exc:                                    # noqa: BLE001
        err = AdapterError.from_exception(exc, "saving the developer log",
                                          primary_action="Choose another folder")
        lay.addWidget(error_banner(err, ctx.tokens))
        return
    lay.addWidget(banner("information", "Log written",
                         "%s — %d records." % (path, count), ctx.tokens,
                         primary=("Open folder", lambda p=path: open_folder(p))))


# --- refusals ---------------------------------------------------------------

def _refusals(ctx) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)
    rows = refusal_ledger.LEDGER.newest_first()
    if not rows:
        lay.addWidget(secondary(NO_REFUSALS))
        return box
    for row in rows[:12]:
        where = " · ".join(p for p in (row.clock, row.where, row.doing) if p)
        lay.addWidget(banner(
            "information" if getattr(row.error, "severity", "") == "info"
            else "error",
            row.title, row.cause, ctx.tokens,
            details=(getattr(row.error, "details", "") or "")
            + ("\n\nWhere: %s" % where if where else "")))
        lay.addWidget(caption(where))
    if len(rows) > 12:
        lay.addWidget(caption("%d older refusals are in the developer log."
                              % (len(rows) - 12)))
    return box


# --- the developer log ------------------------------------------------------

def _log(ctx) -> QWidget:
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)

    try:
        records = tasks_inspect.log_records()
        categories = tasks_inspect.log_categories()
    except Exception:                                           # noqa: BLE001
        records, categories = (), ()

    view = QTableView()
    view.setTabKeyNavigation(False)
    view.setAccessibleName(LOG_TABLE_NAME)
    model = LogTableModel(records, view)
    view.setModel(model)
    view.verticalHeader().setVisible(False)
    view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    view.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
    view.setAlternatingRowColors(True)
    # As tall as its records while the page has room for them; LOG_HEIGHT is
    # the least it is offered, not the most it may take.
    room = fit_to_room(view, lambda: rows_height(view), LOG_HEIGHT)
    for signal in (model.modelReset, model.layoutChanged,
                   model.rowsInserted, model.rowsRemoved):
        signal.connect(lambda *_a: room.refresh())
    header = view.horizontalHeader()
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)

    counted = caption("")

    def restate() -> None:
        if not isValid(counted):
            return
        counted.setText("%d of %d records shown." % (model.shown, model.total))

    controls = QWidget()
    clay = QHBoxLayout(controls)
    clay.setContentsMargins(0, 0, 0, 0)
    clay.setSpacing(ctx.tokens.spacing.sm)
    chooser = QComboBox()
    chooser.setAccessibleName(LOG_CHOOSER_NAME)
    chooser.addItem(ALL_CATEGORIES, "")
    present = model.categories_present()
    for name in categories:
        if name in present:
            chooser.addItem(name, name)
    chooser.setToolTip("The categories this log has records for. SRC knows "
                       "%d in all." % len(categories))
    search = QLineEdit()
    search.setAccessibleName(LOG_SEARCH_NAME)
    search.setPlaceholderText("Search the log…")
    search.setClearButtonEnabled(True)

    def refilter() -> None:
        model.set_filter(chooser.currentData() or "", search.text())
        restate()

    chooser.currentIndexChanged.connect(lambda _i: refilter())
    search.textChanged.connect(lambda _t: refilter())
    clay.addWidget(chooser)
    clay.addWidget(search, 1)
    lay.addWidget(controls)
    lay.addWidget(view)
    lay.addWidget(counted)
    restate()

    if not records:
        # An empty state is a sentence, never an empty frame (UXRN D8). The
        # table appears the moment the first record does.
        view.hide()
        counted.hide()
        lay.addWidget(secondary(
            "Nothing has been logged yet in this session. Open a file, and "
            "what SRC does with it appears here."))

        def first_record() -> None:
            view.show()
            counted.show()
        model.rowsInserted.connect(lambda *_a: first_record())

    _subscribe(ctx, model, restate)
    return box


def _subscribe(ctx, model: LogTableModel, restate) -> None:
    """Live records: the adapter marshals them through the worker's queue and
    the bridge delivers them on the UI thread. The model is a child of the
    table, so Qt drops this connection when the document is replaced."""
    global _UNSUBSCRIBE
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    if ctx.bridge is None:
        return
    if _UNSUBSCRIBE is None and getattr(ctx, "session", None) is not None:
        worker = getattr(ctx.session, "worker", None)
        if worker is not None:
            try:
                _UNSUBSCRIBE = tasks_inspect.log_subscribe(worker.post)
            except Exception:                                   # noqa: BLE001
                _UNSUBSCRIBE = None

    def arrived(record) -> None:
        # A plain Python callable has no QObject receiver, so Qt cannot drop
        # this connection when the document is replaced — and the next log
        # record would then reach a model whose C++ half is gone. The guard is
        # the same one ``documents/home.py`` needs for the same reason.
        if not isValid(model):
            return
        model.append(record)
        restate()

    ctx.bridge.logged.connect(arrived)
