"""EXPLORE surface. The menu bar: File · Selection · View · Help, and the context
menu.

Every verb in this product is a ``QAction`` and lives in a menu with its
shortcut shown (UXRN D20, ARCH §2.4). That is the repair for Concept B's named
weakness — "a toolbar that re-orders with every selection, verbs without
shortcuts or menu entries" — so the rule has one implementation, here:

* **File** opens things and closes them.
* **Selection** (``crossref.VERBS_MENU``) is rebuilt from the current
  document's verbs, in the order the document declared them, followed by the
  ones that always apply (pin, copy address, show in source).
* **View** holds Advanced, Inspector, Research, Theme, Density, the filter,
  and Home.
* **Help** lists the guides the *adapter* found beside this build — never a
  hard-coded list of documents that may not exist — and About.
* The **context menu** on a tree row is the same actions, built fresh from the
  same verbs, so a person can never find a command in one place and not the
  other.

:data:`BINDINGS` below is the one place any key is spelled.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QMenu

from .. import surface
from ..words import counted
from ..theme.tokens import Density
from . import nodes
from .crossref import VERBS_MENU
from .documents import action_for
from .widgets import literal


@dataclass(frozen=True)
class Binding:
    """One key this window installs, and the site that installs it."""

    #: The control the key belongs to, spelled as the window draws it.
    label: str
    #: The key sequence, in Qt's own spelling.
    key: str
    #: Where a person meets it, in the vocabulary ``crossref.Control`` uses.
    where: str
    #: The file that installs it. Four of these are not ``QAction``s and so
    #: are not in this menu bar at all.
    owner: str
    #: The surface the control is on.
    surface: str = surface.EXPLORE


#: **Every key this product binds, QAction or not.**
#:
#: Measured at HEAD before this table existed (register row **C-4**): twelve
#: keys, spelled in four files and written down in none. Eight were literals
#: passed to :func:`action` or to ``setShortcut`` a few lines below the
#: ``QAction`` they belonged to; the other four — ``F6``, ``F``, ``Shift+F``
#: and ``Ctrl+C`` — are not ``QAction``s at all, which is why a list
#: harvested from every ``QAction`` under the shell, with a floor of nine,
#: would have passed while omitting a third of the keys.
#:
#: So the floor this table answers to is **twelve**, and the four non-menu
#: rows are named by their owning file. Stage 2 has those three sites read
#: :func:`key_for` instead of their literal; until they do,
#: ``test_window_state.EveryBindingAgreesWithItsSite`` opens each of those
#: files and asserts the literal there is the one in this row — a table that
#: disagreed with the window would be worse than no table.
#:
#: Nine of the twelve are *application* keys (the eight in this bar, plus F6
#: on the window itself), which is what ARCH §10's budget of ten counts; the
#: other three are one widget's while it has the focus.
BINDINGS: tuple[Binding, ...] = (
    # -- the menu bar's own, in the order the menus draw them --------------
    Binding("Open disc image…", "Ctrl+O", "menu: File", "app/menus.py"),
    Binding("Close selection", "Ctrl+W", "menu: File", "app/menus.py"),
    Binding("Quit", "Ctrl+Q", "menu: File", "app/menus.py"),
    Binding("Advanced", "Ctrl+Shift+A", "menu: View", "app/menus.py"),
    Binding("Inspector", "F7", "menu: View", "app/menus.py"),
    Binding("Research", "Ctrl+Shift+R", "menu: View", "app/menus.py"),
    Binding("Filter the tree", "Ctrl+F", "menu: View", "app/menus.py"),
    Binding("Search and commands", "Ctrl+K", "workbench", "app/workbench.py"),
    Binding("Back", "Alt+Left", "workbench", "app/workbench.py"),
    Binding("Forward", "Alt+Right", "workbench", "app/workbench.py"),
    # -- the four that are not QActions ------------------------------------
    Binding("Cycle panes", "F6", "the window", "app/shell.py"),
    Binding("Frame all", "F", "asset (the viewport toolbar)",
            "view3d/viewport.py"),
    Binding("Frame selected", "Shift+F", "asset (the viewport toolbar)",
            "view3d/viewport.py"),
    # -- the 3D view's own, while the view itself has the focus (2026-12-12)
    Binding("Center on selection", "C", "asset (the 3D view, focused)",
            "view3d/viewport.py"),
    Binding("Reset view center", "Shift+C", "asset (the 3D view, focused)",
            "view3d/viewport.py"),
    Binding("Isolate", "I", "asset (the 3D view, focused)",
            "view3d/viewport.py"),
    Binding("Hide selected", "H", "asset (the 3D view, focused)",
            "view3d/viewport.py"),
    Binding("Show hidden", "Shift+H", "asset (the 3D view, focused)",
            "view3d/viewport.py"),
    Binding("Grid", "G", "asset (the 3D view, focused)",
            "view3d/viewport.py"),
    Binding("Object list", "O", "asset (the 3D view, focused)",
            "view3d/viewport.py"),
    Binding("Full screen", "F11", "asset (a page with a 3D view)",
            "view3d/viewport.py"),
    Binding("Hide controls", "Tab", "asset (the 3D view, focused)",
            "view3d/viewport.py"),
    Binding("Copy", "Ctrl+C", "a data table", "app/widgets/datatable.py"),
) + tuple(Binding(*row, surface=surface.AUTHOR)
          for row in surface.table("BINDINGS"))


def key_for(label: str) -> str:
    """The key :data:`BINDINGS` gives ``label``.

    Raises ``KeyError`` rather than answering ``""``, because the sites that
    call it — the viewport's two ``QShortcut``s, the data table's copy, the
    window's F6 — have a key or they have a defect, and a shortcut that
    silently stopped being installed is exactly the failure this table exists
    to make impossible.
    """
    for binding in BINDINGS:
        if binding.label == label:
            return binding.key
    raise KeyError("no key binding is declared for %r; menus.BINDINGS is "
                   "the one place a key is spelled" % (label,))


def _key(label: str) -> str:
    """The key for a menu entry, or ``""`` for the many that have none."""
    for binding in BINDINGS:
        if binding.label == label:
            return binding.key
    return ""

ADVANCED_TIP = ("Adds each page's technical details: formats, offsets, evidence, and "
                "addresses. Nothing moves.")
#: What a document that ships beside this build promises when it is opened.
#:
#: **It used to say the opposite, and that was a lost capability** (BRIEF
#: 48-49, register RC-R1). Every guide and every walkthrough was listed and
#: **disabled**, under the sentence *"reading it inside this window is not
#: built yet"* — while the Tk panel's *Read* button has opened all ten
#: walkthroughs since they were written, in the reader the platform already
#: has (``tools/explorer_gui.py:964`` ``_open_tutorial`` →
#: ``open_help`` → ``webbrowser``). "Reading it inside this window" was never
#: what the Tk panel did either; declining to do the thing the current
#: product does, and calling the refusal a design, is exactly the shape §49
#: forbids: *a button that exists and is enabled is not parity* — and one
#: that exists and is off is not even that. So the entry opens the document,
#: through the one desktop call this shell already makes for a produced
#: file, and the window stays where it was.
GUIDE_TIP = "Opens in the program your computer uses for this kind of file."

#: Why an entry is off: the release did not carry that file. A person who
#: unzipped a package incompletely learns that here, where a hidden entry
#: would have said nothing (the same argument ``explorer_gui`` makes for
#: disabling rather than hiding a Help entry).
GUIDE_ABSENT_TIP = ("%s did not come with this copy of SRC. It ships in the "
                    "docs folder of the release archive.")

#: The submenus *Help* groups its documents into, as ``(kind, title)``. The
#: kinds are ``tasks_inspect.help_documents``' own. With one kind in this
#: process there is nothing to tell apart, and the entries sit in *Help*
#: itself rather than behind a submenu of their own.
HELP_GROUPS = (("guide", "Guides"),) + tuple(surface.table("HELP_GROUPS"))

#: Revealing the folder they ship in is the same thing this shell already
#: does for a produced file (``build_share.open_folder``), and it is what a
#: person wants when they would rather have the whole folder than one file.
GUIDES_FOLDER_LABEL = "Show the guides folder"
GUIDES_FOLDER_TIP = ("Opens the folder the guides are in, to read one outside "
                     "SRC.")


def action(shell, label: str, slot: Callable[[], None],
           icon: str = "") -> QAction:
    """One action, with its key from :data:`BINDINGS` and its icon from the
    theme.

    The key used to be this function's fourth argument, spelled at the call
    site. It is read from the table now, by label, so that the File menu, the
    shortcuts a person can list, and the three sites that bind a key without a
    ``QAction`` cannot come to disagree (register row **C-4**).
    """
    act = QAction(label, shell)
    shortcut = _key(label)
    if shortcut:
        act.setShortcut(QKeySequence(shortcut))
    if icon:
        from ..theme.icons import load                          # noqa: PLC0415
        act.setIcon(load(icon, 16, shell.tokens.text.primary,
                         shell.devicePixelRatioF()))
    act.triggered.connect(lambda _=False: slot())
    return act


def _tips(*menus) -> None:
    """Let a menu draw its actions' tooltips.

    Qt does **not** show an action's tooltip in a menu unless the menu is told
    to, so every "why is this off" sentence set with ``setToolTip`` on a menu
    entry — the eight guides, the creation routes, a disabled recent file —
    was written and never shown (WALKTHROUGH_BEGINNER A2). BRIEF 27 asks a
    disabled control to explain itself; this is the channel it explains in.
    """
    for menu in menus:
        if menu is not None:
            menu.setToolTipsVisible(True)


def build(shell) -> None:
    """Create the whole bar on ``shell``. Called once, before the body."""
    bar = shell.menuBar()
    shell.file_menu = bar.addMenu("&File")
    # **Two entries, not one, and neither of them asks twice.** *Open game…*
    # opened the disc-image chooser and — only when that was canceled — the
    # folder chooser, so a person whose game is an extracted folder dismissed
    # a file dialog on every single launch (brief §29, register row C-3).
    # File is where a person who knows which they have says so in one press;
    # Home's verb and the header button keep the one label *Open game…* and
    # ask the question once, in the prompt (``Shell.choose_game``).
    shell.act_open_image = action(shell, "Open disc image…",
                                  shell.choose_disc_image, "open-game")
    shell.act_open_folder = action(shell, "Open game folder…",
                                   shell.choose_game_folder, "folder")
    # One file that belongs to no game (RC-C20's Files group). Home promises
    # it; until 2026-10-22 nothing here reached it (redesign A1, loss 1).
    shell.act_open_file = action(shell, "Open file…", shell.choose_file,
                                 "file")
    shell.file_menu.addAction(shell.act_open_image)
    shell.file_menu.addAction(shell.act_open_folder)
    shell.file_menu.addAction(shell.act_open_file)
    added = shell.addon.menu(shell, "open", shell.file_menu)
    shell.recent_menu = shell.file_menu.addMenu("Recent files")
    shell.recent_games_menu = shell.file_menu.addMenu("Recent games")
    shell.file_menu.addSeparator()
    # Until 2026-12-12 the page was reached only through *Help > About* or
    # the search box; a person looking for it looks here first.
    shell.act_settings = action(shell, "Settings", shell.show_settings)
    shell.file_menu.addAction(shell.act_settings)
    shell.file_menu.addSeparator()
    shell.act_close = action(shell, "Close selection", shell.close_selection)
    shell.file_menu.addAction(shell.act_close)
    shell.act_close_source = action(shell, "Close source and its documents",
                                    shell.close_source)
    shell.file_menu.addAction(shell.act_close_source)
    # On Settings, or with no game open, it did nothing and said nothing.
    shell.file_menu.aboutToShow.connect(
        lambda: shell.act_close_source.setEnabled(
            shell.source_shown() is not None))
    shell.file_menu.addAction(action(shell, "Quit", shell.close))

    shell.edit_menu = bar.addMenu("&" + VERBS_MENU)

    view = bar.addMenu("&View")
    shell.act_advanced = QAction("Advanced", shell, checkable=True)
    shell.act_advanced.setShortcut(QKeySequence(key_for("Advanced")))
    shell.act_advanced.setStatusTip(ADVANCED_TIP)
    shell.act_advanced.toggled.connect(shell.set_advanced)
    view.addAction(shell.act_advanced)
    shell.act_inspector = QAction("Inspector", shell, checkable=True,
                                  checked=True)
    shell.act_inspector.setShortcut(QKeySequence(key_for("Inspector")))
    shell.act_inspector.toggled.connect(shell.set_inspector)
    view.addAction(shell.act_inspector)
    shell.act_source = QAction("Source pane", shell, checkable=True,
                               checked=True)
    shell.act_source.toggled.connect(shell.set_source)
    view.addAction(shell.act_source)
    shell.act_research = action(shell, "Research", shell.show_research,
                                "research")
    view.addAction(shell.act_research)
    shell.addon.menu(shell, "research", view)
    view.addSeparator()
    shell.theme_menu = view.addMenu("Theme")
    themes = QActionGroup(shell)
    for name in ("Dark", "Light"):
        act = QAction(name, shell, checkable=True,
                      checked=(name.lower() == shell.tokens.name))
        act.triggered.connect(lambda _=False, n=name: shell.set_theme(n.lower()))
        themes.addAction(act)
        shell.theme_menu.addAction(act)
    shell.density_menu = view.addMenu("Density")
    densities = QActionGroup(shell)
    for density in Density:
        act = QAction(density.value.capitalize(), shell, checkable=True,
                      checked=(density == shell.tokens.density))
        act.triggered.connect(lambda _=False, d=density: shell.set_density(d))
        densities.addAction(act)
        shell.density_menu.addAction(act)
    tick_view(shell)
    view.addSeparator()
    view.addAction(action(shell, "Filter the tree", shell.focus_filter,
                          "filter"))
    view.addAction(action(shell, "Home", lambda: shell.select(None)))

    shell.help_menu = bar.addMenu("&Help")
    _tips(shell.file_menu, *added, shell.recent_menu, shell.edit_menu,
          view, shell.theme_menu, shell.density_menu, shell.help_menu)
    fill_help(shell)


def fill_help(shell) -> None:
    """The documents ``tasks_inspect.help_documents`` found, all of them:
    never a list typed here, and never cut to a number."""
    shell.help_menu.clear()
    docs = ()
    if shell.session is not None:
        from ..adapter import tasks_inspect                     # noqa: PLC0415
        try:
            docs = tasks_inspect.help_documents()
        except Exception:                                       # noqa: BLE001
            docs = ()
    grouped = [(title, [d for d in docs if d.kind == kind])
               for kind, title in HELP_GROUPS]
    grouped = [(title, group) for title, group in grouped if group]
    if len(grouped) == 1:
        for doc in grouped.pop()[1]:
            shell.help_menu.addAction(_document_action(shell, doc))
    for label, group in grouped:
        sub = shell.help_menu.addMenu(label)
        _tips(sub)
        for doc in group:
            sub.addAction(_document_action(shell, doc))
    present = [d for d in docs if d.exists]
    if present:
        folder = present[0].path
        reveal = action(shell, GUIDES_FOLDER_LABEL,
                        lambda p=folder: _open_folder(p), icon="folder")
        reveal.setStatusTip(GUIDES_FOLDER_TIP)
        reveal.setToolTip(GUIDES_FOLDER_TIP)
        shell.help_menu.addAction(reveal)
    shell.help_menu.addSeparator()
    shell.help_menu.addAction(action(shell, "About", shell.show_about))


def _document_action(shell, doc) -> QAction:
    """One guide, opening the file the adapter found.

    The title, the promise and the path are all the adapter's — ``doc`` is a
    ``tasks_inspect.HelpDoc`` — so nothing about which documents exist, what
    they are called or what they promise is decided in this window.
    """
    title = ("%s. %s" % (doc.number, doc.title)) if doc.number else doc.title
    act = QAction(literal(title), shell)
    act.setStatusTip(doc.promise or doc.path)
    if doc.exists:
        act.setToolTip(GUIDE_TIP)
        act.triggered.connect(lambda _=False, p=doc.path: _open_document(p))
    else:
        act.setEnabled(False)
        act.setToolTip(GUIDE_ABSENT_TIP % doc.filename)
    return act


def _open_folder(path: str) -> None:
    """Reveal a guide's folder, through the shell's one desktop call."""
    from .widgets import open_folder                            # noqa: PLC0415
    open_folder(path)


def _open_document(path: str) -> None:
    """Open one shipped document in the reader the platform already has.

    The Tk product's own route (``explorer_gui.open_help``) is
    ``webbrowser.open`` on the same path, for the same reason: these are
    Markdown and HTML written for people, and an in-product renderer would be
    a second presentation layer with nothing to say. Named at module scope so
    a test can stand in front of it and no test opens anything.
    """
    from PySide6.QtCore import QUrl                             # noqa: PLC0415
    from PySide6.QtGui import QDesktopServices                  # noqa: PLC0415
    if path:
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def tick_view(shell) -> None:
    """Tick the theme and the density that are drawn, whatever chose them."""
    for menu, drawn in (("theme_menu", shell.tokens.name),
                        ("density_menu", shell.tokens.density.value)):
        for act in getattr(shell, menu).actions() \
                if hasattr(shell, menu) else ():
            act.setChecked(act.text().lower() == drawn)


def fill_recent(shell) -> None:
    """The recent files, newest first; a missing one is kept and disabled."""
    from ..adapter.tasks_bulk import recent_groups
    shell.recent_menu.clear()
    shell.recent_games_menu.clear()
    items = shell.prefs.recent_files() if shell.prefs else ()
    files, games = recent_groups(items)
    for menu, entries, callback in ((shell.recent_menu, files, shell.show_in_source),
                                     (shell.recent_games_menu, games,
                                      shell.open_game_soon)):
        for item in entries[:15]:
            act = menu.addAction(literal(item.label))
            act.setStatusTip(item.locator)
            act.setToolTip(item.locator)
            act.setEnabled(bool(item.exists))
            act.triggered.connect(lambda _=False, loc=item.locator, run=callback: run(loc))
        if not entries:
            menu.addAction("Nothing yet").setEnabled(False)


def fill_edit(shell) -> None:
    """The current document's verbs, then the ones that always apply.

    *Show in source* is a document verb on the pages that have an address to
    show, **and** the always-on entry at the foot of this menu, so it was
    listed twice in *Edit* and twice in the context menu
    (WALKTHROUGH_EXPERT §4 #9). The document's own verb wins — it is the one
    the page's button row draws — and the always-on entry stands down when it
    would only repeat it.
    """
    shell.edit_menu.clear()
    declared = {verb.label for verb in shell.verbs}
    for verb in shell.verbs:
        shell.edit_menu.addAction(action_for(verb, shell, shell.tokens))
    shell.edit_menu.addSeparator()
    node = shell.nav.selected if shell.nav else None
    # One pin, one tick (2026-10-24): this entry, the row's context
    # menu (which reuses it), the inspector's *Pin*, and the breadcrumb all
    # show ``Navigator.is_pinned`` and all change it through one route.
    pin = QAction("Pin", shell)
    pin.setCheckable(True)
    pin.setChecked(bool(shell.nav is not None and node is not None
                        and shell.nav.is_pinned(node)))
    pin.setEnabled(bool(shell.nav is not None and shell.nav.can_pin(node)))
    pin.setStatusTip("Keep this under Pinned at the top of the tree.")
    pin.triggered.connect(lambda _=False, n=node: shell.toggle_pin(n))
    shell.edit_menu.addAction(pin)
    copy = QAction("Copy address", shell)
    copy.setEnabled(node is not None and bool(node.address))
    copy.triggered.connect(lambda _=False: copy_address(shell))
    shell.edit_menu.addAction(copy)
    if "Show in source" not in declared:
        show = QAction("Show in source", shell)
        show.setEnabled(node is not None and bool(node.address))
        if node is not None:
            show.triggered.connect(
                lambda _=False, a=node.address: shell.show_in_source(a))
        shell.edit_menu.addAction(show)


def copy_address(shell, node=None) -> None:
    from PySide6.QtWidgets import QApplication                  # noqa: PLC0415
    node = node if node is not None else (shell.nav.selected if shell.nav else None)
    if node is not None and node.address:
        QApplication.clipboard().setText(node.address)
        shell.statusBar().showMessage("Address copied.", 3000)


def context_menu(shell, node, position) -> None:
    """The row's own menu: the document's verbs, then Edit's always-on four."""
    shell._open_timer.stop()
    build_context_menu(shell, node).exec(position)


def build_context_menu(shell, node) -> QMenu:
    """The menu :func:`context_menu` shows, built and not shown, so a test
    presses the very actions a right-click offers."""
    if node is not None and shell.nav is not None and \
            node.kind == nodes.PIN and shell.nav.resolve_pin(node) is None:
        # A pinned row whose game is closed: choosing it reopens the game,
        # and its menu must still be able to let it go.
        menu = QMenu(shell)
        unpin = menu.addAction("Pin")
        unpin.setCheckable(True)
        unpin.setChecked(True)
        unpin.triggered.connect(lambda _=False, n=node: shell.toggle_pin(n))
        return menu
    menu = QMenu(shell)
    menu.setToolTipsVisible(True)
    selected = shell.source.selected_nodes() if getattr(shell, "source", None) else []
    batch = selected if len(selected) > 1 and node in selected else ([node] if node else [])
    if len(batch) > 1:
        from .documents import several
        offered = several.exports(batch)
        head = menu.addAction("%s selected" % counted(len(batch), "row"))
        head.setEnabled(False)
        if not offered:
            head.setToolTip(several.NOT_FILES)
        for mode, label, rows in offered:
            action = menu.addAction(label)
            action.triggered.connect(lambda _=False, m=mode, r=rows: shell.export_selection(r, m))
        return menu
    # Looking at a menu must not select, decode or open a different file.
    # Cached document verbs already target the exact subject they were built for.
    entry = next((shell._document_cache[key] for key, route in shell._open_documents.items()
                  if route[0] is node and key in shell._document_cache), None)
    verbs = entry[1] if entry else (shell.verbs if node is getattr(shell, "_shown", None) else [])
    for verb in verbs:
        menu.addAction(action_for(verb, menu, shell.tokens))
    if verbs:
        menu.addSeparator()
    elif node is not None and node.kind == nodes.ASSET:
        menu.addAction("Open", lambda _=False, n=node: shell.select(n))
        menu.addAction("Export file as it is…", lambda _=False, n=node: shell.export_selection([n]))
        if node.family == "audio":
            menu.addAction("Export sound as WAV…", lambda _=False, n=node: shell.export_selection([n], "audio"))
    if node is not None and node.kind == nodes.GAME:
        menu.addAction("Eject game", lambda _=False, n=node: shell.close_source(n))
    if node is not None and node.kind in (nodes.CONTAINER, nodes.TRACK) and node.address:
        from ..adapter import tasks_track_scene
        offer = tasks_track_scene.offer(node.address)
        if offer.supported:
            combined = menu.addAction("Show the whole track")
            combined.setToolTip("Open this track's world with its sky, scenery, props, and gameplay files.")
            combined.triggered.connect(lambda _=False, p=node.address: shell.open_track_components(p))
    if not verbs:
        if node is not None and shell.nav is not None and shell.nav.can_pin(node):
            pin = menu.addAction("Pin")
            pin.setCheckable(True)
            pin.setChecked(shell.nav.is_pinned(node))
            pin.triggered.connect(lambda _=False, n=node: shell.toggle_pin(n))
        for act in rename_actions(shell, node, menu):
            menu.addAction(act)
        return menu
    # Context actions belong to this row even while another document is active.
    pin = menu.addAction("Pin")
    pin.setCheckable(True)
    pin.setChecked(bool(shell.nav and shell.nav.is_pinned(node)))
    pin.setEnabled(bool(shell.nav and shell.nav.can_pin(node)))
    pin.triggered.connect(lambda _=False, n=node: shell.toggle_pin(n))
    copy = menu.addAction("Copy address")
    copy.setEnabled(bool(node and node.address))
    copy.triggered.connect(lambda _=False, n=node: copy_address(shell, n))
    if "Show in source" not in {verb.label for verb in verbs}:
        show = menu.addAction("Show in source")
        show.setEnabled(bool(node and node.address))
        show.triggered.connect(lambda _=False, n=node: shell.show_in_source(n.address))
    for act in rename_actions(shell, node, menu):
        menu.addAction(act)
    return menu


def rename_actions(shell, node, parent) -> list:
    """*Rename…* and *Reset name* for a game, a disc, or a folder
    (2026-10-24): display only, kept in the Explorer's own settings, the real
    name still on the page and in the tooltip."""
    nav = shell.nav
    if nav is None or node is None or not nav.can_rename(node):
        return []
    out = []
    sep = QAction(parent)
    sep.setSeparator(True)
    out.append(sep)
    rename = QAction("Rename…", parent)
    rename.setStatusTip("Change the name this window shows. The disc and the "
                        "folder are not renamed.")
    rename.triggered.connect(lambda _=False, n=node: shell.source.rename(n))
    out.append(rename)
    if node.base_display:
        reset = QAction("Reset name", parent)
        reset.setStatusTip("Show the name SRC gives it: %s"
                           % node.base_display)
        reset.triggered.connect(lambda _=False, n=node: nav.reset_name(n))
        out.append(reset)
    return out
