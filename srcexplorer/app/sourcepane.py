"""EXPLORE surface. The source pane: one tree of everything, a by-kind list, a
filter.

Concept B's spine with Concept A's two lenses (ARCHITECTURE 2.1, 2.3):

* **Tree** — Games · My work · Recent, each group under a one-line caption a
  first-time user reads (Concept C's graft). Levels are fetched one at a time
  and never eagerly beyond the visible one.
* **By kind** — the open game flattened and grouped by the kind the adapter
  identified (``core.formats.describe`` through ``ChildRow.detail``), built on
  a worker because it walks the whole source.
* **Filter** (Ctrl+F) over whichever lens is showing, and **Problems only**,
  which is enabled only when something in the tree actually carries a
  *warning* or *invalid* word. When nothing has been measured the box is
  disabled and says so, because a filter that silently matches nothing is a
  filter that lies (PRODUCT_MODEL 5.2: nobody looked is not a verdict).

Display names come first and file names second (UXRN D12); both are the
adapter's — the pane composes neither. The models it drives live in
``sourcemodels``.
"""
from __future__ import annotations

from PySide6.QtCore import (QModelIndex, QSortFilterProxyModel, Qt, QTimer,
                            Signal)
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QSizePolicy, QStackedWidget,
                               QStyledItemDelegate, QToolButton, QTreeView, QVBoxLayout, QWidget)

from ..theme.icons import load as load_icon
from ..theme.tokens import Tokens
from . import kindmarks, nodes
from .nodes import Node
from .sourcemodels import (COL_KIND_NAME, COL_NAME, COL_STATE,
                           KIND_ORDER_ROLE, NODE_ROLE, NOTHING_WRONG_REASON,
                           PROBLEM_WORDS, PROBLEMS_DISABLED_REASON, ByKindModel,
                           NodeTreeModel, RowDelegate, SourceFilter)
from .widgets import secondary, text

#: What the filter can see, said beside the box while it is in use. The proxy
#: matches the rows that have been **loaded**, and reading an unopened subtree
#: to answer a keystroke is the whole-disc walk this pane exists to avoid. This
#: module's docstring claimed "the pane says so beside the box" and no such
#: sentence was ever drawn (WALKTHROUGH_EXPERT §4 #2); this is that sentence.
FILTER_SCOPE = ("Searching the folders that are open. Expand one, or press "
                "By kind, to search the whole game.")

#: The by-kind lens searches every row it was given, because its proxy is Qt's
#: own and the walk that filled it already read the whole source.
FILTER_SCOPE_KIND = "Searching every file SRC listed in this game."

#: What this pane's three text-less controls are announced as.
#:
#: MEASURED (register row **C-5**, 2026-09-11): a ``QLineEdit`` carrying
#: ``setPlaceholderText("Filter…")``, a bare ``QTreeView`` and a bare
#: ``QTableView`` all report ``accessibleName() == ""``. A placeholder is not
#: a name -- the two properties are independent -- and a view has no ``text``
#: for Qt to fall back to, so all three reached a screen reader as their
#: class and nothing else. The tree's *rows* were already announced
#: (``sourcemodels`` answers ``AccessibleTextRole``); the pane itself was
#: not, which is the gap between an announced row and a findable control.
#:
#: The two lenses are named apart on purpose: they are one pane, they swap in
#: one ``QStackedWidget``, and "which list am I in" is the question the
#: *Tree* / *By kind* buttons answer for everybody else.
FILTER_NAME = "Filter the source pane"
TREE_NAME = "The game's files, as a tree"
KIND_VIEW_NAME = "The game's files, grouped by kind"

#: The icon each kind wears in the control under the tree, and what a name
#: alone leaves open.
KIND_ICONS = {"car": "car", "track": "track", "sound": "sound",
              "texture": "texture", "model": "model", "video": "video",
              "text": "file", "data": "metadata", "foreign": "help"}
KIND_HINTS = {
    "model": "Models that stand alone (.DFF). A vehicle's or a track's own "
             "models are under Vehicles and Tracks.",
    "data": "Tuning and rule tables, and what the menus read.",
    "foreign": "Files of other games that are on the disc.",
}

_NODE_ROLE = NODE_ROLE


class _SelectionGesture:
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        modified = bool(event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        self.setProperty("selectionGesture", modified)
        try:
            super().mousePressEvent(event)
        finally:
            self.setProperty("selectionGesture", False)


class SourceTree(_SelectionGesture, QTreeView):
    pass


class KindRows(QStyledItemDelegate):
    """The rows of *By kind* have the height every row of a list has."""

    def sizeHint(self, option, index):                     # noqa: N802
        size = super().sizeHint(option, index)
        size.setHeight(max(size.height(), self.parent().tokens.row_height))
        return size


class KindFilter(QSortFilterProxyModel):
    """Compose a format-family lens with the text search."""
    family = ""
    problems_only = False
    needle = ""

    def files(self) -> int:
        return sum(self.rowCount(self.index(at, 0))
                   for at in range(self.rowCount()))

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        found = super().data(index, role)
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole) \
                and found and not index.parent().isValid():
            return "%s (%d)" % (found, self.rowCount(index.siblingAtColumn(0)))
        return found

    def filterAcceptsRow(self, row, parent):
        model = self.sourceModel()
        node = model.index(row, 0, parent).data(NODE_ROLE)
        if node is None:
            return False                # a heading stands while a file under it does
        if self.family and kindmarks.family_of(node.family) != self.family:
            return False
        if self.problems_only and node.state not in PROBLEM_WORDS:
            return False
        return not self.needle or self.needle in " ".join(
            (node.display, node.name, node.detail, model.where(node))).lower()


class SourcePane(QWidget):
    """Tree · By kind · Filter · Problems only, over one navigator."""

    #: A node became the current row (single click or arrow key): the shell
    #: shows it, a file after the short open debounce.
    previewed = Signal(object)
    selectionCountChanged = Signal(int)
    #: A node was activated (double-click or Enter): the shell shows it and
    #: opens a file at once. Until 2026-10-24 this signal was ``pinned`` and
    #: held the document, which is what made a click *ready* a file without
    #: showing it (the report: *"clicking on a file should just readying and
    #: opening it, not one then the other"*).
    activated = Signal(object)
    #: The context menu was asked for at a global position.
    contextRequested = Signal(object, object)
    familyRequested = Signal()

    def __init__(self, navigator, tokens: Tokens, parent=None) -> None:
        super().__init__(parent)
        self.nav = navigator
        self.tokens = tokens
        self.model = NodeTreeModel(navigator, self)
        self.proxy = SourceFilter(self)
        self.proxy.setSourceModel(self.model)
        self.by_kind = ByKindModel(self)
        self.by_kind_proxy = KindFilter(self)
        self.family = ""
        self.by_kind_proxy.setRecursiveFilteringEnabled(True)
        self.by_kind_proxy.setSortRole(KIND_ORDER_ROLE)
        self.by_kind_proxy.setSourceModel(self.by_kind)
        self._build()
        navigator.rootsChanged.connect(self._roots_changed)
        navigator.nodeUpdated.connect(self.model.touched)

    # -- construction -------------------------------------------------------
    def _build(self) -> None:
        t = self.tokens
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        lenses = QWidget()
        row = QHBoxLayout(lenses)
        row.setContentsMargins(t.spacing.sm, t.spacing.xs, t.spacing.sm,
                               t.spacing.xs)
        row.setSpacing(t.spacing.xs)
        self.tree_button = QToolButton()
        self.tree_button.setText("Tree")
        self.tree_button.setCheckable(True)
        self.tree_button.setChecked(True)
        self.kind_button = QToolButton()
        self.kind_button.setText("By kind")
        self.kind_button.setCheckable(True)
        self.kind_button.setToolTip("Every file of the open games, under the "
                                    "kind of file it is.")
        self.tree_button.clicked.connect(lambda: self.set_lens("tree"))
        self.kind_button.clicked.connect(lambda: self.set_lens("kind"))
        row.addWidget(self.tree_button)
        row.addWidget(self.kind_button)
        row.addStretch(1)
        # The shell connects it (``Shell.set_source``); in the narrow-window
        # flyout it closes the flyout, which is the same request.
        from .panefold import FOLD_SOURCE, TOWARD_LEFT, fold_button  # noqa: PLC0415
        self.fold_button = fold_button(TOWARD_LEFT, FOLD_SOURCE, lambda: None,
                                       self.tokens)
        row.addWidget(self.fold_button)
        outer.addWidget(lenses)
        self.filter_box = QLineEdit()
        self.filter_box.setObjectName("sourceFilter")
        self.filter_box.setAccessibleName(FILTER_NAME)
        self.filter_box.setPlaceholderText("Filter…")
        self.filter_box.setClearButtonEnabled(True)
        self.filter_box.textChanged.connect(self._filter_changed)
        self.filter_box.addAction(
            load_icon("filter", 16, self.tokens.text.secondary,
                      self.devicePixelRatioF()),
            QLineEdit.ActionPosition.LeadingPosition)
        box = QWidget()
        blay = QVBoxLayout(box)
        blay.setContentsMargins(t.spacing.sm, 0, t.spacing.sm, t.spacing.xs)
        blay.setSpacing(t.spacing.xs)
        blay.addWidget(self.filter_box)
        self.scope = text("", type_="caption", tone="secondary", wrap=True)
        self.scope.hide()
        blay.addWidget(self.scope)
        self.problems = QCheckBox("Problems only")
        self.problems.setEnabled(False)
        self.problems.setToolTip(PROBLEMS_DISABLED_REASON)
        self.problems.setStatusTip(PROBLEMS_DISABLED_REASON)
        self.problems.toggled.connect(self.proxy.set_problems_only)
        self.problems.toggled.connect(self._kind_problems)
        blay.addWidget(self.problems)
        outer.addWidget(box)
        self.tree = SourceTree()
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setAccessibleName(TREE_NAME)
        self.tree.setModel(self.proxy)
        self.tree.setHeaderHidden(False)
        self.tree.setUniformRowHeights(False)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setExpandsOnDoubleClick(False)
        # F2 renames a game, a disc, or a folder for this window only; the
        # model says which rows can be (``flags``), and nothing else edits.
        self.tree.setEditTriggers(
            QAbstractItemView.EditTrigger.EditKeyPressed)
        self.tree.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context)
        self.delegate = RowDelegate(self.tokens, self)
        self.tree.setItemDelegate(self.delegate)
        header = self.tree.header()
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_STATE,
                                    QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        self.tree.selectionModel().currentChanged.connect(self._current)
        self.tree.selectionModel().selectionChanged.connect(self._selection_count)
        self.tree.clicked.connect(self._clicked)
        self.tree.doubleClicked.connect(self._activated)
        self.tree.activated.connect(self._activated)
        self.kind_view = SourceTree()
        self.kind_view.setItemDelegate(KindRows(self))
        self.kind_view.setUniformRowHeights(True)
        self.kind_view.setAllColumnsShowFocus(True)
        self.kind_view.setExpandsOnDoubleClick(False)       # a click does
        self.kind_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.kind_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.kind_view.customContextMenuRequested.connect(lambda pos: self._context(pos, self.kind_view))
        self.kind_view.setAccessibleName(KIND_VIEW_NAME)
        self.kind_view.setModel(self.by_kind_proxy)
        self.kind_view.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.kind_view.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.kind_view.setTextElideMode(Qt.TextElideMode.ElideRight)
        # A heading has the whole width of the pane. Qt forgets that with
        # every change of the rows.
        for changed in (self.by_kind_proxy.modelReset,
                        self.by_kind_proxy.layoutChanged,
                        self.by_kind_proxy.rowsInserted):
            changed.connect(self._span_headings)
        # Sorting is enabled, so Qt sorts by the current indicator — column 0,
        # **descending** — the moment the rows land. Name, ascending.
        self.kind_view.setSortingEnabled(True)
        self.kind_view.sortByColumn(COL_KIND_NAME,
                                    Qt.SortOrder.AscendingOrder)
        self.kind_view.selectionModel().currentChanged.connect(self._current)
        self.kind_view.selectionModel().selectionChanged.connect(self._selection_count)
        self.kind_view.clicked.connect(self._clicked)
        self.kind_view.doubleClicked.connect(self._activated)
        self.kind_view.activated.connect(self._activated)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.tree)
        self.stack.addWidget(self.kind_view)
        outer.addWidget(self.stack, 1)
        self.note = text("", tone="secondary", wrap=True)
        self.note.setContentsMargins(t.spacing.sm, 0, t.spacing.sm,
                                     t.spacing.xs)
        self.note.hide()
        outer.addWidget(self.note)
        self.legend = self._legend()
        outer.addWidget(self.legend)
        self.setFocusProxy(self.tree)

    #: What the control under the tree is announced as.
    LEGEND_NAME = "Show only one kind of file"
    #: Its first row: no kind chosen.
    ALL_KINDS = "All kinds"

    def refresh_legend(self) -> None:
        """Draw the marks again in the current theme's colors."""
        outer = self.layout()
        at = outer.indexOf(self.legend)
        old, self.legend = self.legend, self._legend()
        outer.insertWidget(at, self.legend)
        outer.removeWidget(old)
        # Hidden at once: out of the layout it would still be drawn at its
        # last place until the deferred delete runs (seen over the lens
        # buttons in the first grab, 2026-10-24).
        old.hide()
        old.setParent(None)
        old.deleteLater()

    def _legend(self) -> QWidget:
        """*Show* and the kinds, each with the mark it wears in the tree.

        One labeled list (2026-12-23). It was a grid of nine marks, and in a
        pane of ordinary width the marks had no words beside them, so three
        rows of icons said nothing about themselves. The list is the key to
        the marks and the filter at once, and says which kind is shown."""
        t = self.tokens
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(t.spacing.sm)
        label = secondary("Show")
        lay.addWidget(label)
        self.kinds = QComboBox()
        self.kinds.setAccessibleName(self.LEGEND_NAME)
        self.kinds.setToolTip("Show one kind of file from every open game. "
                              "The colored marks are the ones in the tree.")
        self.kinds.addItem(self.ALL_KINDS, "")
        for family, name in kindmarks.FAMILIES:
            color = (getattr(t, "kinds", None) or {}).get(family, "")
            self.kinds.addItem(load_icon(KIND_ICONS[family], 14, color)
                               if color else QIcon(), name, family)
            self.kinds.setItemData(self.kinds.count() - 1,
                                   KIND_HINTS.get(family, ""),
                                   Qt.ItemDataRole.ToolTipRole)
        self.kinds.setCurrentIndex(self.kinds.findData(self.family))
        self.kinds.activated.connect(
            lambda index: self.set_family(self.kinds.itemData(index)))
        self.kinds.setSizePolicy(QSizePolicy.Policy.Ignored,
                                 QSizePolicy.Policy.Fixed)
        lay.addWidget(self.kinds, 1)
        return box

    # -- lenses --------------------------------------------------------------
    def set_family(self, family):
        self.family = family
        self.by_kind_proxy.family = family
        self.by_kind_proxy.invalidateFilter()
        self.kinds.setCurrentIndex(self.kinds.findData(family))
        self.set_lens("kind")
        self._open_headings()
        self._say_scope()
        self.familyRequested.emit()

    def _kind_problems(self, on):
        self.by_kind_proxy.problems_only = bool(on)
        self.by_kind_proxy.invalidateFilter()
        self._open_headings()

    def _span_headings(self, *_args) -> None:
        for at in range(self.by_kind_proxy.rowCount()):
            self.kind_view.setFirstColumnSpanned(at, QModelIndex(), True)

    def _open_headings(self) -> None:
        """The headings are folded for the whole game, which is a list of what
        is in it, and open for an answer: a kind, a word, or the problems."""
        if self.family or self.filter_box.text() or self.problems.isChecked():
            self.kind_view.expandAll()
        else:
            self.kind_view.collapseAll()
        self._fit_kind_columns()

    def set_lens(self, which: str) -> None:
        tree = which == "tree"
        if tree and self.family:
            # The tree shows every kind, so the control says so.
            self.family = self.by_kind_proxy.family = ""
            self.by_kind_proxy.invalidateFilter()
            self.kinds.setCurrentIndex(0)
        self.tree_button.setChecked(tree)
        self.kind_button.setChecked(not tree)
        self.stack.setCurrentIndex(0 if tree else 1)
        # F6 hands the *pane* the focus and the view inside it never took it,
        # so the arrow keys did nothing until one more Tab (WALKTHROUGH_EXPERT
        # §4 #5). A focus proxy makes "focus the pane" mean "focus the list
        # that is showing", which is what a person means by it.
        self.setFocusProxy(self.tree if tree else self.kind_view)
        self._say_scope()

    @property
    def lens(self) -> str:
        return "tree" if self.stack.currentIndex() == 0 else "kind"

    def set_by_kind_rows(self, rows: list[Node], truncated: bool = False,
                         where: dict[str, str] | None = None) -> None:
        self.by_kind.set_rows(rows, where)
        self._open_headings()
        self._say_scope()
        if truncated:
            self.note.setText("Showing the first %d files SRC listed."
                              % len(rows))
            self.note.show()
        else:
            self.note.hide()

    def resizeEvent(self, event) -> None:                       # noqa: N802
        super().resizeEvent(event)
        self._fit_kind_columns()

    def _fit_kind_columns(self) -> None:
        """The name gets the room it needs, up to half of the pane; what the
        file belongs to gets the rest."""
        available = self.kind_view.viewport().width()
        metrics = self.kind_view.fontMetrics()
        longest = max((metrics.horizontalAdvance(node.display)
                       for kind in self.by_kind._kinds for node in kind.rows),
                      default=0)
        self.kind_view.header().resizeSection(COL_KIND_NAME, max(
            84, min(longest + self.kind_view.indentation() * 2 + 12,
                    available // 2)))

    def set_captions(self, on: bool) -> None:
        """The responsive rule: captions are shown at 1,280 px and wider.

        The row height changes, so the model is reset — and a reset collapses
        the tree, which is why the expansion is put back: a person who resizes
        a window has not asked to lose their place."""
        if self.delegate.captions == on:
            return
        self.delegate.captions = on
        self.refresh_model()

    def refresh_model(self) -> None:
        """Reset the model and put the open branches back.

        Every reason to reset — new tokens, a new row height, a new game — is
        a reason a person did not ask to lose their place in the tree."""
        expanded, node = self._expanded_keys(), \
            self._node_at(self.tree.currentIndex())
        self.model.refresh()
        self._restore(expanded)
        if node is not None and self.lens == "tree":
            self.follow(node)               # nor the row they are on

    # -- filtering -----------------------------------------------------------
    def _filter_changed(self, value: str) -> None:
        # ``set_needle`` and not ``setFilterFixedString``: the tree's proxy
        # matches the text a person typed, and the pattern Qt stores for that
        # call is escaped (``sourcemodels.SourceFilter.set_needle``).
        self.proxy.set_needle(value)
        self.by_kind_proxy.needle = value.strip().lower()
        self.by_kind_proxy.invalidateFilter()
        self._open_headings()
        if value:
            self.tree.expandAll()
        self._say_scope()

    def _say_scope(self) -> None:
        """What the filter can see, while it is being used (UXRN D19: the
        answer a person is given must state what it is an answer about)."""
        if self.family and self.lens == "kind":
            count = self.by_kind_proxy.files()
            self.scope.setText("%s · %d shown across open games" % (kindmarks.LABELS[self.family], count))
            self.scope.show()
            return
        if not self.filter_box.text():
            self.scope.hide()
            return
        self.scope.setText(FILTER_SCOPE_KIND if self.lens == "kind"
                           else FILTER_SCOPE)
        self.scope.show()

    def focus_filter(self) -> None:
        self.filter_box.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.filter_box.selectAll()

    def refresh_problem_state(self) -> None:
        """Enable *Problems only* exactly when a measured problem exists.

        And say the right thing when it is off: a person who has opened a
        dozen files kept being told that nothing had been checked yet
        (WALKTHROUGH_EXPERT §4 #8). *Nobody looked* and *nothing here is
        wrong* are two answers, and the pane knows which one it is holding.
        """
        found = False
        checked = False
        for root in self.nav.roots:
            for node in root.walk():
                if node.state in PROBLEM_WORDS:
                    found = True
                elif node.state:
                    checked = True
        self.problems.setEnabled(found)
        if found:
            reason = "Show only the files SRC found a problem in."
        else:
            if self.problems.isChecked():
                self.problems.setChecked(False)
            reason = (NOTHING_WRONG_REASON if checked
                      else PROBLEMS_DISABLED_REASON)
        self.problems.setToolTip(reason)
        self.problems.setStatusTip(reason)

    # -- selection -----------------------------------------------------------
    def _node_at(self, index) -> Node | None:
        return index.data(_NODE_ROLE) if index.isValid() else None

    def _current(self, index, _previous=None) -> None:
        if getattr(self, "_following", False):
            return
        view = self.tree if index.model() is self.proxy else self.kind_view
        if view.property("selectionGesture") or len(view.selectionModel().selectedRows()) > 1:
            return
        if QApplication.keyboardModifiers() & (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            # *Shift* and an arrow: the row is current before it is selected,
            # and only then can one know whether it is one of several.
            QTimer.singleShot(0, lambda: self._alone(view))
            return
        node = self._node_at(index)
        if node is not None and node.selectable:
            if node.kind == nodes.RECENT and QApplication.mouseButtons() \
                    & Qt.MouseButton.LeftButton:
                return              # `_clicked` goes to what it stands for
            self.previewed.emit(node)

    def _alone(self, view) -> None:
        rows = view.selectionModel().selectedRows()
        node = self._node_at(rows[0]) if len(rows) == 1 else None
        if node is not None and node.selectable:
            self.previewed.emit(node)

    def clear_selection(self) -> None:
        (self.tree if self.lens == "tree" else self.kind_view).clearSelection()

    def _clicked(self, index):
        if QApplication.keyboardModifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return
        node = self._node_at(index)
        if node is None:
            self._fold_heading(index)
        elif node.kind == nodes.RECENT:
            self.activated.emit(node)
        else:
            self._current(index)

    def _fold_heading(self, index) -> None:
        if index.isValid() and index.model() is self.by_kind_proxy:
            at = index.siblingAtColumn(0)
            self.kind_view.setExpanded(at, not self.kind_view.isExpanded(at))

    def selected_nodes(self):
        view = self.tree if self.lens == "tree" else self.kind_view
        return [node for index in view.selectionModel().selectedRows()
                if (node := self._node_at(index)) is not None and node.selectable]

    def _selection_count(self, *_):
        self.selectionCountChanged.emit(len(self.selected_nodes()))

    def _activated(self, index) -> None:
        node = self._node_at(index)
        if node is not None and node.selectable:
            self.activated.emit(node)
        elif node is None and not QApplication.mouseButtons():
            self._fold_heading(index)           # Enter; a click has done it

    def rename(self, node: Node) -> bool:
        """Open the row's name for editing in place (F2, or *Rename…* in its
        menu). What is typed is display only (``Navigator.rename``)."""
        if not self.nav.can_rename(node):
            return False
        index = self.proxy.mapFromSource(self.model.index_of(node))
        if not index.isValid():
            return False
        self.set_lens("tree")
        self.tree.setCurrentIndex(index)
        self.tree.scrollTo(index)
        self.tree.edit(index)
        return True

    def _context(self, pos, view=None) -> None:
        view = view or self.tree
        index = view.indexAt(pos)
        self.contextRequested.emit(self._node_at(index),
                                   view.viewport().mapToGlobal(pos))

    def reveal(self, node: Node) -> None:
        """Select a node, expanding whatever is needed to see it."""
        index = self.model.index_of(node)
        if not index.isValid():
            return
        proxied = self.proxy.mapFromSource(index)
        if not proxied.isValid():
            return                      # the filter is hiding it
        parent = proxied.parent()
        while parent.isValid():
            self.tree.expand(parent)
            parent = parent.parent()
        self.set_lens("tree")
        self.tree.setCurrentIndex(proxied)
        self.tree.scrollTo(proxied)

    def follow(self, node: Node | None) -> None:
        """Keep the tree on what the window shows: a page's own button, Back,
        and the search select things too, and the tree used to stay on the row
        the person had left. *By kind* is a list of its own and stays put."""
        if node is None or self.lens != "tree" or \
                self._node_at(self.tree.currentIndex()) is node:
            return
        self._following = True          # the row is an answer, not a choice
        try:
            self.reveal(node)
        finally:
            self._following = False

    def expand_node(self, node: Node) -> None:
        index = self.proxy.mapFromSource(self.model.index_of(node))
        if index.isValid():
            self.tree.expand(index)

    def focus_game(self, node: Node) -> None:
        """Fold other game roots without changing their descendant expansion."""
        for game in self.nav.game_nodes():
            index = self.proxy.mapFromSource(self.model.index_of(game))
            if index.isValid():
                if game is node:
                    self.tree.expand(index)
                else:
                    self.tree.collapse(index)

    def _roots_changed(self) -> None:
        self.refresh_model()
        self.refresh_problem_state()

    def _expanded_keys(self) -> set[str]:
        out: set[str] = set()
        for root in self.nav.roots:
            for node in root.walk():
                index = self.proxy.mapFromSource(self.model.index_of(node))
                if index.isValid() and self.tree.isExpanded(index):
                    out.add(node.key)
        return out

    def _restore(self, keys: set[str]) -> None:
        for root in self.nav.roots:
            for node in root.walk():
                if node.key in keys:
                    self.expand_node(node)
