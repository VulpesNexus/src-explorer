"""EXPLORE surface. Shared native document context, verbs, and bounded work
surfaces.

The shell retains documents by subject. Local task tabs own their scrolling;
preview and completion actions remain independent of the active task. Adapter
capabilities continue to own every operation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLayout, QScrollArea, QSizePolicy, QSplitter, QTabWidget, QVBoxLayout,
                               QWidget, QPushButton)

from ...theme.icons import load as load_icon
from ...theme.tokens import Tokens
from ...words import counted
from .. import addon
from ..nodes import Node
from ..widgets import chip, literal, secondary, section_heading, text

#: A reading width. Wider than this and a line of prose is hard to track back
#: to its start; the page stays left-aligned inside the scroll area.
READING_WIDTH = 1040


@dataclass
class Verb:
    """One thing the user can do to the selection.

    ``enabled`` is *operational*, not *plausible* (UXRN D7): a verb that
    cannot complete right now is off and carries ``reason``. A verb that can
    never apply to this kind is not a disabled button at all — the document
    draws it as an *unsupported* chip row with its sentence (Concept C's
    graft, ARCHITECTURE 2.3).
    """

    label: str
    run: Callable[[], None] | None = None
    enabled: bool = True
    reason: str = ""
    primary: bool = False
    icon: str = ""
    shortcut: str = ""


@dataclass
class DocumentContext:
    """Everything a document may reach. Nothing else is available to it."""

    node: Node
    tokens: Tokens
    session: Any = None
    bridge: Any = None
    navigator: Any = None
    prefs: Any = None
    advanced: bool = False
    #: The adapter's ``AssetView`` when this node has been opened.
    view: Any = None
    #: Where the document's fields keep unsaved values (``addon.Editing``).
    drafts: Any = None
    playback: Any = None
    #: Callables the shell provides so a document never reaches into it.
    open_game: Callable[[], None] | None = None
    show_in_source: Callable[[str], None] | None = None
    select: Callable[[Node], None] | None = None
    notify: Callable[[str], None] | None = None
    #: Read the file after all, where *Stop* ended its opening.
    resume: Callable[[], None] | None = None
    #: Show a shipped document (``adapter.models.HelpDoc``) in the window.
    open_guide: Callable[[Any], None] | None = None
    media_previous: Callable[[], None] | None = None
    media_next: Callable[[], None] | None = None
    media_navigation_state: Callable[[], tuple[bool, bool]] | None = None
    #: A track file's page draws its whole track unless *Only this file* was
    #: ticked on it: the remembered choice, and the way to record a new one.
    track_only_file: bool = False
    track_only_file_changed: Callable[[bool], None] | None = None
    #: Ask for another file's page to open on that choice:
    #: ``(address, only this file)``.
    request_track_only_file: Callable[[str, bool], None] | None = None
    #: Whether the view of this page shows its whole track now.
    track_whole_shown: Callable[[], bool] | None = None
    #: The 3D views of the page this one replaces: ``{file: (view, whether
    #: the file is still the one it shows)}``. A page is built again for
    #: *Advanced*, and what a person did in the view is not lost by that.
    kept_views: dict = field(default_factory=dict)
    #: The name of the paint the view of this page shows, for the exports.
    paint_shown: Callable[[], str | None] | None = None
    #: Whether that view brightens baked light, None while it shows nothing.
    light_brightened: Callable[[], bool | None] | None = None
    #: What a person took out of that view (``tasks_export.LeftOut``).
    left_out: Callable[[], Any] | None = None
    verbs: list[Verb] = field(default_factory=list)

    def verb(self, label: str, run: Callable[[], None] | None = None, *,
             enabled: bool = True, reason: str = "", primary: bool = False,
             icon: str = "", shortcut: str = "") -> Verb:
        """Declare a verb. The shell turns it into a ``QAction`` in *Edit*,
        in the context menu, and in the page's own button row."""
        v = Verb(label, run, enabled, reason, primary, icon, shortcut)
        self.verbs.append(v)
        return v


def action_for(verb: Verb, parent, tokens: Tokens) -> QAction:
    """One ``QAction`` per verb — the object the menu, the context menu, and
    the page's button all share."""
    act = QAction(literal(verb.label), parent)
    act.setEnabled(verb.enabled and verb.run is not None)
    if verb.reason:
        act.setToolTip(verb.reason)
        act.setStatusTip(verb.reason)
    if verb.icon:
        act.setIcon(load_icon(verb.icon, 16, tokens.text.primary,
                              parent.devicePixelRatioF()
                              if hasattr(parent, "devicePixelRatioF") else 1.0))
    if verb.shortcut:
        act.setShortcut(verb.shortcut)
    if verb.run is not None:
        act.triggered.connect(lambda _=False, v=verb: v.run())
    return act


def size_text(n: int) -> str:
    if n >= 1_000_000:
        return "%.1f MB" % (n / 1_000_000)
    if n >= 1_000:
        return "%d KB" % round(n / 1_000)
    return counted(n, "byte")


class _WorkSplitter(QSplitter):
    """Asks its page how to divide each new height, once it has it."""

    def __init__(self, page) -> None:
        super().__init__(Qt.Orientation.Vertical)
        self._page = page

    def resizeEvent(self, event):                            # noqa: N802
        super().resizeEvent(event)
        self._page.share_out()


class Page(QScrollArea):
    """A stable work surface with a preview above local task tabs.

    The outer QScrollArea is retained for the document protocol. Scrolling
    belongs to each task, so changing a value never scrolls the viewport or
    forces the user through unrelated tools to reach another domain.
    """
    #: The share the person last dragged to, or None: the surface's own.
    _preview_share: float | None = None

    def __init__(self, title: str, tokens: Tokens, subtitle: str = "",
                 state: str = "", *, state_reason: str = "") -> None:
        super().__init__()
        self.tokens = tokens
        self.sections: list[str] = []
        self._advanced_anchor = None
        self._split_initialized = False
        self.setAccessibleName(title)
        self.setWidgetResizable(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body = QWidget()
        self._body.setObjectName("workSurface")
        outer = QVBoxLayout(self._body)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._outer = outer
        self._action_docks = {}
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = QWidget()
        head.setObjectName("documentHeading")
        hlay = QHBoxLayout(head)
        hlay.setContentsMargins(16, 10, 16, 10)
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addWidget(text(title, type_="subtitle", wrap=True))
        if subtitle and subtitle.strip() != title.strip():
            names.addWidget(secondary(subtitle))
        hlay.addLayout(names, 1)
        if state:
            hlay.addWidget(chip(state, tokens, reason=state_reason), 0, Qt.AlignmentFlag.AlignTop)
        outer.addWidget(head)
        self.work_splitter = _WorkSplitter(self)
        self.work_splitter.setChildrenCollapsible(False)
        self.work_splitter.splitterMoved.connect(self._remember_split)
        self.preview = QWidget()
        self.preview.setObjectName("previewSurface")
        self.preview_lay = QVBoxLayout(self.preview)
        self.preview_lay.setContentsMargins(0, 0, 0, 0)
        self.preview.hide()
        self.work_splitter.addWidget(self.preview)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("taskTabs")
        self.tabs.tabBar().setAccessibleName("Parts of this page")
        self.tabs.setDocumentMode(True)
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.tabs.setMinimumHeight(140)
        self.tabs.currentChanged.connect(self._show_task_actions)
        self.tabs.setUsesScrollButtons(True)
        self.work_splitter.addWidget(self.tabs)
        self.work_splitter.setStretchFactor(0, 3)
        self.work_splitter.setStretchFactor(1, 2)
        outer.addWidget(self.work_splitter, 1)
        self._overview, self._lay = self._tab("Overview")
        self._overview_lay = self._lay
        self.setWidget(self._body)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._body.resize(self.viewport().size())

    def _remember_split(self, *_):
        sizes = self.work_splitter.sizes()
        if self.preview.isVisible() and len(sizes) == 2 and sum(sizes):
            Page._preview_share = sizes[0] / sum(sizes)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._split_initialized and not self.preview.isHidden():
            QTimer.singleShot(0, self._restore_split)

    def _restore_split(self):
        if self._split_initialized:
            return
        self._split_initialized = True
        self._body.resize(self.viewport().size())
        self._outer.activate()
        self.share_out()

    def share_out(self) -> None:
        """Give the height to the picture and to what is under it: as the
        person last divided it, or the picture gets all that is over."""
        if self.preview.isHidden() or not self._split_initialized:
            return
        share = Page._preview_share or addon.current().preview_share
        available = self.work_splitter.height() - self.work_splitter.handleWidth()
        under = available * (1 - share)
        if Page._preview_share is None:
            under = min(under, addon.current().tasks_most
                        * self.tokens.text_scale / 100)
        self.work_splitter.setSizes([round(available - under), round(under)])

    def _tab(self, title):
        scroll = QScrollArea()
        scroll.setAccessibleName(title)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(self.tokens.spacing.sm)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(body)
        self.tabs.addTab(scroll, title)
        return scroll, lay

    def add(self, widget: QWidget) -> QWidget:
        if isinstance(widget, QPushButton):
            self._lay.addWidget(widget, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            self._lay.addWidget(widget)
        return widget

    def gap(self, size: int | None = None) -> None:
        self._lay.addSpacing(size if size is not None else self.tokens.spacing.md)

    def section(self, title: str, *widgets: QWidget,
                advanced: bool = False) -> None:
        self.sections.append(title)
        if title == "Preview":
            for widget in widgets:
                self.preview_lay.addWidget(widget)
            self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
            self.preview.setMinimumHeight(230)
            self.preview.show()
            share = Page._preview_share or addon.current().preview_share
            self.work_splitter.setSizes([round(1000 * share), round(1000 * (1 - share))])
            return
        labels = {"What you can do here": "Tools", "Is this file well formed": "Checks",
                  "What this asset is made of": "Contents", "Structure and bytes": "Bytes",
                  "Formats SRC knows": "Formats", "Codecs in this build": "Codecs",
                  "How SRC identified this": "Identification", "Every check that ran": "All checks",
                  "Format and codec": "Format",
                  "What was measured on this file": "Measured"}
        task, self._lay = self._tab(labels.get(title, title))
        self.tabs.setTabToolTip(self.tabs.indexOf(task), title)
        for widget in widgets:
            self._lay.addWidget(widget)
            if hasattr(widget, "actionsChanged"):
                widget.actionsChanged.connect(lambda actions, w=widget, tab=task: self._dock_actions(w, tab, actions))
            if isinstance(getattr(widget, "actions", None), QWidget):
                self._dock_actions(widget, task, getattr(widget, "actions", None))

    def _dock_actions(self, editor, task, actions):
        if actions is None:
            return
        from ..widgets import clear_layout
        dock = self._action_docks.get(task)
        if dock is None:
            dock = QWidget()
            lay = QHBoxLayout(dock)
            lay.setContentsMargins(16, 8, 16, 8)
            self._outer.addWidget(dock)
            self._action_docks[task] = dock
        else:
            clear_layout(dock.layout())
        editor.layout().removeWidget(actions)
        dock.layout().addWidget(actions)
        dock.setVisible(self.tabs.currentWidget() is task)

    def _show_task_actions(self, index):
        for task, dock in self._action_docks.items():
            dock.setVisible(task is self.tabs.widget(index))

    def actions_row(self, buttons: Sequence[QWidget]) -> QWidget:
        from ..widgets.flow import flow_row
        row = flow_row(list(buttons), self.tokens.spacing.sm)
        self._lay.addWidget(row)
        return row

    def finish(self) -> "Page":
        from ..widgets.datatable import DataTable
        # A catalog is the task, rather than a small fixed-height ornament
        # surrounded by unused space. Short tables still keep their row height.
        for i in range(self.tabs.count()):
            scroll = self.tabs.widget(i)
            body = scroll.widget() if isinstance(scroll, QScrollArea) else scroll
            tables = body.findChildren(DataTable)
            if len(tables) == 1:
                table = tables[0]
                table.set_expandable(True)
                if table._expanded and table.model.rowCount() * self.tokens.row_height > table._max_height:
                    host = table
                    while host.parentWidget() is not body and host.parentWidget() is not None:
                        host = host.parentWidget()
                    lay = body.layout()
                    lay.setAlignment(Qt.AlignmentFlag(0))
                    host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                    lay.setStretch(lay.indexOf(host), 1)
        if self._overview_lay.count() == 0 and self.tabs.count() > 1:
            self.tabs.removeTab(self.tabs.indexOf(self._overview))
        # Editors lead with their editable domain, while the status/files
        # summary remains one local tab away.
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i) == "Handling":
                self.tabs.setCurrentIndex(i)
                break
        self._body.resize(self.viewport().size())
        return self
