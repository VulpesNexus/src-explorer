"""EXPLORE surface. The breadcrumb: Game › Container › Child › Nested child,
with siblings.

Opening a child never destroys its parent (PRODUCT_MODEL 3, UXRN D3): the
chain is the adapter's ``Session.source_chain`` plus the selection itself, and
every level is a button that goes back to it. Each level also carries a
sibling dropdown, so moving sideways is one click and never a walk back up
the tree.

Human names everywhere (Concept B's graft, JUDGE_beginner): a level's label is
what the adapter's ``ContainerLevel.label`` or ``ChildRow.display`` says, and
the file name is the tooltip.
"""
from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QHBoxLayout, QLayout, QMenu, QToolButton,
                               QWidget)

from ...theme.tokens import Tokens
from .basic import button, clear_layout, text


class CrumbEntry:
    """A quick-jump destination with an optional lazy child listing."""

    def __init__(self, label: str, key: str,
                 children: Callable[[], Sequence] | None = None):
        self.label, self.key, self.children = label, key, children


class Crumb:
    """One level: what it is called, where it goes, and its siblings.

    ``siblings`` is a callable so the listing is only read when the dropdown
    is opened — a disc directory is cheap (0.003 s measured) but a member list
    need not be paid for on every selection.
    """

    def __init__(self, label: str, key: str, tooltip: str = "",
                 siblings: Callable[[], Sequence] | None = None
                 ) -> None:
        self.label = label
        self.key = key
        self.tooltip = tooltip
        self.siblings = siblings


class Breadcrumb(QWidget):
    """The chain over the document. ``on_go(key)`` receives a level's key."""

    def __init__(self, tokens: Tokens,
                 on_go: Callable[[str], None] | None = None) -> None:
        super().__init__()
        self._tokens = tokens
        self._on_go = on_go
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(tokens.spacing.lg, tokens.spacing.xs,
                                     tokens.spacing.lg, tokens.spacing.xs)
        self._lay.setSpacing(2)
        self._lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._crumbs: list[Crumb] = []
        self._pinned = False
        self._on_release: Callable[[], None] | None = None
        self._levels: list[tuple[QWidget | None, QWidget]] = []
        self._more = text("…", tone="secondary")
        self._more.hide()

    def minimumSizeHint(self) -> QSize:                      # noqa: N802
        """Narrow on purpose: a chain wider than the page folds its outer
        levels. It used to be the page's least width, and a deep file took
        the difference out of the panes on both sides."""
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:                    # noqa: N802
        super().resizeEvent(event)
        self._fold()

    def _fold(self) -> None:
        """Hide levels from the outermost inward until the rest fits. The
        last one always stays, and the ellipsis names the ones that went."""
        margins = self._lay.contentsMargins()
        room = self.width() - margins.left() - margins.right()
        widths = [level.sizeHint().width() + (
            sep.sizeHint().width() + 4 if sep is not None else 0)
            for sep, level in self._levels]
        first = 0
        while first < len(widths) - 1 and sum(widths[first:]) + (
                self._more.sizeHint().width() if first else 0) > room:
            first += 1
        for index, (sep, level) in enumerate(self._levels):
            level.setVisible(index >= first)
            if sep is not None:
                sep.setVisible(index >= first)
        self._more.setVisible(first > 0)
        self._more.setToolTip(" › ".join(
            crumb.label for crumb in self._crumbs[:first]))

    def set_pinned(self, on: bool,
                   on_release: Callable[[], None] | None = None) -> None:
        """Show, at the end of the chain, that this document is pinned.

        A pin worked and did not look like it: the only sign was a status-bar
        message that faded after four seconds, and `14` is a picture of a
        pinned document that looks exactly like an unpinned one (INDEX note 7).
        The indicator sits in the breadcrumb row because that row is where the
        document says which thing it is about, and it is also the control that
        releases the pin — a state you can see and cannot undo is worse than no
        state at all.
        """
        if on == self._pinned and on_release == self._on_release:
            return
        self._pinned = bool(on)
        self._on_release = on_release
        self.set_chain(self._crumbs)

    def set_chain(self, crumbs: Sequence[Crumb]) -> None:
        self._lay.removeWidget(self._more)
        self._more.setParent(self)
        clear_layout(self._lay)
        self._levels = []
        self._crumbs = list(crumbs)
        if not self._crumbs:
            self.setVisible(False)
            return
        # One level is the page's own title, said a second time.
        self.setVisible(len(self._crumbs) > 1 or self._pinned)
        last = len(self._crumbs) - 1
        self._lay.addWidget(self._more)
        for i, crumb in enumerate(self._crumbs):
            sep = text("›", tone="secondary") if i else None
            if sep is not None:
                self._lay.addWidget(sep)
            level = self._level(crumb, current=(i == last))
            self._lay.addWidget(level)
            self._levels.append((sep, level))
        self._lay.addStretch(1)
        if self._pinned:
            # Since 2026-10-24 a pin is a row under *Pinned* at the top of
            # the tree, not a held document; this says so, and unpins.
            pinned = button(
                "Pinned", self._on_release, variant="quiet",
                enabled=self._on_release is not None,
                icon_role="pin", tokens=self._tokens)
            pinned.setToolTip("Listed under Pinned at the top of the tree. "
                              "Click to unpin.")
            self._lay.addWidget(pinned)
        self._fold()

    def _level(self, crumb: Crumb, current: bool) -> QToolButton:
        btn = QToolButton()
        btn.setObjectName("breadcrumbLevel")
        btn.setText(crumb.label)
        btn.setToolTip(crumb.tooltip or crumb.label)
        btn.setAutoRaise(True)
        if current:
            font = btn.font()
            font.setWeight(font.Weight.DemiBold)
            btn.setFont(font)
        if crumb.siblings is not None:
            btn.setProperty("hasSiblings", "true")
            # The style draws its own arrow in the menu section; a bundled
            # chevron here rendered as a thin vertical bar at 1000 px
            # (observed), which read as a divider rather than a control.
            btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            menu = QMenu(btn)
            menu.aboutToShow.connect(
                lambda m=menu, c=crumb: self._fill(m, c))
            btn.setMenu(menu)
        if self._on_go is not None and crumb.key:
            btn.clicked.connect(lambda _=False, k=crumb.key: self._on_go(k))
        return btn

    def _fill(self, menu: QMenu, crumb: Crumb) -> None:
        self._fill_entries(menu, crumb.siblings)

    def _fill_entries(self, menu: QMenu, listing, destination=None) -> None:
        """Populate just the opened level; unopened branches cost no reads."""
        menu.clear()
        if destination is not None and self._on_go is not None:
            jump = menu.addAction("Open " + destination.label)
            jump.triggered.connect(lambda _=False, k=destination.key: self._on_go(k))
            menu.addSeparator()
        try:
            rows = list(listing() or ())
        except Exception:                                    # noqa: BLE001
            menu.addAction("This level could not be listed.").setEnabled(False)
            return
        if not rows:
            menu.addAction("No other destinations here.").setEnabled(False)
            return
        for row in rows[:200]:
            entry = row if isinstance(row, CrumbEntry) else CrumbEntry(*row)
            if entry.children is not None:
                nested = menu.addMenu(entry.label)
                nested.setToolTip("Browse " + entry.label)
                nested.aboutToShow.connect(
                    lambda m=nested, e=entry: self._fill_entries(m, e.children, e))
            else:
                act = menu.addAction(entry.label)
                if self._on_go is not None:
                    act.triggered.connect(lambda _=False, k=entry.key: self._on_go(k))
                else:
                    act.setEnabled(False)
        if len(rows) > 200:
            menu.addSeparator()
            menu.addAction("Showing the first 200 destinations. Use the source tree for the rest.").setEnabled(False)
