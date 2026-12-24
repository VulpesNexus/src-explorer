"""EXPLORE surface. The three banners: information, readiness blocker, inline
error.

BRIEF 26 and UXRN D9 ask the same shape of every failure — *what happened,
why, what can I do* — and ARCHITECTURE 6 fixes it: a title of at most four
words, one plain cause, a primary recovery action, a secondary action, and
*Details…* holding the code, the offset, the codec, and the traceback. The
adapter already produces exactly that shape (``AdapterError``), so this module
only draws it; it never writes a sentence and never calls ``str(exc)``.

A readiness *blocker* is the same widget with a different stripe: it is drawn
on the thing it blocks and carries the action that clears it (UXRN D5).
"""
from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QPlainTextEdit,
                               QVBoxLayout, QWidget)

from ...theme.tokens import Tokens
from .basic import button, secondary, text

#: kind → the stylesheet's stripe key. "information" is the product's word;
#: ``qss.py`` names the same stripe "info".
_KIND_TO_STRIPE = {"information": "info", "blocker": "blocker", "error": "error"}


class Banner(QFrame):
    """One banner. Built from parts the adapter produced, never composed."""

    def showEvent(self, event) -> None:                         # noqa: N802
        """An error the person just caused is scrolled to.

        A refusal drawn below the fold is a refusal nobody reads: at 1280x720
        and 1366x768 the write failure's banner was under the bottom of the
        window and the page did not move (`10`; PHASE3_CRITIQUE 1 row 26). A
        banner is drawn in response to something the person did, so the region
        that holds it moves to it — once, on the turn after it is first shown,
        and only for an error.
        """
        super().showEvent(event)
        if self._revealed:
            return
        self._revealed = True
        QTimer.singleShot(0, self._reveal)

    def _reveal(self) -> None:
        from PySide6.QtWidgets import QAbstractScrollArea        # noqa: PLC0415
        parent = self.parentWidget()
        while parent is not None:
            if isinstance(parent, QAbstractScrollArea):
                try:
                    parent.ensureWidgetVisible(self, 0, 24)
                except RuntimeError:                # the banner went away
                    pass
                return
            parent = parent.parentWidget()

    def __init__(self, kind: str, title: str, body: str, tokens: Tokens,
                 primary: tuple[str, Callable[[], None]] | None = None,
                 secondary_action: tuple[str, Callable[[], None]] | None = None,
                 details: str = "",
                 extra: Sequence[QWidget] = (), reveal: bool = False) -> None:
        super().__init__()
        #: Only an *error* moves its region on its own. A blocker is already
        #: at the top of its page, and an information banner is part of a page
        #: somebody is reading — a page that scrolls itself while being read
        #: is worse than one that does not. ``reveal`` is the exception a
        #: caller may ask for: the answer to something the person just pressed
        #: and is waiting for, drawn where the press was not (BRIEF 83).
        self._revealed = kind != "error" and not reveal
        if kind not in _KIND_TO_STRIPE:
            raise ValueError("banner kind must be information, blocker or "
                             "error; got %r" % (kind,))
        self.setProperty("role", "banner")
        self.setProperty("kind", _KIND_TO_STRIPE[kind])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.spacing.sm)
        if title:
            lay.addWidget(text(title, type_="subtitle", wrap=True))
        if body:
            lay.addWidget(secondary(body))
        for widget in extra:
            lay.addWidget(widget)
        self._details = QPlainTextEdit(details)
        self._details.setReadOnly(True)
        self._details.setMaximumHeight(160)
        self._details.hide()
        row = QHBoxLayout()
        row.setSpacing(tokens.spacing.sm)
        # ``enabled`` is gated on the callable, not assumed from the tuple:
        # a ``(label, None)`` action would otherwise be an enabled primary
        # button that does nothing, which is the defect `basic.button`'s
        # dispatcher makes visible and this makes impossible here.
        if primary is not None:
            row.addWidget(button(primary[0], primary[1], variant="primary",
                                 enabled=primary[1] is not None))
        if secondary_action is not None:
            row.addWidget(button(secondary_action[0], secondary_action[1],
                                 enabled=secondary_action[1] is not None))
        if details:
            row.addWidget(button("Details…", self._toggle_details,
                                 variant="quiet"))
        row.addStretch(1)
        if primary or secondary_action or details:
            holder = QWidget()
            holder.setLayout(row)
            lay.addWidget(holder)
        lay.addWidget(self._details)

    def _toggle_details(self) -> None:
        self._details.setVisible(not self._details.isVisible())


def banner(kind: str, title: str, body: str, tokens: Tokens, *,
           primary: tuple[str, Callable[[], None]] | None = None,
           secondary: tuple[str, Callable[[], None]] | None = None,
           details: str = "", extra: Sequence[QWidget] = (),
           reveal: bool = False) -> Banner:
    """Build a banner. ``title`` is expected to be at most four words — the
    adapter's ``AdapterError.title`` already is (``errors.short_title``).

    ``reveal`` scrolls the region that holds it into view once, the way an
    error does: for the answer to something the person has just asked for."""
    return Banner(kind, title, body, tokens, primary, secondary, details,
                  extra, reveal)


def error_banner(err, tokens: Tokens, *,
                 on_primary: Callable[[], None] | None = None,
                 on_secondary: Callable[[], None] | None = None) -> Banner:
    """An ``adapter.AdapterError`` drawn as the inline error it already is.

    A refusal the backend made calmly (``severity="info"``) is drawn as an
    *information* banner rather than an error, because a refusal that wrote
    nothing and said what to do is not a failure (ADAPTER_NOTES 5)."""
    _remember(err)
    kind = "information" if getattr(err, "severity", "error") == "info" \
        else "error"
    primary = None
    if err.primary_action and on_primary is not None:
        primary = (err.primary_action, on_primary)
    second = None
    if on_secondary is not None and err.secondary_action not in ("", "Details"):
        second = (err.secondary_action, on_secondary)
    return Banner(kind, err.title, err.cause, tokens, primary, second,
                  err.details or "")


def _remember(err) -> None:
    """Keep every refusal this window drew (slice J's Diagnostics tab).

    ``documents/failed_source.py`` names the defect: a refusal in the current
    Explorer is a dialog, and a dialog that has been acknowledged is gone. A
    banner is the moment a refusal became visible, so this is the one place
    that sees all of them. A document rebuild redraws the same banner, so an
    identical refusal in a row is not recorded twice.
    """
    from ..viewmodels import refusals                           # noqa: PLC0415
    rows = refusals.LEDGER.rows
    title = getattr(err, "title", "")
    cause = getattr(err, "cause", "")
    if rows and rows[-1].title == title and rows[-1].cause == cause:
        return
    refusals.record(err)


def blocker_banner(word: str, sentence: str, tokens: Tokens, *,
                   action: tuple[str, Callable[[], None]] | None = None,
                   heading: str = "") -> Banner:
    """The first readiness gap, drawn on the thing it blocks with the action
    that clears it. ``word`` and ``sentence`` come from the adapter's
    readiness composition; the heading is the adapter's ``readiness_line``."""
    b = Banner("blocker", heading or word.capitalize(), sentence, tokens,
               action, None, "")
    b.setProperty("state", word.replace(" ", "_"))
    b.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    return b
