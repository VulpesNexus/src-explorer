"""EXPLORE surface. Preferences: a facade over ``core.settings`` and ``core.recent`` (map §4.7).

The backend keeps process-global state in ``core.theme`` (``use()``
broadcasts and repaints Tk) and ``core.workspace`` (a 32-tab notebook this
shell does not have). This facade touches neither: theme choice is read and
written as *data* through ``core.settings`` only, and design tokens are read
from ``core.theme.THEMES`` without ``apply_ttk``. Under the isolated
environment every write lands in ``<state>/appdata/SRCExplorer/settings.json``
(observed); in the product it lands in the person's real settings file, which
is the point of a preferences facade.
"""
from __future__ import annotations

from .. import surface
from . import bootstrap
from .models import RecentItem

bootstrap.ensure()

from srcsdk.core import recent as recent_mod  # noqa: E402
from srcsdk.core import settings as settings_mod  # noqa: E402
from srcsdk.core import theme as theme_mod  # noqa: E402

# --- the namespace (register RC-C10) ----------------------------------------
#
# One settings file, two products, and for one release two spellings of three
# of its keys. The proof of concept wrote ``explorer_next.<name>``, which names
# the *shell that was asking* about a preference belonging to neither — the
# same mistake ``patchersentences`` corrected for ``SRC_EXPLORER_NEXT_PATCHER``.
# The whole table lives here, in the adapter, because it is one product fact
# with one owner: ``app/viewmodels/settings_catalog.py`` and
# ``app/documents/home.py`` read these names rather than spelling them, and
# ``reconciliation/SETTINGS_MIGRATION.md`` classifies every key in the file.

#: What this shell's own keys are prefixed with, and what they used to be.
NAMESPACE = "srcexplorer."
LEGACY_NAMESPACE = "explorer_next."

#: The shell's own keys. The backend's (``theme``, ``recent_files``,
#: ``authoring.game``, ``patcher.executable``, …) are spelled by the backend
#: and are not renamed by anything here.
DENSITY_KEY = NAMESPACE + "density"
TEXT_SCALE_KEY = NAMESPACE + "text_scale"
LEARN_KEY = NAMESPACE + "learn.completed"

# -- what the window remembers about itself (brief §27, register C-1) -------
#
# Machine state rather than a preference: no row of ``settings_catalog.catalog``
# offers any of these, because a person sets them by using the window — by
# resizing it, by dragging the splitter, by ticking *Advanced*. They are
# classified below all the same, since the rule this table exists for is that
# every key in the person's file is written down, not that every key is a
# preference somebody chose on a settings page.
#
# The whole set is read once, in ``Shell.bootstrap``, and written on change
# (the two modes) or on close (the geometry), always through
# ``Preferences.update`` — never by writing the file, because two Explorers
# share one settings file (register RC-P9) and a raw write would drop whatever
# the other one had just stored.
WINDOW_SIZE_KEY = NAMESPACE + "window.size"
WINDOW_POSITION_KEY = NAMESPACE + "window.position"
WINDOW_MAXIMIZED_KEY = NAMESPACE + "window.maximized"
WINDOW_SPLITTER_KEY = NAMESPACE + "window.splitter"
WINDOW_ADVANCED_KEY = NAMESPACE + "window.advanced"
WINDOW_INSPECTOR_KEY = NAMESPACE + "window.inspector"
WINDOW_SOURCE_KEY = NAMESPACE + "window.source"

#: The tree's own memory (2026-10-24): the names a person gave rows
#: for themselves, ``{node key: label}``, and what they pinned, a list of
#: ``{key, display, address, game, where, kind, family}``. Display only:
#: nothing here is ever written to a disc or a game folder.
TREE_LABELS_KEY = NAMESPACE + "tree.labels"
TREE_PINS_KEY = NAMESPACE + "tree.pinned"
#: What the recent files are called, ``{address: name}``: the car or the track
#: each belongs to, found while it was open. Reading it again for the list
#: would open every game in it.
RECENT_NAMES_KEY = NAMESPACE + "recent.names"
#: The scratch files of an export that did not stop in time when the window
#: closed. The next start removes them and this list.
UNFINISHED_KEY = NAMESPACE + "unfinished"
GAME_LIBRARY_KEY = NAMESPACE + "games.library"
VIDEO_ASSOCIATED_AUDIO_KEY = NAMESPACE + "video.associated_audio"
SEQUENCES_KEY = NAMESPACE + "viewport.sequences"
VIEW_CAPTIONS_KEY = NAMESPACE + "viewport.captions"

#: Every window key, in the order the shell restores them.
WINDOW_KEYS = (WINDOW_SIZE_KEY, WINDOW_POSITION_KEY, WINDOW_MAXIMIZED_KEY,
               WINDOW_SPLITTER_KEY, WINDOW_ADVANCED_KEY,
               WINDOW_INSPECTOR_KEY)

#: Not a stored value: *Reduced motion* is a read-only row reporting what
#: Windows is set to. It names a row and nothing in the file, which is why it
#: is deliberately absent from :data:`LEGACY_KEYS` — a key nothing ever wrote
#: needs no migration.
MOTION_KEY = NAMESPACE + "reduced_motion"

#: new key → the proof of concept's spelling, **read for one release and
#: written by nothing**: :func:`remembered` prefers the new name, and every
#: writer (the settings page's *Apply* and *Reset*, Home's guide tick) writes
#: the new name only, so the first change to a setting retires its old key.
LEGACY_KEYS: dict[str, str] = {
    DENSITY_KEY: LEGACY_NAMESPACE + "density",
    TEXT_SCALE_KEY: LEGACY_NAMESPACE + "text_scale",
    LEARN_KEY: LEGACY_NAMESPACE + "learn.completed",
    **{NAMESPACE + name: LEGACY_NAMESPACE + name
       for name in surface.table("RENAMED_KEYS")},
}

#: Which old keys this process actually read, so About, a report, and the
#: migration test can say the migration is still doing something.
LEGACY_IN_USE: list[str] = []

# -- the classification (brief §38) ----------------------------------------
#
# The brief's four words, and nothing else, so the classification can be read
# against the brief rather than against this file's own vocabulary:
#
#     MIGRATE        the integrated shell reads this preference; where the
#                    key was renamed it reads both spellings for one release
#     DEFAULT        not carried — the shell works the answer out again on
#                    every launch, which is a better answer than a stored one
#     OBSOLETE       nothing writes it any more; it is read for one release
#                    and then it is a dead key in somebody's file
#     DO_NOT_IMPORT  a real, live preference that is **not this shell's**.
#                    Left exactly where it is, read by nobody here.
MIGRATE = "MIGRATE"
DEFAULT = "DEFAULT"
OBSOLETE = "OBSOLETE"
DO_NOT_IMPORT = "DO_NOT_IMPORT"
DISPOSITIONS = (MIGRATE, DEFAULT, OBSOLETE, DO_NOT_IMPORT)

#: Every key either product writes into ``settings.json``, what happens to it,
#: and why — the table ``reconciliation/SETTINGS_MIGRATION.md`` prints and
#: ``tests/test_settings_migration.py`` reads.
#:
#: **It is here rather than only in the document** because a table no test can
#: read is a table that drifts: the test asserts that every key a module names
#: appears here, that the document and this table name the same set, and that
#: a settings file written by the Tk Explorer survives a pass through this
#: shell with nothing dropped.
SETTINGS_TABLE: tuple[tuple[str, str, str, str], ...] = (
    # key, who writes it, disposition, why
    (VIDEO_ASSOCIATED_AUDIO_KEY, "srcexplorer", OBSOLETE,
     "whether a movie played with the soundtrack a game keeps beside it. "
     "Since 2026-12-23 a movie always has its sound tracks, so there is "
     "nothing to switch."),
    (SEQUENCES_KEY, "srcexplorer", MIGRATE,
     "whether the 3D view responds to typed number sequences, `on` or `off`. "
     "**New.** Default on."),
    (VIEW_CAPTIONS_KEY, "srcexplorer", MIGRATE,
     "which buttons of the 3D view's bar carry a word beside the icon: "
     "`off`, `toggles` or `all`. **New.** Default off."),
    ("theme", "srcsdk.core.theme", MIGRATE,
     "light, dark or system. Carried unchanged: the key is the backend's and "
     "both shells read it through `core.theme.load_choice`."),
    ("recent_files", "srcsdk.core.settings", MIGRATE,
     "the recently-opened list. Carried unchanged, and a row written before "
     "`opened` existed (a bare string) is still read as a row whose time was "
     "never recorded rather than dropped (RC-C19)."),
    ("recent_files_max", "srcsdk.core.settings", MIGRATE,
     "how many rows to keep. Nothing in either shell writes it; a person who "
     "set it by hand keeps it, because a constant a user cannot change is a "
     "preference the developer took for themselves."),
    ("recent_paths", "srcsdk.core.recent", MIGRATE,
     "per-workflow folder memory over a closed vocabulary of workflows. "
     "Carried unchanged."),
    ("viewport_rendering", "srcsdk.core.settings", MIGRATE,
     "whether the 3-D viewport draws. Carried unchanged; both shells honor "
     "it and both default it to on."),
    (DENSITY_KEY, "srcexplorer", MIGRATE,
     "how tall rows and controls are. **Renamed** from "
     "`explorer_next.density`."),
    (TEXT_SCALE_KEY, "srcexplorer", MIGRATE,
     "how big the words are, 100-150 %. **Renamed** from "
     "`explorer_next.text_scale`."),
    (LEARN_KEY, "srcexplorer", MIGRATE,
     "which guides have been ticked off. **Renamed** from "
     "`explorer_next.learn.completed`."),
    (WINDOW_SIZE_KEY, "srcexplorer", MIGRATE,
     "the window's width and height in device-independent pixels, as "
     "`[w, h]`. **New in this release**, so there is nothing to carry; it is "
     "classified because every key in the file is. Floored at 640 × 480 "
     "and deliberately not clamped to a screen: the position is the half "
     "that decides whether a window can be reached."),
    (WINDOW_POSITION_KEY, "srcexplorer", MIGRATE,
     "where the window's top-left corner was, as `[x, y]`. **New.** Applied "
     "only when the restored rectangle still meets a live screen — a "
     "position saved on a monitor that is gone would open the window where "
     "nobody can reach it."),
    (WINDOW_MAXIMIZED_KEY, "srcexplorer", MIGRATE,
     "whether the window was maximized when it was closed. **New.** Kept "
     "apart from the size so a maximized window still remembers the size it "
     "had before, which is the one it returns to."),
    (WINDOW_SPLITTER_KEY, "srcexplorer", MIGRATE,
     "the pane widths the person last dragged, in pixels. **New.** "
     "Re-applied only at the layout topology they were dragged at; crossing "
     "a breakpoint drops them, so `app/layout.py`'s documented widths stay "
     "true."),
    (WINDOW_ADVANCED_KEY, "srcexplorer", MIGRATE,
     "whether *Advanced* was on. **New.** A mode the person chose, written "
     "when the toggle changes rather than only on close, so a crash does not "
     "lose it."),
    (WINDOW_INSPECTOR_KEY, "srcexplorer", MIGRATE,
     "whether the inspector pane was wanted. **New.** Restored as the "
     "person's own choice and never as the automatic fold a narrow window "
     "performs — `layout.reflow` owns that half through "
     "`inspector_auto_hidden`."),
    (WINDOW_SOURCE_KEY, "srcexplorer", MIGRATE,
     "whether the source pane was wanted beside the document. **New.** "
     "Written when the person folds or unfolds it; no breakpoint changes "
     "it, because below the medium width the pane is the flyout's."),
    (TREE_LABELS_KEY, "srcexplorer", MIGRATE,
     "the names a person gave games, discs, and folders in the tree, as "
     "`{row key: label}`. **New.** Display only: the disc and the folder are "
     "never renamed, the real name stays on the page and in the tooltip, and "
     "*Reset name* removes the entry."),
    (UNFINISHED_KEY, "srcexplorer", MIGRATE,
     "the `.partial` files an export left behind because it did not stop "
     "within 15 seconds of the window closing, as a list of paths. **New.** "
     "Removed, files and list, at the next start."),
    (RECENT_NAMES_KEY, "srcexplorer", MIGRATE,
     "what the recent files are called, as `{address: name}`: the car or the "
     "track each belongs to. **New.** Holds only files that are in "
     "`recent_paths`."),
    (TREE_PINS_KEY, "srcexplorer", MIGRATE,
     "what the person pinned, listed under *Pinned* at the top of the tree, "
     "as rows of `{key, display, address, game, where, kind, family}`. "
     "**New.** A row whose game is not open is kept and reopens that game "
     "when it is chosen."),
    (LEGACY_KEYS[DENSITY_KEY], "the proof of concept", OBSOLETE,
     "read for one release into `%s`, written by nothing." % DENSITY_KEY),
    (LEGACY_KEYS[TEXT_SCALE_KEY], "the proof of concept", OBSOLETE,
     "read for one release into `%s`, written by nothing." % TEXT_SCALE_KEY),
    (LEGACY_KEYS[LEARN_KEY], "the proof of concept", OBSOLETE,
     "read for one release into `%s`, written by nothing." % LEARN_KEY),
    (MOTION_KEY, "nobody", DEFAULT,
     "*Reduced motion* is Windows' setting, read at every launch and never "
     "stored. The name identifies a row on the settings page and nothing in "
     "the file; a key nothing ever wrote needs no migration."),
    ("viewers", "srcsdk.core.settings", DO_NOT_IMPORT,
     "`{facet: tab}` — which tab the Tk Explorer opens for each kind of "
     "data. This shell has no tabs and nothing to map them onto; it neither "
     "reads nor writes the key, and the Tk Explorer keeps it."),
    ("workspace", "srcsdk.core.workspace", DO_NOT_IMPORT,
     "which of the Tk notebook's three workspaces is chosen. The workspace "
     "system is retired here (register RC-R3); importing it would invent a "
     "mode this window does not have."),
    ("workspace_tabs", "srcsdk.core.workspace", DO_NOT_IMPORT,
     "the pane-visibility override, per workspace. Same reason: the panes it "
     "names are not this shell's documents."),
    ("archive", "srcsdk.tools.accession", DO_NOT_IMPORT,
     "where the corpus archive is kept. Tooling state that happens to share "
     "the file; no surface in this product offers it and none may write it."),
) + tuple(surface.table("SETTINGS_ROWS")) + tuple(
    (LEGACY_NAMESPACE + name, "the proof of concept", OBSOLETE,
     "read for one release into `%s`, written by nothing. The first change "
     "to the setting retires it." % (NAMESPACE + name))
    for name in surface.table("RENAMED_KEYS"))


def table_keys() -> tuple[str, ...]:
    return tuple(row[0] for row in SETTINGS_TABLE)


def image_filters() -> tuple[tuple[str, str], ...]:
    """What a chooser that wants a DISC IMAGE should offer: `(label, patterns)`.

    The SDK's own answer (`core.openable.image_filters`), spelled nowhere in
    this product. The window used to carry the literal
    `"Disc images (*.iso *.bin *.img *.cso *.nrg)"`, which is a second,
    untested copy of a list the SDK derives from what it can actually open —
    and `openable`'s own docstring says why that is wrong: *a surface that
    spells ``*.iso`` has decided what this SDK reads, and the day a container
    arrives that sentence is wrong with nothing pointing at it*.

    It lives beside :meth:`Preferences.directory`, which answers the other
    half of the same question — where that chooser starts — so the file
    chooser's two facts have one adapter module rather than two. Returned as
    data, not as Qt's `";;"` string: the adapter imports no toolkit
    (`test_tkfree_adapter`), so the window composes the spelling.
    """
    from srcsdk.core import openable                            # noqa: PLC0415
    return tuple((str(label), str(patterns))
                 for label, patterns in openable.image_filters())


def disposition(key: str) -> str:
    for name, _owner, verdict, _why in SETTINGS_TABLE:
        if name == key:
            return verdict
    return ""


def remembered(source, key: str, default=""):
    """One stored value, accepting the proof of concept's old key name.

    ``source`` is either a settings dict a caller already read or anything
    answering ``get(key, default)`` — a ``Preferences``, say. The new name
    always wins, and an empty new value is **not** a stored one, so a key
    present and blank does not shadow the old key it replaced.

    Reading the old name records it in :data:`LEGACY_IN_USE`, which is what
    lets a report say whether the migration is still carrying anybody.
    """
    if source is None:
        return default
    value = source.get(key, default)
    if value not in (None, "", (), [], {}):
        return value
    old = LEGACY_KEYS.get(key)
    if not old:
        return default
    legacy = source.get(old, default)
    if legacy not in (None, "", (), [], {}):
        if old not in LEGACY_IN_USE:
            LEGACY_IN_USE.append(old)
        return legacy
    return default


class Preferences:
    """Read and write the user's real preferences — nothing else."""

    # -- where ---------------------------------------------------------------
    @staticmethod
    def settings_path() -> str:
        return settings_mod.path()

    @staticmethod
    def read() -> dict:
        return settings_mod.read()

    @staticmethod
    def get(key: str, default=None):
        return settings_mod.get(key, default)

    @staticmethod
    def update(values: dict) -> bool:
        return settings_mod.update(values)

    @staticmethod
    def remembered(key: str, default=None):
        """One stored value, accepting the proof of concept's old key name."""
        return remembered(settings_mod.read(), key, default)

    # -- recent files ------------------------------------------------------------
    @staticmethod
    def recent_files() -> tuple[RecentItem, ...]:
        """Most recent first; a missing file is kept and marked, as today.

        ``when`` is ``RecentEntry.opened``, carried through untouched
        (RC-C19): the list is a history of openings and the SDK restamps a row
        each time the file is opened again.
        """
        names = settings_mod.read().get(RECENT_NAMES_KEY) or {}
        return tuple(RecentItem(e.locator, names.get(e.locator) or e.label,
                                e.detail, bool(e.exists),
                                settings_mod.reachable_root(e.locator),
                                e.opened)
                     for e in settings_mod.recent_entries())

    @staticmethod
    def remember_name(locator: str, name: str) -> None:
        """Call a recent file by ``name``. Not one that is not recent."""
        names = settings_mod.read().get(RECENT_NAMES_KEY) or {}
        recent = {e.locator for e in settings_mod.recent_entries()}
        held = {k: v for k, v in names.items() if k in recent}
        if locator in recent:
            held[locator] = name
        if held != names:
            settings_mod.update({RECENT_NAMES_KEY: held})

    @staticmethod
    def remember_file(locator: str) -> None:
        settings_mod.remember_file(locator)

    @staticmethod
    def forget_file(locator: str) -> None:
        settings_mod.forget_file(locator)

    @staticmethod
    def prune_recent_files() -> int:
        return settings_mod.prune_recent_files()

    @staticmethod
    def clear_recent_files() -> None:
        settings_mod.clear_recent_files()

    # -- viewer preferences ----------------------------------------------------------
    @staticmethod
    def viewer_prefs() -> dict[str, str]:
        return settings_mod.viewer_prefs()

    @staticmethod
    def set_viewer_pref(facet: str, tab: str) -> None:
        settings_mod.set_viewer_pref(facet, tab)

    @staticmethod
    def rendering_enabled() -> bool:
        return settings_mod.rendering_enabled()

    @staticmethod
    def set_rendering_enabled(enabled: bool) -> None:
        settings_mod.set_rendering_enabled(enabled)

    # -- per-workflow directories -------------------------------------------------
    @staticmethod
    def workflows() -> tuple[tuple[str, str], ...]:
        """The closed vocabulary, ``(key, sentence)``."""
        return tuple(recent_mod.WORKFLOWS)

    @staticmethod
    def directory(workflow: str, fallback: str | None = None) -> str | None:
        return recent_mod.directory(workflow, fallback)

    @staticmethod
    def remember_directory(workflow: str, path: str) -> str | None:
        return recent_mod.remember(workflow, path)

    @staticmethod
    def directory_history(workflow: str) -> tuple[str, ...]:
        return tuple(recent_mod.history(workflow))

    @staticmethod
    def forget_directory(workflow: str | None = None) -> None:
        """``core.recent.forget`` — drop what was remembered for one workflow
        (or, with no argument, all of them).

        Added for the settings page's per-setting *Reset* (slice J, BRIEF 55):
        without it a folder could be remembered and never un-remembered, so
        *Reset* would have had to be a disabled button with an apology.
        """
        recent_mod.forget(workflow)

    # -- the remembered window ---------------------------------------------------------
    @staticmethod
    def forget_window() -> None:
        """Unset the six window keys, so the next bootstrap starts from the
        defaults. ``None`` is the value the shell already reads as "nothing
        remembered" for every one of them.

        Added for the test harness (``tests/_env.py``), and the reason is
        measured: the suite's isolated profile persists across processes on
        purpose (recent files, the library), and once the window keys
        landed (2026-09-12) a walkthrough that had toggled Advanced left
        ``window.advanced: true`` behind, every later process restored it at
        bootstrap, and a test that then turned Advanced ON asserted that rows
        were added when the toggle had been a no-op. Window state is a fact
        about one session; the suite starts each process from none.
        """
        settings_mod.update({key: None for key in WINDOW_KEYS})

    # -- theme, as data ----------------------------------------------------------------
    @staticmethod
    def theme_choice() -> str:
        """``light``, ``dark``, or ``system`` — read from the file, never from
        ``core.theme``'s process-global."""
        return theme_mod.load_choice()

    @staticmethod
    def set_theme_choice(name: str) -> bool:
        if name != theme_mod.SYSTEM and name not in theme_mod.THEMES:
            raise ValueError("unknown theme %r" % (name,))
        return settings_mod.update({"theme": name})

    @staticmethod
    def theme_names() -> tuple[str, ...]:
        return tuple(theme_mod.THEMES)

    @staticmethod
    def theme_tokens(name: str) -> dict[str, str]:
        """The backend's design tokens for a theme, resolved through its
        base, as plain data. This shell's own design system decides what to
        do with them; nothing here calls ``apply_ttk`` or ``use``."""
        seen: list = []
        node = theme_mod.THEMES[name]
        while node is not None:
            seen.append(node)
            node = theme_mod.THEMES.get(node.base) if node.base else None
        out: dict[str, str] = {}
        for t in reversed(seen):
            out.update(t.tokens)
        return out
