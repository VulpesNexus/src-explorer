"""EXPLORE surface. Task navigation and open-document controls for the SDK
workbench. The approved suite defines these regions.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFontMetrics, QIcon, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel,
                               QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QScrollArea, QSizePolicy, QStyle, QStyleOptionTab, QStylePainter, QTabBar, QToolButton,
                               QVBoxLayout, QWidget)

from .. import surface
from . import kindmarks, layout
from .nodes import KIND_LABEL, RECENT
from ..theme.icons import load as icon
from .widgets import button, secondary, text
from .tabstate import TabState

@dataclass(frozen=True)
class Workspace:
    """One entry of the workspace row: a stable route name, the word drawn
    for it, its icon, and the surface it is on."""

    name: str
    label: str
    icon: str
    surface: str = surface.EXPLORE


def _workspaces() -> tuple[Workspace, ...]:
    rows = [Workspace("Library", "Library", "game-folder"),
            Workspace("Vehicle", "Vehicles", "car"),
            Workspace("Track & World", "Tracks", "track"),
            Workspace("Assets & Media", "Assets", "materials"),
            Workspace("Research", "Research", "research"),
            Workspace("Learn", "Learn", "learn")]
    for name, label, icon_name, before in surface.table("WORKSPACES"):
        at = next(i for i, row in enumerate(rows) if row.name == before)
        rows.insert(at, Workspace(name, label, icon_name, surface.AUTHOR))
    return tuple(rows)


#: The workspaces this process has, in the order they are drawn.
WORKSPACE_ROWS = _workspaces()
WORKSPACES = tuple(row.name for row in WORKSPACE_ROWS)
WORKSPACE_ICONS = {row.name: row.icon for row in WORKSPACE_ROWS}
WORKSPACE_LABELS = {row.name: row.label for row in WORKSPACE_ROWS}

#: The workspace a node's page belongs to, by its kind. An asset's follows
#: the page it was reached from (:func:`workspace_for`).
WORKSPACE_OF_KIND = {"guide": "Learn", "research": "Research",
                     "car": "Vehicle", "track": "Track & World",
                     **dict(surface.table("WORKSPACE_OF_KIND"))}


def workspace_label(workspace):
    """Displayed names stay independent of stable workspace route IDs."""
    return WORKSPACE_LABELS.get(workspace, workspace)


#: The workspace of a file that wears a subject's mark (``kindmarks``).
WORKSPACE_OF_MARK = {"car": "Vehicle", "track": "Track & World"}


def workspace_for(node, previous="Library", shown=None):
    """The workspace ``node`` belongs to. A car's file is among the vehicles
    and a track's among the tracks, unless the person comes from the page of
    the assets. A sound, and any other file, stays with the car or the track
    when ``shown``, the page they come from, is that page or a file of the same
    folder.

    What a file is of, the game says and not its format: a Burnout 1 car on
    Xbox is a ``.dff``, and a track on Nintendo DS a ``.rgd``, and both were
    among the assets (2026-12-24)."""
    from ..adapter import tasks_entities                       # noqa: PLC0415
    if node is None:
        return "Library"
    if node.kind in WORKSPACE_OF_KIND:
        return WORKSPACE_OF_KIND[node.kind]
    if node.kind == "shelf":                    # a game's vehicles or tracks
        return WORKSPACE_OF_MARK.get(kindmarks.family_of(node.family),
                                     "Library")
    if node.kind == "asset":
        parent = node.parent
        while parent is not None:
            if parent.kind in ("car", "track"):
                return "Vehicle" if parent.kind == "car" else "Track & World"
            parent = parent.parent
        if shown is node or previous == "Assets & Media" and shown is None:
            return previous
        family = kindmarks.family_of(node.family)
        own = WORKSPACE_OF_MARK.get(
            family != "sound" and tasks_entities.kind_of(node.address)
            or family)
        if own:
            return own
        if previous in WORKSPACE_OF_MARK.values() and shown is not None and (
                shown.kind in ("car", "track") or
                _folder(shown) == _folder(node)):
            return previous
        return "Assets & Media"
    return "Library"


def _folder(node) -> str:
    return node.address.replace("\\", "/").rpartition("/")[0].lower()


class WorkbenchBar(QFrame):
    def __init__(self, shell):
        super().__init__()
        self.setObjectName("workbenchBar")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.shell = shell
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 6, 14, 6)
        lay.setSpacing(10)
        brand = QLabel("SRC Explorer")
        self.brand = brand
        brand.setObjectName("workbenchBrand")
        brand.setToolTip("SRC Explorer")
        lay.addWidget(brand)
        self.explorer = QToolButton()
        self.explorer.setText("Explorer")
        self.explorer.setCheckable(True)
        self.explorer.setChecked(True)
        self.explorer.toggled.connect(shell.header.source_box.setChecked)
        shell.header.source_box.toggled.connect(self.explorer.setChecked)
        lay.addWidget(self.explorer)
        self.explorer.hide()
        self.back = self._icon("chevron-left", "Back · Alt+Left", lambda: shell.go_history(-1))
        self.forward = self._icon("chevron-right", "Forward · Alt+Right", lambda: shell.go_history(1))
        lay.addWidget(self.back)
        lay.addWidget(self.forward)
        self.after_back, self.at_end = shell.addon.bar(self)
        for control in self.after_back:
            lay.addWidget(control)
        scroll = QScrollArea()
        scroll.setObjectName("workspaceScroll")
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # its buttons take it
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav = QWidget()
        nav.setObjectName("workspaceNav")
        row = QHBoxLayout(nav)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        self.buttons = {}
        for name in WORKSPACES:
            control = QToolButton()
            control.setText(workspace_label(name).replace("&", "&&"))
            control.setIcon(icon(WORKSPACE_ICONS[name], 16, shell.tokens.text.secondary))
            control.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            control.setToolTip(workspace_label(name) + " workspace")
            control.setCheckable(True)
            control.setAccessibleName(workspace_label(name) + " workspace")
            control.clicked.connect(lambda checked=False, n=name: shell.activate_workspace(n))
            row.addWidget(control)
            self.buttons[name] = control
        scroll.setWidget(nav)
        lay.addWidget(scroll, 1)
        self.navigation_scroll = scroll
        self.workspace_menu = QToolButton()
        self.workspace_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.workspace_menu.setAccessibleName("Choose workspace")
        menu = QMenu(self.workspace_menu)
        for name in WORKSPACES:
            menu.addAction(workspace_label(name).replace("&", "&&"), lambda n=name: shell.activate_workspace(n))
        self.workspace_menu.setMenu(menu)
        lay.addWidget(self.workspace_menu)
        self.workspace_menu.hide()
        self.search = button("Search / commands   Ctrl+K", shell.show_commands,
                             tokens=shell.tokens)
        self.search.setObjectName("commandTrigger")
        lay.addWidget(self.search)
        for control in self.at_end:
            lay.addWidget(control)
        self.setMinimumHeight(48)
        self.setMaximumHeight(52)

    def _icon(self, role, label, callback):
        control = QToolButton()
        # All graphics come from the suite's existing icon library.
        control.setIcon(icon(role, 16, self.shell.tokens.text.secondary))
        control.setToolTip(label)
        control.setAccessibleName(label)
        control.clicked.connect(callback)
        return control

    def update_state(self):
        self.workspace_menu.setText(workspace_label(self.shell.workspace).replace("&", "&&"))
        for name, control in self.buttons.items():
            if control.isChecked() != (name == self.shell.workspace):
                control.setChecked(not control.isChecked())
                self._draw_icon(name, control, self.shell.tokens)
        self.back.setEnabled(self.shell._history_index > 0)
        self.forward.setEnabled(self.shell._history_index + 1 < len(self.shell._history))
        self.shell.addon.bar_state(self)

    @staticmethod
    def _draw_icon(name, control, tokens):
        """In the color of its words, which the stylesheet cannot give it."""
        control.setIcon(icon(WORKSPACE_ICONS[name], 16, tokens.text.link
                             if control.isChecked()
                             else tokens.text.secondary))

    def set_tokens(self, tokens):
        self.back.setIcon(icon("chevron-left", 16, tokens.text.secondary))
        self.forward.setIcon(icon("chevron-right", 16, tokens.text.secondary))
        self.shell.addon.bar_tokens(self, tokens)
        for name, control in self.buttons.items():
            self._draw_icon(name, control, tokens)
        self.setMinimumHeight(tokens.height + 20)
        self.setMaximumHeight(tokens.height + 24)
        self._layout_controls()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_controls()

    SEARCH = ("Search / commands   Ctrl+K", "Search   Ctrl+K")

    def _needs(self, step):
        """The width the bar needs with the names shown at ``step``."""
        names = [b.sizeHint().width() for b in self.buttons.values()]
        icons = sum(b.iconSize().width() + 4 for b in self.buttons.values())
        bare = next(iter(self.buttons.values())).toolButtonStyle() \
            == Qt.ToolButtonStyle.ToolButtonTextOnly
        words = self.search.fontMetrics().horizontalAdvance
        rest = [self.back, self.forward, *self.at_end]
        if step == 0:
            rest += [self.brand, *self.after_back]
        if self.width() < layout.MEDIUM:
            rest.append(self.explorer)
        margins = self.layout().contentsMargins()
        return (sum(names) + 2 * len(names) + 4
                + icons * (bare - (step == 2))
                + self.search.sizeHint().width()
                + words(self.SEARCH[step > 0]) - words(self.search.text())
                + sum(w.sizeHint().width() for w in rest)
                + self.layout().spacing() * (len(rest) + 1)
                + margins.left() + margins.right())

    def _layout_controls(self):
        """What gives way to the names of the workspaces, in turn: the brand
        and the long search label, the icons of the names, and only then the
        names, which a menu holds. At 1,024 px a menu had taken their place
        beside a search button 700 px wide (2026-12-23)."""
        step = next((n for n in range(3) if self._needs(n) <= self.width()), 3)
        self.workspace_menu.setVisible(step == 3)
        self.navigation_scroll.setVisible(step < 3)
        for control in self.buttons.values():
            control.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextOnly if step == 2
                else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.explorer.setVisible(self.width() < layout.MEDIUM)
        self.search.setText(self.SEARCH[step > 0])
        for control in (self.brand, *self.after_back):
            control.setVisible(step == 0)
        for control in (self.search, *self.at_end, self.workspace_menu, self.explorer):
            control.ensurePolished()
            control.setMinimumWidth(control.sizeHint().width())


#: The least width of a tab at 100 % text size. The strip scrolls.
TAB_LEAST = 144


class DocumentTabBar(QTabBar):
    """Adaptive native tabs with page scrolling and quiet close controls."""

    selectionChanged = Signal(object)
    contextRequested = Signal(int, QPoint)
    #: Declared here because this bar owns its close controls: `tabInserted`
    #: replaces Qt's native close button with the suite's own, so Qt never
    #: emits its `tabCloseRequested` for a tab of this bar, and `_close` and
    #: the middle click emit this one instead. Same name and argument as
    #: Qt's, so every listener keeps its connection; declared so that no
    #: module under `app` emits a signal it does not declare
    #: (`test_viewmodel_census`, 2026-12-11).
    tabCloseRequested = Signal(int)

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.selected_keys = set()
        self._anchor = None
        self._pinned_keys = set()
        self.setMovable(True)
        self.setAccessibleName("Open documents")
        self.setAccessibleDescription("Drag to reorder. Ctrl-click or Shift-click to select tabs. Right-click for tab and group actions.")
        self.setElideMode(Qt.TextElideMode.ElideMiddle)
        self._widths = None

    def forget_widths(self):
        """A tab came, went, moved, or is called something else."""
        self._widths = None

    def setTabText(self, index, text):
        self.forget_widths()
        super().setTabText(index, text)

    def setTabIcon(self, index, image):
        self.forget_widths()
        super().setTabIcon(index, image)

    def setTabData(self, index, data):
        self.forget_widths()
        super().setTabData(index, data)

    def changeEvent(self, event):
        self.forget_widths()                 # another font, or another style
        super().changeEvent(event)

    def tabRemoved(self, index):
        self.forget_widths()
        super().tabRemoved(index)

    def _tab_widths(self):
        """The width of every tab, and the scale of their names. Qt asks for
        each tab in turn, several times for every tab that is opened: all of
        them were measured for each, and with 120 tabs a page took 9 s to
        open (2026-12-24)."""
        tokens = self.shell.tokens
        asked = (self.count(), self.width(), tokens.text_scale,
                 tokens.type.small.size)
        if self._widths is None or self._widths[0] != asked:
            self._widths = (asked, self._measure_tabs())
        return self._widths[1]

    def _measure_tabs(self):
        # The least a tab takes grows with the text size: at 150 % a tab of
        # 112 px had room for *C...V*.
        # A file is called by its car or its track, so the names are longer.
        floor = round(TAB_LEAST * self.shell.tokens.text_scale / 100)
        natural = []
        metrics = {}
        for index in range(self.count()):
            bold = self._is_landing(index)
            if bold not in metrics:
                metrics[bold] = QFontMetrics(self._base_tab_font(index))
            width = metrics[bold].horizontalAdvance(self.tabText(index)) + 58
            if not self.tabIcon(index).isNull():
                width += self.iconSize().width() + 4
            natural.append(min(240 + floor - TAB_LEAST, max(floor, width)))
        available = max(1, self.width())
        if sum(natural) <= available:
            return natural, 1.0
        if len(natural) * floor >= available:
            return [floor] * len(natural), 0.90
        fraction = (available - len(natural) * floor) / max(1, sum(natural) - len(natural) * floor)
        widths = [floor + int((width - floor) * fraction) for width in natural]
        for index in range(available - sum(widths)):
            widths[index % len(widths)] += 1
        return widths, 0.90 + 0.10 * fraction

    def tabSizeHint(self, index):
        native = super().tabSizeHint(index)
        widths, _scale = self._tab_widths()
        return QSize(widths[index] if 0 <= index < len(widths) else 96,
                     max(36, native.height()))

    def minimumTabSizeHint(self, index):
        return self.tabSizeHint(index)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Qt caches tab hints; changing the elision mode invalidates the
        # layout without changing labels, selection or the active document.
        self.setElideMode(Qt.TextElideMode.ElideRight)
        self.setElideMode(Qt.TextElideMode.ElideMiddle)
        self._page_buttons()
        self.update()

    def _page_buttons(self):
        buttons = [button for button in self.findChildren(QToolButton)
                   if button.arrowType() in (Qt.ArrowType.LeftArrow, Qt.ArrowType.RightArrow)]
        for button in buttons:
            button.installEventFilter(self)
            button.setAutoRepeat(False)
            button.setToolTip("Previous page of document tabs" if button.arrowType() == Qt.ArrowType.LeftArrow
                              else "Next page of document tabs")
        return buttons

    def _scroll_page(self, button):
        buttons = self._page_buttons()
        right = min((item.geometry().left() for item in buttons if item.isVisible()), default=self.width())
        whole = sum(self.tabRect(index).left() >= 0 and self.tabRect(index).right() < right
                    for index in range(self.count()))
        for _ in range(max(1, whole)):
            if not button.isEnabled():
                break
            button.click()

    def eventFilter(self, obj, event):
        if isinstance(obj, QToolButton) and obj.arrowType() in (Qt.ArrowType.LeftArrow, Qt.ArrowType.RightArrow):
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                obj.setFocus(Qt.FocusReason.MouseFocusReason)
                self._scroll_page(obj)
                return True
            if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                return True
            if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return):
                self._scroll_page(obj)
                return True
            if event.type() == QEvent.Type.KeyRelease and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return):
                return True
        return super().eventFilter(obj, event)

    def tabInserted(self, index):
        super().tabInserted(index)
        # The style's native close glyph was a filled square on this host.
        # Reserve its normal slot but use the suite's bundled stroke icon.
        # Qt only hides the button it made, so it goes here: one was left
        # behind for each tab that was ever opened.
        for side in (QTabBar.ButtonPosition.LeftSide,
                     QTabBar.ButtonPosition.RightSide):
            made = self.tabButton(index, side)
            self.setTabButton(index, side, None)
            if made is not None:
                made.deleteLater()
        close = QToolButton(self)
        close.setObjectName("documentTabClose")
        close.setAutoRaise(True)
        close.setFixedSize(22, 22)
        close.setIconSize(QSize(12, 12))
        close.setIcon(icon("close", 12, self.shell.tokens.text.secondary))
        close.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        close.clicked.connect(lambda _checked=False, button=close: self._close(button))
        self.setTabButton(index, QTabBar.ButtonPosition.RightSide, close)

    def _close(self, button):
        for index in range(self.count()):
            if self.tabButton(index, QTabBar.ButtonPosition.RightSide) is button:
                self.tabCloseRequested.emit(index)
                return

    def selected(self):
        return [self.tabData(i) for i in range(self.count())
                if TabState.key(self.tabData(i)) in self.selected_keys]

    def select_keys(self, keys):
        available = {TabState.key(self.tabData(i)) for i in range(self.count())}
        self.selected_keys = {TabState.key(key) for key in keys} & available
        count = len(self.selected_keys)
        selection = "1 tab selected." if count == 1 else "%d tabs selected." % count
        self.setAccessibleDescription(selection + " Drag to reorder. Ctrl-click or Shift-click to select tabs. Press Shift+F10 for tab and group actions.")
        self.selectionChanged.emit(self.selected())
        self.update()

    def mousePressEvent(self, event):
        index = self.tabAt(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and index >= 0:
            key = TabState.key(self.tabData(index))
            modifiers = event.modifiers()
            if modifiers & Qt.KeyboardModifier.ShiftModifier:
                anchor = next((i for i in range(self.count()) if TabState.key(self.tabData(i)) == self._anchor),
                              max(0, self.currentIndex()))
                keys = [self.tabData(i) for i in range(min(anchor, index), max(anchor, index) + 1)]
                self.select_keys(keys)
                event.accept()
                return
            if modifiers & Qt.KeyboardModifier.ControlModifier:
                self.selected_keys.symmetric_difference_update({key})
                self._anchor = key
                self.select_keys(self.selected_keys)
                event.accept()
                return
            if key not in self.selected_keys or len(self.selected_keys) <= 1:
                self.select_keys([key])
            self._anchor = key
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            index = self.tabAt(event.position().toPoint())
            if index >= 0 and TabState.key(self.tabData(index)) not in self._pinned_keys:
                self.tabCloseRequested.emit(index)
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):
        index = self.tabAt(event.pos())
        if index >= 0:
            if TabState.key(self.tabData(index)) not in self.selected_keys:
                self.select_keys([self.tabData(index)])
            self.contextRequested.emit(index, event.globalPos())
            event.accept()

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.select_keys([self.tabData(i) for i in range(self.count())])
            event.accept()
            return
        if (event.key() == Qt.Key.Key_Menu or
                (event.key() == Qt.Key.Key_F10 and event.modifiers() & Qt.KeyboardModifier.ShiftModifier)):
            index = self.currentIndex()
            if index >= 0:
                if not self.selected_keys:
                    self.select_keys([self.tabData(index)])
                self.contextRequested.emit(index, self.mapToGlobal(self.tabRect(index).bottomLeft()))
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QStylePainter(self)
        order = [i for i in range(self.count()) if i != self.currentIndex()]
        if self.currentIndex() >= 0:
            order.append(self.currentIndex())
        for index in order:
            option = QStyleOptionTab()
            self.initStyleOption(option, index)
            font = self.tab_font(index)
            option.fontMetrics = QFontMetrics(font)
            painter.setFont(font)
            label = self.tabText(index)
            option.text = ""
            painter.drawControl(QStyle.ControlElement.CE_TabBarTabShape, option)
            # Stylesheet styles reset the painter font while drawing a
            # native label. Retain their icon/shape and draw each label
            # at its adaptive size and actual navigation weight.
            rect = self.style().subElementRect(QStyle.SubElement.SE_TabBarTabText, option, self)
            painter.setFont(font)
            painter.setPen(self.tabTextColor(index))
            if not option.icon.isNull():
                option.icon.paint(painter, QRect(rect.left(), rect.center().y() - option.iconSize.height() // 2,
                                                 option.iconSize.width(), option.iconSize.height()))
                rect.adjust(option.iconSize.width() + 4, 0, 0, 0)
            label = QFontMetrics(font).elidedText(label, self.elideMode(), rect.width())
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label.replace("&&", "&"))
        painter.end()
        if len(self.selected_keys) > 1:
            painter = QPainter(self)
            painter.setPen(QPen(QColor(self.shell.tokens.accent.base), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for index in range(self.count()):
                if TabState.key(self.tabData(index)) in self.selected_keys:
                    painter.drawRoundedRect(self.tabRect(index).adjusted(2, 2, -2, -3), 4, 4)
            painter.end()

    def _is_landing(self, index):
        """Whether a tab is the first page of a workspace."""
        key = TabState.key(self.tabData(index))
        organizer = getattr(self, "organizer", None)
        record = organizer.state.tabs.get(key) if organizer else None
        return bool(record and record.get("kind") == "workspace")

    def _base_tab_font(self, index):
        """Only workspace landing documents carry navigation emphasis."""
        font = self.font()
        font.setPixelSize(self.shell.tokens.type.small.size)
        font.setBold(self._is_landing(index))
        return font

    def tab_font(self, index):
        font = self._base_tab_font(index)
        _widths, scale = self._tab_widths()
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() * scale)
        elif font.pixelSize() > 0:
            font.setPixelSize(max(1, round(font.pixelSize() * scale)))
        return font

    def set_tokens(self, tokens):
        for index in range(self.count()):
            close = self.tabButton(index, QTabBar.ButtonPosition.RightSide)
            if close is not None:
                close.setIcon(icon("close", 12, tokens.text.secondary))
        organizer = getattr(self, "organizer", None)
        if organizer is not None:
            organizer._sync_tabs()


class DocumentStrip(QFrame):
    stateChanged = Signal()
    closeRequested = Signal(object)
    activateWaiting = Signal(object)

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.state = TabState()
        self._syncing = False
        self._indices = {}
        self._rendered = {}
        self._batch_depth = 0
        self._pending_sync = False
        self._pending_change = False
        self.setObjectName("documentStrip")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(12)
        self.tabs = DocumentTabBar(shell)
        self.tabs.organizer = self
        self.tabs.setObjectName("documentTabs")
        self.tabs.setExpanding(False)
        self.tabs.setMovable(True)
        self.tabs.setMinimumWidth(0)
        self.tabs.setTabsClosable(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.currentChanged.connect(self._activate)
        self.tabs.tabCloseRequested.connect(shell.close_document)
        self.tabs.tabMoved.connect(self._moved)
        self.tabs.contextRequested.connect(self._show_context)
        lay.addWidget(self.tabs, 1)
        self.context = QLabel("No source open")
        self.context.setObjectName("documentContext")
        self.context.setMaximumWidth(360)
        self.context.setToolTip("The game this page is about")
        lay.addWidget(self.context)
        self.setMinimumHeight(36)

    def show_document(self, key, node, workspace, title=""):
        key = TabState.key(key)
        before = dict(self.state.tabs[key]) if key in self.state.tabs else None
        game = node.game() if node is not None and callable(getattr(node, "game", None)) else None
        self.state.upsert(key, title=title or (node.display if node else workspace_label(workspace)),
                          workspace=workspace, kind=getattr(node, "kind", "workspace"),
                          locator=getattr(node, "address", ""),
                          source=getattr(game, "path", ""), available=True)
        changed = before != self.state.tabs.get(key)
        if changed:
            if self._batch_depth and self.index_of(key) < 0:
                blocked = self.tabs.blockSignals(True)
                index = self.tabs.addTab("")
                self.tabs.setTabData(index, key)
                self.tabs.blockSignals(blocked)
                self._indices[key] = index
            self._sync_tabs()
        index = self.index_of(key)
        self.tabs.blockSignals(True)
        self.tabs.setCurrentIndex(index)
        self.tabs.blockSignals(False)
        self._select_shown(key)
        if changed:
            self._state_changed()

    def _select_shown(self, key):
        """A page outside the selection ends it: tabs selected some time ago
        must not close with *Ctrl+W* on another page."""
        if len(self.tabs.selected_keys) <= 1 or key not in self.tabs.selected_keys:
            self.tabs.select_keys([key])
            self.tabs._anchor = key

    def index_of(self, key):
        key = TabState.key(key)
        return self._indices.get(key, -1)

    def set_route(self, key, **fields):
        """Fill source/focus metadata supplied by the shell's actual route."""
        key = TabState.key(key)
        before = dict(self.state.tabs[key]) if key in self.state.tabs else None
        self.state.upsert(key, **fields)
        if before == self.state.tabs.get(key):
            return
        self._sync_tabs()
        self._state_changed()

    def set_document_title(self, key, title, *, dirty=False):
        record = self.state.tabs.get(TabState.key(key))
        if record is not None:
            if record["title"] == title and bool(record.get("dirty")) == bool(dirty):
                return
            record["title"] = title
            record["dirty"] = bool(dirty)
            self._sync_tabs()

    def _sync_tabs(self):
        if self._batch_depth:
            self._pending_sync = True
            return
        self._syncing = True
        self.tabs.forget_widths()
        blocked = self.tabs.blockSignals(True)
        updates = self.tabs.updatesEnabled()
        self.tabs.setUpdatesEnabled(False)
        try:
            current = [TabState.key(self.tabs.tabData(i)) for i in range(self.tabs.count())]
            positions = {key: i for i, key in enumerate(current)}
            for target, key in enumerate(self.state.order):
                index = positions.get(key, -1)
                if index < 0:
                    index = self.tabs.addTab("")
                    self.tabs.setTabData(index, key)
                    current.append(key)
                    positions[key] = index
                if index != target:
                    self.tabs.moveTab(index, target)
                    current.insert(target, current.pop(index))
                    for i in range(min(index, target), max(index, target) + 1):
                        positions[current[i]] = i
            self._indices = positions
            previous_group = None
            pinned = set()
            for index, key in enumerate(current):
                record = self.state.tabs.get(key)
                if record is None:
                    continue
                group = record["group"]
                label = record["title"] + (" *" if record.get("dirty") else "")
                if group and group != previous_group:
                    label = group + " · " + label
                previous_group = group
                persistent = self.state.persistent(key)
                if persistent:
                    pinned.add(key)
                role = "pin" if persistent else "folder" if group else ""
                tip = list(dict.fromkeys(
                    (record["title"], workspace_label(record["workspace"]))))
                if group:
                    tip.append("Group: " + group)
                if persistent:
                    tip.append("Pinned — retained across restarts")
                if not record["available"]:
                    tip.append("Waiting for its source. Open that game again to use this tab.")
                if record["locator"]:
                    tip.append(record["locator"])
                values = {"label": label.replace("&", "&&"), "persistent": persistent,
                          "icon": (role, self.shell.tokens.text.secondary), "tip": "\n".join(tip),
                          "color": self.shell.tokens.text.primary if record["available"] else self.shell.tokens.text.disabled,
                          "close": "Close " + record["title"]}
                before = self._rendered.get(key, {})
                if before.get("label") != values["label"]:
                    self.tabs.setTabText(index, values["label"])
                if before.get("icon") != values["icon"]:
                    self.tabs.setTabIcon(index, icon(role, 12, values["icon"][1]) if role else QIcon())
                if before.get("color") != values["color"]:
                    self.tabs.setTabTextColor(index, QColor(values["color"]))
                if before.get("tip") != values["tip"]:
                    self.tabs.setTabToolTip(index, values["tip"])
                close = self.tabs.tabButton(index, QTabBar.ButtonPosition.RightSide)
                if close is not None:
                    if before.get("persistent") != persistent:
                        close.setVisible(not persistent)
                    if before.get("close") != values["close"]:
                        close.setAccessibleName(values["close"])
                        close.setToolTip(values["close"])
                self._rendered[key] = values
            self._rendered = {key: value for key, value in self._rendered.items() if key in self.state.tabs}
            self.tabs._pinned_keys = pinned
        finally:
            self.tabs.blockSignals(blocked)
            self.tabs.setUpdatesEnabled(updates)
            self._syncing = False

    def _state_changed(self):
        if self._batch_depth:
            self._pending_change = True
        else:
            self.stateChanged.emit()

    @contextmanager
    def batch_update(self):
        """Keep accepted mutations immediate, notifying/rendering once at exit.

        Close guards stay in the shell. A canceled or failed batch commits
        only earlier accepted removals; this is batching, not a transaction.
        """
        outer = not self._batch_depth
        updates = self.tabs.updatesEnabled()
        self._batch_depth += 1
        if outer:
            self.tabs.setUpdatesEnabled(False)
        try:
            yield self
        finally:
            self._batch_depth -= 1
            if outer:
                sync, changed = self._pending_sync, self._pending_change
                self._pending_sync = self._pending_change = False
                try:
                    if sync:
                        self._sync_tabs()
                finally:
                    self.tabs.setUpdatesEnabled(updates)
                if changed:
                    self.stateChanged.emit()

    def _moved(self, *_args):
        self.tabs.forget_widths()
        if not self._syncing:
            self._indices = {TabState.key(self.tabs.tabData(i)): i for i in range(self.tabs.count())}
            self.state.reorder([self.tabs.tabData(i) for i in range(self.tabs.count())])
            self._sync_tabs()
            self._state_changed()

    def snapshot(self):
        if not self._pending_sync:
            self.state.reorder([self.tabs.tabData(i) for i in range(self.tabs.count())])
        return self.state.snapshot()

    def restore_state(self, payload):
        """Restore pinned records as waiting tabs without opening any source."""
        restored = TabState()
        if not restored.restore(payload):
            return False
        for key, record in self.state.tabs.items():
            if key in restored.tabs:
                # A workspace or document already opened by startup is
                # authoritative for availability; retain its saved grouping.
                restored.tabs[key]["available"] = record["available"]
            else:
                restored.upsert(key, **{name: value for name, value in record.items() if name != "key"})
        self.state = restored
        self._sync_tabs()
        return True

    def remove_document(self, key, *, explicit=True):
        """Call only after the shell accepted the close."""
        key = TabState.key(key)
        if key not in self.state.tabs:
            return
        self.state.remove(key, explicit=explicit)
        if key not in self.state.tabs:
            index = self.index_of(key)
            if index >= 0:
                blocked = self.tabs.blockSignals(True)
                self.tabs.removeTab(index)
                self.tabs.blockSignals(blocked)
                self._indices = {candidate: position - (position > index)
                                 for candidate, position in self._indices.items() if candidate != key}
            self._rendered.pop(key, None)
            self.tabs.selected_keys.discard(key)
        self._sync_tabs()
        self._state_changed()

    def mark_unavailable(self, keys):
        with self.batch_update():
            for key in list(keys):
                self.remove_document(key, explicit=False)

    def resolve_waiting(self, resolver):
        """Check source availability through a cheap shell callback; never open."""
        changed = False
        for key in self.state.order:
            record = self.state.tabs[key]
            if not record["available"]:
                try:
                    available = bool(resolver(dict(record)))
                except Exception:                              # noqa: BLE001
                    available = False
                if available:
                    record["available"] = True
                    changed = True
        if changed:
            self._sync_tabs()
            self._state_changed()

    def pin_tabs(self, keys, on=True):
        self.state.pin(keys, on)
        self._sync_tabs()
        self._state_changed()

    def group_tabs(self, keys, name):
        self.state.assign_group(keys, name)
        self._sync_tabs()
        self._state_changed()

    def pin_group(self, name, on=True):
        self.state.pin_group(name, on)
        self._sync_tabs()
        self._state_changed()

    def _context_menu(self, index):
        key = TabState.key(self.tabs.tabData(index))
        record = self.state.tabs.get(key)
        menu = QMenu(self)
        if record is None:
            return menu
        selected = self.tabs.selected() or [key]
        count = len(selected)
        subject = "tab" if count == 1 else "%d tabs" % count
        pinned = all(self.state.tabs.get(TabState.key(k), {}).get("pinned") for k in selected)
        menu.addAction(("Unpin " if pinned else "Pin ") + subject,
                       lambda: self.pin_tabs(selected, not pinned))
        groups = menu.addMenu("Move to group")
        groups.addAction("New group…", lambda: self._new_group(selected))
        for name in self.state.groups:
            groups.addAction(name.replace("&", "&&"), lambda n=name: self.group_tabs(selected, n))
        if any(self.state.tabs.get(TabState.key(k), {}).get("group") for k in selected):
            groups.addSeparator()
            groups.addAction("Remove from group", lambda: self.group_tabs(selected, ""))
        group = record["group"]
        if group:
            group_menu = menu.addMenu("Group: " + group.replace("&", "&&"))
            group_pinned = self.state.groups[group].get("pinned", False)
            group_menu.addAction("Unpin group" if group_pinned else "Pin group",
                                 lambda: self.pin_group(group, not group_pinned))
            group_menu.addAction("Rename group…", lambda: self._rename_group(group))
            group_menu.addAction("Select group", lambda: self.tabs.select_keys(
                [k for k in self.state.order if self.state.tabs[k]["group"] == group]))
            group_menu.addAction("Close group", lambda: self.closeRequested.emit(
                [k for k in self.state.order if self.state.tabs[k]["group"] == group]))
        menu.addSeparator()
        menu.addAction("Close selected" if count > 1 else "Close tab",
                       lambda: self.closeRequested.emit(selected))
        others = [candidate for candidate in self.state.order
                  if candidate not in selected and not self.state.persistent(candidate)]
        action = menu.addAction("Close others", lambda: self.closeRequested.emit(others))
        action.setEnabled(bool(others))
        menu.addAction("Close all unpinned", lambda: self.closeRequested.emit(
            [k for k in self.state.order if not self.state.persistent(k)]))
        return menu

    def _new_group(self, keys):
        name, accepted = QInputDialog.getText(self, "New tab group", "Group name")
        if accepted and TabState.group_name(name):
            self.group_tabs(keys, name)

    def _rename_group(self, name):
        value, accepted = QInputDialog.getText(self, "Rename tab group", "Group name", text=name)
        if accepted and self.state.rename_group(name, value):
            self._sync_tabs()
            self._state_changed()

    def _show_context(self, index, position):
        self._menu = self._context_menu(index)
        self._menu.popup(position)

    def _activate(self, index):
        if index >= 0:
            key = TabState.key(self.tabs.tabData(index))
            self._select_shown(key)
            record = self.state.tabs.get(key)
            routes = getattr(self.shell, "_open_documents", {})
            if record is not None and (not record["available"] or key not in routes):
                self.activateWaiting.emit(dict(record))
            else:
                # Moving the active native tab changes its index, not its
                # document. Avoid reopening/rebinding that cached editor.
                if key != getattr(self.shell, "_document_key", None):
                    self.shell.restore_document(key)


class CommandDialog(QDialog):
    """Search navigable subjects and actual commands; no inert results.

    The files are those of every open game, whether its folders were opened
    in the tree or not. Until 2026-12-24 only opened folders counted, so a
    file searched by its name was not there, and the empty list said nothing.
    """
    #: As many rows as a person reads; past that, another word finds it.
    SHOWN = 200
    KEYS = "Enter opens a result · Escape or click outside to close"

    def __init__(self, shell):
        super().__init__(shell)
        self.setWindowFlags(Qt.WindowType.Popup)
        self.setWindowTitle("Search and commands")
        self.resize(660, 440)
        self.setModal(True)
        self._commands = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Find a car, track, file, workspace, or command…")
        self.query.setAccessibleName("Search subjects and commands")
        lay.addWidget(self.query)
        self.results = QListWidget()
        self.results.setAccessibleName("Search results")
        lay.addWidget(self.results, 1)
        self.said = secondary(self.KEYS)
        lay.addWidget(self.said)
        self._files: list[tuple[str, str, Any]] = []
        self._gathering = False
        self.query.textChanged.connect(self._filter)
        self.query.returnPressed.connect(self._run)
        self.results.itemActivated.connect(lambda _: self._run())
        for name in WORKSPACES:
            self._commands.append(("Workspace / " + workspace_label(name), lambda n=name: shell.activate_workspace(n)))
        self._commands += [("Research / Outline, bytes and evidence", shell.show_research),
                           ("Library / Open game…", shell.choose_game),
                           ("Library / Open file…", shell.choose_file),
                           ("Settings / Preferences", shell.show_settings),
                           *shell.addon.commands(shell)]
        for verb in shell.verbs:
            if verb.enabled and verb.run is not None:
                self._commands.append(("Selection / " + verb.label, verb.run))
        if shell.nav is not None:
            seen = set()
            def walk(node):
                if node.key in seen:
                    return
                seen.add(node.key)
                if node.kind == RECENT:
                    self._commands.append((
                        "Recent / " + node.display,
                        lambda n=node: shell.show_in_source(n.address)))
                elif node.kind not in ("root", "group") and node.selectable:
                    self._commands.append((
                        node.display + " / " + (
                            node.address or KIND_LABEL.get(node.kind, "")),
                        lambda n=node: shell.select(n)))
                for child in node.children:
                    walk(child)
            for root in shell.nav.roots:
                walk(root)
            self._gathering = True
            shell.gather_files(self._take_files)
        self._filter("")
        self.query.setFocus()

    def _take_files(self, rows) -> None:
        """Every file of the open games: ``(game's name, row)``. May come
        after this window was closed; the shell keeps them for the next."""
        from shiboken6 import isValid                           # noqa: PLC0415
        self._gathering = False
        if not isValid(self):
            return
        self._files = [
            ("%s / %s · %s" % (row.display or row.name, game,
                               row.internal_path.lstrip("/")),
             (row.name or row.display).casefold(), row.locator)
            for game, row in rows]
        self._filter(self.query.text())

    def showEvent(self, event):
        super().showEvent(event)
        QApplication.instance().installEventFilter(self)

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if (self.isVisible() and event.type() == QEvent.Type.MouseButtonPress
                and not self.frameGeometry().contains(event.globalPosition().toPoint())):
            self.reject()
            return True
        return super().eventFilter(watched, event)

    def _filter(self, query):
        self.results.clear()
        words = query.casefold().split()
        found = [(label, run) for label, run in self._commands
                 if all(word in label.casefold() for word in words)]
        if words:
            # A file of that very name first, then one that begins with it.
            asked = " ".join(words)
            shell = self.parent()
            files = [entry for entry in self._files
                     if all(word in entry[0].casefold() for word in words)]
            files.sort(key=lambda e: (e[1] != asked,
                                      not e[1].startswith(asked)))
            found += [(label, lambda at=at: shell.show_in_source(at))
                      for label, _name, at in files]
        for label, run in found[:self.SHOWN]:
            row = QListWidgetItem(label)
            row.setData(Qt.ItemDataRole.UserRole, run)
            self.results.addItem(row)
        if self.results.count():
            self.results.setCurrentRow(0)
        if words and self._gathering:
            self.said.setText("Still looking through the files of the open "
                              "games…")
        elif len(found) > self.SHOWN:
            self.said.setText("%d of %s results. Another word narrows them."
                              % (self.SHOWN, format(len(found), ",")))
        elif not found:
            self.said.setText(
                "Nothing by that name in the open games."
                if self._files else "Nothing by that name. The files of a "
                "game are searched while it is open.")
        else:
            self.said.setText(self.KEYS)

    def _run(self):
        row = self.results.currentItem()
        if row is not None:
            callback = row.data(Qt.ItemDataRole.UserRole)
            self.accept()
            callback()


def install_shortcuts(shell):
    for label, callback in (("Search and commands", shell.show_commands),
                            ("Back", lambda: shell.go_history(-1)),
                            ("Forward", lambda: shell.go_history(1))):
        action = QAction(label, shell)
        from .menus import key_for
        action.setShortcut(QKeySequence(key_for(label)))
        action.triggered.connect(callback)
        shell.addAction(action)
