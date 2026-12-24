"""EXPLORE surface. The header: the band that names what is open.

A context widget answers *what · what state · what next* for the open game,
and the toggles for the panes sit beside it. The row wraps whole items
(``widgets.flow``) rather than squeezing a label (UXRN D19).

The band composes nothing: it is handed an identity line, a state word, and a
next-step label by the shell, which has them from the adapter or its own
honest empty state (*No game open*). A surface with more to say subclasses it
(``addon.Addon.header``).
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QWidget

from ..theme.tokens import Tokens
from .widgets import ContextWidget
from .widgets.flow import FlowLayout

#: Kept for callers that still ask: above it the band fits one line at the
#: common identity lengths. The band wraps by itself; ``place`` is a no-op.
HEADER_ONE_ROW = 1180

ADVANCED_TIP = ("Adds each page's technical details: formats, offsets, evidence, and "
                "addresses. Nothing moves.")
FLYOUT_TIP = ("The window is too narrow for three columns, so the tree opens "
              "over the document.")

#: The band's modes and the tag each draws. ``none`` claims nothing: with no
#: game open there is nothing to say.
TAG = {"original": "", "none": ""}
TAG_TIP: dict[str, str] = {}


class Header(QFrame):
    """The band: a tag, the context widgets for the mode, and the toggles."""

    #: The band's modes and their tags; a subclass may know more.
    tags, tag_tips = TAG, TAG_TIP

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.tokens = tokens
        self.setProperty("role", "band")
        self.setProperty("mode", "none")
        self.mode = "none"
        self.flow = FlowLayout(self, tokens.spacing.md, 0)
        self.flow.setContentsMargins(tokens.spacing.lg, tokens.spacing.sm,
                                     tokens.spacing.lg, tokens.spacing.sm)
        self.tag = QLabel("")
        self.tag.setProperty("role", "tag")
        self.context = {
            "source": ContextWidget("Source", tokens, compact=True),
        }
        self.toggles = QWidget()
        lay = QHBoxLayout(self.toggles)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.spacing.md)
        #: Only below the flyout breakpoint: the pane is never lost, and this
        #: is how its width is reclaimed.
        self.source_box = QCheckBox("Source pane")
        self.source_box.setChecked(True)
        self.source_box.setToolTip(FLYOUT_TIP)
        self.source_box.hide()
        self.advanced_box = QCheckBox("Advanced")
        self.advanced_box.setToolTip(ADVANCED_TIP)
        self.inspector_box = QCheckBox("Inspector")
        self.inspector_box.setChecked(True)
        lay.addWidget(self.source_box)
        lay.addWidget(self.advanced_box)
        lay.addWidget(self.inspector_box)
        self._ready()

    def _ready(self) -> None:
        """Everything the band holds exists; lay it out."""
        self._arrange()

    # -- layout --------------------------------------------------------------
    def place(self, one_row: bool) -> None:
        """Kept for ``layout.reflow``. The band wraps by itself."""

    def _shown(self) -> list[QWidget]:
        """What the band holds in this mode, in reading order."""
        out: list[QWidget] = []
        if self.tags.get(self.mode):
            out.append(self.tag)
        out += [self.context["source"], self.toggles]
        return out

    def _everything(self) -> list[QWidget]:
        return [self.tag, self.toggles, *self.context.values()]

    def _arrange(self) -> None:
        """Hold exactly what ``_shown`` names; hide the rest. The flow layout
        places every item it holds, hidden or not, so the hidden ones are
        taken out of it rather than only hidden."""
        while self.flow.count():
            self.flow.takeAt(0)
        shown = self._shown()
        everything = self._everything()
        for widget in everything:
            if widget not in shown:
                widget.hide()
        for widget in shown:
            self.flow.addWidget(widget)
            widget.show()
        self.flow.invalidate()
        self.updateGeometry()

    def set_tokens(self, tokens: Tokens) -> None:
        """A theme change. The chips and buttons tint their icons from the
        tokens they are drawn with, which a stylesheet cannot change, and the
        header kept the ones it was built with: after a switch to light it
        drew dark-theme icon colors, near-invisible on light fills (redesign
        program O-31; the renderer was measured and is not the cause). The
        shell redraws the header after this."""
        self.tokens = tokens
        for widget in self.context.values():
            widget._tokens = tokens

    # -- content -------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        """One of :attr:`tags`' modes. Restyles the band."""
        mode = mode if mode in self.tags else "none"
        self.mode = mode
        self.tag.setText(self.tags[mode])
        self.tag.setToolTip(self.tag_tips.get(mode, ""))
        self.tag.setAccessibleName(self.tags[mode])
        for widget in (self, self.tag):
            widget.setProperty("mode", mode)
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        self._arrange()

    def set_source(self, identity: str, word: str, action: str,
                   on_click: Callable[[], None] | None,
                   tooltip: str = "") -> None:
        self.context["source"].set(identity, word, action, on_click,
                                   icon_role="open-game")
        if tooltip:
            chips = [w for w in self.context["source"].findChildren(QFrame)
                     if w.property("role") == "chip"]
            if chips:
                chips[0].setToolTip(tooltip)


def tag_text(header: Header) -> str:
    """The band's tag as drawn (for tests and the script harness)."""
    return header.tag.text() if header.tag.isVisible() else ""
