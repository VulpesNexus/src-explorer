"""EXPLORE surface. The Navigator: what is selected, what the document shows, and how you got
there.

ARCHITECTURE 3 is four rules, and this module is their one implementation:

* **Selection drives.** A single click opens a node's document in the one
  document slot; double-click and Enter open it too, at once rather than
  after the arrow-key debounce. The previous document is replaced, never
  stacked. *(Until 2026-10-24 double-click and Enter pinned the document,
  and a pinned document ignored every later click, so a file a person
  clicked was opened in the background and not shown -- the report "it
  readies it, then opens it". A pin is now a row kept under* Pinned *at the
  top of the tree, one state shared by the context menu, Edit, the
  inspector's checkbox, and the breadcrumb; it never holds the document.)*
* **The chain persists.** Opening a child never destroys its parent: the
  breadcrumb is the node's own ancestors, with human names and a sibling
  dropdown per level, and *Show in source* walks back from any address.
* **Three container behaviors.** Walkable → a lazy subtree; indexed → a
  member list; leaf → a document, never a level. The policy comes from the
  adapter's row, never from a file extension.
* **The groups are open-ended.** *Games*, *Files*, and *Recent* are this
  window's; a subclass may add one (``addon.Addon.navigator``).

The navigator owns nodes and nothing visual. It never composes a sentence and
never decides a state word: health, readiness, identity, and validation all
arrive from the adapter.
"""
from __future__ import annotations

import os
from typing import Callable, Sequence

from PySide6.QtCore import QObject, Signal

from ..kindnames import plain
from . import nodes
from .nodes import CONTAINER, GAME, RECENT, Node
from .widgets.breadcrumb import Crumb, CrumbEntry

#: The one-line caption under each group header (Concept C's graft). Kept
#: short on purpose: it has to fit a 260-px pane on one line, and a caption
#: that has to be cut is worse than a shorter caption (UXRN D19).
GAMES_CAPTION = "Discs and folders"
FILES_CAPTION = "Opened on their own"
RECENT_CAPTION = "Newest first"
PINNED_CAPTION = "Right-click a row to unpin it."
#: The rule under a game's *Cars* and *Tracks*: what is below it is the
#: build's own folders, as they are on the disc.
FOLDERS_CAPTION = "Folders on the disc"


class Navigator(QObject):
    """Selection, preview versus pin, the chain, and Recent."""

    #: The tree's shape changed (a game opened, a group was filled).
    rootsChanged = Signal()
    #: One node's row changed (a state word arrived, names landed).
    nodeUpdated = Signal(object)
    #: The selection moved: (node or None).
    selectionChanged = Signal(object)
    #: What the document slot must show: (node or None, pinned).
    documentChanged = Signal(object, bool)
    #: A source refused to open: (Node of kind failed_source).
    sourceFailed = Signal(object)
    #: Something was pinned or unpinned. Every control that shows the pin
    #: state redraws from :meth:`is_pinned` on this, so the context menu,
    #: Edit, the inspector's *Pin*, and the breadcrumb cannot disagree.
    pinsChanged = Signal()
    #: A *Pinned* row was chosen whose thing is not in the tree (its game is
    #: closed): (the record). The shell opens the game and asks again.
    pinUnresolved = Signal(object)

    def __init__(self, session, bridge, prefs, parent: QObject | None = None
                 ) -> None:
        super().__init__(parent)
        self.session = session
        self.bridge = bridge
        self.prefs = prefs
        self.games = nodes.group_node("games", "Games", GAMES_CAPTION)
        #: The synthetic root a file that belongs to no game lives under
        #: (register RC-C20). It is a group like the other three: a row in the
        #: one tree, with a caption, so a loose file has a place in the
        #: architecture rather than an exception in it.
        self.files = nodes.group_node("files", "Files", FILES_CAPTION)
        self.recent = nodes.group_node("recent", "Recent", RECENT_CAPTION)
        #: *Pinned*: one row per pin, and in the tree only while there is
        #: one, at the top, where the person who pinned something looks for
        #: it. The rows are copies (:func:`nodes.pin_node`); the thing stays
        #: where it lives.
        self.pinned_group = nodes.group_node("pinned", "Pinned",
                                             PINNED_CAPTION)
        self.roots: list[Node] = self._groups()
        self.selected: Node | None = None
        #: **Retired 2026-10-24, kept ``None``.** This was the held
        #: document; nothing holds the document any more (the module
        #: docstring), and a reader that still asks gets the honest answer.
        self.pinned: Node | None = None
        #: ``{node key: label}`` the person chose (display only).
        self.labels: dict[str, str] = {}
        self._load_tree_memory()

    def _groups(self) -> list[Node]:
        """The groups under *Pinned*, in the order the tree shows them."""
        return [self.games, self.files, self.recent]

    # -- lookup ------------------------------------------------------------
    def node_for(self, key: str) -> Node | None:
        """A node by its key, or by the address it answers to."""
        for root in self.roots:
            got = root.find(key)
            if got is not None:
                return got
        return self.find_by_address(key)

    def find_by_address(self, address: str) -> Node | None:
        want = (address or "").replace("\\", "/").lower()
        if not want:
            return None
        for root in self.roots:
            for node in root.walk():
                if node.address.replace("\\", "/").lower() == want:
                    return node
        return None

    def game_nodes(self) -> list[Node]:
        return list(self.games.children)

    # -- opening a source ---------------------------------------------------
    def open_game(self, path: str, behind: bool = False) -> Node:
        """Open a disc image or a game folder.

        ``open_source`` is cheap by construction — an image is identified
        through the boot executable read out of it, never by hashing the
        pressing (0.004–0.010 s measured) — so it runs here on the UI thread.
        Health and the game's own car names are measurements and go to the
        source's own worker lane.

        A refusal does not vanish: it becomes a node marked *failed* carrying
        the backend's sentence (ARCHITECTURE 2.1).

        ``behind``: nobody asked for it just now, so it changes nothing a
        person looks at (``Session.open_source``).
        """
        wanted = os.path.normcase(os.path.abspath(path))
        for existing in self.game_nodes():
            if existing.kind == nodes.GAME and os.path.normcase(os.path.abspath(existing.path)) == wanted:
                return existing
        from .. import adapter                                # noqa: PLC0415
        try:
            source = self.session.open_source(path, behind)
        except adapter.AdapterError as err:
            node = nodes.failed_source_node(path, err)
            self._replace_child(self.games, node)
            self.rootsChanged.emit()
            if not behind:
                self.sourceFailed.emit(node)
            return node
        node = nodes.game_node(source)
        node.loader = self._children_of
        self._replace_child(self.games, node)
        self._disambiguate_games()
        self.rootsChanged.emit()
        self._measure_source(node, source)
        return node

    def _disambiguate_games(self) -> None:
        """Tell two roots with the same title apart, and only then.

        The retail folder and the retail image are both *Burnout 3*, and the
        tree drew them as two identical rows (`06`, `07`, `08`; INDEX 4.3). A
        source that is the only one of its title stays quiet, which is the
        rule for a clean source (BRIEF 85).
        """
        seen: dict[str, list] = {}
        for child in self.games.children:
            base = getattr(child.data, "label", "") if child.kind == \
                nodes.GAME else ""
            seen.setdefault((base or child.display).strip().lower(),
                            []).append(child)
        for rows in seen.values():
            games = [c for c in rows if c.kind == nodes.GAME]
            labels = self._distinct_labels(games) if len(rows) > 1 else {}
            for child in games:
                self._set_display(child, labels.get(id(child)) or getattr(
                    child.data, "label", "") or child.display)

    #: The facts that tell two builds of one title apart, in the order a
    #: label adds them (2026-10-24: *"it can get difficult to parse if
    #: you have multiple builds of the same game and need to hover to get the
    #: details"*). All of them are the backend's own words for the build
    #: (``GameSource.build``), the ones the inspector's *Build* row prints.
    DISAMBIGUATE = ("platform_label", "region_label", "build_type",
                    "identifier")

    def _distinct_labels(self, games: list[Node]) -> dict[int, str]:
        """``{id(node): label}`` for rows that share a title: the title, then
        the first fact that differs, and one more only between those it leaves
        alike (2026-12-23; every differing fact used to be added, and two
        copies of one disc were the same long line).

        Platform, region, build type, and serial first; then *disc image* or
        *game folder* (the same build opened both ways); then the last part of
        the path that differs. The whole path is in the tooltip and in the
        inspector."""
        def build(name):
            return lambda g: str(getattr(
                getattr(g.data, "build", None), name, "") or "")

        def path_part(back):
            def part(g):
                parts = os.path.normpath(g.path).split(os.sep)
                return parts[-back] if back <= len(parts) else ""
            return part
        facts = [build(name) for name in self.DISAMBIGUATE]
        facts.append(lambda g: "disc image" if getattr(g.data, "kind", "")
                     == "disc" else "game folder")
        facts += [path_part(back + 1) for back in range(max(
            os.path.normpath(g.path).count(os.sep) + 1 for g in games)
            if games else 0)]
        said: dict[int, list[str]] = {
            id(g): [getattr(g.data, "label", "") or g.display] for g in games}

        def split(rows, facts) -> None:
            for at, fact in enumerate(facts):
                apart: dict[str, list[Node]] = {}
                for g in rows:
                    apart.setdefault(fact(g).lower(), []).append(g)
                if len(apart) > 1:
                    for g in rows:
                        if fact(g):
                            said[id(g)].append(fact(g))
                    for alike in apart.values():
                        split(alike, facts[at + 1:])
                    return
        split(games, facts)
        return {key: " · ".join(parts) for key, parts in said.items()}

    # -- names a person chose (display only) ---------------------------------
    def _set_display(self, node: Node, default: str) -> None:
        """Give ``node`` its default label, or the person's when they chose
        one. ``base_display`` keeps the default for the tooltip and *Reset
        name*; it is ``""`` when the row was not renamed."""
        chosen = self.labels.get(node.key, "")
        if chosen and chosen != default:
            node.display = chosen
            node.base_display = default
        else:
            node.display = default
            node.base_display = ""

    def original_display(self, node: Node) -> str:
        """What the row is called when nobody renamed it."""
        return node.base_display or node.display

    def can_rename(self, node: Node | None) -> bool:
        return node is not None and node.kind in nodes.RENAMEABLE

    def rename(self, node: Node, label: str) -> bool:
        """Show ``label`` for this game, disc, or folder from now on.

        **Display only** (2026-10-24): the name is kept in the
        Explorer's own settings under the row's key and nothing on the disc
        or in the folder changes. The page and the tooltip keep the real
        name. An empty label, or the real name itself, is *Reset name*.
        Returns whether anything changed."""
        if not self.can_rename(node):
            return False
        default = self.original_display(node)
        label = " ".join((label or "").split())
        if not label or label == default:
            if node.key not in self.labels:
                return False
            self.labels.pop(node.key, None)
        else:
            if self.labels.get(node.key) == label:
                return False
            self.labels[node.key] = label
        self._set_display(node, default)
        self._save("labels")
        # A pinned copy of this row says what the row says.
        copies = [p for p in self.pinned_group.children
                  if (p.data or {}).get("key") == node.key]
        for copy in copies:
            copy.display = node.display
            copy.data["display"] = node.display
        if copies:
            self._save("pins")
            self.rootsChanged.emit()
        self.nodeUpdated.emit(node)
        return True

    def reset_name(self, node: Node) -> bool:
        return self.rename(node, "")

    def _measure_source(self, node: Node, source) -> None:
        """Health and display names, on the source's lane."""
        def health_done(updated) -> None:
            node.data = updated
            self._disambiguate_games()
            if updated.health is not None:
                node.state = updated.health.user_word or ""
                node.sentence = updated.health.sentence
            self.nodeUpdated.emit(node)

        task = self.session.check_health(source, on_done=health_done)
        if task is None and source.kind == "disc":
            # An image answers nothing: the check lists a directory
            # (ADAPTER_NOTES 10.7). That is not a verdict, and the shell must
            # not draw one — the game document prints the adapter's sentence.
            node.state = ""
        self.session.display_names(
            source, on_done=lambda _names: self._names_arrived(node))

    def _names_arrived(self, node: Node) -> None:
        """The game's own car names landed (0.65 s measured). Rows built
        before that carry file names; re-label the loaded ones in place so a
        row never changes identity, only its display name."""
        source = node.data
        root = source.path if getattr(source, "kind", "") == "folder" \
            else source.path
        names = self.session.names_for(root)
        if not names:
            return
        for child in node.walk():
            row = child.data
            identity = getattr(row, "identity", "")
            if identity and names.get(identity):
                child.display = names[identity]
        self.nodeUpdated.emit(node)

    def close_game(self, node: Node) -> None:
        """Take the game out of the tree -- and out of the session with it.

        **Closing the game closes what was open inside it.** The row went
        away, the selection let go, and the session went on holding every
        asset that had been opened under that game: a phase-1 open or an
        enrichment still in flight for one of them landed afterwards and
        published a view of a file inside a game that is no longer in the
        window (revalidation D-1, navigation.py:246 -- ``session.close`` had
        exactly one caller in the whole app, and it was the *file* route).

        ``Session.close`` is what bumps the session's generation, so this loop
        is also what makes the in-flight work refusable: the drain asks
        ``Session._accepts`` before it calls a task's ``on_done``, and after
        this the epoch those tasks were stamped in is gone.

        Addresses are compared by prefix over the game's own path, normalized
        the way the session normalizes a source key, because an address inside
        an image is ``<image>!<inner path>`` and one inside a folder is a
        child path. A loose file opened from disk matches neither, which is
        the point -- it is not part of this game and closing the game must
        leave it alone (the T22 rule, ``test_container_chain_qt``).
        """
        if node in self.games.children:
            self.games.children.remove(node)
        for locator in self._opened_under(node):
            self.session.close(locator)
        if self.selected is not None and self.selected.game() is node:
            self.select(None)
        self.rootsChanged.emit()

    def _opened_under(self, node: Node) -> list[str]:
        """Every locator this session has open that belongs to ``node``."""
        root = (getattr(node, "path", "") or "").replace("\\", "/").lower()
        if not root:
            return []
        found = []
        for locator in self.session.opened():
            here = str(locator).replace("\\", "/").lower()
            if here == root or here.startswith(root + "!") \
                    or here.startswith(root.rstrip("/") + "/"):
                found.append(locator)
        return found

    # -- children -----------------------------------------------------------
    def load_children(self, node: Node) -> list[Node]:
        """One level, computed and *not* attached.

        The tree model attaches them itself between ``beginInsertRows`` and
        ``endInsertRows``; anything else would report a row count Qt has not
        been told about. Listing a level is 1–3 ms measured (a disc directory,
        a folder, 221 ``.TXD`` members), which is why it is allowed on the UI
        thread; the subtree below it is not touched.
        """
        if node.loaded:
            return node.children
        loader = node.loader or self._children_of
        try:
            return list(loader(node))
        except Exception:                                    # noqa: BLE001
            return []

    def children_of(self, node: Node) -> list[Node]:
        """One level, loaded on demand and attached to the node."""
        if not node.loaded:
            node.replace_children(self.load_children(node))
        return node.children

    def _children_of(self, node: Node) -> list[Node]:
        """The adapter's listing for one node, as nodes."""
        if node.kind == GAME:
            rows = self.session.list_children(node.data, "/")
        elif node.kind == CONTAINER:
            # Always list *through the game*, with the address inside it —
            # never the subfolder as its own root. The adapter derives a car's
            # identity (``MSCLCAR1``) and its display name from the path
            # relative to the root it was given, so listing a folder as its own
            # root silently loses both below the top level (observed).
            row = node.data
            internal = getattr(row, "internal_path", "") or "/"
            game = node.game()
            if game is not None:
                host = game.path
            elif "!" in node.locator:
                host, internal = node.locator.split("!", 1)[0], internal
            else:
                host, internal = node.path, "/"
            rows = self.session.list_children(host, internal)
        else:
            return []
        names = self._names_for(node)
        children = [nodes.child_node(row, node, names) for row in rows]
        self._dress(children)
        if node.kind == GAME:
            shelves = self._shelves_for(node)
            if shelves and children:
                # 2026-10-24: *"a separator between the classes
                # and the actual folders of the build"*. A row of its own,
                # so the rule and its words are in the tree's model and a
                # test reads them as the delegate draws them.
                divider = nodes.divider_node(node, FOLDERS_CAPTION)
                divider.parent = node
                shelves.append(divider)
            children = shelves + children
        return children

    def _dress(self, children: list[Node]) -> None:
        """The two things a listed row gets after it is built: the family
        its color mark shows (the SDK's word, through the adapter), and the
        name the person gave it, if any."""
        from ..adapter import listing                        # noqa: PLC0415
        for child in children:
            if child.kind == nodes.ASSET:
                row = child.data
                child.family = listing.format_family(
                    getattr(row, "internal_path", "") or child.name)
                measured = self.session.view(child.address)
                if getattr(measured, "content_family", ""):
                    # Another game's file stays one, whatever it holds.
                    if child.family != "foreign":
                        child.family = measured.content_family
                    child.detail = plain(measured.kind_label)
            elif child.kind == nodes.CONTAINER:
                # A folder wears a mark only when the whole of it is another
                # game's data (`knowledge.foreigngames`, census-derived);
                # every other folder answers "" and stays unmarked.
                row = child.data
                child.family = listing.format_family(
                    getattr(row, "internal_path", "") or child.name,
                    is_dir=True)
            if child.kind in nodes.RENAMEABLE:
                self._set_display(child, child.display)

    def _shelves_for(self, game: Node) -> list[Node]:
        """*Cars* and *Tracks* above the game's files (redesign 2026-10-22).

        The SDK groups them (``knowledge.entities``) from the names of the
        files; nothing is decoded, so this stays on the UI thread like the
        other one-level listings here (``Session.read_ahead`` has usually
        asked already). A folder that holds no game gets no shelves, and its
        files are listed as before.
        """
        if not game.path:
            return []
        try:
            from ..adapter import tasks_entities             # noqa: PLC0415
            found = tasks_entities.game_entities(game.path)
        except Exception:                                    # noqa: BLE001
            return []
        out = []
        if found.cars or found.others:
            out.append(nodes.shelf_node(game, nodes.CAR, found.cars,
                                        found.note("car"),
                                        found.unnamed("car"), found.others,
                                        tasks_entities.OTHERS))
        if found.tracks:
            out.append(nodes.shelf_node(game, nodes.TRACK, found.tracks,
                                        found.note("track"),
                                        found.unnamed("track")))
        for shelf in out:
            shelf.parent = game
        return out

    # -- a file that turns out to be a level (P3, P4) ------------------------
    def note_members(self, node: Node, view) -> bool:
        """A file whose codec declares openable members becomes a level.

        ``INDEXED`` was defined in :mod:`nodes` and written by nothing
        (measured; debt row GE-024), so a ``.TXD`` opened out of a disc drew
        its 221 members in the document and had no expander in the tree — and
        CONTAINER_LOCATOR §3.7.1's T20 walk, *ISO → a container inside it → a
        member of that*, had no third level to reach in this shell at all.

        The two questions are the backend's and are kept apart, because the
        backend keeps them apart (PRODUCT_MODEL 3): ``is_parent_context`` is
        P3/P4 — *this file declares members and they have bytes* — and
        ``member_tree`` is P2 — *the members form a tree*. A tree is walkable;
        a flat list is indexed. Neither is inferred from an extension.

        Returns whether the node changed, so the caller can tell the tree.
        """
        if node is None or node.kind != nodes.ASSET or view is None:
            return False
        if not getattr(view, "is_parent_context", False):
            return False
        policy = nodes.WALKABLE if getattr(view, "member_tree", False) \
            else nodes.INDEXED
        if node.policy == policy:
            return False
        node.policy = policy
        node.loader = self._members_of
        node.loaded = False
        return True

    def _members_of(self, node: Node) -> list[Node]:
        """The members of one container file, as nodes.

        ``list_children`` on the file's own locator is the adapter's answer
        (1–3 ms for a 221-member ``.TXD``, measured), and ``child_node`` turns
        a row into a node exactly as it does for a directory listing — a
        member is a row with ``kind == "member"``, so it lands as a leaf
        asset with the locator the backend composed.
        """
        rows = self.session.list_children(node.locator)
        return [nodes.child_node(row, node) for row in rows]

    def _names_for(self, node: Node) -> dict[str, str]:
        """The game's own car names, as the adapter read them."""
        game = node if node.kind == GAME else node.game()
        if game is None:
            return {}
        return self.session.names_for(getattr(game.data, "path", "") or "")

    # -- a file that belongs to no game (RC-C20) -----------------------------
    def open_file(self, path: str, select: bool = True) -> Node | None:
        """Put one loose file under *Files* and select it.

        **The route is ``Session.open_asset`` already** — the register's own
        words. Nothing new opens anything: the node's kind is ``asset``, so the
        shell's ordinary selection path runs phase 1 on the source's lane and
        the ordinary asset document is built. What this adds is the *place*
        such a file lives in the one tree.

        It refuses a path that is not a file rather than making a row that
        cannot open: a directory chosen here is a game or a container, and
        both have their own verbs.

        A loose open is deliberately **not** a container level. CONTAINER_
        LOCATOR §3.7.1's T22 — *open an ISO, then a loose file from disk; the
        ISO is unchanged* — is a regression this shell can only fail once it
        has a loose-file route at all, which is why the walk and this group
        land together (register RC-R2).
        """
        if not path or not os.path.isfile(path.split("!", 1)[0]):
            return None
        from ..adapter import listing                        # noqa: PLC0415
        node = nodes.loose_node(path)
        node.family = listing.format_family(path)
        before = next((n for n in self.files.children if n.key == node.key),
                      None)
        if before is not None:
            # The row keeps what SRC found out about the file: opening it a
            # second time reads nothing again, so nothing else would say it.
            node.state, node.family = before.state, before.family
            node.detail = before.detail
            node.validation_detail = before.validation_detail
        self._replace_child(self.files, node)
        self.files.loaded = True
        self.rootsChanged.emit()
        if select:
            self.pinned = None
            self.select(node)
        return node

    def loose_nodes(self) -> list[Node]:
        return list(self.files.children)

    def forget_file(self, node: Node) -> None:
        """Take one row out of *Files*. Closing a loose file is the only way
        a row leaves this group; nothing prunes it behind a person's back."""
        if node in self.files.children:
            self.files.children.remove(node)
            if self.selected is node:
                self.select(None)
            self.rootsChanged.emit()

    # -- Recent -------------------------------------------------------------
    def refresh_recent(self) -> None:
        """``core.settings`` recent files, newest first; a missing entry keeps
        its row and is marked (map 4.7)."""
        items = self.prefs.recent_files()
        self.recent.replace_children(nodes.recent_node(i) for i in items)
        self.rootsChanged.emit()

    # -- selection ----------------------------------------------------------
    def select(self, node: Node | None, pin: bool = False) -> None:
        """Show ``node``: the document slot and the inspector both follow.

        ``pin`` is accepted and has no effect on the document any more: the
        document always follows the selection (module docstring). Callers
        that passed it meant *show this page now*, which is what every
        selection does. A *Pinned* row selects the thing it stands for; when
        that thing is not in the tree, ``pinUnresolved`` asks the shell to
        open its game.
        """
        if node is not None and node.kind == nodes.PIN:
            target = self.resolve_pin(node)
            if target is None:
                self.pinUnresolved.emit(dict(node.data or {}))
                return
            node = target
        if node is not None and not node.selectable:
            return
        self.selected = node
        self.selectionChanged.emit(node)
        self.documentChanged.emit(node, False)

    # -- pins (2026-10-24) --------------------------------------------------
    @property
    def pins(self) -> list[Node]:
        """The *Pinned* rows, in the order they were pinned."""
        return list(self.pinned_group.children)

    def _pin_key(self, node: Node | None) -> str:
        if node is None:
            return ""
        if node.kind == nodes.PIN:
            return (node.data or {}).get("key", "")
        return node.key

    def can_pin(self, node: Node | None) -> bool:
        return node is not None and node.selectable and \
            node.kind not in (nodes.RECENT,)

    def is_pinned(self, node: Node | None) -> bool:
        key = self._pin_key(node)
        return bool(key) and any((p.data or {}).get("key") == key
                                 for p in self.pinned_group.children)

    def pin(self, node: Node | None = None) -> bool:
        """Keep ``node`` (the selection when omitted) under *Pinned*."""
        node = node or self.selected
        if node is None or node.kind == nodes.PIN or \
                not self.can_pin(node) or self.is_pinned(node):
            return False
        game = node.game()
        record = {"key": node.key, "display": node.display,
                  "address": node.address, "kind": node.kind,
                  "family": node.family,
                  "game": game.path if game is not None else "",
                  "where": game.display if game is not None
                  and game is not node else ""}
        row = nodes.pin_node(record)
        self.pinned_group.add(row)
        self.pinned_group.loaded = True
        self._pins_changed()
        return True

    def unpin(self, node: Node | None = None) -> bool:
        """Take ``node`` (or the selection) out of *Pinned*."""
        key = self._pin_key(node or self.selected)
        rows = [p for p in self.pinned_group.children
                if (p.data or {}).get("key") == key]
        if not key or not rows:
            return False
        for row in rows:
            self.pinned_group.children.remove(row)
        self._pins_changed()
        return True

    def toggle_pin(self, node: Node | None = None) -> bool:
        """Pin or unpin; returns whether the row is pinned afterwards."""
        node = node or self.selected
        if self.is_pinned(node):
            self.unpin(node)
            return False
        return self.pin(node)

    def resolve_pin(self, row: Node) -> Node | None:
        """The live node a *Pinned* row stands for, or ``None`` when it is
        not in the tree now (its game was closed, or this is a new session).
        By key first -- the identity that does not move -- then by address,
        never landing on another *Pinned* row or a *Recent* one."""
        record = row.data or {}
        key = record.get("key", "")
        for root in self.roots:
            if root is self.pinned_group:
                continue
            got = root.find(key) if key else None
            if got is not None:
                return got
        address = record.get("address", "")
        if address and record.get("kind") not in (nodes.CAR, nodes.TRACK,
                                                  nodes.SHELF):
            got = self.find_by_address(address)
            if got is not None and got.kind not in (nodes.RECENT, nodes.PIN):
                return got
        return None

    def _pins_changed(self) -> None:
        """Show or hide *Pinned*, store the list, and tell every control."""
        present = self.pinned_group in self.roots
        # A new list, never the old one changed in place: the tree model
        # holds the old list until its reset, and the pane reads which rows
        # are expanded through it first. Inserting in place shifted every
        # row by one under it and collapsed the open game (first grab).
        if self.pinned_group.children and not present:
            self.roots = [self.pinned_group] + self.roots
        elif not self.pinned_group.children and present:
            self.roots = [r for r in self.roots if r is not self.pinned_group]
        self._save("pins")
        self.rootsChanged.emit()
        self.pinsChanged.emit()

    # -- the tree's memory ---------------------------------------------------
    def _load_tree_memory(self) -> None:
        from ..adapter import prefs as prefs_mod             # noqa: PLC0415
        if self.prefs is None:
            return
        try:
            labels = self.prefs.get(prefs_mod.TREE_LABELS_KEY, {}) or {}
            pins = self.prefs.get(prefs_mod.TREE_PINS_KEY, []) or []
        except Exception:                                    # noqa: BLE001
            return
        if isinstance(labels, dict):
            self.labels = {str(k): str(v) for k, v in labels.items()
                           if str(v).strip()}
        if isinstance(pins, list):
            for record in pins:
                if isinstance(record, dict) and record.get("key"):
                    self.pinned_group.add(nodes.pin_node(record))
        if self.pinned_group.children:
            self.pinned_group.loaded = True
            self.roots.insert(0, self.pinned_group)

    def _save(self, what: str) -> None:
        """Write one half of the tree's memory through ``Preferences.update``
        (never the file directly: two Explorers share it, RC-P9)."""
        from ..adapter import prefs as prefs_mod             # noqa: PLC0415
        if self.prefs is None:
            return
        if what == "labels":
            value = {prefs_mod.TREE_LABELS_KEY: dict(self.labels)}
        else:
            value = {prefs_mod.TREE_PINS_KEY: [
                dict(p.data or {}) for p in self.pinned_group.children]}
        try:
            self.prefs.update(value)
        except Exception:                                    # noqa: BLE001
            pass

    # -- the chain ----------------------------------------------------------
    def crumbs_for(self, node: Node | None) -> list[Crumb]:
        """Game › Container › Child › Nested child, human names, siblings.

        The chain is the node's own ancestry, which is the same chain the
        adapter keeps for an opened asset (``Session.source_chain``) — the
        tree and the backend agree because both are built from the locator's
        segments.
        """
        if node is None:
            return []
        chain = [n for n in node.ancestors() if n.kind != nodes.GROUP]
        out: list[Crumb] = []
        for level in chain:
            out.append(Crumb(level.display, level.key,
                             tooltip=level.address,
                             siblings=self._siblings_for(level)))
        return out

    def _siblings_for(self, node: Node
                      ) -> Callable[[], Sequence] | None:
        parent = node.parent
        if parent is None or parent.kind == nodes.GROUP:
            return (lambda n=node: self._crumb_entries(n)) if node.expandable else None

        def rows() -> list[CrumbEntry]:
            return self._crumb_entries(parent)
        return rows

    def _crumb_entries(self, parent: Node) -> list[CrumbEntry]:
        """One existing navigation level; descendants stay unopened."""
        return [CrumbEntry(child.display, child.key,
                           (lambda n=child: self._crumb_entries(n))
                           if child.expandable else None)
                for child in self.children_of(parent) if child.selectable]

    # -- show in source ------------------------------------------------------
    def show_in_source(self, address: str) -> Node | None:
        """Reveal an address in the tree, loading only the levels it needs.

        Every document carries this verb (ARCHITECTURE 1): a person who
        reached a file through Recent or a search must be able to see where it
        lives without opening its game again.
        """
        got = self.find_by_address(address)
        if got is not None and got.kind != RECENT:
            return got
        host = address.split("!", 1)[0]
        game = self._game_for(host)
        if game is None:
            return got
        node = game
        for step in self._steps_to(game, address):
            node = self._descend(node, step)
            if node is None:
                return got
        return node

    def entity_for(self, game_path: str, kind: str, code: str) -> Node | None:
        """The car or track ``code`` of the open game at ``game_path``, or
        ``None`` when that game is not open or has no shelf for it. How a
        project's page goes back to the thing it was made from."""
        game = self._game_for(game_path) if game_path else None
        # Only a level the tree already holds: attaching one here, outside
        # the tree model's insert calls, would report rows Qt was not told
        # about (``load_children``). The caller falls back to the file.
        if game is None or not game.loaded:
            return None
        for shelf in game.children:
            if shelf.kind != nodes.SHELF:
                continue
            for child in shelf.children:
                if child.kind == kind and child.name.upper() == code.upper():
                    return child
        return None

    def _game_for(self, host: str) -> Node | None:
        want = host.replace("\\", "/").lower()
        best: Node | None = None
        for game in self.games.children:
            root = game.path.replace("\\", "/").lower()
            if want == root or want.startswith(root.rstrip("/") + "/"):
                if best is None or len(game.path) > len(best.path):
                    best = game
        return best

    def _steps_to(self, game: Node, address: str) -> list[str]:
        """The path segments between a game and an address."""
        host, _sep, inner = address.partition("!")
        if inner:
            return [p for p in inner.split("!")[0].split("/") if p]
        rel = os.path.relpath(host, game.path).replace("\\", "/")
        if rel.startswith(".."):
            return []
        return [p for p in rel.split("/") if p and p != "."]

    def _descend(self, node: Node, name: str) -> Node | None:
        for child in self.children_of(node):
            if child.name.lower() == name.lower():
                return child
        return None

    # -- helpers -------------------------------------------------------------
    @staticmethod
    def _replace_child(parent: Node, node: Node) -> None:
        """Add a child, replacing one with the same key so opening the same
        game twice is one row, not two."""
        for i, existing in enumerate(parent.children):
            if existing.key == node.key:
                node.parent = parent
                node.source_key = node.source_key or parent.source_key
                parent.children[i] = node
                return
        parent.add(node)
        parent.loaded = True
