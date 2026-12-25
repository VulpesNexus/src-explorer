"""EXPLORE surface. Every preference SRC Explorer actually has, as one list of rows.

BRIEF 55 asks that settings hold *real* preferences, grouped coherently, and
UXRN's rejected-patterns table names the failure to avoid: Visual Studio's
options tree of hundreds of pages, for a product that has about a dozen real
choices. So this module is a **catalog**, not a form: one flat ordered list of
:class:`Setting` rows that the document draws, searches, filters to *changed
only*, and resets one at a time (UXRN L18). Its last group is not choices.

Three rules hold the module to the adapter boundary (ARCHITECTURE 4):

* **Every value is read back from where it is actually stored**, never from a
  variable the document kept. ``theme`` is ``core.theme.load_choice`` through
  ``Preferences``; the state root is what ``bootstrap`` wired. A settings page
  that shows its own last write is a settings page that can lie.
* **"Changed" is a fact on disk, not a comparison.** A row is *changed* when an
  explicit choice is stored and it differs from what SRC would do on its own —
  which is why :func:`catalog` reads the settings file rather than guessing.
* **No rule is re-derived here.** What this module owns is which choices exist
  and in what order they read.

A surface that brings settings of its own adds rows and groups
(``addon.Addon.setting_rows``, ``surface.table("SETTING_GROUPS")``).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from ... import surface as surface_mod
from ...adapter import prefs as prefs_mod
from .. import addon

# --- kinds of control -------------------------------------------------------

CHOICE = "choice"        # one of a fixed, named set
FILE = "file"            # a path to an executable, chosen with a file dialog
FOLDER = "folder"        # a path to a directory, chosen with a folder dialog
READONLY = "readonly"    # a fact about this installation, with Open folder

#: Groups, in the order they read.
GROUPS: tuple[str, ...] = (
    "Appearance", *surface_mod.table("SETTING_GROUPS"), "3D view",
    "Where SRC keeps things", "Keyboard shortcuts")

#: Settings-file keys this shell owns, and the migration that renamed them
#: (register RC-C10). **Spelled once, in the adapter**: the settings file is
#: one product fact with one owner, and this page is a reader of it like any
#: other. ``reconciliation/SETTINGS_MIGRATION.md`` is the table in prose;
#: ``adapter/prefs.SETTINGS_TABLE`` is the same table as data.
DENSITY_KEY = prefs_mod.DENSITY_KEY
TEXT_SCALE_KEY = prefs_mod.TEXT_SCALE_KEY
MOTION_KEY = prefs_mod.MOTION_KEY
LEGACY_KEYS = prefs_mod.LEGACY_KEYS
LEGACY_IN_USE = prefs_mod.LEGACY_IN_USE
remembered = prefs_mod.remembered

#: Theme choices. ``system`` is ``core.theme.SYSTEM``; the two named themes are
#: ``Preferences.theme_names()``. The labels are the shell's.
THEME_CHOICES: tuple[tuple[str, str], ...] = (
    ("system", "Match Windows"), ("light", "Light"), ("dark", "Dark"))

DENSITY_CHOICES: tuple[tuple[str, str], ...] = (
    ("compact", "Compact"), ("default", "Default"),
    ("comfortable", "Comfortable"))

#: "Text size" (design system 17 #3). Qt does not honor the Windows "Make
#: text bigger" setting, so this is the shell's own preference; 150 % is where
#: a 1280x720 window stops fitting three panes, and is the ceiling.
TEXT_SCALE_CHOICES: tuple[tuple[str, str], ...] = (
    ("100", "100 %"), ("125", "125 %"), ("150", "150 %"))


@dataclass
class Setting:
    """One row of the settings page.

    ``sentence`` says what the choice does; ``note`` carries the evidence
    underneath it — the search trail, the folder SRC would fall back to, the
    resolved theme. ``owner`` records who wrote the sentence, so a later pass
    can move the shell's own words into ``adapter.vocab`` (UXRN D22).
    """

    key: str
    group: str
    label: str
    sentence: str
    kind: str
    value: str
    display: str = ""
    default: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    stored: bool = False
    resettable: bool = True
    reset_reason: str = ""
    note: str = ""
    owner: str = "shell"
    #: Anything the document needs beside the value.
    extra: Any = field(default=None)
    #: The title of the chooser a path setting opens, and its file filter.
    chooser: str = ""
    pattern: str = "All files (*)"
    #: The surface the setting is on.
    surface: str = surface_mod.EXPLORE

    @property
    def changed(self) -> bool:
        """An explicit choice is on file and it differs from SRC's own."""
        return bool(self.stored) and self.value != self.default

    @property
    def shown(self) -> str:
        return self.display or self.value

    def matches(self, query: str) -> bool:
        """Search covers the label, the sentence, and the value."""
        if not query:
            return True
        needle = query.strip().lower()
        return any(needle in part.lower() for part in
                   (self.label, self.sentence, self.note, self.value,
                    self.shown, self.group))


# --- reading ----------------------------------------------------------------

def catalog(prefs, density: str = "default", tokens: Any = None
            ) -> tuple[Setting, ...]:
    """Every setting, read back from where it is stored.

    ``prefs`` is the adapter's :class:`Preferences`; ``density`` is the shell's
    current one (it is the only setting whose live value the window, not the
    file, is authoritative for while it is running).
    """
    stored = prefs.read() if prefs is not None else {}
    rows: list[Setting] = []
    rows.append(_theme(prefs, stored))
    rows.append(_density(stored, density))
    rows.append(_text_scale(stored, tokens))
    rows.append(_motion(tokens))
    rows.extend(addon.current().setting_rows(prefs, stored))
    rows.extend(_view_rows(stored) + _where(prefs) + _shortcut_rows())
    return tuple(rows)


def _theme(prefs, stored: dict) -> Setting:
    choice = prefs.theme_choice() if prefs is not None else "system"
    resolved = resolve_theme(choice)
    return Setting(
        key="theme", group="Appearance", label="Theme",
        sentence="Light, dark, or whatever Windows is set to.",
        kind=CHOICE, value=choice,
        display=dict(THEME_CHOICES).get(choice, choice),
        default="system", choices=THEME_CHOICES,
        stored="theme" in stored,
        note=("Windows is set to %s just now, so SRC is drawing %s."
              % (resolved, resolved)) if choice == "system" else "",
        owner="backend (core.theme)")


def _density(stored: dict, density: str) -> Setting:
    """The stored choice wins over the running window's.

    They agree in normal use — changing it here stores it and applies it, and
    :func:`apply_startup` applies it again on the next launch. They differ for
    exactly two reasons, and in both the stored value is the honest answer:
    *View › Density* is a session-only override the shell owns, and a stored
    choice is visible here before the window has been rebuilt for it.
    """
    saved = str(remembered(stored, DENSITY_KEY) or "")
    value = saved if saved in dict(DENSITY_CHOICES) else density
    return Setting(
        key=DENSITY_KEY, group="Appearance", label="Density",
        sentence="How tall rows and controls are. It does not change the "
                 "size of the words — Text size does that.",
        kind=CHOICE, value=value,
        display=dict(DENSITY_CHOICES).get(value, value),
        default="default", choices=DENSITY_CHOICES,
        stored=bool(saved),
        note=("The window is drawing %s until it is rebuilt." % density)
        if value != density else "")


def _text_scale(stored: dict, tokens: Any) -> Setting:
    """How big the words are, 100-150 %.

    Windows' own "Make text bigger" is not read by Qt (design system 2), so a
    person who has set it sees SRC ignore it. This is the answer to that, and
    it scales the type ramp and the row heights that must contain it — never
    the 4-px spacing grid, so the layout keeps its rhythm.
    """
    saved = str(remembered(stored, TEXT_SCALE_KEY) or "")
    running = str(getattr(tokens, "text_scale", 100) or 100)
    value = saved if saved in dict(TEXT_SCALE_CHOICES) else running
    return Setting(
        key=TEXT_SCALE_KEY, group="Appearance", label="Text size",
        sentence="How big the words are. Windows' own text-size setting is "
                 "not one SRC can read, so this is the one that works.",
        kind=CHOICE, value=value,
        display=dict(TEXT_SCALE_CHOICES).get(value, value),
        default="100", choices=TEXT_SCALE_CHOICES, stored=bool(saved),
        note=("The window is drawing %s %% until it is rebuilt." % running)
        if value != running else "")


def _motion(tokens: Any) -> Setting:
    """Reduced motion is not a setting here; it is Windows', and SRC obeys."""
    enabled = True
    if tokens is not None:
        enabled = any(getattr(tokens.motion, name) for name in
                      ("fast", "base", "slow", "longest"))
    return Setting(
        key=MOTION_KEY, group="Appearance",
        label="Reduced motion",
        sentence="SRC follows the Windows animation setting; there is nothing "
                 "to choose here.",
        kind=READONLY,
        value="animations off" if not enabled else "animations on",
        default="", stored=False, resettable=False,
        reset_reason="This is Windows' setting, not SRC's.",
        note="Change it in Settings › Accessibility › Visual effects.")


def _where(prefs) -> list[Setting]:
    """Three facts about this installation. Read-only on purpose: they are
    where SRC put things, not choices a person makes."""
    from ...adapter import bootstrap                            # noqa: PLC0415
    env = bootstrap.environment()
    rows = [
        Setting(key="state.root", group="Where SRC keeps things",
                label="State folder",
                sentence="Settings, caches, and temporary files.",
                kind=READONLY, value=env.state, resettable=False,
                reset_reason="SRC chooses this folder.",
                note="Kept apart from your own settings, for a test." if env.isolated
                else "",
                owner="backend (bootstrap)"),
        Setting(key="settings.file", group="Where SRC keeps things",
                label="Settings file",
                sentence="The file every choice on this page is written to.",
                kind=READONLY,
                value=(prefs.settings_path() if prefs is not None
                       else env.settings_path),
                resettable=False,
                reset_reason="SRC chooses where this file is.",
                owner="backend (core.settings)"),
        # The proof of concept read through a frozen, vendored copy of the
        # Explorer and this row named it. There is no vendored copy here --
        # the SDK is the checkout (``Environment.checkout``) -- so the row
        # names what a person is actually running and claims nothing about
        # what is or is not written to it.
        Setting(key="checkout.root", group="Where SRC keeps things",
                label="SRC engine",
                sentence="The folder of the library that reads the games.",
                kind=READONLY, value=env.checkout, resettable=False,
                reset_reason="This comes with SRC Explorer.",
                owner="backend (bootstrap)"),
    ]
    return rows


# --- writing ----------------------------------------------------------------

def apply(prefs, setting: Setting, value: str) -> None:
    """Store one choice where that choice actually lives.

    Nothing here decides what the value *means*: the theme goes through
    ``Preferences.set_theme_choice`` (which validates the name against the
    backend's own table and raises otherwise), and a remembered folder through
    ``core.recent.remember``, which is the function that owns the history.
    """
    if setting.key == "theme":
        prefs.set_theme_choice(value)
    elif setting.key.startswith("recent:"):
        prefs.remember_directory(setting.key.split(":", 1)[1], value)
    else:
        prefs.update({setting.key: value})
    addon.current().setting_stored(prefs, setting.key)


def reset(prefs, setting: Setting) -> None:
    """Put a setting back to what SRC does on its own."""
    if setting.key == "theme":
        prefs.set_theme_choice(setting.default or "system")
    elif setting.key.startswith("recent:"):
        prefs.forget_directory(setting.key.split(":", 1)[1])
    else:
        prefs.update({setting.key: setting.default})
    addon.current().setting_stored(prefs, setting.key)


def apply_startup(prefs, shell=None) -> None:
    """Apply the stored choices the window cannot read for itself.

    The theme is applied by ``Shell.apply_saved_theme`` because it is the
    backend's own key. Without this call a stored density would be written,
    shown on the page, and then ignored by everything — settings that do not
    take effect are worse than settings that do not exist.
    """
    addon.current().startup(prefs)
    if shell is None or prefs is None:
        return
    try:
        from ...theme.tokens import Density                     # noqa: PLC0415
        name = str(remembered(prefs, DENSITY_KEY) or "")
        if name in dict(DENSITY_CHOICES) and name != shell.tokens.density.value:
            shell.set_density(Density(name), store=False)
    except Exception:                                           # noqa: BLE001
        pass
    try:
        scale = str(remembered(prefs, TEXT_SCALE_KEY) or "")
        if scale in dict(TEXT_SCALE_CHOICES):
            shell.set_text_scale(int(scale))
    except Exception:                                           # noqa: BLE001
        pass


# --- the one thing presentation decides -------------------------------------

def resolve_theme(choice: str) -> str:
    """*system* → the theme to draw right now.

    Which theme a person prefers is a stored preference (the backend's); which
    theme *Windows* is set to is a property of the running window system, and
    Qt is the only thing in this process that can see it. Unknown falls to
    dark, which is what the window opens on (``app/main.py``).
    """
    from ... import firstlook                                  # noqa: PLC0415
    return choice if choice in ("light", "dark") \
        else firstlook.system_theme() or "dark"


# --- the keys this build binds ----------------------------------------------
#
# Nothing in this section is ever written: every row it makes is READONLY,
# non-resettable and unstored, so neither :func:`apply` nor :func:`reset`
# above can reach one.

#: The group :func:`_shortcut_rows` fills -- the last entry of :data:`GROUPS`,
#: read from it rather than spelled twice.
#:
#: It reads **last**, and that is a measurement rather than a taste: it is the
#: only group nobody can change, and it is the longest one -- twelve rows
#: against the nine choices above it -- so anywhere earlier it would push the
#: choices below the fold at 720 px, the height UXRN D19 holds this page to.
SHORTCUTS_GROUP = GROUPS[-1]

#: Why no shortcut row offers *Reset*. Rebinding is not something this build
#: can do, and a *Reset* on a row that was never a choice would say it could.
SHORTCUT_REASON = "SRC sets this key."

#: How a binding's label becomes a row key.
#:
#: **It is not a settings-file key, and no shortcut row is ever written.**
#: Every one is built with ``stored=False`` and ``resettable=False``, so
#: :attr:`Setting.changed` is false, *Reset* is never enabled, and neither
#: :func:`apply` nor :func:`reset` is reachable for one. That is why
#: ``adapter/prefs.SETTINGS_TABLE`` and
#: ``reconciliation/SETTINGS_MIGRATION.md`` are owed nothing for this group --
#: and ``test_slice_settings.TheKeyboardShortcutsGroup`` asserts it stays true
#: by reading the settings file back after the page has drawn.
SHORTCUT_KEY_PREFIX = "shortcut:"

#: What *Advanced* does. ``menus.ADVANCED_TIP`` carries the same sentence on
#: the menu entry's status tip, and the two are held together by an assertion
#: (``test_slice_settings``) rather than by an import, because importing
#: ``app.menus`` at this module's scope closes a cycle -- ``app.menus``
#: imports ``app.documents``, which imports this module. A key described one
#: way in the menu and another way on this page would be two answers to one
#: question, which is the thing the assertion exists to prevent.
ADVANCED_ROW_SENTENCE = ("Adds each page's technical details: formats, offsets, evidence, and "
                         "addresses. Nothing moves.")

#: What each key does, in one sentence, keyed by the label ``menus.BINDINGS``
#: spells.
#:
#: The sentences live here rather than in the binding table because the table
#: answers *which key, installed where, by which file* -- four facts a test
#: can check against the running window -- while this is prose a person reads,
#: in the same voice as the twenty other sentences on this page. They cannot
#: drift apart: the gate in ``test_slice_settings`` fails when a ``BINDINGS``
#: row has no sentence here, and the product falls back to naming the
#: installing module rather than drawing an empty row.
SHORTCUT_SENTENCES: dict[str, str] = {
    "Search and commands": "Finds open subjects, workspaces, and available commands.",
    "Back": "Returns to the previous subject and workspace.",
    "Forward": "Returns to the next subject and workspace after going back.",
    "Open disc image…":
        "Opens a game straight from a disc image, without asking first which "
        "kind of game you have.",
    "Close selection": "Closes the current tab, or every selected tab. The game "
                       "stays open.",
    "Quit": "Closes SRC Explorer. The window's size and its panes come back "
            "the next time you open it.",
    "Advanced": ADVANCED_ROW_SENTENCE,
    "Inspector": "Shows or hides the inspector down the right-hand side.",
    "Research": "Shows how a file is laid out, byte by byte, and what that "
                "reading rests on.",
    "Filter the tree": "Puts the cursor in the source pane's filter box.",
    "Cycle panes": "Moves the focus on: source pane, document, inspector, "
                   "and back to the source pane.",
    "Frame all": "Points the 3D view's camera at everything it is drawing.",
    "Frame selected":
        "Points the 3D view's camera at the parts you have selected.",
    "Center on selection":
        "Makes the 3D view's camera turn about what is selected, without "
        "changing the zoom.",
    "Reset view center":
        "Makes the 3D view's camera turn about the middle of the whole "
        "scene again.",
    "Isolate": "Draws only what is selected, or everything again.",
    "Hide selected": "Stops drawing the selected objects.",
    "Show hidden": "Draws again what Hide selected put away.",
    "Grid": "Shows or hides the ground grid in the viewport.",
    "Object list": "Shows or hides the list of objects beside the viewport.",
    "Full screen": "Gives the viewport the whole screen, and takes it back.",
    "Hide controls":
        "Puts the viewport's bar of controls away, and brings it back. In a "
        "view reached with Tab, it goes on to the next control.",
    "Copy": "Copies a data table's selected rows — or all of them, when "
            "none are selected — as tab-separated text.",
    **dict(surface_mod.table("SHORTCUT_SENTENCES")),
}


def _shortcut_rows() -> list[Setting]:
    """Every key this build installs, as rows nobody can change.

    MEASURED at HEAD before this landed (register row **C-4**, 2026-09-11):
    twelve keys, spelled in four modules, written down in none, and listed on
    no surface a person can reach -- not in Help, not in a guide, not here. A
    grep for ``Ctrl+Shift+A`` over every ``.md`` in the checkout returned
    nothing, so they were not documented outside the code either.
    ``menus.BINDINGS`` ended the first half of that; this ends the second.

    The rows are **harvested, never typed**, so a key added to the table
    appears on this page by existing. The other direction -- a key installed
    in the window with no row in the table -- cannot be caught here, and is
    caught by ``test_slice_settings.TheKeyboardShortcutsGroup``, which walks
    the live window's ``QAction``s and ``QShortcut``s and fails on one the
    table does not carry.

    ``menus`` is imported inside the function because ``app.menus`` imports
    ``app.documents``, which imports this module: at module scope the three
    would form a cycle whose failure depended on which was imported first.
    """
    from ..menus import BINDINGS                                # noqa: PLC0415
    rows: list[Setting] = []
    for binding in BINDINGS:
        rows.append(Setting(
            key=SHORTCUT_KEY_PREFIX + binding.label,
            group=SHORTCUTS_GROUP,
            label=binding.label,
            # A binding with no sentence names the module that installs it
            # rather than drawing an empty row -- the row is still true, and
            # the missing sentence is what the gate reports.
            sentence=SHORTCUT_SENTENCES.get(
                binding.label,
                "A key of this window, set in %s."
                % binding.owner),
            kind=READONLY, value=binding.key, default="",
            stored=False, resettable=False,
            reset_reason=SHORTCUT_REASON,
            note=where_it_works(binding.where),
            owner=binding.owner, surface=binding.surface))
    return rows


#: ``menus.Binding.where``, the control table's own words, for a player.
_WHERE = {
    "workbench": "Works anywhere in the window.",
    "the window": "Works anywhere in the window.",
    "asset (the viewport toolbar)": "Works on a page with a 3D view.",
    "asset (a page with a 3D view)": "Works on a page with a 3D view.",
    "asset (the 3D view, focused)":
        "Works while the 3D view has the keyboard. Click the view first.",
    "a data table": "Works in a table.",
}


def where_it_works(where: str) -> str:
    """Where a key works, in a sentence."""
    if where.startswith("menu: "):
        menu, _sep, more = where[6:].partition(" · ")
        return "In the %s menu%s, and works anywhere in the window." % (
            menu, " and in the Library" if "home" in more else "")
    return _WHERE.get(where, "Works in %s." % where)


# --- the 3D view -------------------------------------------------------------

VIEW_GROUP = "3D view"

SEQUENCE_CHOICES: tuple[tuple[str, str], ...] = (("on", "On"), ("off", "Off"))


#: ``Setting.extra`` of a row whose control is drawn but cannot be used on
#: this computer: the row keeps its place and its control is switched off.
UNAVAILABLE = "unavailable"


def _sequence_rows(stored: dict) -> list[Setting]:
    """One row where the build holds what the choice switches; its control
    is off, and shows Off, on a computer that cannot use it."""
    from ...adapter import extras
    if not extras.installed():
        return []
    usable = extras.available()
    saved = str(stored.get(extras.KEY) or "")
    value = saved if saved in dict(SEQUENCE_CHOICES) else extras.ON
    if not usable:
        value = extras.OFF
    return [Setting(
        key=extras.KEY, group=VIEW_GROUP, label="Typed sequences",
        sentence="Whether the 3D view responds to sequences typed on the "
                 "number keys.",
        kind=CHOICE, value=value,
        display=dict(SEQUENCE_CHOICES).get(value, value),
        default=extras.ON if usable else extras.OFF,
        choices=SEQUENCE_CHOICES, stored=bool(saved) and usable,
        resettable=usable, extra=None if usable else UNAVAILABLE)]


CAPTION_CHOICES: tuple[tuple[str, str], ...] = (
    ("off", "Icons only"), ("toggles", "Switches"), ("all", "Every button"))


def _caption_rows(stored: dict) -> list[Setting]:
    """Whether the 3D view's bar draws a short word beside its icons."""
    from ...adapter import prefs as prefs_mod
    saved = str(stored.get(prefs_mod.VIEW_CAPTIONS_KEY) or "")
    value = saved if saved in dict(CAPTION_CHOICES) else "off"
    return [Setting(
        key=prefs_mod.VIEW_CAPTIONS_KEY, group=VIEW_GROUP,
        label="Captions on the bar",
        sentence="A short word beside the icons of the 3D view's bar: on "
                 "none, on the switches (Isolate, Grid, Objects), or on "
                 "every button. A view already open takes the change when "
                 "it is next shown.",
        kind=CHOICE, value=value,
        display=dict(CAPTION_CHOICES).get(value, value),
        default="off", choices=CAPTION_CHOICES, stored=bool(saved),
        resettable=True)]


def _view_rows(stored: dict) -> list[Setting]:
    """The 3D view's group, in the order it is drawn."""
    return _caption_rows(stored) + _sequence_rows(stored)
