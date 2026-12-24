"""EXPLORE surface. The header's three context widgets — Source · Project ·
Build.

Concept A's one graft every judge asked to keep (ARCHITECTURE 2.3, UXRN D4):
each widget answers *what · what state · what next* from every state the shell
can be in, and the next step is a button whose label names its target ("Build
.bpatch for Burnout 3 (NTSC-U) — adds Sports Type 2 remake", Concept C's
outcome-named button).

The widget composes nothing. It is given an identity line, a readiness word,
and a label; all three come from the adapter.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ...theme.tokens import Tokens
from .basic import chip, clear_layout, plain, text, verb_button


class ContextWidget(QWidget):
    """Title, identity line, one chip, one primary action."""

    def __init__(self, heading: str, tokens: Tokens,
                 compact: bool = False) -> None:
        super().__init__()
        self._tokens = tokens
        self._heading = heading
        #: One line, no heading: the header band's form (redesign
        #: 2026-10-23). The heading becomes the identity's accessible name,
        #: and an off action's reason its tooltip, status tip, and accessible
        #: description, so the band stays one line high.
        self.compact = compact
        lay = QHBoxLayout(self) if compact else QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.spacing.sm if compact else 2)
        if not compact:
            lay.addWidget(text(heading, type_="caption"))
        self.identity = text("", tone=None if compact else "secondary",
                             wrap=not compact)
        self.identity.setAccessibleName(heading)
        self.identity.setAlignment((Qt.AlignmentFlag.AlignVCenter if compact
                                    else Qt.AlignmentFlag.AlignTop) |
                                   Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.identity)
        self._line = QHBoxLayout()
        self._line.setContentsMargins(0, 0, 0, 0)
        self._line.setSpacing(tokens.spacing.sm)
        lay.addLayout(self._line)
        if not compact:
            self.setMinimumWidth(220)

    def set(self, identity: str, word: str = "", action: str = "",
            on_click: Callable[[], None] | None = None,
            reason: str = "", icon_role: str = "") -> None:
        """Fill the widget. An action with no callback is drawn disabled and
        carries ``reason`` in place, on hover, and on keyboard focus."""
        clear_layout(self._line)
        # ``setText`` on a live label bypasses ``basic.text``, so the
        # header alone still drew *CUPE -- COUPE* after the typography pass
        # reached every other surface (`09`, `11`).
        self.identity.setText(plain(identity))
        if word:
            self._line.addWidget(chip(word, self._tokens), 0,
                                 Qt.AlignmentFlag.AlignVCenter)
        if action and self.compact:
            from .basic import button                       # noqa: PLC0415
            btn = button(action, on_click,
                         variant="primary" if on_click else "",
                         enabled=on_click is not None, reason=reason,
                         icon_role=icon_role, tokens=self._tokens)
            btn.setAccessibleDescription(reason)
            self._line.addWidget(btn)
        elif action:
            # ``verb_button`` prints ``reason`` under a disabled action. The
            # header's own docstring promised the reason was stated "in place,
            # on hover, and on keyboard focus" and only the two mouse channels
            # existed: a disabled QPushButton takes no focus at all
            # (PHASE3_CRITIQUE 4.2). *Build a mod…* on `01` and *Install a mod
            # into a copy of this game…* on `02` are the instances.
            self._line.addWidget(verb_button(
                action, on_click, variant="primary" if on_click else "",
                enabled=on_click is not None, reason=reason,
                icon_role=icon_role, tokens=self._tokens))
        if not self.compact:
            self._line.addStretch(1)

    @property
    def heading(self) -> str:
        return self._heading
