"""EXPLORE surface. The one window: header · source pane · document · inspector · status bar.

ARCHITECTURE 2.1 draws this window and 2.2 explains why it is this one. There
is **no mode rail**: the three navigation mechanisms are the tree, the
breadcrumb, and the Advanced toggle. The header carries three context widgets
— Source · Project · Build — each with an identity line, one chip, and one
primary action whose label is the next step and names its target.

What this class owns: the regions, the menu bar, the responsive rules, and the
one document slot. What it does not own: any backend rule. Readiness,
identity, health, and validation arrive from the adapter; every sentence it
prints was written by the adapter or by one of the documents.

Threading, in one line: the bridge drains the adapter's worker on a 30 ms
timer on this thread, so every callback below already runs on the UI thread.
"""
from __future__ import annotations

import fnmatch
import gc
import os
import sys
import time
from typing import Any

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QDialog, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QMainWindow, QSplitter, QVBoxLayout,
                               QWidget)

from ..theme import DARK, LIGHT, Density, Tokens
from ..kindnames import plain
from ..theme import qss
from ..words import counted
from . import addon as addon_mod, layout, menus, nodes
from .documents import DocumentContext, document_for, install_defaults
from .documents.base import Page
from .header import Header
from .inspector import Inspector
from .nodes import Node
from .viewmodels.validation import reasons_text
from .sourcemodels import walk_game
from .sourcepane import SourcePane
from .widgets import (Breadcrumb, ProgressRow, body, button, discard,
                      error_banner, open_folder)


#: How long after a selection the shell opens the file. An arrow key held
#: down must not queue one open per row; 150 ms is under the 0.1–1 s band
#: where a person expects a response but tolerates a moment (UXP: Nielsen).
OPEN_DEBOUNCE_MS = 150

#: How long the interpreter may take to hand the GIL back to this window's
#: thread while a worker lane is running (``sys.setswitchinterval``, seconds).
#:
#: **A measurement, not a preference** (revalidation D-4). Every lane thread
#: this window starts runs *Python* -- a scene flatten, a roster resolve, a
#: semantic census -- so it holds the GIL and gives it up at the interpreter's
#: switch interval, which CPython ships at **5 ms**. The GUI thread does not
#: pay that once: it pays it wherever Qt calls back into Python, and one
#: document build crosses that boundary hundreds of times. Measured on this
#: tree, offscreen, CPython 3.14, Windows 11 Pro 10.0.26200, as the worst
#: event-loop gap of ``srcexplorer.tests._env.Heartbeat``:
#:
#:     open_game(Burnout 3 folder)         632 ms ->  52 ms
#:     open CAR1.BGV                     1,249 ms -> 177 ms
#:     open_game(Burnout 2 folder)          95 ms ->  73 ms
#:     open the largest Burnout 2 track   2,650 ms -> 142 ms
#:
#: The work was never the wait: the track's document build measured 1,067 ms
#: of wall clock for **156 ms** of ``time.thread_time`` -- the GUI thread was
#: not running for seven eighths of it -- and the same drive's total did not
#: regress (8.9 s -> 7.3 s on the track). What is bought is more context
#: switches; what is avoided is a window that stops answering while its own
#: worker reads a file for it.
#:
#: Set here rather than in ``main`` because it is a property of *running a
#: worker under an event loop*, which is what :meth:`Shell.bootstrap` starts,
#: and a shell built by a harness needs it for the same reason a shell on a
#: desk does.
#: **Only where there are cores to spare** (2026-12-24). Windows counts this
#: wait in whole milliseconds, so half of one is none, and the thread that waits
#: spins. With a core for each that costs power and nothing else. On one core
#: the thread that spins is the one that holds up the other: a car took 245 s
#: to open, and 4.3 with the wait below. Two cores: a track 72 s against 27,
#: three: 34 against 25, four: the same.
GIL_HANDOFF_SECONDS = 0.0005
GIL_HANDOFF_FEW_CORES = 0.001
CORES_TO_SPARE = 6


def cores() -> int:
    """How many processors this process may run on."""
    try:
        import ctypes                                          # noqa: PLC0415
        mine, all_of_them = ctypes.c_size_t(), ctypes.c_size_t()
        kernel = ctypes.windll.kernel32
        if kernel.GetProcessAffinityMask(
                ctypes.c_void_p(-1), ctypes.byref(mine),
                ctypes.byref(all_of_them)) and mine.value:
            return mine.value.bit_count()
    except (AttributeError, OSError):
        pass
    return os.cpu_count() or 1



#: *Open game…* asks **once**, and these are the two answers.
#:
#: It used to ask twice: the disc-image chooser opened first and the folder
#: chooser only when that one was cancelled, so a person whose game is an
#: extracted folder — which is what every walkthrough in this product tells
#: them to make — dismissed a file dialog on every launch before they could
#: get to the one they wanted (brief §29, register row C-3). One question,
#: asked in this product's own words, then exactly one native chooser.
#:
#: *File* carries the two routes directly (*Open disc image…* on Ctrl+O and
#: *Open game folder…*), so a person who knows which they have never meets
#: this prompt at all; Home's verb and the header button keep the one label
#: *Open game…* for the person who has not thought about it yet.
GAME_PROMPT_TITLE = "Open game"
GAME_PROMPT_QUESTION = ("SRC opens a game either as a single disc image or "
                        "as a folder you extracted from one. Which do you "
                        "have?")
GAME_IMAGE_LABEL = "Disc image…"
GAME_FOLDER_LABEL = "Game folder…"
GAME_CANCEL_LABEL = "Cancel"

#: What :meth:`Shell.ask_game_kind` answers.
GAME_IMAGE, GAME_FOLDER, GAME_NONE = "image", "folder", ""

#: The window's caption. The product's name has one owner —
#: ``srcsdk.core.version.EXPLORER_NAME`` — and neither way of reading it here
#: is free: this package may not import ``srcsdk`` (the adapter is the one
#: door), and importing the adapter costs 0.99 s (measured 2026-09-06 on this
#: tree), which is the whole reason ``main`` builds this window before the
#: adapter exists. So the name is pinned here and ``main.self_test`` compares
#: it with ``adapter.tasks_inspect.product_identity()`` on every Lane A run:
#: a copy that is checked against its owner cannot drift in silence.
WINDOW_TITLE = "SRC Explorer"


def _two_numbers(value) -> tuple[int, int] | None:
    """``[w, h]`` from the settings file, or ``None`` for anything else.

    A settings file is the person's and can hold anything; a stored pair that
    is not two positive numbers is not an error to report, it is a value to
    ignore.
    """
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    try:
        first, second = int(value[0]), int(value[1])
    except (TypeError, ValueError):
        return None
    return first, second


def _on_a_screen(rect: QRect) -> bool:
    """Does ``rect`` meet a screen that exists **now**?

    The overlap has to be big enough to grab: a window whose last two pixels
    are on screen is a window nobody can move. 120 × 60 is a title bar's
    worth.
    """
    for screen in QGuiApplication.screens():
        shared = screen.availableGeometry().intersected(rect)
        if shared.width() >= 120 and shared.height() >= 60:
            return True
    return False


#: The smallest window worth restoring, and the largest a widget may be.
#: A stored 40 × 20 is a window with no room for a document; Qt's own ceiling
#: is 16,777,215 and a settings file can hold any number at all.
MIN_WINDOW, MAX_WINDOW = (640, 480), 16777215


def _sane_size(size: tuple[int, int]) -> tuple[int, int]:
    """A stored size, floored and capped — and **not** clamped to a screen.

    Deliberately not clamped: a window may legitimately be larger than the
    screen Qt reports, and the reachability hazard is the *position*, not the
    size. Measured while this was written: under ``QT_QPA_PLATFORM=offscreen``
    Qt reports one 800 × 800 screen, while every harness in this suite builds
    a 1,440 × 900 window on it and the product's own default is that size — a
    size clamp would have made the restore disagree with the window the
    person actually had, on the platform the whole suite runs on. What is
    refused is a position no screen holds (:func:`_on_a_screen`), which is
    the half that can leave a person with no title bar to grab.
    """
    width = min(MAX_WINDOW, max(MIN_WINDOW[0], size[0]))
    height = min(MAX_WINDOW, max(MIN_WINDOW[1], size[1]))
    return width, height


def _current_task(document) -> str:
    """The label of the task tab a document shows, or ``""``."""
    from shiboken6 import isValid                               # noqa: PLC0415
    from PySide6.QtWidgets import QTabWidget                    # noqa: PLC0415
    if document is None or not isValid(document):
        return ""
    tabs = getattr(document, "tabs", None)
    if not isinstance(tabs, QTabWidget) or not isValid(tabs):
        return ""
    return tabs.tabText(tabs.currentIndex()) if tabs.count() else ""


def _facets(document):
    """The tabs a file's views are in (*Scene*, *Textures*), or ``None``."""
    from shiboken6 import isValid                               # noqa: PLC0415
    from PySide6.QtWidgets import QTabWidget                    # noqa: PLC0415
    if document is None or not isValid(document):
        return None
    return document.findChild(QTabWidget, "fileViews")


def _views_of(document, same: bool) -> dict:
    """The 3D views of a page that is about to be built again, by file, with
    whether what they show still holds (``DocumentContext.kept_views``)."""
    from shiboken6 import isValid                               # noqa: PLC0415
    if document is None or not isValid(document):
        return {}
    return {view.awaiting() or view.source: (view, same)
            for view in document.findChildren(QWidget)
            if hasattr(view, "take_after")}


def _select_task(document, label: str) -> None:
    """Show the task tab named ``label`` when the document has one."""
    from PySide6.QtWidgets import QTabWidget                    # noqa: PLC0415
    tabs = getattr(document, "tabs", None)
    if not label or not isinstance(tabs, QTabWidget):
        return
    for index in range(tabs.count()):
        if tabs.tabText(index) == label:
            tabs.setCurrentIndex(index)
            return


class Shell(QMainWindow):
    """The window. ``bootstrap()`` attaches the adapter after the first paint."""

    # **No signals.** ``ready`` was declared here and emitted once at the end
    # of :meth:`bootstrap`, with nothing under ``srcexplorer/app`` listening
    # (register RC-B13's shape, found by ``test_viewmodel_census``). What a
    # caller actually waits on is ``bridge.idle()``, which every harness in
    # this suite already polls.
    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        # Qt recreates a raster top-level native window when its first
        # QOpenGLWidget is added later. Reserve that surface before first show
        # so opening the first model never hides/flashes the application.
        from PySide6.QtOpenGLWidgets import QOpenGLWidget
        self._gl_surface_reserve = QOpenGLWidget(self)
        self._gl_surface_reserve.setGeometry(0, 0, 1, 1)
        self._gl_surface_reserve.hide()
        # Capability probing creates a native offscreen helper on Windows.
        # Warm its per-application cache before first show, never per asset.
        from ..view3d.glview import gl_available
        gl_available()
        self.tokens = tokens
        self.session: Any = None
        self.worker: Any = None
        self.bridge: Any = None
        self.prefs: Any = None
        self.nav: Any = None
        self.advanced = False
        self.inspector_wanted = True
        #: Whether the person wants the source pane beside the document. It
        #: is theirs alone: no breakpoint folds it, the flyout replaces it.
        self.source_wanted = True
        #: True while the inspector is folded away because the window is
        #: narrow rather than because the person turned it off. Widening
        #: gives it back; ``layout.reflow`` owns both halves.
        self.inspector_auto_hidden = False
        self.workspace = "Library"
        self._history = []
        self._history_index = -1
        self._restoring_document = False
        self._requested_workspace = None
        self._open_documents = {}
        self._document_cache = {}
        #: ``{address: open it after all}`` of the files *Stop* left unread.
        self._halted = {}
        # It takes up to 0.2 s, so it waits until the new page is drawn.
        self._room = QTimer(self, singleShot=True, interval=400)
        self._room.timeout.connect(self._let_go)
        self._closed_heavy = False
        self._document_key = None
        self._workspace_subjects = {}
        self._research_origin = None
        self._document: QWidget | None = None
        self.verbs: list = []
        self._views: dict[str, Any] = {}
        self._pending_open: Node | None = None
        #: The page of several selected rows, over the document (``several``).
        self._several = None
        self._shown: Node | None = None
        #: How deep we are inside :func:`layout.reflow`. A splitter move the
        #: window itself caused is not a drag, and recording it would make
        #: the memory agree with the computed widths for ever — a
        #: persistence feature that could not fail. A counter rather than a
        #: flag because ``reflow`` re-enters itself through
        #: :meth:`set_inspector` on the auto-fold path.
        self._reflowing = 0
        #: ``(topology, sizes)`` the person dragged — see ``app/layout.py``.
        self._pane_memory: tuple[str, list[int]] | None = None
        #: The two-answer prompt while it is open, so a test can press its
        #: real buttons rather than a callable behind them.
        self._game_prompt: QDialog | None = None
        #: True while :meth:`_restore_window` is applying what was stored.
        #: Restoring a value is not a person deciding it, so it is not
        #: written back — otherwise every launch would rewrite the settings
        #: file with the values it had just read out of it.
        self._restoring = False
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(1440, 900)
        # Files and folders dropped anywhere on the window open the way the
        # File menu would open them (redesign program 2026-10-22, A1 loss 2:
        # the Tk Explorer took drops, the Qt shell never did).
        self.setAcceptDrops(True)
        #: What another surface adds to this window (``app/addon.py``), asked
        #: before the first part of it is built.
        self.addon = addon_mod.current()
        self.addon.attach(self)
        #: The documents' unsaved work; nothing in the exploring build.
        self.editing = self.addon.editing(self)
        menus.build(self)
        self._build_body()
        self._build_status()
        self._open_timer = QTimer(self)
        self._open_timer.setSingleShot(True)
        self._open_timer.setInterval(OPEN_DEBOUNCE_MS)
        self._open_timer.timeout.connect(self._open_pending)
        self._tab_state_dirty = False
        self._tab_state_timer = QTimer(self)
        self._tab_state_timer.setSingleShot(True)
        self._tab_state_timer.setInterval(200)
        self._tab_state_timer.timeout.connect(self._flush_tab_state)
        install_defaults()
        self._reflow()

    # ---------------------------------------------------------------- chrome
    def _build_body(self) -> None:
        t = self.tokens
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = self.addon.header(self.tokens) or Header(self.tokens)
        self.header.setParent(self)
        self.header.advanced_box.toggled.connect(self.set_advanced)
        self.header.inspector_box.toggled.connect(self.set_inspector)
        self.header.source_box.toggled.connect(self._toggle_flyout)
        self.header.hide()
        from .workbench import WorkbenchBar, DocumentStrip, install_shortcuts
        self.workbench_bar = WorkbenchBar(self)
        outer.addWidget(self.workbench_bar)
        self.document_strip = DocumentStrip(self)
        outer.addWidget(self.document_strip)
        install_shortcuts(self)
        self.reset_header()
        from . import panefold                                  # noqa: PLC0415
        self.splitter = panefold.FoldSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.handleDoubleClicked.connect(self._handle_double_clicked)
        self._centre = None
        # A drag is the person's answer to the question the breakpoints
        # answer by default, and it used to survive exactly until the next
        # resize event (register row C-2, measured: a 1 px resize inside the
        # same breakpoint put the computed widths back). ``layout`` owns what
        # is remembered and when it is dropped.
        self.splitter.splitterMoved.connect(self._splitter_dragged)
        self.source_holder = QWidget()
        self.source_lay = QVBoxLayout(self.source_holder)
        self.source_lay.setContentsMargins(0, 0, 0, 0)
        self.source_lay.setSpacing(0)
        self.source_holder.setMinimumWidth(200)
        centre = QWidget()
        self.centre_lay = QVBoxLayout(centre)
        self.centre_lay.setContentsMargins(0, 0, 0, 0)
        self.centre_lay.setSpacing(0)
        self.breadcrumb = Breadcrumb(t, self._go_to_key)
        self.breadcrumb.hide()
        self.centre_lay.addWidget(self.breadcrumb)
        self.doc_slot = QWidget()
        self.doc_lay = QVBoxLayout(self.doc_slot)
        self.doc_lay.setContentsMargins(0, 0, 0, 0)
        self.doc_lay.setSpacing(0)
        self.centre_lay.addWidget(self.doc_slot, 1)
        self.inspector = Inspector(t)
        self.inspector.pinToggled.connect(self._inspector_pin)
        self.splitter.addWidget(self.source_holder)
        self.splitter.addWidget(centre)
        from PySide6.QtWidgets import QTabWidget
        self.inspector_deck = QTabWidget()
        self.inspector_deck.tabBar().setAccessibleName("Inspector")
        self.inspector_deck.setDocumentMode(True)
        self.inspector_deck.setMinimumWidth(240)
        self.inspector_deck.addTab(self.inspector, "Inspector")
        for title, widget in self.addon.side_tabs(self):
            self.inspector_deck.addTab(widget, title)
        evidence = QWidget()
        evidence_lay = QVBoxLayout(evidence)
        evidence_lay.setContentsMargins(16, 14, 16, 16)
        evidence_lay.addWidget(body("How the selected file is laid out, byte by byte, and what that reading rests on."))
        evidence_lay.addWidget(button("Open evidence & bytes", self.show_research, tokens=t))
        for control in self.addon.evidence_actions(self):
            evidence_lay.addWidget(control)
        evidence_lay.addStretch(1)
        self.inspector_deck.addTab(evidence, "Evidence")
        self.inspector_deck.setCornerWidget(panefold.fold_button(
            panefold.TOWARD_RIGHT, panefold.FOLD_INSPECTOR,
            lambda: self.set_inspector(False), t))
        self.splitter.addWidget(self.inspector_deck)
        self.splitter.setStretchFactor(1, 1)
        self._centre = centre
        # A folded pane leaves a rail at its edge of the window; the rail's
        # button is the way back (``panefold``). ``layout`` shows and hides them.
        self.source_rail = panefold.Rail(
            panefold.TOWARD_RIGHT, panefold.UNFOLD_SOURCE,
            lambda: self.set_source(True), t)
        self.inspector_rail = panefold.Rail(
            panefold.TOWARD_LEFT, panefold.UNFOLD_INSPECTOR,
            lambda: self.set_inspector(True), t)
        body_row = QWidget()
        body_lay = QHBoxLayout(body_row)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)
        body_lay.addWidget(self.source_rail)
        body_lay.addWidget(self.splitter, 1)
        body_lay.addWidget(self.inspector_rail)
        outer.addWidget(body_row, 1)
        #: The flyout the source pane moves into below MEDIUM (never hidden).
        self.flyout = QFrame(root)
        self.flyout.setProperty("role", "pane")
        self.flyout_lay = QVBoxLayout(self.flyout)
        self.flyout_lay.setContentsMargins(0, 0, 0, 0)
        self.flyout.hide()
        self.splitter.resized.connect(lambda: layout.fit_flyout(self))

    def _build_status(self) -> None:
        from PySide6.QtWidgets import QGridLayout
        self.status_task = ProgressRow(self.tokens)
        self.status_right = QLabel("")
        self.status_right.setMaximumWidth(230)
        #: *Open folder*, beside the line that says where an export went.
        self._status_folder = ""
        self.status_open = button("Open folder", self._open_status_folder,
                                  icon_role="folder", tokens=self.tokens)
        self.status_open.hide()
        surface = QWidget()
        grid = QGridLayout(surface)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self.status_task, 0, 1, Qt.AlignmentFlag.AlignCenter)
        grid.addWidget(self.status_right, 0, 2, Qt.AlignmentFlag.AlignRight)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)
        grid.setColumnMinimumWidth(0, 230)
        grid.setColumnMinimumWidth(2, 230)
        self._status_grid = grid
        self.statusBar().addWidget(surface, 1)
        self.statusBar().addPermanentWidget(self.status_open)
        # The bar hides its widgets under a message and, when its height
        # changes in the same moment, shows them again on top of it: *Burnout
        # 3 · STREAMED.DAT* was printed over the end of a long result
        # (2026-12-23). Hidden here as well, they stay hidden.
        self.statusBar().messageChanged.connect(self._status_said)
        self.statusBar().setSizeGripEnabled(True)

    def _status_said(self, message: str) -> None:
        self.status_right.parentWidget().setVisible(not message)
        self.status_open.setVisible(False)

    def _open_status_folder(self) -> None:
        open_folder(self._status_folder)

    # ------------------------------------------------------------- bootstrap
    def bootstrap(self) -> None:
        """Attach the adapter after the window is on screen.

        Importing the adapter imports ``srcsdk`` (0.30 s measured), so it is
        deliberately not on the path to the first paint: the window shows,
        then this runs on the next event-loop turn.
        """
        if self.session is not None:
            return
        self._hand_the_gil_back_faster()
        from .. import adapter                                  # noqa: PLC0415
        from .bridge import Bridge                              # noqa: PLC0415
        from .navigation import Navigator                       # noqa: PLC0415
        self.worker = adapter.Worker()
        self.prefs = adapter.Preferences()
        self.session = adapter.Session(worker=self.worker, prefs=self.prefs)
        self.bridge = Bridge(self.worker, self)
        self.document_strip.stateChanged.connect(self._remember_tab_state)
        self.document_strip.closeRequested.connect(self.close_documents)
        self.document_strip.activateWaiting.connect(self._activate_waiting_tab)
        self.document_strip.tabs.tabBarClicked.connect(
            lambda _i: self._several and self.source.clear_selection())
        self.document_strip.restore_state(self.prefs.remembered("srcexplorer.tabs", {}))
        from .playback import PlaybackController, CompactAudioPlayer
        self.playback = PlaybackController(self.bridge, self)
        self.compact_player = CompactAudioPlayer(self.playback, self.tokens, self)
        self.centralWidget().layout().addWidget(self.compact_player)
        self.bridge.taskProgress.connect(self._task_progress)
        self.bridge.taskFailed.connect(self._task_failed)
        # *Nothing is running any more* has one owner, and it is the bridge:
        # the status row is cleared when the worker says it is idle, not when
        # each task guesses whether it was the last (UXRN D10). Until this
        # was connected the signal was declared and consumed by nobody.
        self.bridge.idleReached.connect(self.status_task.clear)
        self.bridge.written.connect(self._written)
        self.bridge.idleReached.connect(self._fit_status)
        belongings = (self.session, self.bridge, self.prefs, self)
        self.nav = self.addon.navigator(*belongings) or Navigator(*belongings)
        self.source = SourcePane(self.nav, self.tokens, self)
        self.source.fold_button.clicked.connect(
            lambda _=False: self.set_source(False))
        self.source_lay.addWidget(self.source)
        self.source.previewed.connect(lambda n: self.nav.select(n))
        self.source.selectionCountChanged.connect(self._source_selection_count)
        # Double-click and Enter open at once; a click opens after the short
        # debounce the arrow keys need. Neither pins (2026-10-24).
        self.source.activated.connect(self._activate)
        self.nav.pinsChanged.connect(self._pins_changed)
        self.nav.pinUnresolved.connect(self._open_pinned)
        self.source.contextRequested.connect(
            lambda node, pos: menus.context_menu(self, node, pos))
        self.nav.selectionChanged.connect(self._selection_changed)
        self.nav.documentChanged.connect(self._document_changed)
        self.nav.nodeUpdated.connect(self._node_updated)
        self.nav.sourceFailed.connect(lambda node: self.nav.select(node))
        self.source.kind_button.clicked.connect(self.build_by_kind)
        self.source.familyRequested.connect(self.build_by_kind)
        self._kind_sources = ()
        self._kind_request = 0
        self.nav.rootsChanged.connect(self._refresh_kind_sources)
        self.nav.rootsChanged.connect(self._resolve_waiting_tabs)
        self.nav.rootsChanged.connect(self._retitle_tabs)
        self.nav.refresh_recent()
        self.addon.attached(self)
        menus.fill_help(self)
        menus.fill_recent(self)
        self.apply_saved_theme()
        QGuiApplication.styleHints().colorSchemeChanged.connect(
            self._windows_theme_changed)
        # Slice J: the stored choices the window cannot read for itself.
        from .viewmodels import settings_catalog                # noqa: PLC0415
        settings_catalog.apply_startup(self.prefs, self)
        # Before the first reflow, so the reflow sees the restored panes.
        self._restore_window()
        self._clear_unfinished()
        self._restore_game_library()
        self.select(None)
        self._reflow()
        # The arrow keys work at once, and no button of the bar wears the
        # keyboard's ring beside the workspace that is current.
        self.source.setFocus()

    @staticmethod
    def _hand_the_gil_back_faster() -> None:
        """Stop making this thread wait 5 ms for its own interpreter.

        :data:`GIL_HANDOFF_SECONDS` carries the three figures this is worth.
        It is set **once and only downward**: a process that already asked for
        something shorter -- a profiler, a harness measuring this very thing --
        knows something this window does not, and widening it back would be
        this method overruling it.
        """
        import sys                                              # noqa: PLC0415
        wait = GIL_HANDOFF_SECONDS if cores() >= CORES_TO_SPARE \
            else GIL_HANDOFF_FEW_CORES
        try:
            if sys.getswitchinterval() > wait:
                sys.setswitchinterval(wait)
        except (ValueError, AttributeError):                    # noqa: BLE001
            # An interpreter without the knob is an interpreter without the
            # defect; nothing here is worth failing a launch over.
            pass

    def _restore_window(self) -> None:
        """Put the window back the way the person left it — on a screen that
        still exists.

        Six keys (``adapter/prefs.WINDOW_KEYS``), read once. Nothing here is
        a preference the settings page offers: a person sets these by using
        the window, and until this existed the window opened 1,440 × 900 with
        *Advanced* off and the inspector shown, every single time, however
        they had left it (register row C-1).

        **The rectangle is checked, not trusted.** A position saved on a
        monitor that has since been unplugged is dropped and Qt places the
        window instead; restoring it blind would open the window where
        nobody can reach it, and there would be no way back. Measured with a
        planted rect at (9,000, 9,000), which no screen on this machine
        holds: the size is restored and the position is not.
        """
        if self.prefs is None:
            return
        from ..adapter import prefs as prefs_mod                # noqa: PLC0415
        try:
            stored = self.prefs.read() or {}
        except Exception:                                       # noqa: BLE001
            return
        size = _two_numbers(stored.get(prefs_mod.WINDOW_SIZE_KEY))
        position = _two_numbers(stored.get(prefs_mod.WINDOW_POSITION_KEY))
        if size:
            self._resize_to(*_sane_size(size))
        if position:
            rect = QRect(position[0], position[1],
                         self.width(), self.height())
            if _on_a_screen(rect):
                # ``move`` places the **frame**, so the frame's corner is
                # what was stored: storing the client rectangle and applying
                # it with ``move`` would walk the window down and to the
                # right by the title bar's size on every restart.
                self.move(position[0], position[1])
        pane = stored.get(prefs_mod.WINDOW_SPLITTER_KEY)
        if isinstance(pane, dict):
            layout.restore_sizes(self, pane.get("topology", ""),
                                 pane.get("sizes", ()))
        self._restoring = True
        try:
            self._restore_modes(stored)
        finally:
            self._restoring = False
        if bool(stored.get(prefs_mod.WINDOW_MAXIMIZED_KEY, False)):
            self.showMaximized()

    def _restore_modes(self, stored: dict) -> None:
        """*Advanced* and the inspector, with the header boxes and the View
        entries brought into agreement rather than left to a signal that will
        not fire: both setters block the controls' signals and set them from
        the value, which is the one wiring (``test_action_wiring``'s rule)."""
        from ..adapter import prefs as prefs_mod                # noqa: PLC0415
        if bool(stored.get(prefs_mod.WINDOW_ADVANCED_KEY, False)):
            self.set_advanced(True)
        wanted = stored.get(prefs_mod.WINDOW_INSPECTOR_KEY, None)
        if wanted is not None:
            # Their own choice, never the automatic fold: a narrow window
            # decides that for itself on the next reflow, and
            # ``inspector_auto_hidden`` starts False so it can.
            self.inspector_auto_hidden = False
            self.set_inspector(bool(wanted))
        if stored.get(prefs_mod.WINDOW_SOURCE_KEY, True) is False:
            self.set_source(False)

    def _resize_to(self, width: int, height: int) -> None:
        """Resize, letting the layout relax before insisting.

        Qt clamps a resize to the layout's minimum, and this window's minimum
        depends on the width it is about to have: the header packs its three
        context widgets into one row above ``HEADER_ONE_ROW`` and into two
        below it, and the one-row minimum is **1,051 px** (measured on this
        tree, offscreen, with no game open). So a window asked to go from
        1,440 px to 1,000 px in one step stops at 1,051 px, reflows into the
        two-row header, and stays there, because nothing asks a second time.

        A person dragging the frame edge never meets this — they cross the
        breakpoint a few pixels at a time and each step reflows — but a
        restore does, and so does every test that resizes in one jump.
        """
        self.resize(width, height)
        layout.reflow(self)
        if self.width() != width or self.height() != height:
            self.resize(width, height)

    def _remember(self, values: dict) -> None:
        """One write, through ``Preferences.update``.

        **Never a write of the whole file.** Two Explorers share one settings
        file (register RC-P9) and the other one may have stored something
        between this window's read and its write; ``update`` merges, a raw
        write would not.
        """
        if self.prefs is None or self._restoring:
            return
        try:
            self.prefs.update(values)
        except Exception:                                       # noqa: BLE001
            pass

    def _remember_window(self) -> None:
        """The geometry and the panes, written on close.

        On close rather than on change: a size and a splitter change
        continuously while a person drags, and writing the settings file on
        every mouse move would be hundreds of writes a session. The two
        modes are the other way round — they are a decision, and
        :meth:`set_advanced` and :meth:`set_inspector` write them as they
        happen, so a crash does not cost the person their choice.
        """
        from ..adapter import prefs as prefs_mod                # noqa: PLC0415
        # A maximized window still remembers the size it had before, because
        # that is the one it goes back to when a person un-maximizes it.
        rect = self.normalGeometry() if self.isMaximized() else self.geometry()
        # The position is the **frame's**, because that is what ``move``
        # takes: ``geometry()`` is the client area, and storing one while
        # applying the other would move the window by the title bar's height
        # on every restart until it walked off the screen.
        corner = rect.topLeft() if self.isMaximized() else self.pos()
        values = {
            prefs_mod.WINDOW_SIZE_KEY: [int(rect.width()), int(rect.height())],
            prefs_mod.WINDOW_POSITION_KEY: [int(corner.x()),
                                            int(corner.y())],
            prefs_mod.WINDOW_MAXIMIZED_KEY: bool(self.isMaximized()),
        }
        topology, sizes = layout.dragged_sizes(self)
        if sizes:
            values[prefs_mod.WINDOW_SPLITTER_KEY] = {"topology": topology,
                                                     "sizes": list(sizes)}
        self._remember(values)

    def apply_saved_theme(self) -> None:
        """The user's remembered theme, once the adapter can be asked for it.

        The window opens on the default theme because reading the choice needs
        ``srcsdk``; a differing choice is applied here, on the first turn after
        the paint. Density is the shell's own key.

        SUPERSEDED 2026-12-23, kept: a window started from the command line
        opens on the stored look already (``firstlook``), and this finds
        nothing to change.
        """
        from .. import firstlook                                # noqa: PLC0415
        try:
            choice = self.prefs.theme_choice()
        except Exception:                                       # noqa: BLE001
            return
        drawn = choice if choice in ("light", "dark") \
            else firstlook.system_theme()
        if drawn:
            self.set_theme(drawn, choice)

    def _windows_theme_changed(self, *_scheme) -> None:
        """Windows went from light to dark, or back, while SRC is open."""
        if self.prefs is not None \
                and self.prefs.theme_choice() not in ("light", "dark"):
            self.apply_saved_theme()

    # ----------------------------------------------------------- the actions
    def choose_game(self) -> None:
        """*Open game…* — ask which kind of source, then open one chooser.

        The one two-choice prompt, behind Home's first verb, the header's
        button, and the refusal page's recovery action. It replaces the
        double ask described at :data:`GAME_PROMPT_QUESTION`: one question in
        this product's words, then the native chooser for the answer.
        """
        answer = self.ask_game_kind()
        if answer == GAME_IMAGE:
            self.choose_disc_image()
        elif answer == GAME_FOLDER:
            self.choose_game_folder()

    def ask_game_kind(self) -> str:
        """The prompt itself: :data:`GAME_IMAGE`, :data:`GAME_FOLDER` or
        :data:`GAME_NONE`.

        Three real buttons in a small modal, not a ``QMessageBox`` with
        standard roles, because the two answers are verbs of this product and
        a person reads *Disc image…* faster than *Yes*. It is held on
        ``self._game_prompt`` while it is open so a test presses the widget a
        person presses.
        """
        dialog = QDialog(self)
        dialog.setWindowTitle(GAME_PROMPT_TITLE)
        outer = QVBoxLayout(dialog)
        outer.setSpacing(self.tokens.spacing.md)
        outer.addWidget(body(GAME_PROMPT_QUESTION))
        row = QHBoxLayout()
        row.setSpacing(self.tokens.spacing.sm)
        row.addStretch(1)
        answers = ((GAME_IMAGE_LABEL, GAME_IMAGE, "open-game"),
                   (GAME_FOLDER_LABEL, GAME_FOLDER, "folder"),
                   (GAME_CANCEL_LABEL, GAME_NONE, ""))
        for label, answer, icon in answers:
            # The folder is the primary answer because it is the one this
            # product's own walkthroughs tell a person to make, and because
            # it is the answer the old double ask put *second*.
            row.addWidget(button(
                label, (lambda a=answer: self._answer_game_kind(a)),
                variant="primary" if answer == GAME_FOLDER else "",
                icon_role=icon, tokens=self.tokens))
        outer.addLayout(row)
        self._game_prompt = dialog
        self._game_kind = GAME_NONE
        try:
            dialog.exec()
        finally:
            self._game_prompt = None
            discard(dialog)
        return self._game_kind

    def _answer_game_kind(self, answer: str) -> None:
        self._game_kind = answer
        if self._game_prompt is not None:
            self._game_prompt.accept()

    def choose_disc_image(self) -> None:
        """*File ▸ Open disc image…* (Ctrl+O) — one native chooser.

        The filter is the SDK's own list of what it can open, through
        ``adapter.prefs.image_filters``. This window used to spell
        ``*.iso *.bin *.img *.cso *.nrg`` here, an untested second copy that
        disagreed with the SDK in both directions (measured 2026-09-12): the
        SDK offers eight patterns and four of them — ``*.gcm``, ``*.mdf``,
        ``*.nds``, ``*.xiso`` — could not be chosen in this dialog, while
        ``*.nrg``, which the SDK does not read, could.
        """
        start = ""
        if self.prefs is not None:
            start = self.prefs.directory("open") or ""
        path, _filter = QFileDialog.getOpenFileName(
            self, "Open game — choose a disc image", start,
            self._image_filter())
        if path:
            self.open_game_soon(path)

    def choose_game_folder(self) -> None:
        """*File ▸ Open game folder…* — one native chooser, no file dialog
        in front of it."""
        start = ""
        if self.prefs is not None:
            start = self.prefs.directory("open") or ""
        path = QFileDialog.getExistingDirectory(
            self, "Open game — choose an extracted game folder", start)
        if path:
            self.open_game_soon(path)

    def choose_file(self) -> None:
        """*File ▸ Open file…* — one file that belongs to no game.

        Home has said *"open any file and SRC will tell you what it is"*
        since the Qt shell shipped, and :meth:`open_file` has existed since
        register row RC-C20, but no control reached it: the Tk Explorer's
        *Open…* was not carried over (redesign program 2026-10-22, A1 loss
        1). The filter is every file, because what a file is gets decided
        from its bytes, not from the name the chooser would filter on.
        """
        start = ""
        if self.prefs is not None:
            start = self.prefs.directory("open") or ""
        path, _filter = QFileDialog.getOpenFileName(
            self, "Open file — SRC will say what it is", start,
            "All files (*)")
        if path:
            self.open_file(path)

    def open_game_soon(self, path: str, then: str = "") -> None:
        """:meth:`open_game` for a game a person picked: a worker reads it
        once first (``Session.read_ahead``), so a disc image on a slow drive
        does not stop the window, and the status row says what is happening.
        ``then`` is an address in it to go to.
        """
        if self.nav is None:
            self.bootstrap()

        def opened(_answer) -> None:
            if self.open_game(path) is not None and then:
                self.show_in_source(then)
        name = os.path.basename(path.rstrip("\\/")) or path
        task = self.bridge.run(
            lambda _surface: self.session.read_ahead(path),
            name="opening %s" % name,
            on_done=opened, on_error=opened)
        self._task_progress(task, "", -1.0)

    def open_dropped(self, path: str) -> Node | None:
        """One dropped path, opened the way the File menu would open it.

        A folder is a game folder. A file whose name the SDK lists as a disc
        image goes to :meth:`open_game_soon` too, which reads it on a
        worker: a ``.bin`` that is not a disc then lands on the failed-source
        page, whose *Open it as a file* is the way on, rather than this
        handler reading a multi-gigabyte image on the UI thread to decide.
        Anything else opens on its own (:meth:`open_file`).
        """
        if not path:
            return None
        if os.path.isdir(path) or (os.path.isfile(path)
                                   and self._named_like_disc_image(path)):
            self.open_game_soon(path)
            return None
        if not os.path.isfile(path):
            return None
        return self.open_file(path)

    def _named_like_disc_image(self, path: str) -> bool:
        try:
            from ..adapter import prefs as prefs_mod            # noqa: PLC0415
            rows = prefs_mod.image_filters()
        except Exception:                                       # noqa: BLE001
            return False
        name = os.path.basename(path).lower()
        for _label, patterns in rows:
            for pattern in patterns.split():
                # The SDK's list ends with an *All files* row; a pattern
                # that matches every name says nothing about a disc.
                if pattern in ("*", "*.*"):
                    continue
                if fnmatch.fnmatch(name, pattern.lower()):
                    return True
        return False

    @staticmethod
    def _dropped_paths(mime) -> list[str]:
        """Local paths in the drop, spelled the way the choosers spell them.

        ``QUrl.toLocalFile`` answers with forward slashes and the native
        choosers with backslashes; without the normalization the same file
        opened once each way became two rows under *Files*.
        """
        if mime is None or not mime.hasUrls():
            return []
        return [os.path.normpath(url.toLocalFile()) for url in mime.urls()
                if url.isLocalFile() and url.toLocalFile()]

    def dragEnterEvent(self, event) -> None:                     # noqa: N802
        if self._dropped_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:                      # noqa: N802
        self.dragEnterEvent(event)

    def dropEvent(self, event) -> None:                          # noqa: N802
        paths = self._dropped_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        for path in paths:
            self.open_dropped(path)

    def image_filter(self) -> str:
        """Qt's filter string, composed from the adapter's ``(label, patterns)``.

        The adapter imports no toolkit, so the ``";;"`` spelling is the
        window's half of the job and the list itself is the SDK's.
        """
        try:
            from ..adapter import prefs as prefs_mod            # noqa: PLC0415
            rows = prefs_mod.image_filters()
        except Exception:                                       # noqa: BLE001
            return ""
        return ";;".join("%s (%s)" % (label, patterns)
                         for label, patterns in rows)

    #: The name the chooser helpers used before 2026-09-12; kept bound for one release.
    _image_filter = image_filter

    def open_game(self, path: str) -> Node | None:
        """Open a source, remember it, and select it.

        **Remembered.** Only files opened *inside* a game were ever recorded
        (``Session.open_asset`` calls ``remember_file``), so a person who
        opened their game, browsed it, and came back the next day found
        *Games* empty, nothing in *Recent*, and the file chooser as the only
        way back (WALKTHROUGH_BEGINNER A10) — which is the one thing they do
        every session. The list is the backend's own recent list, through the
        same adapter call the asset route uses.
        """
        if self.nav is None:
            self.bootstrap()
        node = self.nav.open_game(path)
        if node is not None and node.kind == nodes.GAME and                 self.prefs is not None:
            try:
                self.prefs.remember_file(path)
            except Exception:                                   # noqa: BLE001
                pass
        self.nav.select(node, pin=False)
        self.source.reveal(node)
        self.source.expand_node(node)
        if node is not None and node.kind == nodes.GAME:
            self._remember_game_path(path)
            self.source.focus_game(node)
        menus.fill_recent(self)
        return node

    def _restore_game_library(self):
        """Restore explicitly retained sources, independently of file/tab history."""
        from ..adapter.prefs import GAME_LIBRARY_KEY
        retained = self.prefs.remembered(GAME_LIBRARY_KEY, None)
        # **An explicit empty list is a stored answer** (2026-12-11).
        # ``remembered`` reads every empty value as "not stored" so that a
        # blank new key never shadows a legacy one, and so an ejected-to-empty
        # library came back as "never set" and the recent games were migrated
        # into it again on the next launch, the opposite of the December 7
        # decision below. The raw value tells the two apart.
        if retained is None and self.prefs.get(GAME_LIBRARY_KEY, None) == []:
            retained = []
        stored = retained
        if stored is None:
            from ..adapter.tasks_bulk import recent_groups
            _files, games = recent_groups(self.prefs.recent_files())
            stored = [item.locator for item in reversed(games) if item.exists]
        self._library_paths = list(dict.fromkeys(path for path in stored
                                  if isinstance(path, str) and path)) if isinstance(stored, list) else []
        available = []

        def restore(path: str) -> None:
            node = self.nav.open_game(path, behind=True)
            if node.kind == nodes.GAME:
                available.append(node)
                self.source.expand_node(self.nav.games)
                if len(available) == 1 and self.nav.selected is None:
                    self.source.focus_game(node)

        for path in self._library_paths:
            if os.path.isdir(path):
                restore(path)
            elif os.path.exists(path):
                # A disc image is read on the worker first, as when a person
                # opens it (``open_game_soon``): three images on a cold hard
                # drive kept the first window from answering for a minute.
                self.bridge.run(
                    lambda _surface, p=path: self.session.read_ahead(p),
                    name="opening %s" % os.path.basename(path),
                    on_done=lambda _none, p=path: restore(p),
                    on_error=lambda _err, p=path: restore(p))
        if available:
            self.source.focus_game(available[-1])
        # **Written only when it changed** (2026-12-11). This wrote on every
        # bootstrap, so a fresh, read-only launch left a settings file holding
        # `{"srcexplorer.games.library": []}` (`test_default_interface`).
        # The December 7 decision still holds and still needs the stored
        # value to tell "never set" (absent: migrate once from recent games)
        # from "explicitly empty" (`[]`: an ejected library stays empty), so
        # a migration that found nothing is not written: the key stays
        # absent, which is the same answer the next launch would reach. An
        # explicit `[]` is written by `_remember_game_path` (Eject), and a
        # stored list is rewritten only when restoring normalized it.
        if self._library_paths != retained and \
                not (retained is None and not self._library_paths):
            self._remember({GAME_LIBRARY_KEY: self._library_paths})

    def _remember_game_path(self, path, *, remove=False):
        from ..adapter.prefs import GAME_LIBRARY_KEY
        normalize = lambda value: os.path.normcase(os.path.abspath(value))
        paths = [p for p in getattr(self, "_library_paths", []) if normalize(p) != normalize(path)]
        if not remove:
            paths.append(path)
        self._library_paths = paths
        self._remember({GAME_LIBRARY_KEY: paths})

    def open_file(self, path: str) -> Node | None:
        """Open one file that belongs to no game (register RC-C20).

        The *Files* group is the navigator's; this adds the two things a
        window owes such a file and a bare node does not carry: it appears in
        *Recent* like every other opened file, and the tree reveals the row it
        just made — the same pair ``open_game`` owes a game, and the second
        half of WALKTHROUGH_BEGINNER A10 (a thing you opened that you cannot
        find again).
        """
        if self.nav is None:
            self.bootstrap()
        node = self.nav.open_file(path)
        if node is None:
            self.statusBar().showMessage(
                ("%s is a folder. A game's folder opens with Open game…."
                 if os.path.isdir(path) else "%s is not there any more.")
                % (os.path.basename(path.rstrip("\\/")) or path), 8000)
            return None
        if self.prefs is not None:
            try:
                self.prefs.remember_file(path)
            except Exception:                                   # noqa: BLE001
                pass
        self.source.reveal(node)
        menus.fill_recent(self)
        return node

    def run_verb(self, prefix: str) -> bool:
        """Run the current document's verb whose label starts with ``prefix``.

        Slice H's capture harness and any test drive a page through the same
        objects a person clicks: every verb is a ``QAction`` the document
        declared (ARCHITECTURE 2.4), so this needs to know nothing about the
        document itself. Returns ``False`` when no enabled verb matches.
        """
        found = self._verb_named(prefix)
        if found is None and self._pending_open is not None:
            # The document for a just-selected file is still behind the
            # 150 ms open debounce and its phase-1 task, and a verb is only
            # declared when its document is built. A person waits for the
            # page; the harness has to as well.
            self._open_timer.stop()
            self._open_pending()
            if self.bridge is not None:
                self.bridge.wait_until_idle(30.0)
            found = self._verb_named(prefix)
        if found is None:
            return False
        found.run()
        return True

    def _verb_named(self, prefix: str):
        for verb in self.verbs:
            if verb.label.startswith(prefix) and verb.enabled and \
                    verb.run is not None:
                return verb
        return None

    def select(self, node: Node | None, pin: bool = False) -> None:
        if self.nav is None:
            return
        self.nav.select(node, pin=pin)

    def select_key(self, key: str) -> Node | None:
        """Select by node key or by address — the harness's ``select``.

        An address is resolved *through the tree* first (``show_in_source``,
        which loads the levels it needs), so a path that also appears in
        Recent selects the file where it lives rather than the Recent row
        pointing at it."""
        if self.nav is None:
            return None
        node = None
        if ("/" in key or "\\" in key) and not key.startswith(("game:",
                                                              "recent:")):
            node = self.nav.show_in_source(key)
        if node is None:
            node = self.nav.node_for(key)
        if node is not None:
            self.nav.select(node)
            self.source.reveal(node)
        return node

    def close_selection(self) -> None:
        """Ctrl+W closes the selected tabs, or the current one, and leaves the
        game open."""
        selected = self.document_strip.tabs.selected()
        if len(selected) > 1:
            self.close_documents(selected)
        elif self.document_strip.tabs.currentIndex() >= 0:
            self.close_document(self.document_strip.tabs.currentIndex())

    def source_shown(self) -> Node | None:
        """The game *Close source and its documents* is about, or ``None``."""
        if self.nav is None:
            return None
        return self._game_of(self._shown)

    def _game_of(self, node: Node | None) -> Node | None:
        game = node.game() if node is not None else None
        if game is None and node is not None and node.kind == "research":
            route = self._open_documents.get(self._document_key)
            locator = route[2].replace("\\", "/").lower() if route and route[2] else ""
            for candidate in self.nav.game_nodes():
                prefix = candidate.path.replace("\\", "/").lower().rstrip("/")
                if locator == prefix or locator.startswith(prefix + "/") or locator.startswith(prefix + "!"):
                    game = candidate
                    break
        return game

    def close_source(self, target=None) -> None:
        """Close a source and all of its owned documents."""
        node = target if isinstance(target, Node) else self._shown
        game = self._game_of(node)
        if game is None:
            return
        def owned(subject):
            return subject is not None and (subject is game or subject.game() is game)
        source_prefix = game.path.replace("\\", "/").lower().rstrip("/")
        def owned_route(route):
            locator = route[2].replace("\\", "/").lower() if route[2] else ""
            return owned(route[0]) or bool(locator and (locator == source_prefix or
                locator.startswith(source_prefix + "/") or locator.startswith(source_prefix + "!")))
        keys = [key for key, route in self._open_documents.items() if owned_route(route)]
        purged_subjects = {id(self._open_documents[key][0]) for key in keys}
        if any(not self.editing.may_discard(self._document_cache[key][0])
               for key in keys if key in self._document_cache):
            return
        self.document_strip.mark_unavailable(keys)
        for key in keys:
            entry = self._document_cache.pop(key, None)
            self._open_documents.pop(key, None)
            self.editing.drop(key)
            if entry is not None:
                if entry[0] is self._document:
                    self.doc_lay.removeWidget(self._document)
                    self._document = None
                discard(entry[0])
        self._workspace_subjects = {k: n for k, n in self._workspace_subjects.items()
                                    if not owned(n) and id(n) not in purged_subjects}
        from .documents import research
        focus = research._FOCUS.replace("\\", "/").lower()
        if focus == source_prefix or focus.startswith(source_prefix + "/") or focus.startswith(source_prefix + "!"):
            research.focus("")
        self._history = [route for route in self._history if not owned_route(route)]
        self._history_index = len(self._history) - 1
        for address in list(self._views):
            subject = self.nav.find_by_address(address)
            if owned(subject):
                self._views.pop(address, None)
        self.addon.closed(self, game)
        self.nav.close_game(game)
        self._remember_game_path(game.path, remove=True)
        self._requested_workspace = "Library"
        self._set_document(None)

    def _source_selection_count(self, count):
        """Several rows have a page of their own, over the one that is shown.
        With one row left, that row's page is shown."""
        from .documents import several                          # noqa: PLC0415
        if count > 1:
            self._open_timer.stop()
            if self.session is not None:
                self.session.cancel_superseded(keep="")
            self._end_several()
            self._several = several.build(
                self._context_for(None), self.source.selected_nodes(),
                self.export_selection)
            if self._document is not None:
                self._document.hide()
            self.doc_lay.addWidget(self._several, 1)
            self._several.show()
            self.breadcrumb.set_chain([])
            said = "%s selected" % counted(count, "row")
            self.inspector.show_nothing(said, several.ONE_BY_ONE)
            self.status_right.setText(said)
        elif self._several is not None:
            self._end_several()
            node = next(iter(self.source.selected_nodes()), None)
            if node is not None and self.nav.selected is not node:
                self.nav.select(node)
            else:                       # its file may not have been read yet
                self._selection_changed(self.nav.selected)

    def _end_several(self) -> None:
        page, self._several = self._several, None
        if page is None:
            return
        self.doc_lay.removeWidget(page)
        page.hide()
        page.deleteLater()
        if self._document is not None:
            self._document.show()
            node = self._shown
            if node is not None and node.kind not in ("settings", "research"):
                self.breadcrumb.set_chain(self.nav.crumbs_for(node))

    def export_selection(self, selected, mode="raw", told=None):
        """Write what these rows stand for into a new folder. ``told`` gets
        the outcome too: ``(sentence, folder)``."""
        from ..adapter import tasks_bulk
        from .documents import several
        files = [several.files_of(node) for node in selected]
        entries = [(address, name) for rows in files for address, name, _f in rows]
        if not entries or not all(files):
            self.statusBar().showMessage(several.NOT_FILES, 6000)
            return
        destination = QFileDialog.getExistingDirectory(self, "Export copies — choose a folder outside the game")
        if not destination:
            return
        roots = [node.game().path if node.game() is not None else os.path.dirname(node.address.split("!", 1)[0])
                 for node in selected]
        def run(surface):
            return tasks_bulk.export_files(entries, destination, roots, mode, surface)
        def done(result):
            def some(names):
                return ", ".join(names[:3]) + ("…" if names[3:] else "")
            failed, same = result["errors"], result["same"]
            cut = result.get("cut")
            said = " · ".join(filter(None, (
                "Exported %s to %s" % (counted(len(result["files"]), "file"),
                                       result["outdir"]),
                "%s could not be exported: %s" % (
                    counted(len(failed), "file"),
                    some([name for name, _why in failed])) if failed else "",
                "the disc image ends too early and holds only a part of: %s"
                % some(cut) if cut else "",
                "in a track that is there already: %s" % some(same)
                if same else "")))
            folder = result["outdir"] if result["files"] else ""
            self.notify(said, folder)
            if told is not None:
                told(said, folder)
        self.bridge.run(run, writes=True, name="Export selected files", key="batch-export", on_done=done, cancellable=True)

    def focus_filter(self) -> None:
        """*Ctrl+F*: the Find box of the text the keyboard is in, or the
        tree's filter."""
        from PySide6.QtWidgets import QApplication               # noqa: PLC0415
        at = QApplication.focusWidget()
        while at is not None and not hasattr(at, "focus_find"):
            at = at.parentWidget()
        if at is not None:
            at.focus_find()
            return
        if getattr(self, "source", None) is not None:
            self.source.focus_filter()

    def show_research(self) -> None:
        self._remember_research_origin()
        from .documents import research                         # noqa: PLC0415
        # Three tabs called *Research* were the workspace, the page of no
        # file, and the page of one.
        focus = research._FOCUS or getattr(self.session, "current", "") or ""
        about = focus.replace("\\", "/").rstrip("/").rpartition("/")[2] \
            if self.session and self.session.view(focus) is not None else ""
        self._show_synthetic("research", "Research · %s" % about
                             if about else "Research",
                             "How a file is laid out, byte by byte, and what that reading rests on.")

    def _remember_research_origin(self) -> None:
        node = self._shown
        if node is None or node.kind == "research" \
                or self.addon.is_research(node):
            return
        if node.kind == nodes.ASSET:
            # The file on screen, which is not the last one that was read
            # when its page came back from the cache (2026-12-23).
            from .documents import research                     # noqa: PLC0415
            research.focus(node.address)
        view = self._views.get(node.address)
        game = node.game()
        build = getattr(view, "build", None) or (
            getattr(game.data, "build", None) if game else None)
        # An unrecognized source must not inherit the last recognized build.
        self._research_origin = (build, node.display)

    def show_about(self) -> None:
        """*Help › About* — the Settings document, opened on its About tab."""
        self.show_settings("About")

    def show_settings(self, tab: str = "") -> None:
        """Settings · About · Diagnostics (slice J).

        Which tab is a property of the *request*, not of the node, so it is
        handed to the document's module before the node is built — a document
        is given a node and a context and nothing else (``documents/base.py``).
        """
        from .documents import settings as settings_document    # noqa: PLC0415
        settings_document.show_tab(tab)
        self._show_synthetic("settings", "Settings",
                             "Preferences, the diagnostic bundle, and what "
                             "this build is.")

    def _show_synthetic(self, kind: str, display: str, detail: str) -> None:
        """A document about no selection (Research, Settings)."""
        node = Node(kind=kind, key=("guide:" + detail if kind == "guide" else kind), display=display, detail=detail, path=detail if kind == "guide" else "")
        self._set_document(node)

    # ------------------------------------------------------------- selection
    def _selection_changed(self, node: Node | None) -> None:
        self.inspector.show_node(node, self._views.get(node.address)) \
            if node is not None else self.inspector.show_nothing()
        if node is not None and self.nav is not None:
            self.inspector.set_pinned(self.nav.is_pinned(node),
                                      enabled=self.nav.can_pin(node))
        self.status_right.setText(self._status_line(node))
        self.source.follow(node)
        self._open_timer.stop()
        # **The reader moved on, and so does the work.** Arrowing down a file
        # list queues one open — and one enrich behind it — per row on the
        # source's single lane, so by the time a person stops on the row they
        # wanted, the lane is still working through the rows they passed.
        # ``cancel_superseded`` drops those while they are still *queued*:
        # ``Worker._run`` raises before it calls ``fn``, so nothing is read,
        # ``on_done`` never runs, and no view is half made. The locator this
        # selection is about is kept, which is what makes a second selection
        # of the same row free rather than a cancel-and-resubmit.
        if self.session is not None:
            self.session.cancel_superseded(
                keep=node.address if node is not None
                and node.kind == nodes.ASSET else None)
        if node is not None and node.kind == nodes.ASSET and \
                node.address not in self._views:
            self._pending_open = node
            self._open_timer.start()

    def _document_changed(self, node: Node | None, pinned: bool) -> None:
        """The page of the row that was chosen. Choosing the row that is
        already shown changes nothing: a click is a press, which selects, and
        a release, which selected again and built the page a second time,
        without the paint and the hidden parts (2026-12-23).

        Only for what the tree lists: the page of a mod, a patch, or a
        project chooses its own row to be built again."""
        entry = self._document_cache.get(self._document_key)
        if node is not None and node is self._shown and entry is not None \
                and node.kind in (nodes.GAME, nodes.SHELF, nodes.CONTAINER,
                                  nodes.CAR, nodes.TRACK, nodes.ASSET,
                                  nodes.RECENT, nodes.FAILED_SOURCE) \
                and entry[0] is self._document \
                and self._requested_workspace is None \
                and entry[3] == id(self._views.get(node.address)):
            return
        self._set_document(node, pinned)

    def _inspector_pin(self, on: bool) -> None:
        """The inspector's *Pin* is the navigator's pin of the row it shows
        (2026-10-24: the context menu's pin and this tick were two
        states). The tick asks; the navigator decides; ``pinsChanged`` puts
        every control, this tick included, back in step."""
        if self.nav is None:
            return
        node = self.inspector._last[0]
        if node is None:
            return
        if on != self.nav.is_pinned(node):
            self.toggle_pin(node)
        self._pins_changed()

    #: What the status bar says when a pin is made: where to find it, which
    #: is the question that went unanswered (2026-10-24).
    PINNED_MESSAGE = "Pinned %s. It is listed under Pinned at the top of " \
                     "the tree."

    def toggle_pin(self, node: Node | None = None) -> bool:
        """Pin or unpin ``node`` (the selection by default) -- the one route
        the context menu, *Edit*, and the inspector's tick all take. A new
        pin is revealed under *Pinned*, and the status bar says where it
        went. Returns whether it is pinned afterwards."""
        if self.nav is None:
            return False
        node = node or self.nav.selected
        if node is None:
            return False
        on = self.nav.toggle_pin(node)
        if on:
            self.statusBar().showMessage(self.PINNED_MESSAGE % node.display,
                                         6000)
            if getattr(self, "source", None) is not None:
                self.source.expand_node(self.nav.pinned_group)
        else:
            self.statusBar().showMessage("Unpinned %s." % node.display, 4000)
        return on

    def _activate(self, node: Node) -> None:
        """Double-click or Enter: show it and, for a file, open it now rather
        than after the arrow-key debounce."""
        if self.nav is None:
            return
        if node.kind == nodes.RECENT:
            self.show_in_source(node.address)
            return
        if self.nav.selected is not node:
            self.nav.select(node)
        if self._pending_open is not None:
            self._open_timer.stop()
            self._open_pending()

    def _pins_changed(self) -> None:
        """Every control that shows the pin redraws from the navigator."""
        if self.nav is None:
            return
        node = self.inspector._last[0]
        self.inspector.set_pinned(bool(node is not None
                                       and self.nav.is_pinned(node)),
                                  enabled=node is not None
                                  and self.nav.can_pin(node))
        shown = self._shown
        self.breadcrumb.set_pinned(
            shown is not None and self.nav.is_pinned(shown),
            self._release_pin)
        menus.fill_edit(self)

    def _open_pinned(self, record: dict) -> None:
        """A *Pinned* row whose thing is not in the tree: open the game it
        lives in (or the thing itself, when it is a game), then select it."""
        if self.nav is None:
            return
        where = record.get("game") or record.get("address") or ""
        if where and os.path.exists(where.split("!", 1)[0]):
            self.show_in_source(where)
            key = record.get("key", "")
            target = self.nav.node_for(key) if key else None
            if target is None and record.get("address"):
                target = self.nav.show_in_source(record["address"])
            if target is not None and target.kind != nodes.RECENT:
                self.nav.select(target)
                return
        self.statusBar().showMessage(
            "SRC cannot find %s where it was pinned. Unpin it from its "
            "menu, or open its game again." % (record.get("display")
                                               or "this row"), 6000)

    def _node_updated(self, node: Node) -> None:
        """A measurement landed on a row that is already on screen.

        Health takes 0.2–1.6 s and the game's car names 0.65 s, so a document
        opened before they arrive is a document showing *not checked*. When
        the answer lands it replaces the sentence in place — the same node,
        the same document, one more fact (UXRN D10: status is never stale)."""
        if self.nav is not None and self.nav.selected is node:
            self.inspector.show_node(node, self._views.get(node.address))
        if self._shown is node:
            self._set_document(node, bool(self.nav and self.nav.pinned))
        self.reset_header()
        if getattr(self, "source", None) is not None:
            self.source.refresh_problem_state()

    def _set_document(self, node: Node | None, pinned: bool = False) -> None:
        """Show a document, keeping the ones already built."""
        from .workbench import workspace_for
        from .documents import workspaces
        self._end_several()
        previous = self._shown
        workspace = self._requested_workspace or workspace_for(
            node, self.workspace, self._shown)
        self._requested_workspace = None
        self.workspace = workspace
        subject = node.key if node is not None else "workspace:" + workspace
        if node is not None and node.kind == "research":
            from .documents import research
            subject += ":" + (research._FOCUS or getattr(self.session, "current", "") or "")
        # One file by either slash is one page.
        key = (subject if node is None or node.kind != "research"
               else subject.replace("\\", "/"),)
        signature = (self.advanced, self.tokens.name, self.tokens.density.value, self.tokens.text_scale)
        stamp = id(self._views.get(node.address)) if node is not None else 0
        if self._document is not None:
            self.doc_lay.removeWidget(self._document)
            self._document.hide()
        self._shown = node
        self.addon.shown(self, node)
        entry = self._document_cache.get(key)
        refresh = (node is not None and node.kind in ("settings", *self.addon.fresh_kinds)) or (entry is not None and (entry[3] != stamp or entry[4][0] != signature[0])) or (
            previous is node and not self._restoring_document)
        waits = entry is not None and node is not None \
            and node.kind == nodes.ASSET and self.session.gave_back(node.address)
        if waits:
            self._read_again(node, entry[0], refresh)
        if entry is not None and (waits or not refresh) and node is not None:
            widget, verbs, state, _, _ = entry
            qss.wake(widget)
            if entry[4] != signature:
                from .appearance import update_document
                update_document(widget, self.tokens)
                self._document_cache[key] = (widget, verbs, state, stamp, signature)
            self.verbs = verbs
            activation = getattr(widget, "on_activate", None)
            if activation is not None:
                activation()
            if getattr(widget, "fill_in", None) is not None:
                self._connect_again(node)
            self.addon.restore_page_state(self, node, state)
            if waits and refresh:
                self._document_cache[key] = entry       # still to be built
        else:
            self.verbs = []
            ctx = self._context_for(node)
            ctx.drafts = self.editing.for_document(key)
            task = _current_task(entry[0]) if entry is not None else ""
            facet = _facets(entry[0]) if entry is not None else None
            facet = facet.tabText(facet.currentIndex()) if facet else ""
            ctx.kept_views = _views_of(entry[0], entry[3] == stamp) \
                if entry is not None else {}
            widget = document_for(ctx) if node is not None else workspaces.build(self, workspace, ctx)
            # A rebuild of the same subject keeps the task the person was on
            # (2026-12-11). Task tabs came with the work surface (December
            # 6), and every rebuild (a health verdict landing, Advanced, a
            # re-select) put the page back on its first task: the controls of
            # the task in use vanished under the person
            # (``test_controlgate_qt``, *asset (advanced)*).
            _select_task(widget, task)
            facets = _facets(widget)
            for at in range(facets.count() if facets and facet else 0):
                if facets.tabText(at) == facet:
                    facets.setCurrentIndex(at)
            self.verbs = ctx.verbs
            state = self.addon.page_state(self)
            if entry is not None:
                discard(entry[0])
            self._document_cache[key] = (widget, self.verbs, state, stamp, signature)
        self._document_cache[key] = self._document_cache.pop(key)   # the newest
        self._document = widget
        self._document_key = key
        self._room.start()
        self.editing.bind(key, widget)
        self._open_documents[key] = (node, workspace, subject.split(":", 1)[1] if node is not None and node.kind == "research" else "")
        if node is not None:
            self._workspace_subjects[workspace] = node
        self.doc_lay.addWidget(widget, 1)
        widget.show()
        self._reflow()
        crumbs = self.nav.crumbs_for(node) if self.nav and node else []
        if node is None or node.kind in ("settings", "research") \
                or self.addon.is_research(node):
            crumbs = []
        self.breadcrumb.set_chain(crumbs)
        menus.fill_edit(self)
        self.reset_header()
        self.setWindowTitle("%s — %s" % (node.display, WINDOW_TITLE)
                            if node is not None else WINDOW_TITLE)
        # ``pinned`` is what callers still pass; the breadcrumb asks the
        # navigator, which is the one place the pin lives (2026-10-24).
        pinned = bool(node is not None and self.nav is not None
                      and self.nav.is_pinned(node))
        self.breadcrumb.set_pinned(pinned, self._release_pin)
        self.document_strip.show_document(key, node, workspace,
                                          self.tab_title(node))
        route = self._open_documents[key]
        focus = route[2]
        source = node.game().path if node is not None and node.game() is not None else ""
        if focus and not source:
            source = next((game.path for game in self.nav.game_nodes()
                           if focus.replace("\\", "/").lower().startswith(game.path.replace("\\", "/").lower())), "")
        self.document_strip.set_route(key, focus=focus, source=source)
        if not self._restoring_document:
            route = self._open_documents[key]
            if self._history_index < 0 or self._history[self._history_index] != route:
                self._history = self._history[:self._history_index + 1] + [route]
                self._history_index = len(self._history) - 1
        self.workbench_bar.update_state()
        self.editing.refresh()
        # A four-second message about a pin was still on screen in the
        # 1920 pass of `05`, long after the pin was released: nothing
        # cleared it (AUD 3 #10's class, "the status bar outlives its
        # tasks"). A new page is the event that retires it.
        self.statusBar().clearMessage()

    def activate_workspace(self, name: str) -> None:
        from .workbench import WORKSPACES
        if name not in WORKSPACES:
            return
        if name == "Research":
            self._remember_research_origin()
            if self._shown is not None and self._shown.kind == nodes.ASSET:
                # The page of the file on screen. The last page of Research
                # was shown before, with this file's bytes under that one's
                # name (2026-12-25).
                self.show_research()
                return
        # The workspace a person is in already: its first page, not the thing
        # they are looking at. A game that would not open is no place to
        # come back to either.
        node = self._workspace_subjects.get(name) \
            if name != self.workspace and (
                self.addon.returns_to_subject or
                name not in ("Vehicle", "Track & World")) else None
        if node is not None and node.kind == nodes.FAILED_SOURCE:
            node = None
        self._requested_workspace = name
        if node is not None:
            self.nav.select(node)
        else:
            self._set_document(None)

    def browse_workspace_game(self, game: Node, workspace: str) -> None:
        """Start with a game already in the library, using its real tree."""
        children = self.nav.children_of(game)
        family = {"Vehicle": "car", "Track & World": "track"}.get(workspace)
        target = next((n for n in children if n.kind == "shelf" and
                       isinstance(n.data, tuple) and n.data[0] == family), None)
        if target is None:
            folders = {"Vehicle": {"RACECARS", "VEHICLES", "CARS"},
                       "Track & World": {"TRACKS"}}.get(workspace, set())
            target = next((n for n in children if n.display.upper() in folders), game)
        self._requested_workspace = workspace
        self._select_and_expand(target)

    def restore_document(self, key) -> None:
        route = self._open_documents.get(key)
        if route is None:
            return
        node, workspace, focus = route
        if focus:
            from .documents import research
            research.focus(focus)
        self._requested_workspace = workspace
        self._restoring_document = True
        try:
            if node is not None and self.nav is not None:
                self.nav.select(node)
            else:
                self._set_document(None)
        finally:
            self._restoring_document = False

    def _remember_tab_state(self):
        self._tab_state_dirty = True
        self._tab_state_timer.start()

    def _flush_tab_state(self):
        self._tab_state_timer.stop()
        if self._tab_state_dirty:
            self._remember({"srcexplorer.tabs": self.document_strip.snapshot()})
            self._tab_state_dirty = False

    def close_documents(self, keys):
        removed = False
        self._closing_document_batch = True
        try:
            with self.document_strip.batch_update():
                for key in keys:
                    index = self.document_strip.index_of(key)
                    if index < 0:
                        continue
                    self.close_document(index)
                    if self.document_strip.index_of(key) >= 0:
                        break                 # Cancel protects the rest of the batch.
                    removed = True
        finally:
            self._closing_document_batch = False
        if removed:
            self._restore_after_close()

    def _waiting_source_available(self, record):
        source = record.get("source", "")
        if not source:
            if record.get("kind") in ("workspace", "research", "settings") \
                    or not record.get("locator") and not record.get("focus"):
                return True
            locator = record.get("locator", "")
            from ..adapter.tasks_bulk import standalone_available
            return standalone_available(locator)
        normalized = os.path.normcase(os.path.abspath(source))
        return any(os.path.normcase(os.path.abspath(game.path)) == normalized
                   for game in self.nav.game_nodes())

    def _resolve_waiting_tabs(self):
        self.document_strip.resolve_waiting(self._waiting_source_available)

    def _activate_waiting_tab(self, record):
        if not self._waiting_source_available(record):
            self.statusBar().showMessage("Waiting for %s. Open that game to resume this pinned tab." %
                                         (record.get("source") or record.get("title")), 8000)
            return
        kind = record.get("kind")
        if kind == "workspace" or not record.get("locator") and not record.get("focus"):
            if not self.addon.reopen(self, record):
                self.activate_workspace(record.get("workspace") or "Library")
            return
        focus = record.get("focus")
        if kind == "research" and focus:
            from .documents import research
            research.focus(focus)
            self.show_research()
            return
        self._requested_workspace = record.get("workspace") or None
        locator = record.get("locator") or focus
        if not record.get("source") and self.addon.reopen(self, record):
            return
        if not record.get("source") and kind == "asset":
            self.open_file(locator)
        else:
            self.show_in_source(locator)

    def tab_title(self, node) -> str:
        """What the tab of ``node`` is called: a file by the car or the track
        it belongs to, or six files called ``STREAMED.DAT`` are one name."""
        if node is None:
            return ""
        view = self._views.get(node.address) \
            if node.kind == nodes.ASSET else None
        return getattr(view, "tab", "") or node.display

    def _retitle_tabs(self) -> None:
        """A second game of one title gives the first a longer label."""
        for key, (node, _workspace, _focus) in self._open_documents.items():
            if node is not None and self.document_strip.index_of(key) >= 0:
                self.document_strip.set_route(key, title=self.tab_title(node))

    #: How many triangles the pages out of sight may hold. A track of
    #: Burnout 3 is 300,000 to 700,000 and a third of a gigabyte, and every
    #: track that was looked at used to be kept until its tab was closed.
    KEPT_TRIANGLES = 1_500_000

    #: From how many triangles on the file behind a page out of sight gives
    #: back what it holds decoded, which its view has a copy of. For a track
    #: of Burnout Revenge that is 180 to 390 MB; a car reads too fast to tell.
    HEAVY_FILE = 100_000

    def _let_go(self) -> None:
        """Take the scenes back from the pages not looked at for longest. The
        pages stay as they were left, with everything on them, and read the
        scene again when they are shown."""
        viewport = sys.modules.get("srcexplorer.view3d.viewport")
        if viewport is None:                 # no page has shown a scene yet
            return
        held = 0
        for key in reversed(list(self._document_cache)):
            if key == self._document_key:
                continue
            page = self._document_cache[key][0]
            for view in page.findChildren(viewport.Viewport):
                weight = view.weight()
                held += weight
                if weight > self.HEAVY_FILE:
                    self.session.let_go(view.source)
                if weight and held > self.KEPT_TRIANGLES and \
                        not self.editing.unfinished(key) and view.let_go():
                    held -= weight
                    # Qt ends a view's drawing context when its page changes
                    # window, and only then does the graphics driver give its
                    # part back, 0.06 GB for each track.
                    home = page.parentWidget()
                    page.setParent(None)
                    page.setParent(home)
        if self._closed_heavy:
            # A page and what works for it hold each other, so Python keeps
            # both until it next looks for such rings: 250 to 570 MB after a
            # track, for as long as nothing else happens. This takes 0.2 s.
            self._closed_heavy = False
            gc.collect()

    def _read_again(self, node: Node, page: QWidget, build: bool) -> None:
        """The file of a page that is shown again, on a worker: what it gave
        back takes a second or two. A page that has to be built again, for
        *Advanced* for one, stays as it was until then."""
        asset = self.session.asset(node.address)

        def read(_surface) -> None:
            getattr(asset, "previews")

        def done(_none) -> None:
            if build and self._document is page:
                self._set_document(node)
        self.bridge.run(read, name="reading %s again" % node.display,
                        key=node.address, on_done=done)

    def _is_heavy(self, page: QWidget) -> bool:
        viewport = sys.modules.get("srcexplorer.view3d.viewport")
        return viewport is not None and any(
            view.weight() > self.HEAVY_FILE
            for view in page.findChildren(viewport.Viewport))

    def close_document(self, index: int) -> None:
        key = self.document_strip.tabs.tabData(index)
        entry = self._document_cache.get(key)
        if entry is not None and not self.editing.may_discard(entry[0]):
            return
        self.document_strip.remove_document(key, explicit=True)
        route = self._open_documents.pop(key, None)
        self._document_cache.pop(key, None)
        self.editing.drop(key)
        if entry is not None:
            subject = route[0] if route else None
            self._workspace_subjects = {n: s for n, s in self._workspace_subjects.items() if s is not subject}
            self.addon.closed(self, subject)
            if entry[0] is self._document:
                self.doc_lay.removeWidget(self._document)
                self._document = None
            if self._is_heavy(entry[0]):
                self._closed_heavy = True
                self._room.start()
            discard(entry[0])
        self._release_closed_file(route[0] if route else None)
        if not getattr(self, "_closing_document_batch", False):
            self._restore_after_close()

    def _release_closed_file(self, subject) -> None:
        """Closing a file's document closes the file, not its source.

        Until the document strip (2026-12-06), *Close* on a file popped its
        view and called ``Session.close`` for it, so the container chain went
        back to what it was before the file was opened (T21, register
        ``test_container_chain_qt``). ``close_document`` kept the tab half
        and lost this half: a closed member stayed open in the session and
        its level stayed in the chain with no document showing it. A game is
        left open ("preserving the open source"), and a file another open
        document still shows is left alone.

        **Only an asset's own tab, only the file, only its work**
        (2026-12-12, review of the December 11 change). A car, track, or
        shelf node answers to its game's path, so only an asset subject
        releases. Another document "still shows" the file when its route
        names the address, as a node or as the Research focus (``route[2]``),
        not only when it holds the same node object. And the release is
        ``Session.release``, not ``Session.close``: closing moves the epoch
        every file's work is checked against, which refused the second phase
        of another file still being read (``test_tab_release``)."""
        if subject is None or subject.kind != nodes.ASSET or self.session is None:
            return
        address = getattr(subject, "address", "")
        if not address or address not in self._views:
            return
        if any(route[2] == address or (route[0] is not None and
                                       getattr(route[0], "address", "") == address)
               for route in self._open_documents.values()):
            return
        self._views.pop(address, None)
        self.session.release(address)

    def _restore_after_close(self):
        """The page of the tab in front, or of another one that has a page. A
        pinned tab of a game that was ejected waits without one, and was all
        that was left: the window was empty, under the closed file's name."""
        tabs = self.document_strip.tabs
        keys = [tabs.tabData(tabs.currentIndex())] + [
            tabs.tabData(k) for k in range(tabs.count())]
        key = next((k for k in keys if k in self._open_documents), None)
        if key is not None:
            self.restore_document(key)
        else:
            self._shown = None
            self._requested_workspace = "Library"
            self._set_document(None)

    def go_history(self, step: int) -> None:
        index = self._history_index + step
        if not 0 <= index < len(self._history):
            return
        self._history_index = index
        node, workspace, focus = self._history[index]
        if focus:
            from .documents import research
            research.focus(focus)
        self._requested_workspace = workspace
        self._restoring_document = True
        try:
            if node is not None:
                self.nav.select(node)
            else:
                self._set_document(None)
        finally:
            self._restoring_document = False
        self.workbench_bar.update_state()

    def scope_subjects(self, family: str) -> None:
        if not family:
            self.source.set_family("")
            self.source.set_lens("tree")
            self.source.filter_box.clear()
            self.activate_workspace("Library")
            return
        if family == "asset":
            self.activate_workspace("Assets & Media")
            return
        kind_name = "Vehicles" if family == "car" else "Tracks"
        for game in self.nav.game_nodes():
            shelf = next((n for n in game.children if n.kind == "shelf" and n.display == kind_name), None)
            if shelf is not None:
                self.source.reveal(shelf)
                self._requested_workspace = "Vehicle" if family == "car" else "Track & World"
                self.select(shelf)
                return
        self.activate_workspace("Vehicle" if family == "car" else "Track & World")

    def open_guide(self, doc) -> None:
        if doc.exists:
            node = Node(kind="guide", key="guide:" + doc.filename,
                        display=doc.title, detail=doc.promise, path=doc.path)
            self._requested_workspace = "Learn"
            self._set_document(node)

    def show_commands(self) -> None:
        from .workbench import CommandDialog
        CommandDialog(self).exec()

    def _release_pin(self) -> None:
        """The breadcrumb's *Pinned* control: unpin the page on screen."""
        if self.nav is not None and self._shown is not None:
            self.nav.unpin(self._shown)

    def _context_for(self, node: Node | None) -> DocumentContext:
        target = node if node is not None else Node(kind="home", key="home",
                                                    display="Home")
        ctx = DocumentContext(
            node=target, tokens=self.tokens, session=self.session,
            bridge=self.bridge, navigator=self.nav, prefs=self.prefs,
            playback=getattr(self, "playback", None),
            advanced=self.advanced,
            view=self._views.get(target.address) if target.address else None,
            resume=self._halted.get(target.address),
            open_game=self.choose_game,
            show_in_source=self.show_in_source, select=self._select_and_expand,
            notify=self.notify, open_guide=self.open_guide,
            media_previous=lambda n=target: self._navigate_media(n, -1),
            media_next=lambda n=target: self._navigate_media(n, 1),
            track_only_file=target.address.replace("\\", "/").casefold() in getattr(self, "_track_only_files", set()),
            track_only_file_changed=lambda only, address=target.address: self._remember_track_only_file(address, only),
            request_track_only_file=self._remember_track_only_file,
            track_whole_shown=lambda address=target.address: address.replace("\\", "/").casefold() not in getattr(self, "_track_only_files", set()),
            media_navigation_state=lambda n=target: (
                self._media_neighbor(n, -1) is not None,
                self._media_neighbor(n, 1) is not None))
        # Here and not at one caller: a menu asks for a context too.
        self.addon.context(self, ctx, node)
        return ctx

    def notify(self, message: str, folder: str = "") -> None:
        """Window-level completion feedback survives navigation and document
        close. ``folder`` puts *Open folder* beside it."""
        from shiboken6 import isValid
        if isValid(self):
            self.statusBar().showMessage(message, 30000 if folder else 12000)
            self._status_folder = folder
            self.status_open.setVisible(bool(folder))

    def open_track_components(self, path: str) -> None:
        """Open the whole track a folder or a track file belongs to."""
        from ..adapter import tasks_track_scene
        offer = tasks_track_scene.offer(path)
        if not offer.supported:
            self.notify(offer.reason)
            return
        self._remember_track_only_file(offer.world, False)
        self.show_in_source(offer.world)
        # An already-open document keeps its camera and selection. New ones
        # consume the context flag when their asynchronous scene is built.
        from PySide6.QtWidgets import QAbstractButton
        for key, route in self._open_documents.items():
            subject = route[0]
            if subject is None or subject.address.replace("\\", "/").casefold() != offer.world.replace("\\", "/").casefold():
                continue
            entry = self._document_cache.get(key)
            if entry:
                for control in entry[0].findChildren(QAbstractButton, "onlyThisFile"):
                    control.setChecked(False)

    def _remember_track_only_file(self, address: str, only: bool) -> None:
        """The *Only this file* choice of a track file, for this session."""
        files = getattr(self, "_track_only_files", set())
        key = address.replace("\\", "/").casefold()
        if only:
            files.add(key)
        else:
            files.discard(key)
        self._track_only_files = files

    def _media_neighbor(self, node: Node, direction: int) -> Node | None:
        """Known sibling video order, without loading folders or probing payloads."""
        parent = node.parent
        if parent is None:
            return None
        siblings = [n for n in parent.children if n.family == "video" and not n.expandable]
        index = next((i for i, n in enumerate(siblings) if n.key == node.key), -1)
        wanted = index + (-1 if direction < 0 else 1)
        return siblings[wanted] if index >= 0 and 0 <= wanted < len(siblings) else None

    def _navigate_media(self, node: Node, direction: int) -> None:
        sibling = self._media_neighbor(node, direction)
        if sibling is not None:
            self._select_and_expand(sibling)

    def _select_and_expand(self, node: Node) -> None:
        self.nav.select(node)
        self.source.reveal(node)
        self.source.expand_node(node)

    def show_in_source(self, address: str) -> None:
        """Walk an address back into the tree, opening its game if need be.

        A *Recent* row naming a game SRC does not currently have open
        resolved to nothing and the click did nothing at all — the second
        half of WALKTHROUGH_BEGINNER A10. What a path *is* stays the
        adapter's answer (``Session.identity_of``, 0.001–0.008 s, no hashing);
        the shell only decides that a game is opened as a game.
        """
        node = self.nav.show_in_source(address) if self.nav else None
        if node is None or node.kind == nodes.RECENT:
            # Nothing in the tree holds this address, or the only thing that
            # does is the Recent row that pointed at it: the navigator falls
            # back to that row when the game it belongs to is not open
            # (``Navigator.show_in_source``), which is exactly the case a
            # person is in on their second launch.
            row, node = node, self._open_source_at(address)
            if node is None:
                if row is not None and self.nav.selected is not row:
                    self.nav.select(row)            # its page says the rest
                return
        self.nav.select(node)
        self.source.reveal(node)

    def _open_source_at(self, address: str) -> Node | None:
        """Open what is at ``address``, which nothing open holds: a game as a
        game, a file inside a disc image through its image, and any other file
        by itself. ``None`` while an image is read, and for nothing there."""
        if not address or self.session is None:
            return None
        host, _sep, inner = address.partition("!")
        try:
            identity = self.session.identity_of(host)
        except Exception:                                       # noqa: BLE001
            identity = None
        kind = getattr(identity, "kind", "missing")
        if inner:
            if kind == "image" and self.nav._game_for(host) is None:
                self.open_game_soon(host, then=address)
                return None
            kind = "missing"        # the open image does not hold it
        if kind in ("folder", "image"):
            return self.open_game(address)
        if kind != "missing":
            return self.open_file(address)
        self.statusBar().showMessage(
            "%s is not where it was the last time."
            % os.path.basename(address.replace("!", "/").rstrip("\\/")), 8000)
        return None

    def _go_to_key(self, key: str) -> None:
        self.select_key(key)

    # -------------------------------------------------------- opening assets
    def _open_pending(self) -> None:
        """Phase 1 for the selected file, on the source's own lane.

        ``cancellable=True`` is honest in both halves and differently in each:
        phase 1 is one ``OpenAsset`` call with no interior poll, so what it
        buys is the **queued drop** — the case that actually happens when a
        person arrows through a list faster than a one-thread lane can read;
        phase 2, the enrichment the session chains behind it, polls at both of
        its slow doors and commits nothing until its last lines, so it stops
        while it is running and leaves the view at phase 1
        (``adapter/session.py``).
        """
        node = self._pending_open
        self._pending_open = None
        if node is None or self.nav is None or self.nav.selected is not node:
            return
        locator = node.address
        if self._halted.pop(locator, None) is not None:
            self._set_document(node)        # it said that it was stopped
        task = self.session.open_asset_async(
            locator,
            on_done=lambda view, n=node: self._asset_opened(n, view),
            on_error=lambda err, n=node: self._open_failed(n, err),
            on_enriched=lambda view, n=node: self._asset_opened(n, view),
            cancellable=True)
        # Say what was queued, through the one method that draws a task in the
        # status row. A *queued* task reports nothing — the first progress
        # event arrives only when a lane thread picks it up — so without this
        # line the work a person most wants to stop, the work still waiting
        # behind a busy lane, is the one work they cannot see or stop. What is
        # drawn is only what is true of it: the adapter's own name for the
        # task, an indeterminate bar (no fraction is invented, UXRN D10), and
        # ``Task.elapsed``, which is 0.0 until it starts.
        self._task_progress(task, "", -1.0)

    def _asset_opened(self, node: Node, view) -> None:
        """Phase 1 or the enrichment landed for ``node``.

        **What is true of the file, and what is true of the window.** The two
        halves below are not the same kind of claim and they are no longer
        guarded the same way. A validation word and a member count are facts
        about the file: they stay right however the selection moved, and the
        row wears them. The *view cache* is a fact about what this window is
        showing, and it used to be written on the first line of this method --
        before a single check -- so a result for an address the person had
        closed, or opened again since, put that address back in ``_views``.
        That is not a cosmetic slip: ``_selection_changed`` schedules an open
        only when ``node.address not in self._views``, so a resurrected entry
        *suppressed* the fresh open and the reopened file was drawn from the
        previous open's view (revalidation D-1, shell.py:573 and :426).

        The generation stamp on the task is the first answer and it refuses a
        superseded result before this method is ever called; the identity
        checks here are the second, and they are kept rather than replaced,
        because a result can be of the current generation and still be about a
        row the reader has moved off.

        The cache is written **first** and not last, once the checks are made:
        the state-word branch below calls ``refresh_problem_state``, which
        re-enters the selection path, which reads ``_views`` to fill the
        inspector -- and the inspector refuses a second showing of a node it
        is already on. Measured: with the write at the end of this method the
        inspector was handed ``None`` on the way through and then declined the
        real view as a repeat (``test_slice_asset``'s
        *the inspector carries the asset's measurements*, which read an empty
        panel). The checks move up; the write stays where it was.
        """
        if node.address == getattr(view, "locator", node.address) and \
                self.nav is not None and (self.nav.selected is node
                                          or self._shown is node):
            self._views[node.address] = view
            if getattr(view, "subject", "") and self.prefs is not None:
                self.prefs.remember_name(node.address, view.tab)
        # A file that turns out to declare openable members is a level, and
        # the tree is what has to be told (register RC-R2: the disc never
        # leaves the tree, which is only true if every level is in it). The
        # decision is the navigator's; this is the row it changed.
        if self.nav is not None and self.nav.note_members(node, view) and \
                getattr(self, "source", None) is not None:
            self.source.model.touched(node)
        # A file that has been opened and measured carries its word on its own
        # row. Only a *failure* used to write one, so the State column stayed
        # empty for every file the person had actually looked at, and
        # *Problems only* went on saying nothing had been checked
        # (WALKTHROUGH_EXPERT §4 #8). The word is the adapter's — never
        # invented here — and an unmeasured file still gets none.
        word = getattr(view.validation, "user_word", "") or ""
        detail = reasons_text(view.validation)
        changed = detail != node.validation_detail
        node.validation_detail = detail
        family = getattr(view, "content_family", "")
        if family and node.family not in (family, "foreign"):
            node.family = family
            node.detail = plain(view.kind_label)
            if getattr(self, "source", None) is not None:
                self.source.by_kind.touched(node)
            if getattr(self, "source", None) is not None:
                self.source.model.touched(node)
        from ..adapter import tasks_members
        contextual = tasks_members.image_context(self.session, node.address)
        node.preview_context = contextual[2] if contextual else ''
        if contextual is not None:
            node.sentence = contextual[2] + '. The record is previewed through its dictionary; its raw bytes are not a standalone image format.'
        if word and (node.state != word or changed) and getattr(self, "source", None) \
                is not None:
            node.state = word
            # The row, not the document: ``nodeUpdated`` would rebuild the
            # document this method is about to rebuild anyway.
            self.source.model.touched(node)
            self.source.by_kind.touched(node)
            self.source.refresh_problem_state()
        try:
            if self.nav.selected is node:
                self.inspector.show_node(node, view)
            if not self._filled_in(node, view) and self._shown is node:
                self._set_document(node)
        except Exception as exc:                                 # noqa: BLE001
            # The reader answered and the page of its answer broke. Without
            # the answer the page can be built, and choosing the file asks
            # for it again.
            self._views.pop(node.address, None)
            self._asset_failed(node, exc)

    def _filled_in(self, node: Node, view) -> bool:
        """Whether this file's page took the second half of its open.

        Only a page that says it can (``fill_in``), and once: any other is
        built again. The page need not be the one on screen. A file that was
        left while SRC looked for its connections has them when it is shown
        next.
        """
        key = (node.key,)
        entry = self._document_cache.get(key)
        fill = getattr(entry[0], "fill_in", None) if entry else None
        if fill is None or getattr(view, "phase", 0) < 2 \
                or node.address not in self._views:
            return False
        fill(view)
        entry[0].fill_in = None
        self._views[node.address] = view
        self._document_cache[key] = (*entry[:3], id(view), entry[4])
        return True

    def _connect_again(self, node: Node) -> None:
        """Look for a file's connections when an earlier look was dropped.

        Leaving a file drops the work still queued for it, and nothing asked
        for it again: the page said *SRC is still looking* for good.
        """
        view = self._views.get(node.address)
        if self.session is None or view is None or view.phase > 1 or \
                self.session.at_work_on(node.address):
            return
        self.session.enrich(
            node.address,
            on_done=lambda found, n=node: self._asset_opened(n, found),
            on_error=lambda err, n=node: self._open_failed(n, err),
            cancellable=True)

    def _open_failed(self, node: Node, err) -> None:
        """A file the person stopped is not a file that failed.

        ``_asset_failed`` writes a failure word onto the row and a sentence
        under it, and the pane's *Problems only* filter is built from exactly
        that word — right for a file SRC could not read, wrong for one whose
        open was dropped because the person arrowed past it or pressed
        *Stop*. Without this branch, enabling cancellation would have marked
        every row a fast reader passed over as failed, which is a defect the
        cancellation itself created. Nothing was read, so nothing is said.
        """
        from ..adapter.worker import Cancelled                  # noqa: PLC0415
        if isinstance(err, Cancelled):
            if self._shown is node and self._pending_open is not node \
                    and not self.session.at_work_on(node.address):
                self._opening_stopped(node)
            return
        if node.address in self._views:
            # The file is open, and it was the look around it that failed: a
            # page with a car on it is not thrown away for that.
            self._own_fault(node, err)
            halt = getattr(self._document, "halt", None)
            if halt is not None and self._shown is node:
                halt(lambda: self._connect_again(node), "not_looked")
            return
        self._asset_failed(node, err)

    @staticmethod
    def _own_fault(node: Node, err):
        """``err`` with a title, a cause, and a way on, whoever raised it."""
        from ..adapter import AdapterError                      # noqa: PLC0415
        return AdapterError.own_fault(err, "opening this file", node.display)

    def _opening_stopped(self, node: Node) -> None:
        """*Stop* ended the opening of the file on screen. Its page went on
        saying that SRC was at work (2026-12-23)."""
        if node.address in self._views:
            halt = getattr(self._document, "halt", None)
            if halt is not None:
                halt(lambda: self._connect_again(node))
            return

        def resume() -> None:
            self._pending_open = node
            self._open_pending()
        self._halted[node.address] = resume
        self._set_document(node)

    def _asset_failed(self, node: Node, err) -> None:
        """The page and the row of a file that did not open.

        An error nobody expected has no sentence of its own. Its banner could
        not be drawn, and the page said that SRC was opening the file for
        good (2026-12-25).
        """
        err = self._own_fault(node, err)
        node.state = getattr(err, "user_word", "") or "failed"
        node.sentence = getattr(err, "cause", "")
        self.nav.nodeUpdated.emit(node)
        self.source.by_kind.touched(node)
        self.source.refresh_problem_state()
        if self._shown is node:
            page = Page(node.display, self.tokens, subtitle=node.address)
            # A refusal with no way out is the dead end BRIEF 23 forbids, and
            # this page carried a banner and *Details…* and nothing else
            # (WALKTHROUGH_BEGINNER A5). The failed **source** document has
            # answered this shape since slice A — *what still works* — and a
            # file that would not open has the same two honest answers.
            page.add(error_banner(err, self.tokens))
            page.add(self._failed_asset_actions(node))
            old = self._document
            if old is not None:
                self.doc_lay.removeWidget(old)
            self._document = page.finish()
            # **The cache follows the page on screen** (2026-12-11). The
            # document cache (December 6) still held the discarded page, so
            # a scan of it and the close guard later reached a deleted C++
            # object: "Internal C++ object (Page) already deleted" when the
            # window closed (``test_slice_errors``, truncated car), whenever
            # the deferred delete had run first.
            key = self._document_key
            entry = self._document_cache.get(key)
            if old is not None and entry is not None and entry[0] is old:
                self._document_cache[key] = (self._document,) + tuple(entry[1:])
                self.editing.bind(key, self._document)
            if old is not None:
                discard(old)
            self.doc_lay.addWidget(self._document, 1)

    #: What the shell says on a file that would not open. The two recoveries
    #: are the ones the failed-source document already offers for a source,
    #: said about a file (UXRN D22: collected so they can move to
    #: ``adapter.vocab`` in one edit).
    FAILED_ASSET_SENTENCES = {
        "beside": "Show what is beside it",
        "beside_why": ("The folder this file is in opens in the tree, with "
                       "everything else SRC could read there."),
        "diagnose": "Diagnostics…",
        "diagnose_why": ("Opens Diagnostics, where the bundle lists what it "
                         "holds before it is written."),
    }

    def _failed_asset_actions(self, node: Node) -> QWidget:
        """*What still works* for a file that would not open."""
        from .widgets import verb_button                          # noqa: PLC0415
        from .widgets.flow import flow_row                        # noqa: PLC0415
        says = self.FAILED_ASSET_SENTENCES
        parent = node.parent
        beside = parent.address if parent is not None else ""
        # A loose file has no folder in the tree, so there is nothing to show.
        around = [verb_button(says["beside"],
                              lambda a=beside: self.show_in_source(a),
                              reason=says["beside_why"], icon_role="browse",
                              tokens=self.tokens)] if beside else []
        return flow_row(around + [
            verb_button(says["diagnose"],
                        lambda: self.show_settings("Diagnostics"),
                        reason=says["diagnose_why"], icon_role="diagnostics",
                        tokens=self.tokens),
        ], self.tokens.spacing.sm)

    # ------------------------------------------------------------ the header
    def reset_header(self) -> None:
        """Three widgets, filled from what the adapter knows right now."""
        games = self.nav.game_nodes() if self.nav else []
        node = self.nav.selected if self.nav else None
        game = node.game() if node is not None else None
        if game is None and games:
            game = games[0]
        if game is None:
            self.header.set_source("No game open", "", "Open game…",
                                   self.choose_game)
        else:
            source = game.data
            # ``identity_line`` already opens with the game's title, so the
            # pair drew **Burnout 3 · Burnout 3 - PS2 - NTSC-U - SLUS-21050 -
            # Retail** on every screen with a game open (PHASE3_CRITIQUE 2 row
            # 1). The identity line is the adapter's own composition; the
            # header draws it and composes nothing (header.py's docstring).
            identity = getattr(source, "identity_line", "") or game.display
            self.header.set_source(identity, game.state, "Change game…",
                                    self.choose_game,
                                    game.sentence if getattr(
                                        getattr(source, "health", None),
                                        "classification", "") ==
                                    "UNKNOWN_INTACT" else "")
        self.header.set_mode("original" if game is not None else "none")
        self.addon.header_state(self, game)
        if hasattr(self, "document_strip"):
            shown = self._shown
            kind = shown.kind if shown is not None else ""
            # Whose files the page shows: the game it is inside, or what the
            # window's own page is. *Original · read-only* stood here while
            # every page was either an original or a project's copy; with
            # nothing to tell apart, the game's name is what a person with
            # three discs open wants to read.
            said = self.addon.document_label(shown)
            label = said or ("" if kind in ("settings", "guide", "research")
                             or game is None
                             else game.display)
            self.document_strip.context.setText(label)
            self.document_strip.context.setVisible(bool(label))
            self.document_strip.context.setToolTip(
                identity if game is not None else label)

    # ------------------------------------------------------------ the status
    def _context_changed(self) -> None:
        """What the header or the status line says has changed, and the
        document asked for it, so the document is not redrawn."""
        self.reset_header()
        self.status_right.setText(
            self._status_line(self.nav.selected if self.nav else None))

    def _status_line(self, node: Node | None) -> str:
        games = self.nav.game_nodes() if self.nav else []
        game = node.game() if node is not None else (games[0] if games else None)
        left = game.display if game is not None else ("File" if node is not None else "No game open")
        status = self.addon.status(self) if self.nav else ""
        if node is not None and node.kind in ("guide", "settings", "research"):
            left = node.display             # a page of the window, not a file
        elif node is not None and node is not game:
            left = "%s · %s" % (left, node.display)
        return "%s · %s" % (left, status) if status else left

    def _task_progress(self, task, stage: str, fraction: float) -> None:
        # The bridge's third value is the backend's own fraction, or -1.0 for
        # *there is no total, and this window invents no percentage*
        # (UXRN D10). It was arriving here and being dropped, so the status
        # row could only ever draw a busy bar; passed by **keyword** because
        # ProgressRow's positional order is being settled in this same sprint.
        self.status_task.show_task(
            stage or task.name, task.elapsed,
            (lambda t=task: t.cancel()) if task.cancellable else None,
            fraction=fraction)
        self._fit_status()

    def _task_failed(self, task, error) -> None:
        # **A stop the person asked for is not a failure.** ``worker.Cancelled``
        # arrives on the ERROR branch, and until 2026-09-12 it drew
        # "list X stopped: list X" — the task's own name where a cause should
        # be. The sentence is the vocabulary's (``longtask`` / ``cancelled``),
        # not a second spelling here.
        from ..adapter import vocab                         # noqa: PLC0415
        from ..adapter.worker import Cancelled              # noqa: PLC0415
        if isinstance(error, Cancelled):
            sentence = vocab.describe("longtask", "cancelled").sentence
            self.statusBar().showMessage("%s: %s" % (task.name, sentence),
                                         3000)
            return
        # A refusal of the adapter's is a sentence that names its file; only
        # a bare exception needs the task's name in front of it.
        cause = getattr(error, "cause", "")
        self.statusBar().showMessage(
            cause or "%s stopped: %s" % (task.name, error), 6000)

    # ------------------------------------------------------------- the modes
    def set_advanced(self, on: bool) -> None:
        if on == self.advanced:
            return
        self.advanced = bool(on)
        for widget in (self.header.advanced_box, self.act_advanced):
            widget.blockSignals(True)
            widget.setChecked(on)
            widget.blockSignals(False)
        self.inspector.set_advanced(self.advanced)
        from ..adapter import prefs as prefs_mod                # noqa: PLC0415
        self._remember({prefs_mod.WINDOW_ADVANCED_KEY: self.advanced})
        self._set_document(self._shown,
                           bool(self.nav and self.nav.pinned))

    def set_inspector(self, on: bool, automatic: bool = False) -> None:
        """Show or fold the inspector.

        ``automatic`` is :func:`layout.reflow` folding the pane because the
        window is narrow, which is **not** the person turning it off: the
        stored preference has to survive a session spent at 1,100 px, or
        widening the window would be the only way to get it back and the
        next launch would have forgotten it (UXRN D7's other half).
        """
        changed = bool(on) != bool(self.inspector_wanted)
        self.inspector_wanted = bool(on)
        for widget in (self.header.inspector_box, self.act_inspector):
            widget.blockSignals(True)
            widget.setChecked(on)
            widget.blockSignals(False)
        if changed and not automatic:
            from ..adapter import prefs as prefs_mod            # noqa: PLC0415
            self._remember({prefs_mod.WINDOW_INSPECTOR_KEY:
                            self.inspector_wanted})
        self._reflow()

    def set_source(self, on: bool) -> None:
        """Show or fold the source pane beside the document.

        Below the breakpoint where the pane lives in the flyout there is
        nothing beside the document to fold, so the request opens or closes
        the flyout and the stored choice is left as it was.
        """
        if self.source_holder.parent() is not self.splitter:
            self.header.source_box.setChecked(bool(on))
            return
        changed = bool(on) != bool(self.source_wanted)
        self.source_wanted = bool(on)
        act = getattr(self, "act_source", None)
        if act is not None:
            act.blockSignals(True)
            act.setChecked(bool(on))
            act.blockSignals(False)
        if changed:
            from ..adapter import prefs as prefs_mod            # noqa: PLC0415
            self._remember({prefs_mod.WINDOW_SOURCE_KEY: self.source_wanted})
        self._reflow()

    def _handle_double_clicked(self, index: int) -> None:
        """A double click on a divider folds the side pane it borders."""
        right = self.splitter.widget(index)
        if right is self.inspector_deck:
            self.set_inspector(False)
        elif right is self._centre and index > 0:
            self.set_source(False)

    def set_theme(self, name: str, choice: str = "") -> None:
        """Draw in the theme ``name``, and remember ``choice``: the same, or
        *system* for the one Windows is set to."""
        if self.prefs is not None:
            try:
                if self.prefs.theme_choice() != (choice or name):
                    self.prefs.set_theme_choice(choice or name)
            except Exception:                                   # noqa: BLE001
                pass
        if self.tokens.name == name:
            menus.tick_view(self)
            return
        tokens = (DARK if name == "dark" else LIGHT).for_runtime(
            density=self.tokens.density).with_text_scale(
                self.tokens.text_scale)
        self.tokens = tokens
        self._dress()
        qss.apply_window_frame(self, tokens)
        self._rebuild_for_tokens()

    def _dress(self) -> None:
        """Put the current tokens on the program. The pages that are not on
        screen follow when they are shown (``_set_document``)."""
        from PySide6.QtWidgets import QApplication               # noqa: PLC0415
        qss.apply(QApplication.instance(), self.tokens, [
            entry[0] for entry in self._document_cache.values()
            if entry[0] is not self._document])

    def set_density(self, density: Density, store: bool = True) -> None:
        if store:
            from ..adapter.prefs import DENSITY_KEY             # noqa: PLC0415
            self._remember({DENSITY_KEY: density.value})
        if self.tokens.density == density:
            menus.tick_view(self)
            return
        self.tokens = self.tokens.with_density(density)
        self._dress()
        self._rebuild_for_tokens()

    def set_text_scale(self, percent: int) -> None:
        """"Text size" — 100-150 % (design system 17 #3).

        Qt does not follow the Windows "Make text bigger" setting, so text
        scaling has to be the shell's own preference or it does not exist.
        It takes the same path as density: new tokens, one stylesheet, one
        rebuild, so the chips redraw their icons at the new size too.
        """
        if int(percent) == self.tokens.text_scale:
            return
        self.tokens = self.tokens.with_text_scale(int(percent))
        self._dress()
        self._rebuild_for_tokens()

    def _rebuild_for_tokens(self) -> None:
        """Rebuild the pieces that hold a token value (chips draw an icon in
        the chip's own color, which a stylesheet cannot tint)."""
        if getattr(self, "source", None) is not None:
            self.source.tokens = self.tokens
            self.source.delegate.tokens = self.tokens
            self.source.tree.doItemsLayout()
            self.source.tree.viewport().update()
            self.source.kind_view.doItemsLayout()
            self.source.kind_view.viewport().update()
            self.source.refresh_legend()
            self.source._fit_kind_columns()
        menus.tick_view(self)
        self.inspector.tokens = self.tokens
        self.header.set_tokens(self.tokens)
        for fold in (self.source_rail, self.inspector_rail,
                     self.source.fold_button,
                     self.inspector_deck.cornerWidget()):
            if fold is not None:
                fold.set_tokens(self.tokens)
        self.workbench_bar.set_tokens(self.tokens)
        self.document_strip.tabs.set_tokens(self.tokens)
        from .appearance import update_document
        update_document(self.statusBar(), self.tokens)
        node, view = self.inspector._last
        if node is None:
            self.inspector.show_nothing()
        else:
            self.inspector.show_node(node, view, force=True)
        self.reset_header()
        if self._document is not None:
            update_document(self._document, self.tokens)
            entry = self._document_cache.get(self._document_key)
            if entry is not None:
                signature = (self.advanced, self.tokens.name, self.tokens.density.value, self.tokens.text_scale)
                self._document_cache[self._document_key] = (*entry[:4], signature)
        if hasattr(self, "compact_player"):
            self.compact_player.set_tokens(self.tokens)

    # -------------------------------------------------------------- by kind
    def _kind_signature(self) -> tuple:
        """What *By kind* lists: the games and the files that are open."""
        return tuple((n.key, id(n.data)) for n in (
            *self.nav.game_nodes(), *self.nav.loose_nodes())) \
            if self.nav else ()

    def _refresh_kind_sources(self):
        signature = self._kind_signature()
        if signature == self._kind_sources:
            return
        self._kind_sources = signature
        self._kind_request += 1
        self.source.set_by_kind_rows([])
        if self.source.lens == "kind":
            self.build_by_kind()

    def build_by_kind(self) -> None:
        """Flatten the open games for the *By kind* lens, on its own lane, and
        add the files opened on their own."""
        # Noted here too: a list asked for by its button was made once more
        # when the next notice of the tree came.
        self._kind_sources = self._kind_signature()
        games = self.nav.game_nodes() if self.nav else []
        self._kind_request = getattr(self, "_kind_request", 0) + 1
        request = self._kind_request
        loose = self.nav.loose_nodes() if self.nav else []
        alone = {node.address: os.path.dirname(node.address) for node in loose}
        if not games:
            self.source.set_by_kind_rows(loose, where=alone)
            return
        session = self.session
        sources = [(game, game.data) for game in games]
        self.source.scope.setText("Gathering files across open games…")
        self.source.scope.show()

        labels = {game.key: game.display for game in games}
        where: dict[str, str] = {}
        from ..adapter import tasks_entities                    # noqa: PLC0415

        def run(surface):
            # The surface as well as its reporter: ``walk_game`` polls it once
            # per BFS level, which is the one place in the walk where nothing
            # is half done. A 64-directory image is 64 chances to stop, so the
            # *Stop* the status row draws from ``task.cancellable`` is telling
            # this task's truth and not a general permission.
            result = []
            for game, source in sources:
                rows = walk_game(session, source, limit=max(1, 20000-len(result)), report=surface.report,
                                 surface=surface)
                result.extend((game.key, row) for row in rows)
                where.update(tasks_entities.belongings(
                    game.path, rows, labels[game.key]))
                if len(result) >= 20000:
                    break
            return result

        def done(rows) -> None:
            if request != self._kind_request:
                return
            current = {game.key: game for game in self.nav.game_nodes()}
            identities = {game.key: source for game, source in sources}
            children = [nodes.child_node(row, current[key]) for key, row in rows
                        if key in current and current[key].data is identities[key]]
            self.nav._dress(children)
            # What SRC found out about a file already is on its row in the tree.
            known = {node.address: node for root in self.nav.roots
                     for node in root.walk()
                     if node.kind == nodes.ASSET and node.state}
            for child in children:
                found = known.get(child.address)
                if found is not None:
                    child.state = found.state
                    child.validation_detail = found.validation_detail
            self.source.set_by_kind_rows(
                [*children, *self.nav.loose_nodes()],
                truncated=len(rows) >= 20000, where={**where, **alone})
            self.source._say_scope()

        self.bridge.run(run, name="List assets across open games",
                        key="source-by-kind", on_done=done, cancellable=True)

    def gather_files(self, done) -> None:
        """Every file of the open games, for the search: ``done`` gets
        ``(game's name, row)`` for each. Walked once for the games that are
        open, and kept until others are."""
        games = self.nav.game_nodes() if self.nav else []
        asked = tuple((game.key, id(game.data)) for game in games)
        kept = getattr(self, "_files_kept", None)
        if not games or (kept is not None and kept[0] == asked):
            done(kept[1] if games else [])
            return
        session = self.session
        sources = [(game.display, game.data) for game in games]

        def run(surface):
            found: list = []
            for name, source in sources:
                found += [(name, row) for row in walk_game(
                    session, source, limit=max(1, 20000 - len(found)),
                    report=surface.report, surface=surface)]
            return found

        def finish(rows) -> None:
            self._files_kept = (asked, rows)
            done(rows)

        self.bridge.run(run, name="List the files of the open games",
                        key="source-by-kind", on_done=finish,
                        on_error=lambda _exc: done([]), cancellable=True)

    # ----------------------------------------------------------- responsive
    def resizeEvent(self, event) -> None:                       # noqa: N802
        super().resizeEvent(event)
        layout.reflow(self)
        self._fit_status()

    def _fit_status(self):
        if not hasattr(self, "_status_grid"):
            return
        side = min(230, max(70, round(self.width() * .18)))
        bar = min(420, max(180, self.width() - 700))
        self._status_grid.setColumnMinimumWidth(0, side)
        self._status_grid.setColumnMinimumWidth(2, side)
        # **The status line may use its whole column** (2026-12-11). It was
        # capped at the column's *minimum*, 18% of the window, so at 1,000 px
        # "Burnout 3 · Muscle Type 2" (325 px of words since the status line
        # names the subject's game, DESIGN.md December 6) was cut at 180 px
        # with half of its column empty (`test_shell_smoke`). The two side
        # columns share what the centered progress bar leaves; the minimum
        # still reserves the old room.
        #
        # **The middle is the whole task row, not the bar** (2026-12-12).
        # While a stoppable task runs the row is a balance spacer, the bar,
        # *Stop*, and the spacing between them (``ProgressRow``), so halving
        # what the bar leaves gave a long status line more room than its
        # column has, and it pushed the row off center
        # (``test_status_line_room``). The row's own size hint is used while
        # it is shown, nothing while it is hidden, and this is run again when
        # a task is drawn and when the window goes idle.
        self.status_task._bar.setFixedWidth(bar)
        row = self.status_task
        middle = row.sizeHint().width() if not row.isHidden() else 0
        room = (self.width() - middle) // 2 - 24
        self.status_right.setMaximumWidth(max(side, room))

    def _reflow(self) -> None:
        layout.reflow(self)

    def _toggle_flyout(self, on: bool) -> None:
        layout.toggle_flyout(self, on)

    def _splitter_dragged(self, _pos: int = 0, _index: int = 0) -> None:
        """The person moved a splitter handle — unless the window did."""
        if self._reflowing:
            return
        layout.note_drag(self)

    # ------------------------------------------------------------- keyboard
    def focusNextPrevChild(self, forward: bool) -> bool:       # noqa: N802
        """Tab and Shift+Tab follow the window's reading order (UXRN D20)."""
        from . import keyboard                                  # noqa: PLC0415
        current = self.focusWidget()
        if current is not None and not (current.isVisible()
                                        and current.isEnabled()):
            # Nobody pressed Tab: Qt asks where the keys go now that their
            # control is gone or off. The next button of the bar would wear
            # the ring as if it had been chosen.
            tree = getattr(getattr(self, "source", None), "tree", None)
            for widget in (tree, self._document):
                if widget is not None and widget.isVisible():
                    widget.setFocus(Qt.FocusReason.OtherFocusReason)
                    return True
        return keyboard.move(self, current, forward)

    # ---------------------------------------------------------------- misc
    def cycle_panes(self) -> None:
        """F6: source pane → document → inspector → source pane."""
        from . import keyboard                                  # noqa: PLC0415
        order = [getattr(self, "source", None), self._document,
                 self.inspector]
        order = [w for w in order if w is not None and w.isVisible()]
        if not order:
            return
        focused = self.focusWidget()
        index = 0
        for i, widget in enumerate(order):
            if focused is not None and widget.isAncestorOf(focused):
                index = (i + 1) % len(order)
                break
        pane = order[index]
        if pane is self._document:          # its first control, not its frame
            pane = next(iter(keyboard.stops(pane)), pane)
        pane.setFocus(Qt.FocusReason.TabFocusReason)

    def keyPressEvent(self, event) -> None:                     # noqa: N802
        if event.key() == Qt.Key.Key_F6:
            self.cycle_panes()
            return
        super().keyPressEvent(event)

    #: How long *Stop and close* waits for the file being written, seconds.
    STOP_WAIT = 15.0

    def _ask_about_writing(self, names) -> bool:
        """An export is running and the window is asked to close: whether to
        finish it first. *Enter* and *Esc* finish it."""
        from PySide6.QtWidgets import QMessageBox               # noqa: PLC0415
        box = QMessageBox(QMessageBox.Icon.Question, "Close SRC Explorer",
                          "An export is still running (%s). Finish it "
                          "before SRC closes?" % ", ".join(names), parent=self)
        box.setInformativeText(
            "If you finish it, SRC closes by itself afterward. If you stop "
            "it, the files it has written so far are removed.")
        finish = box.addButton("Finish the export",
                               QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Stop and close",
                      QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(finish)
        box.setEscapeButton(finish)
        box.exec()
        return box.clickedButton() is finish

    def _may_stop_writing(self) -> bool:
        """Whether the window can close now. An export that runs is finished
        first, or stopped at the end of a file, and what it wrote is taken
        back (``adapter.leftovers``)."""
        writing = self.bridge.writing if self.bridge is not None else []
        if not writing:
            return True
        if self._ask_about_writing([task.name for task in writing]) \
                and self.bridge.writing:
            self._close_when_written = True
            self.statusBar().showMessage(
                "SRC closes when the export is finished.")
            return False
        self._close_when_written = False
        from ..adapter import tasks_bulk                        # noqa: PLC0415
        tasks_bulk.stop_writing(True)
        for task in self.bridge.writing:
            task.cancel()
        deadline = time.monotonic() + self.STOP_WAIT
        while self.bridge.writing and time.monotonic() < deadline:
            self.bridge.drain()
            time.sleep(0.01)
        if not self.bridge.writing:
            tasks_bulk.stop_writing(False)
        else:
            from ..adapter.prefs import UNFINISHED_KEY          # noqa: PLC0415
            self._remember({UNFINISHED_KEY: tasks_bulk.unfinished()})
        return True

    def _clear_unfinished(self) -> None:
        """Remove what an export that was stopped at the last close left
        half-written, so nobody has to wonder what a ``.partial`` file is."""
        from ..adapter import leftovers, tasks_bulk             # noqa: PLC0415
        from ..adapter.prefs import UNFINISHED_KEY              # noqa: PLC0415
        paths = self.prefs.get(UNFINISHED_KEY, None) or []

        def clear(_surface):
            leftovers.clear()
            return tasks_bulk.clear_unfinished(paths)
        self.bridge.run(
            clear, name="removing what an earlier run left",
            on_done=lambda left: self._remember({UNFINISHED_KEY: left})
            if left != paths else None)

    def _written(self, ok: bool) -> None:
        if not getattr(self, "_close_when_written", False) \
                or self.bridge.writing:
            return
        self._close_when_written = False
        if ok:
            QTimer.singleShot(0, self.close)
        else:
            self.statusBar().showMessage(
                "The export did not finish, so SRC stays open.")

    def closeEvent(self, event) -> None:                        # noqa: N802
        from ..view3d import viewport                           # noqa: PLC0415
        viewport.leave_full_screen()        # it would cover a question too
        if not self._may_stop_writing():
            event.ignore()
            return
        for entry in list(self._document_cache.values()):
            if not self.editing.may_discard(entry[0]):
                event.ignore()
                return
        self._remember_window()
        self._flush_tab_state()
        if getattr(self, "playback", None) is not None:
            self.playback.stop()
        if self.bridge is not None:
            self.bridge.stop()
        if self.worker is not None:
            self.worker.shutdown()
        self._let_go_of_movies()
        super().closeEvent(event)

    def _let_go_of_movies(self) -> None:
        """A player holds its movie open, and Windows removes no open file:
        each of them gives its movie back, and then this run's folder goes."""
        from ..adapter import leftovers                         # noqa: PLC0415
        from .widgets.mediapreview import VideoPreview          # noqa: PLC0415
        for view in self.findChildren(VideoPreview):
            view.give_back()
        leftovers.close(wait=1.0)
