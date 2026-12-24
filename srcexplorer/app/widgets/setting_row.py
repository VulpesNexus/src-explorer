"""EXPLORE surface. One preference, drawn once, so a settings page is a list
and not a form.

BRIEF 55 and UXRN L18: SRC has about a dozen real preferences, so the surface
that holds them is a searchable list with a *changed only* filter and a reset
on every row — not a tree of pages (the Visual Studio pattern UXRN rejects).
That shape only stays honest if every row looks the same, which is what this
module is for.

A row draws four things and decides none of them:

* the **label** and the **sentence** under it — what the choice does;
* the **control**, chosen by the setting's ``kind`` (a named choice, a file, a
  folder, or a fact SRC is only reporting);
* the **note** under that — the evidence: the search trail's answer, the theme
  Windows is currently set to, the folder SRC would fall back to;
* **changed** and **Reset** — and *Reset* is disabled with its reason in place
  when a row cannot be reset (UXRN D7), because "this is Windows' setting" is
  a better answer than a button that does nothing.

Every value comes from ``viewmodels/settings_catalog.py``, which reads it back
from where it is actually stored. Nothing here caches a value.
"""
from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLineEdit,
                               QSizePolicy, QSpacerItem, QWidget)

from ...theme.tokens import Tokens
from ..viewmodels.settings_catalog import (CHOICE, FILE, FOLDER, READONLY,
                                           UNAVAILABLE, Setting)
from .basic import breakable, button, caption, secondary, text

#: The word beside a row whose value is not what SRC does on its own. It is
#: not one of the readiness words and is deliberately not a chip: a
#: preference is not a state of the user's work (PRODUCT_MODEL 5.2).
CHANGED_MARK = "changed"

RESET_TIP = "Put this back to what SRC does on its own."
UNCHANGED_TIP = "This is already what SRC does on its own."

#: The narrowest the label column is drawn, and the most of a row it takes:
#: past that a label wraps, so large text in a small window does not push the
#: controls out of it.
LABEL_MIN, LABEL_SHARE = 150, 0.32


class SettingRow(QWidget):
    """One setting: label, control, evidence, and its reset."""

    def __init__(self, setting: Setting, tokens: Tokens,
                 on_change: Callable[[Setting, str], None] | None = None,
                 on_browse: Callable[[Setting], None] | None = None,
                 on_reset: Callable[[Setting], None] | None = None,
                 on_reveal: Callable[[Setting], None] | None = None) -> None:
        super().__init__()
        self.setting = setting
        self._tokens = tokens
        self._on_change = on_change
        grid = QGridLayout(self)
        grid.setContentsMargins(0, tokens.spacing.xs, 0, tokens.spacing.xs)
        grid.setHorizontalSpacing(tokens.spacing.lg)
        grid.setVerticalSpacing(2)

        label = text(setting.label, type_="subtitle", wrap=True)
        label.setAlignment(Qt.AlignmentFlag.AlignTop |
                           Qt.AlignmentFlag.AlignLeft)
        self._label = label
        self._grid = grid
        grid.addWidget(label, 0, 0)
        grid.addWidget(self._control(setting, on_browse, on_reveal), 0, 1)

        # The reset column is as wide in every row as it is in a changed one,
        # and its contents sit at its right edge: the controls of every row
        # then end on one line and every *Reset* stands under the last.
        marks = QWidget()
        mlay = QHBoxLayout(marks)
        mlay.setContentsMargins(0, 0, 0, 0)
        mlay.setSpacing(tokens.spacing.sm)
        mlay.addStretch(1)
        mark = text(CHANGED_MARK, type_="caption")
        if setting.changed:
            mlay.addWidget(mark)
        reset = button(
            "Reset", (lambda s=setting: _later(on_reset, s))
            if on_reset is not None and setting.changed else None,
            variant="quiet",
            enabled=bool(setting.changed and on_reset is not None),
            reason=RESET_TIP if setting.changed else UNCHANGED_TIP)
        mlay.addWidget(reset)
        marks.setFixedWidth(mark.sizeHint().width() + tokens.spacing.sm
                            + reset.sizeHint().width())
        if setting.resettable:
            grid.addWidget(marks, 0, 2, Qt.AlignmentFlag.AlignTop)
        else:
            # A folder SRC chose, or a key it sets, can never be put back:
            # there is no *Reset* to draw, and its room is there while the
            # row has room.
            grid.addItem(QSpacerItem(marks.width(), 0,
                                     QSizePolicy.Policy.Maximum), 0, 2)
            marks.deleteLater()
            self.setToolTip(setting.reset_reason)

        # The sentence and the evidence run under the control *and* the reset:
        # they are prose about the whole row, and wrapping them into the
        # control's column alone makes a five-line paragraph out of one line.
        grid.addWidget(secondary(setting.sentence), 1, 1, 1, 2)
        if setting.note:
            grid.addWidget(caption(setting.note), 2, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        self.label_width = LABEL_MIN
        self.controls_width = 0
        self.fit_label()

    def fit_label(self) -> None:
        """The label column: the widest label of the page, or what the widest
        controls of the page leave, or its share."""
        self._label.setFixedWidth(min(self.label_width, max(LABEL_MIN, min(
            self.width() - self.controls_width,
            round(self.width() * LABEL_SHARE)))))

    def beside_label(self) -> int:
        """The least width of everything but the label."""
        return super().minimumSizeHint().width() - self._label.width()

    def minimumSizeHint(self):                               # noqa: N802
        """The label column gives way, so its width of the moment is not the
        least the row can take: it kept the page wider than its pane."""
        hint = super().minimumSizeHint()
        hint.setWidth(self.beside_label() + LABEL_MIN)
        return hint

    def resizeEvent(self, event) -> None:                      # noqa: N802
        super().resizeEvent(event)
        self.fit_label()

    # -- the control ---------------------------------------------------------
    def _control(self, setting: Setting, on_browse, on_reveal) -> QWidget:
        if setting.kind == CHOICE:
            return self._choice(setting)
        if setting.kind in (FILE, FOLDER):
            return self._path(setting, on_browse)
        return self._readonly(setting, on_reveal)

    def _choice(self, setting: Setting) -> QWidget:
        box = QComboBox()
        # The row's label is a ``QLabel`` in the column to the left, which is
        # a spatial relation and not an announced one: a combo box reports
        # its current item as its *value* and, with no name, a screen reader
        # says "dark" without ever saying what is dark. Measured: a
        # ``QComboBox`` reports ``accessibleName() == ""`` on construction.
        box.setAccessibleName(setting.label)
        for value, label in setting.choices:
            box.addItem(label, value)
        index = box.findData(setting.value)
        box.setCurrentIndex(index if index >= 0 else 0)
        box.setSizePolicy(QSizePolicy.Policy.Maximum,
                          QSizePolicy.Policy.Fixed)
        box.setEnabled(setting.extra != UNAVAILABLE)
        box.currentIndexChanged.connect(
            lambda _i, b=box, s=setting: self._chose(s, b.currentData()))
        # At the right edge of its column, where a path row's button ends.
        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addStretch(1)
        lay.addWidget(box)
        return holder

    def _chose(self, setting: Setting, value: str) -> None:
        """Deferred, because applying a theme or a density rebuilds the
        document this combo box lives in — and a widget must not be destroyed
        inside its own signal."""
        if value is None or value == setting.value:
            return
        _later(self._on_change, setting, value)

    def _path(self, setting: Setting, on_browse) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(self._tokens.spacing.sm)
        field = QLineEdit(setting.value)
        field.setAccessibleName(setting.label)
        field.setReadOnly(True)
        field.setPlaceholderText(setting.display or
                                 "Not set — SRC decides on its own")
        field.setToolTip(setting.display or setting.value)
        lay.addWidget(field, 1)
        lay.addWidget(button(
            "Locate…" if setting.kind == FILE else "Change…",
            (lambda s=setting: _later(on_browse, s))
            if on_browse is not None else None,
            enabled=on_browse is not None, icon_role="folder",
            tokens=self._tokens))
        return box

    def _readonly(self, setting: Setting, on_reveal) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(self._tokens.spacing.sm)
        # ``breakable`` puts a zero-width space after every separator: a path
        # is otherwise one unbreakable word and decides the width of the whole
        # page (observed at 1280×720 — the settings file's path forced a
        # horizontal scrollbar and clipped *Changed only*).
        value = text(breakable(setting.value), mono=True, wrap=True)
        value.setToolTip(setting.value)
        lay.addWidget(value, 1)
        # Only a real path gets *Open folder*: a read-only row may be a fact
        # about Windows ("animations on"), and a button that cannot act is
        # worse than no button (UXRN D7).
        real_path = bool(setting.value) and os.path.exists(setting.value)
        if on_reveal is not None and real_path:
            # The button has its words first, and the path wraps in the rest.
            policy = value.sizePolicy()
            policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
            value.setSizePolicy(policy)
            reveal = button("Open folder", lambda s=setting: on_reveal(s),
                            variant="quiet", icon_role="external",
                            tokens=self._tokens)
            lay.addWidget(reveal, 0, Qt.AlignmentFlag.AlignTop)
        return box


def align_rows(rows) -> None:
    """Give every row the label column of the widest label among them, so
    the second column starts on one line down the whole page."""
    rows = [row for row in rows if isinstance(row, SettingRow)]
    if not rows:
        return
    _align(rows)
    # Once more when the rows are in the window: a label takes its type from
    # the stylesheet, and is only as wide as it will be drawn once it has one.
    QTimer.singleShot(0, lambda: _align(rows))


def _align(rows) -> None:
    from shiboken6 import isValid                              # noqa: PLC0415
    rows = [row for row in rows if isValid(row)]
    if not rows:
        return
    width = max([LABEL_MIN] + [
        row._label.fontMetrics().horizontalAdvance(row._label.text()) + 4
        for row in rows])
    beside = max(row.beside_label() for row in rows)
    for row in rows:
        row.label_width, row.controls_width = width, beside
        row.fit_label()


#: What the settings search box is announced as. Its placeholder says the
#: same thing and stops saying it as soon as a person types a letter.
SEARCH_NAME = "Search settings"


def filter_bar(tokens: Tokens, on_query: Callable[[str], None],
               on_changed_only: Callable[[bool], None],
               query: str = "", changed_only: bool = False) -> QWidget:
    """*Search settings…* and *Changed only*, on one line.

    Search is earned here rather than assumed (UXRN D20): a dozen rows over
    four groups is exactly the size at which reading is slower than typing a
    word you already know ("blender", "folder", "dark").
    """
    from PySide6.QtWidgets import QCheckBox                     # noqa: PLC0415
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(tokens.spacing.md)
    field = QLineEdit(query)
    # A placeholder is not a name: the two properties are independent, and a
    # placeholder is gone the moment somebody types (register row **C-5**).
    field.setAccessibleName(SEARCH_NAME)
    field.setProperty("draftExclude", True)     # a search is not an edit
    field.setPlaceholderText("Search settings…")
    field.setClearButtonEnabled(True)
    #: The field gives up width before the checkbox does: nothing is truncated
    #: below its words, and a search box is legible at any width (UXRN D19).
    field.setMinimumWidth(96)
    field.textChanged.connect(lambda value: on_query(value))
    lay.addWidget(field, 1)
    only = QCheckBox("Changed only")
    only.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    only.setChecked(changed_only)
    only.setToolTip("Show only the settings that are not what SRC does on "
                    "its own.")
    only.toggled.connect(lambda on: on_changed_only(bool(on)))
    lay.addWidget(only)
    box.field = field                                          # for focus
    return box


def _later(callback, *args) -> None:
    """Run a callback on the next event-loop turn.

    Every settings action can rebuild the page (a theme change repaints the
    whole window), so no control may invoke one while it is still inside its
    own signal emission.
    """
    if callback is None:
        return
    QTimer.singleShot(0, lambda: callback(*args))
