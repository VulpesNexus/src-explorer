"""EXPLORE surface. The models behind the source pane: the tree, the filter,
the flat list.

Split from ``sourcepane`` so the pane stays a pane. Three models and one
delegate:

* :class:`NodeTreeModel` over the navigator's nodes, fetching one level at a
  time — a disc directory costs 1–3 ms, a whole-disc walk costs seconds, and
  the difference is the difference between a pane that opens and one that
  hangs;
* :class:`SourceFilter`, the text filter and *Problems only*, over the rows
  that are loaded;
* :class:`ByKindModel`, the open game flattened and grouped by the kind the
  adapter identified;
* :class:`RowDelegate`, which draws the two things the standard delegate
  cannot: a group's one-line caption, and a file name beside a display name
  in the secondary color.

And :func:`walk_game`, the worker-side listing the by-kind model is built
from. Nothing here imports ``srcsdk``; every row is an adapter value.
"""
from __future__ import annotations

from typing import Any, Callable
import html
import re

from PySide6.QtCore import (QAbstractItemModel,
                            QModelIndex, QRect, QSortFilterProxyModel, Qt)
from PySide6.QtGui import QColor, QFont, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QTreeView

from ..theme.tokens import Tokens
from ..words import agree, in_order
from . import kindmarks, nodes
from .nodes import Node

#: Rows that keep room for a family's color mark (files, and the cars,
#: tracks, and shelves that gather them), so names in one list line up.
MARKED_KINDS = frozenset({nodes.ASSET, nodes.CAR, nodes.TRACK, nodes.SHELF,
                          nodes.PIN, nodes.CONTAINER})

#: The words that make a row a "problem" for the Problems-only lens. They are
#: two of the twelve; *incomplete* is a step, not a problem, and *not checked*
#: is nobody having looked.
PROBLEM_WORDS = ("warning", "invalid")

PROBLEMS_DISABLED_REASON = (
    "SRC has not checked any file here yet. It checks each file you open.")

#: The other reason the box is off, and it is a different answer. Opening a
#: file that turns out to be fine used to leave the checkbox saying *nothing
#: has been checked yet* after a dozen checks (WALKTHROUGH_EXPERT §4 #8):
#: "nobody looked" and "nothing here is wrong" are not the same sentence
#: (PRODUCT_MODEL 5.2).
NOTHING_WRONG_REASON = (
    "SRC found no problem in the files you opened, so this would hide every "
    "row.")

#: What a node's row carries in each column.
COL_NAME, COL_STATE = 0, 1

#: The role that hands a widget the ``Node`` behind a row.
NODE_ROLE = int(Qt.ItemDataRole.UserRole) + 1
_NODE_ROLE = NODE_ROLE


def node_tooltip(node):
    """A source hint with complete facts and bounded, escaped health prose."""
    bits = [node.display]
    if node.base_display:
        bits.append("Real name: %s" % node.base_display)
    bits.extend(value for value in (node.secondary_text, node.caption) if value)
    if node.detail and not (node.kind == nodes.PIN and node.detail in nodes.KIND_LABEL.values()):
        bits.append(node.detail)
    if kindmarks.label_of(node.family):
        bits.append("Color mark: %s" % kindmarks.label_of(node.family))
    if node.sentence:
        bits.append(node.sentence)
    if node.validation_detail:
        bits.append(node.validation_detail)
    bits = list(dict.fromkeys(agree(b) for b in bits if b))
    if node.kind == nodes.GAME or node.validation_detail:
        paragraphs = []
        for bit in bits:
            sentences = re.split(r'(?<=[.!?])\s+(?=[A-Z])', bit)
            paragraphs.append('<br>'.join(html.escape(sentence) for sentence in sentences))
        return '<qt><table width="440"><tr><td>' + '<br><br>'.join(paragraphs) + '</td></tr></table></qt>'
    return "\n".join(bits)


class NodeTreeModel(QAbstractItemModel):
    """A model over the navigator's nodes, fetched one level at a time."""

    def __init__(self, navigator, parent=None) -> None:
        super().__init__(parent)
        self.nav = navigator
        self._roots: list[Node] = navigator.roots

    # -- structure ---------------------------------------------------------
    def node(self, index: QModelIndex) -> Node | None:
        if not index.isValid():
            return None
        return index.internalPointer()

    def index_of(self, node: Node) -> QModelIndex:
        """The index of a node whose ancestors are already loaded."""
        parent = node.parent
        if parent is None:
            if node in self._roots:
                return self.createIndex(self._roots.index(node), 0, node)
            return QModelIndex()
        try:
            row = parent.children.index(node)
        except ValueError:
            return QModelIndex()
        return self.createIndex(row, 0, node)

    def index(self, row: int, column: int, parent=QModelIndex()) -> QModelIndex:
        if not self.hasIndex(row, column, parent):
            return QModelIndex()
        holder = self.node(parent)
        children = self._roots if holder is None else holder.children
        if row >= len(children):
            return QModelIndex()
        return self.createIndex(row, column, children[row])

    def parent(self, index: QModelIndex) -> QModelIndex:  # noqa: A003
        node = self.node(index)
        if node is None or node.parent is None:
            return QModelIndex()
        return self.index_of(node.parent)

    def rowCount(self, parent=QModelIndex()) -> int:       # noqa: N802
        if parent.column() > 0:
            return 0
        holder = self.node(parent)
        if holder is None:
            return len(self._roots)
        return len(holder.children)

    def columnCount(self, parent=QModelIndex()) -> int:    # noqa: N802
        return 2

    def hasChildren(self, parent=QModelIndex()) -> bool:   # noqa: N802
        holder = self.node(parent)
        if holder is None:
            return bool(self._roots)
        if holder.children:
            return True
        return holder.expandable and not holder.loaded

    def canFetchMore(self, parent) -> bool:                # noqa: N802
        holder = self.node(parent)
        return holder is not None and holder.expandable and not holder.loaded

    def fetchMore(self, parent) -> None:                   # noqa: N802
        """Load one level. The rows are computed *before* ``beginInsertRows``
        so the model never reports a count Qt has not been told about."""
        holder = self.node(parent)
        if holder is None or holder.loaded:
            return
        children = self.nav.load_children(holder)
        if not children:
            holder.loaded = True
            return
        self.beginInsertRows(parent, 0, len(children) - 1)
        holder.replace_children(children)
        self.endInsertRows()

    # -- content -----------------------------------------------------------
    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation != Qt.Orientation.Horizontal or \
                role != Qt.ItemDataRole.DisplayRole:
            return None
        return ("Name", "State")[section]

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        node = self.node(index)
        if node is None:
            return None
        column = index.column()
        if role == _NODE_ROLE:
            return node
        if role == Qt.ItemDataRole.DisplayRole:
            if column == COL_NAME:
                return node.display
            return node.state
        if role == Qt.ItemDataRole.EditRole and column == COL_NAME:
            return node.display
        if role == Qt.ItemDataRole.AccessibleTextRole and column == COL_NAME:
            parts = [node.display]
            if node.secondary_text:
                parts.append(node.secondary_text)
            if kindmarks.label_of(node.family):
                parts.append(kindmarks.label_of(node.family))
            if node.state:
                parts.append(node.state)
            if self.nav.is_pinned(node):
                parts.append("pinned")
            return " — ".join(parts)
        if role == Qt.ItemDataRole.ToolTipRole:
            return node_tooltip(node)
        if role == Qt.ItemDataRole.FontRole and node.kind == nodes.GROUP:
            font = QFont()
            font.setWeight(QFont.Weight.DemiBold)
            return font
        return None

    def flags(self, index: QModelIndex):
        node = self.node(index)
        base = Qt.ItemFlag.ItemIsEnabled
        if node is not None and node.selectable:
            base |= Qt.ItemFlag.ItemIsSelectable
        if node is not None and index.column() == COL_NAME and \
                self.nav.can_rename(node):
            base |= Qt.ItemFlag.ItemIsEditable
        return base

    def setData(self, index: QModelIndex, value,             # noqa: N802
                role=Qt.ItemDataRole.EditRole) -> bool:
        """A rename typed into the row: display only (``Navigator.rename``)."""
        node = self.node(index)
        if role != Qt.ItemDataRole.EditRole or node is None or \
                index.column() != COL_NAME:
            return False
        if not self.nav.rename(node, str(value or "")):
            return False
        self.dataChanged.emit(index, index)
        return True

    def refresh(self) -> None:
        """The tree's shape changed under us (a game opened, work found)."""
        self.beginResetModel()
        self._roots = self.nav.roots
        self.endResetModel()

    def touched(self, node: Node) -> None:
        """One row and everything loaded under it changed.

        Display names arrive on a worker 0.65 s after a game opens, so rows
        listed before then are relabeled in place — the row keeps its identity
        and only its name changes, which is why this is a ``dataChanged`` and
        not a reset (a reset would drop the selection the user is on)."""
        index = self.index_of(node)
        if not index.isValid():
            self.refresh()
            return
        last = self.index(index.row(), COL_STATE, index.parent())
        self.dataChanged.emit(index, last)
        for parent in node.walk():
            if not parent.children:
                continue
            holder = self.index_of(parent)
            if not holder.isValid() and parent is not node:
                continue
            top = self.index(0, 0, holder)
            bottom = self.index(len(parent.children) - 1, COL_STATE, holder)
            if top.isValid() and bottom.isValid():
                self.dataChanged.emit(top, bottom)


class SourceFilter(QSortFilterProxyModel):
    """Text filter and Problems only, over the rows already loaded.

    Recursive filtering keeps a parent whose child matches, which is what
    makes typing in the box feel like a search rather than a level filter.
    It sees loaded rows only: a subtree nobody has expanded has not been read,
    and reading it to answer a keystroke is the walk this pane exists to
    avoid. The pane says so beside the box.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setRecursiveFilteringEnabled(True)
        self.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._problems = False
        self._needle = ""

    def set_problems_only(self, on: bool) -> None:
        self._problems = bool(on)
        self.invalidateFilter()

    def set_needle(self, value: str) -> None:
        """The text to look for, as the person typed it.

        This model matched ``filterRegularExpression().pattern()`` as a literal
        substring, and ``setFilterFixedString`` stores that pattern **escaped**:
        *Sports Experiment* became ``Sports\\ Experiment`` and *CAR1.BGV* became
        ``CAR1\\.BGV``, so no term containing a space, a dot, or a hyphen could
        ever match — and every display name this product draws has a space in it
        (WALKTHROUGH_EXPERT §4 #1, reproduced outside the shell). The needle is
        kept here, unescaped, and the proxy no longer reads a pattern it did not
        write.
        """
        self._needle = (value or "").lower()
        self.invalidateFilter()

    @property
    def needle(self) -> str:
        return self._needle

    def filterAcceptsRow(self, row, parent) -> bool:       # noqa: N802
        index = self.sourceModel().index(row, 0, parent)
        node = index.data(_NODE_ROLE)
        if node is None:
            return False
        if node.kind == nodes.GROUP:
            return True
        if node.kind == nodes.DIVIDER:
            # A rule between two halves of a list is a rule only while both
            # halves are shown; a filtered list is one answer.
            return not self._problems and not self._needle
        if self._problems and node.state not in PROBLEM_WORDS:
            return False
        if not self._needle:
            return True
        hay = " ".join((node.display, node.name, node.detail)).lower()
        return self._needle in hay


class RowDelegate(QStyledItemDelegate):
    """Two things the standard delegate cannot draw: a group's caption under
    its name, and a file name beside a display name in the secondary color.

    The item's accessible text still carries every word (see
    ``AccessibleTextRole`` above), so nothing is conveyed by paint alone.
    """

    def __init__(self, tokens: Tokens, parent=None) -> None:
        super().__init__(parent)
        self.tokens = tokens
        self.captions = True

    def sizeHint(self, option, index):                     # noqa: N802
        size = super().sizeHint(option, index)
        node = index.data(_NODE_ROLE)
        size.setHeight(max(size.height(), self.tokens.row_height))
        if self.captions and node is not None and node.caption \
                and index.column() == COL_NAME:
            size.setHeight(size.height() + self.tokens.type.caption.line)
        return size

    def paint(self, painter, option, index):
        node = index.data(_NODE_ROLE)
        style_option = option
        self.initStyleOption(style_option, index)
        widget = style_option.widget
        bare = node is not None and not index.siblingAtColumn(
            COL_STATE).data()
        if bare and index.column() == COL_STATE:
            return                  # the name's cell has drawn both
        if node is None or index.column() != COL_NAME or widget is None:
            super().paint(painter, option, index)
            return
        if bare and isinstance(widget, QTreeView):
            # A car has no state to show, and three of them read *Compact
            # Typ…* in a narrow pane beside an empty column (2026-12-23).
            style_option.rect.setRight(
                style_option.rect.right() + widget.columnWidth(COL_STATE))
        style = widget.style()
        style_option.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem,
                          style_option, painter, widget)
        rect = style_option.rect.adjusted(2, 0, -2, 0)
        painter.save()
        painter.setClipRect(style_option.rect)
        if node.kind == nodes.DIVIDER:
            self._paint_divider(painter, rect, node)
            painter.restore()
            return
        selected = bool(style_option.state & QStyle.StateFlag.State_Selected)
        if node.kind in MARKED_KINDS:
            # A chosen row is colored while its list has the keyboard, and
            # gray after, where a white mark was gone (2026-12-24).
            rect = self._paint_mark(
                painter, rect, node, selected and bool(
                    style_option.state & QStyle.StateFlag.State_Active))
        # An unfocused view paints ``selection.inactive_bg`` (a pale gray in
        # light), and this delegate was drawing ``selection.fg`` — white — on
        # top of it: 1.29:1, measured on `03` light, against 11.48:1 for the
        # same row in dark (INDEX note 2). The token pair for the inactive
        # state existed all along; the delegate simply never asked which state
        # it was in.
        active = bool(style_option.state & QStyle.StateFlag.State_Active)
        sel_fg = (self.tokens.selection.fg if active
                  else self.tokens.selection.inactive_fg)
        primary = sel_fg if selected else self.tokens.text.primary
        second = sel_fg if selected else self.tokens.text.secondary
        font = painter.font()
        if node.kind == nodes.GROUP:
            font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(primary)
        metrics = painter.fontMetrics()
        line_h = metrics.height()
        baseline = rect.top() + metrics.ascent() \
            + max(0, (self.tokens.row_height - line_h) // 2)
        # Elide rather than clip. The tree drew ``node.display`` under a clip
        # rect and never checked that it fits, so a long name simply stopped
        # at the pane edge with no ellipsis and no horizontal scrollbar --
        # ``srcreference.vehicle-1.0.0.b`` in `11` and `12` (INDEX note 10).
        # UXRN D19 asks that nothing be truncated below its words; an ellipsis
        # is the sign that there are more words, and the whole name is in the
        # tooltip, the inspector, and the document.
        shown = metrics.elidedText(node.display, Qt.TextElideMode.ElideRight,
                                   rect.width())
        painter.drawText(rect.left(), baseline, shown)
        used = metrics.horizontalAdvance(shown)
        if shown != node.display:
            painter.restore()
            return
        # The file name is drawn only when it fits whole beside the display
        # name. Dropping it is not a loss — it stays in the tooltip, the
        # inspector, and the document — and a name cut in half is (UXRN D19).
        if node.secondary_text:
            left = rect.left() + used + self.tokens.spacing.sm
            if left + metrics.horizontalAdvance(node.secondary_text) \
                    <= rect.right():
                painter.setPen(second)
                painter.drawText(left, baseline, node.secondary_text)
        if self.captions and node.caption:
            small = painter.font()
            small.setPixelSize(self.tokens.type.caption.size)
            painter.setFont(small)
            painter.setPen(second)
            # Elided, never dropped. The caption is the sentence that teaches
            # what *Games*, *My work*, and *Recent* are, and the token that
            # tells two same-titled games apart (*disc image* / *game folder*);
            # both disappeared with no ellipsis and no tooltip the moment the
            # State column took width (WALKTHROUGH_BEGINNER A11,
            # WALKTHROUGH_ERROR §4 row 17). A file name beside a display name
            # is still dropped whole — it is repeated in the tooltip, the
            # inspector, and the document, and a caption is not.
            small_metrics = painter.fontMetrics()
            painter.drawText(rect.left(),
                             rect.top() + self.tokens.row_height
                             + self.tokens.type.caption.size,
                             small_metrics.elidedText(
                                 node.caption, Qt.TextElideMode.ElideRight,
                                 rect.width()))
        painter.restore()

    #: The mark's side, and the room it takes before the name.
    MARK = 8

    def mark_rect(self, rect: QRect) -> QRect:
        """Where the family's square goes in a row whose box is ``rect``:
        centered on the first line, at the left of the name."""
        top = rect.top() + max(0, (self.tokens.row_height - self.MARK) // 2)
        return QRect(rect.left() + 1, top, self.MARK, self.MARK)

    def _paint_mark(self, painter, rect: QRect, node, on_color: bool
                    ) -> QRect:
        """The family's square, and the rect the name is drawn in after it.

        The room is kept on every row of a marked kind, with a mark or not,
        so names in one folder line up whatever they are."""
        color = kindmarks.color_of(self.tokens, node.family)
        if color:
            box = self.mark_rect(rect)
            # Selection belongs to the row outline. A white stroke around an
            # eight-pixel color mark produces a bright fringe in dark mode.
            painter.setRenderHint(painter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            # On the light theme's blue the marks are 1.1:1 and more: white
            # says as much there, and the name beside it is the name.
            painter.setBrush(QColor(self.tokens.selection.fg if on_color
                                    and not self.tokens.is_dark else color))
            painter.drawRoundedRect(box, self.tokens.radius.small,
                                    self.tokens.radius.small)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        return rect.adjusted(self.MARK + self.tokens.spacing.sm, 0, 0, 0)

    #: How far below the row's top the rule is drawn.
    RULE_INSET = 4

    def rule_y(self, rect: QRect) -> int:
        return rect.top() + self.RULE_INSET

    def _paint_divider(self, painter, rect: QRect, node) -> None:
        """The rule under a game's shelves: a line across the whole row in
        the decorative divider color, its words under it in caption type
        (2026-10-24). The line spans the row rather than following
        the words: at the depth a game's children sit in a 280-px pane the
        words fill the row (measured: 126 px of row for 120 px of words)."""
        y = self.rule_y(rect)
        painter.setPen(QPen(QColor(self.tokens.divider), 1))
        painter.drawLine(rect.left(), y, rect.right(), y)
        small = painter.font()
        small.setPixelSize(self.tokens.type.caption.size)
        painter.setFont(small)
        metrics = painter.fontMetrics()
        painter.setPen(QColor(self.tokens.text.secondary))
        painter.drawText(rect.left(), y + 2 + metrics.ascent(),
                         metrics.elidedText(node.display,
                                            Qt.TextElideMode.ElideRight,
                                            rect.width()))


#: The by-kind lens's columns: a file, and what it belongs to. The kind is the
#: heading the files stand under (2026-12-23). It was a column, and a pane of
#: ordinary width had no room for a third: *GAMEDATA.BGD* stood there 38 times
#: with nothing to tell one from another.
COL_KIND_NAME, COL_KIND_WHERE = 0, 1

class _Kind:
    """One heading and the files under it."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.rows: list[Node] = []


class ByKindModel(QAbstractItemModel):
    """The files of the open games under the kind SRC identified each as.
    ``where`` says what a file belongs to, by address. Built on a worker."""

    HEADERS = ("Name", "Where")
    OTHER = "Other files"

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._kinds: list[_Kind] = []
        self._where: dict[str, str] = {}

    def set_rows(self, rows: list[Node],
                 where: dict[str, str] | None = None) -> None:
        self.beginResetModel()
        self._where = where or {}
        kinds: dict[str, _Kind] = {}
        for node in rows:
            label = node.detail or self.OTHER
            kinds.setdefault(label, _Kind(label)).rows.append(node)
        self._kinds = sorted(kinds.values(), key=lambda k: in_order(k.label))
        for kind in self._kinds:
            kind.rows.sort(key=lambda n: in_order(n.display))
        self.endResetModel()

    def files(self) -> int:
        return sum(len(kind.rows) for kind in self._kinds)

    def touched(self, node) -> None:
        """A file was opened: its measured kind beats the one its name gave,
        and it moves to that heading. Its state comes along, which is what
        *Problems only* asks."""
        top = QModelIndex()
        for at, kind in enumerate(self._kinds):
            for row, held in enumerate(kind.rows):
                if held.address != node.address:
                    continue
                held.family, held.detail = node.family, node.detail
                held.state = node.state
                held.validation_detail = node.validation_detail
                label = held.detail or self.OTHER
                if label == kind.label:
                    self.dataChanged.emit(*(self.createIndex(row, c, kind)
                                            for c in (0, 1)))
                    return
                self.beginRemoveRows(self.index(at, 0), row, row)
                del kind.rows[row]
                self.endRemoveRows()
                if not kind.rows:
                    self.beginRemoveRows(top, at, at)
                    del self._kinds[at]
                    self.endRemoveRows()
                to = next((k for k, other in enumerate(self._kinds)
                           if other.label == label), None)
                if to is None:
                    to = len(self._kinds)
                    self.beginInsertRows(top, to, to)
                    self._kinds.append(_Kind(label))
                    self.endInsertRows()
                target = self._kinds[to]
                end = len(target.rows)
                self.beginInsertRows(self.index(to, 0), end, end)
                target.rows.append(held)
                self.endInsertRows()
                return

    def index(self, row, column, parent=QModelIndex()):    # noqa: N802
        if not self.hasIndex(row, column, parent):
            return QModelIndex()
        return self.createIndex(row, column, self._kinds[parent.row()]
                                if parent.isValid() else None)

    def parent(self, index):
        kind = index.internalPointer() if index.isValid() else None
        return QModelIndex() if kind is None else \
            self.createIndex(self._kinds.index(kind), 0, None)

    def rowCount(self, parent=QModelIndex()) -> int:       # noqa: N802
        if not parent.isValid():
            return len(self._kinds)
        if parent.internalPointer() is not None or parent.column():
            return 0
        return len(self._kinds[parent.row()].rows)

    def columnCount(self, parent=QModelIndex()) -> int:    # noqa: N802
        return 2

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and \
                role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        kind = index.internalPointer()
        if kind is None:
            label = self._kinds[index.row()].label
            if role == Qt.ItemDataRole.FontRole:
                font = QFont()
                font.setWeight(QFont.Weight.DemiBold)
                return font
            if role in (Qt.ItemDataRole.DisplayRole,
                        Qt.ItemDataRole.ToolTipRole, KIND_ORDER_ROLE):
                return "" if index.column() else \
                    in_order(label) if role == KIND_ORDER_ROLE else label
            return None
        node = kind.rows[index.row()]
        if role == _NODE_ROLE:
            return node
        if role == KIND_ORDER_ROLE:
            cells = [node.display, self.where(node)]
            return in_order(" ".join(cells[::-1] if index.column()
                                      else cells))
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            cell = self.where(node) if index.column() else node.display
            # The cell's own words first: this list elides, and a tooltip that
            # names only the address cannot give elided words back.
            return cell if role == Qt.ItemDataRole.DisplayRole or not cell \
                else "%s\n%s" % (cell, node.address)
        return None

    def where(self, node: Node) -> str:
        return self._where.get(node.address) or _folder(node)


#: What the by-kind lens sorts by.
KIND_ORDER_ROLE = Qt.ItemDataRole.UserRole + 41


def _folder(node: Node) -> str:
    row = node.data
    internal = getattr(row, "internal_path", "") or node.path
    return internal.strip("/").rpartition("/")[0]


def walk_game(session, source, limit: int = 20000,
              report: Callable[[str], None] | None = None,
              surface: Any = None) -> list[Any]:
    """Every file under one source, one level at a time (worker only).

    Bounded at ``limit`` rows so a pathological tree cannot fill memory; the
    pane says when it stopped. Directories are listed with the adapter's own
    three shapes — this function never touches the filesystem itself.

    ``surface`` is the worker's, and it is polled **once per BFS level**: the
    level boundary is the one place in this walk where nothing is half done,
    because a level's rows are appended whole and the next level's directories
    are already on the stack. Stopping here loses a listing and no state —
    the function writes nothing outside ``out``. It stays optional (and is
    separate from ``report``) so a command-line caller and a test can still
    call the walk with no worker at all, which is the ``say(surface, ...)``
    convention this package already keeps (``adapter/worker.py``).

    Cancellation is only honest where a poll exists, so this is the poll: a
    64-directory image is 64 chances to stop, and the *Stop* button the shell
    draws from ``task.cancellable`` is therefore telling the truth for this
    task.
    """
    out: list[Any] = []
    stack: list[tuple[Any, str]] = [(source, "/")]
    while stack and len(out) < limit:
        where, path = stack.pop(0)
        if surface is not None and hasattr(surface, "raise_if_cancelled"):
            surface.raise_if_cancelled()
        if report is not None:
            report("listing %s" % path)
        rows = session.list_children(where, path)
        for row in rows:
            if row.kind == "dir":
                # Always from the game, with the folder in it: a folder listed
                # as a root of its own lost where its files are in the game,
                # by which many of them are told (2026-12-24).
                stack.append((source.path, row.internal_path))
            else:
                out.append(row)
                if len(out) >= limit:
                    break
    return out


