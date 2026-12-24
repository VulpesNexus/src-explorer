"""EXPLORE surface. Settings · About · Diagnostics — one document, reached from the menu.

ARCHITECTURE 2.1 puts Settings and About in the workspace rather than in a
dialog: they are documents about no selection, exactly like Research, and a
window whose preferences arrive in a modal is a window that stops while you
read them. Three tabs, because BRIEF 55's *"real preferences, grouped
coherently"* and BRIEF 97's *About* and BRIEF 76's *diagnose a failure* are
three different questions asked at three different moments — and because a
tab strip of three is inside UXRN D19's budget of seven in one row at 1280.

What this module owns: which rows exist, in what order, and what happens when
one is changed. What it does not own: any value. Every setting is read back
from where it is stored by ``viewmodels/settings_catalog.py`` after every
write, so the page can never show its own last intention instead of the truth.

The search box and *Changed only* filter one flat list; the groups are
headings inside it, so filtering never leaves a person looking at an empty
group with no explanation (UXRN D8 — an empty state is a sentence).
"""
from __future__ import annotations

import os
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QScrollArea,
                               QTabWidget, QVBoxLayout, QWidget)

from ...theme.tokens import Density
from ...words import counted
from ..viewmodels import settings_catalog
from ..viewmodels.settings_catalog import (FILE, FOLDER, GROUPS, Setting,
                                           catalog)
from .. import addon
from ..widgets import caption, secondary, section_heading, separator, text
from ..widgets.setting_row import SettingRow, align_rows, filter_bar
from . import about, diagnostics
from .base import DocumentContext

#: Tab titles, in reading order. Sentence case, like every other label.
TABS: tuple[str, ...] = ("Settings", "About", "Diagnostics")

#: Which tab to open on. Set by ``Shell.show_settings`` before the document is
#: built, because a document is handed a node and a context and nothing else.
_TAB = ""

#: A request from the error walkthrough (``viewmodels/error_walk.py``). It
#: names a real action to perform as the page is built, so a scripted capture
#: shows the real refusal instead of an empty page behind a file dialog.
_REQUEST = ""

#: Search text and the *changed only* filter survive a rebuild, because
#: changing a setting rebuilds the page and losing the filter mid-search would
#: be the state-loss trap BRIEF 8 names.
_QUERY = ""
_CHANGED_ONLY = False

SUBTITLE = ("What SRC does on its own, what you have changed, and what this "
            "build is.")

NOTHING_MATCHES = "No setting matches that. Clear the box to see them all."
NOTHING_CHANGED = ("Nothing has been changed: every setting is what SRC does "
                   "on its own. Clear *Changed only* to see them.")


def show_tab(name: str) -> None:
    """Which tab the next build opens on."""
    global _TAB
    _TAB = name if name in TABS else ""


def request(action: str) -> None:
    """Ask the next build to perform one real action (the error walkthrough)."""
    global _REQUEST
    _REQUEST = action


def build(ctx: DocumentContext) -> QWidget:
    """The Settings document: a fixed heading, then one scrolling tab.

    The heading stays put and each tab scrolls on its own, rather than the
    whole page scrolling inside one ``Page``. Two reasons, both observed at
    1280×720: a ``QTabWidget`` reports the width of its *widest* page, so
    About's digests would have decided how wide the Settings tab had to be and
    pushed *Changed only* off the edge; and a person who has scrolled to the
    last row should still be able to see which tab they are on.
    """
    global _REQUEST
    pending, _REQUEST = _REQUEST, ""
    t = ctx.tokens
    page = QWidget()
    lay = QVBoxLayout(page)
    lay.setContentsMargins(t.spacing.xl, t.spacing.lg, t.spacing.xl, 0)
    lay.setSpacing(t.spacing.sm)
    lay.addWidget(text("Settings", type_="title", wrap=True))
    lay.addWidget(secondary(SUBTITLE))
    tabs = QTabWidget()
    tabs.tabBar().setAccessibleName("Parts of this page")
    tabs.setDocumentMode(True)
    tabs.addTab(_scrolling(TABS[0], _SettingsTab(ctx, pending)), TABS[0])
    tabs.addTab(_scrolling(TABS[1], _tab(ctx, about.build)), TABS[1])
    tabs.addTab(_scrolling(TABS[2], _tab(ctx, diagnostics.build, pending)),
                TABS[2])
    if _TAB in TABS:
        tabs.setCurrentIndex(TABS.index(_TAB))
    tabs.currentChanged.connect(lambda i: show_tab(TABS[i]))
    lay.addWidget(tabs, 1)
    _declare_verbs(ctx)
    return page


def _scrolling(name: str, body: QWidget) -> QWidget:
    """One tab's body in its own scroll area, at the reading width.

    This **is** the document's only scroll region, and the polish pass had to
    find that out the hard way. The failure banner at the bottom of
    *Diagnostics* was cut by the window edge at 1280x720 and 1366x768 (`10`),
    which reads exactly like a nested-scroll defect, so the first repair
    deleted this area — and the tab widget's content height then became the
    window's *minimum* height: a 1280x720 walk came back with 1280x1274
    pictures (observed). The Settings document is a plain ``QWidget`` and never
    was a ``Page``, so there is only one region here and always was. The real
    cause was in the capture harness, whose ``scroll`` asked the document for a
    scrollbar a ``QWidget`` does not have and moved nothing
    (``app/main.ScriptRunner._scroll_bar``).
    """
    area = QScrollArea()
    area.setAccessibleName(name)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    # No width cap since 2026-12-12: on a wide window the page stopped at the
    # reading width beside a third of the screen left empty, and its rows and
    # tables are not prose. The body is the width of its pane.
    area.setWidget(body)
    return area


def _declare_verbs(ctx: DocumentContext) -> None:
    """The page's verbs, so they reach *Edit* and the context menu too
    (ARCHITECTURE 2.4).

    **They are the same callables the buttons use, and now that is true.** It
    was written here as a claim while *Export diagnostic bundle…* pointed at
    ``_open_tab`` — a menu entry that switched tabs and wrote nothing, beside
    a button of the same name that wrote the bundle. The export and the log
    are declared by `diagnostics.build`, which owns their callables; what is
    left here is the verb that genuinely only opens a tab, named for that.
    """
    ctx.verb("Diagnostics…", lambda: _open_tab(ctx, "Diagnostics"),
             icon="diagnostics")
    addon.current().setting_verbs(ctx)


def _tab(ctx: DocumentContext, filler, *args) -> QWidget:
    """A tab body: a plain column the filler appends widgets to."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, ctx.tokens.spacing.md, 0, ctx.tokens.spacing.md)
    lay.setSpacing(ctx.tokens.spacing.sm)
    filler(ctx, lay.addWidget, *args)
    lay.addStretch(1)
    return box


# --- the settings tab -------------------------------------------------------

class _SettingsTab(QWidget):
    """The rows, and the two filters over them.

    The filters show and hide what stands here. They used to build the page
    again at every letter, and the keyboard's place went to the tree with the
    box that was being typed in: the second letter of a search chose a file
    (2026-12-23).
    """

    def __init__(self, ctx: DocumentContext, pending: str = "") -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, ctx.tokens.spacing.md, 0,
                               ctx.tokens.spacing.md)
        lay.setSpacing(ctx.tokens.spacing.sm)
        lay.addWidget(filter_bar(ctx.tokens, self._set_query,
                                 self._set_changed, _QUERY, _CHANGED_ONLY))
        rows = _rows(ctx)
        self._nothing = secondary("")
        lay.addWidget(self._nothing)
        #: ``(line above, heading, [(setting, its widgets)])`` of each group.
        self._groups = []
        drawn: list[SettingRow] = []
        for group in GROUPS:
            held = []
            line, heading = separator(), section_heading(group)
            for setting in (s for s in rows if s.group == group):
                if not held:
                    lay.addWidget(line)
                    lay.addWidget(heading)
                drawn.append(SettingRow(
                    setting, ctx.tokens,
                    on_change=lambda s, v: _change(ctx, s, v),
                    on_browse=lambda s: _browse(ctx, s),
                    on_reset=lambda s: _reset(ctx, s),
                    on_reveal=_reveal))
                lay.addWidget(drawn[-1])
                panel = addon.current().setting_panel(ctx, setting, pending)
                if panel is not None:
                    lay.addWidget(panel)
                held.append((setting, [w for w in (drawn[-1], panel) if w]))
            if held:
                self._groups.append((line, heading, held))
        align_rows(drawn)
        changed = sum(1 for s in rows if s.changed)
        lay.addWidget(caption(
            "%s · %d changed from what SRC does on its own."
            % (counted(len(rows), "setting"), changed)))
        lay.addStretch(1)
        self._filter()

    def _set_query(self, value: str) -> None:
        global _QUERY
        _QUERY = value
        self._filter()

    def _set_changed(self, on: bool) -> None:
        global _CHANGED_ONLY
        _CHANGED_ONLY = on
        self._filter()

    def _filter(self) -> None:
        found = False
        for line, heading, held in self._groups:
            here = False
            for setting, widgets in held:
                on = setting.matches(_QUERY) and (
                    not _CHANGED_ONLY or setting.changed)
                here = here or on
                for widget in widgets:
                    widget.setVisible(on)
            line.setVisible(here and found)
            heading.setVisible(here)
            found = found or here
        self._nothing.setText(NOTHING_CHANGED if _CHANGED_ONLY
                              else NOTHING_MATCHES)
        self._nothing.setVisible(not found)


def _rows(ctx: DocumentContext) -> tuple[Setting, ...]:
    density = ctx.tokens.density.value
    return catalog(ctx.prefs, density=density, tokens=ctx.tokens)


# --- acting -----------------------------------------------------------------

def _change(ctx: DocumentContext, setting: Setting, value: str) -> None:
    """Store one choice, then let the window do what that choice means."""
    settings_catalog.apply(ctx.prefs, setting, value)
    _after(ctx, setting, value)


def _reset(ctx: DocumentContext, setting: Setting) -> None:
    settings_catalog.reset(ctx.prefs, setting)
    _after(ctx, setting, setting.default)


def _after(ctx: DocumentContext, setting: Setting, value: str) -> None:
    """Apply a stored choice to the running window.

    Only three settings change the window itself, and all three go through the
    shell's own methods so the menus, the tree delegate, and the chips are
    rebuilt with the same tokens as everything else. The page is then built
    again like after any other choice: a row knows the value it was drawn
    with, and *100 %* chosen after *125 %* was no change to a row that still
    held *100 %* (2026-12-24).
    """
    shell = _shell(ctx)
    if setting.key == "theme" and shell is not None:
        shell.set_theme(settings_catalog.resolve_theme(value), value)
    elif setting.key == settings_catalog.DENSITY_KEY and shell is not None:
        shell.set_density(Density(value))
    elif setting.key == settings_catalog.TEXT_SCALE_KEY and shell is not None:
        shell.set_text_scale(int(value or 100))
    _rebuild(ctx)


def _browse(ctx: DocumentContext, setting: Setting | None) -> None:
    """The native dialog for a path setting. A dialog that must precede the
    choice is the one modal ARCHITECTURE 6 allows."""
    if setting is None:
        return
    shell = _shell(ctx)
    start = setting.value or ""
    if setting.kind == FILE:
        path, _f = QFileDialog.getOpenFileName(
            shell, setting.chooser, os.path.dirname(start) or start,
            setting.pattern)
    elif setting.kind == FOLDER:
        path = QFileDialog.getExistingDirectory(
            shell, setting.chooser, start)
    else:
        return
    if path:
        _change(ctx, setting, path)


def _rebuild(ctx: DocumentContext) -> None:
    """Redraw the document from the stored values, on the next turn. The
    keyboard stays on the control it was on."""
    shell = _shell(ctx)
    if shell is None:
        return

    def again() -> None:
        at = QApplication.focusWidget()
        at = (type(at), at.accessibleName()) if at is not None else None
        shell.show_settings(_TAB)
        same = next((w for w in shell._document.findChildren(QWidget)
                     if at and at[1] and (type(w), w.accessibleName()) == at),
                    None)
        if same is not None:
            same.setFocus()
    QTimer.singleShot(0, again)


def _shell(ctx: DocumentContext) -> Any:
    """The window, reached through the navigator's Qt parent.

    A document is given four callables and no window on purpose, and theme,
    density, and *which document is shown* belong to the window. Rather than
    widen ``DocumentContext`` for one page, this reaches the ``QObject`` parent
    the navigator was constructed with — and checks that it is really the
    shell, so nothing else can be driven through here by accident.
    """
    nav = ctx.navigator
    parent = nav.parent() if nav is not None else None
    return parent if hasattr(parent, "show_settings") else None


def _reveal(setting: Setting) -> None:
    from PySide6.QtCore import QUrl                             # noqa: PLC0415
    from PySide6.QtGui import QDesktopServices                  # noqa: PLC0415
    path = setting.value
    target = path if os.path.isdir(path) else os.path.dirname(path)
    if target:
        QDesktopServices.openUrl(QUrl.fromLocalFile(target))


def _open_tab(ctx: DocumentContext, name: str) -> None:
    show_tab(name)
    _rebuild(ctx)
