"""EXPLORE surface. The node model: everything the user has, as one kind of thing.

ARCHITECTURE 1 and 2.1: *everything the user has is a node in one tree, and
selecting a node shows its document*. That sentence is a data structure, and
this module is it. A track, an audio bank, or a table is a new **kind** with a
document and inspector sections — never a new pane (JUDGE_engineer, ts 5).

A node holds four things and derives nothing:

* an **identity** (``key``) that is stable for the life of the window, so the
  tree, the navigator, Recent, and the capture harness can all name the same
  row with one string;
* a **display name first and a file name second** (BRIEF's own rule, UXRN
  D12) — both come from the adapter's ``ChildRow``;
* a **state word**, which is one of the twelve the adapter produces, or ``""``
  when nobody has looked. Presentation never fills one in: *not checked* and
  *no word yet* are different answers (PRODUCT_MODEL 5.2);
* a **children policy**: walkable (a lazy subtree), indexed (a member list),
  or leaf. Those are the backend's three container behaviors, kept apart
  because the backend keeps them apart (PRODUCT_MODEL 3, ADAPTER_NOTES 1).

Nothing here imports Qt or ``srcsdk``; a node is plain data, which is what
lets the tree model, the by-kind list, the breadcrumb, and a test share it.
"""
from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .. import surface
from ..kindnames import plain
from ..words import counted, listed

# --- kinds ------------------------------------------------------------------

GAME = "game"
CONTAINER = "container"
ASSET = "asset"
RECENT = "recent"
FAILED_SOURCE = "failed_source"
#: What a person sees in a game rather than its files (redesign 2026-10-22,
#: product model §2): a shelf lists the cars or the tracks the SDK groups, a
#: car or a track is one entity gathering its files. The grouping is
#: ``srcsdk.knowledge.entities``'s, through ``adapter.tasks_entities``.
SHELF = "shelf"
CAR = "car"
TRACK = "track"

#: The kinds another surface adds, as ``(kind, label, icon)``.
_ADDED = tuple(surface.table("NODE_KINDS"))

ADDED = frozenset(kind for kind, _label, _icon in _ADDED)

#: The entity kinds a document is registered for (ARCHITECTURE 1).
KINDS: tuple[str, ...] = (GAME, CONTAINER, ASSET, RECENT, FAILED_SOURCE,
                          SHELF, CAR, TRACK) + tuple(
                              kind for kind, _label, _icon in _ADDED)

#: The structural header of a source-pane group (Games · Files · Recent).
#: Not an entity: it has no document and cannot be selected.
GROUP = "group"

#: The rule between a game's *Cars* and *Tracks* and its own folders
#: (2026-10-24: *"a separator between the classes and the actual
#: folders of the build"*). Not an entity either: no document, never
#: selected, never expanded.
DIVIDER = "divider"

#: A row of the *Pinned* group: a second row for something pinned where it
#: lives (2026-10-24: *"I genuinely don't know where to find pinned
#: stuff"*). It has no document of its own -- selecting it selects the
#: thing it stands for (``Navigator.select``), so it is not in ``KINDS``.
PIN = "pin"

#: What each kind is called in a sentence — the one place the shell spells it.
KIND_LABEL: dict[str, str] = {
    GAME: "game",
    CONTAINER: "folder",
    ASSET: "file",
    RECENT: "recent item",
    FAILED_SOURCE: "did not open",
    GROUP: "group",
    DIVIDER: "separator",
    PIN: "pinned row",
    SHELF: "list",
    CAR: "car",
    TRACK: "track",
    **{kind: label for kind, label, _icon in _ADDED},
}

#: The icon role for each kind (``theme.icons`` owns the drawing).
KIND_ICON: dict[str, str] = {
    GAME: "game", CONTAINER: "folder", ASSET: "file", RECENT: "recent",
    FAILED_SOURCE: "failed", GROUP: "folder", SHELF: "browse", CAR: "car",
    TRACK: "track", DIVIDER: "folder", PIN: "pin",
    **{kind: icon for kind, _label, icon in _ADDED},
}

#: Kinds whose tree label a person may change for themselves
#: (2026-10-24: *"rename discs/folders (display only)"*). The name is kept in
#: the Explorer's own settings and never written to the disc or the folder.
RENAMEABLE = frozenset({GAME, CONTAINER})

# --- children policies --------------------------------------------------------

WALKABLE = "walkable"      # a subtree, fetched one level at a time
INDEXED = "indexed"        # a member list under the parent (a .TXD's members)
LEAF = "leaf"              # a document and an inspector, never a level


@dataclass
class Node:
    """One row of the one tree.

    ``data`` carries whatever the adapter returned for this row — a
    ``GameSource``, a ``ChildRow``, a ``RecentItem``, an ``AdapterError``.
    Documents read it; the tree never does.
    """

    kind: str
    key: str
    display: str
    name: str = ""
    state: str = ""
    sentence: str = ""
    locator: str = ""
    path: str = ""
    policy: str = LEAF
    detail: str = ""
    caption: str = ""
    source_key: str = ""
    #: The asset family the SDK's format description puts this file in
    #: (``core.formats.describe``'s subsystem word, through the adapter):
    #: what the tree's color mark and the legend say. ``""`` draws none.
    family: str = ""
    #: The label the row had before the person renamed it, or ``""`` when it
    #: was not renamed. The tooltip and the inspector show it as the real
    #: name; a rename is display only (``Navigator.rename``).
    base_display: str = ""
    data: Any = None
    parent: "Node | None" = None
    children: list["Node"] = field(default_factory=list)
    #: False until the children have been asked for once. A walkable node
    #: whose children are not loaded is *not* a node with no children.
    loaded: bool = False
    #: How to load them; set by the navigator, called on the UI thread only
    #: for listings the adapter measured under 50 ms (ADAPTER_NOTES 1).
    loader: Callable[["Node"], Iterable["Node"]] | None = None
    validation_detail: str = ""
    preview_context: str = ""

    # -- reading -----------------------------------------------------------
    @property
    def selectable(self) -> bool:
        return self.kind not in (GROUP, DIVIDER)

    @property
    def expandable(self) -> bool:
        return self.policy in (WALKABLE, INDEXED) or self.kind == GROUP

    @property
    def secondary_text(self) -> str:
        """The file name, when it differs from the display name (UXRN D12).
        A car's or a track's ``name`` is its code, which is no file; its page
        and the inspector say it."""
        if self.kind in (CAR, TRACK):
            return ""
        return self.name if self.name and self.name != self.display else ""

    @property
    def address(self) -> str:
        """The address this node answers to: its locator, else its path."""
        return self.locator or self.path

    def ancestors(self) -> list["Node"]:
        """Outermost first, this node last."""
        chain: list[Node] = []
        node: Node | None = self
        while node is not None:
            chain.append(node)
            node = node.parent
        chain.reverse()
        return chain

    def game(self) -> "Node | None":
        """The game this node lives under, if any."""
        for node in self.ancestors():
            if node.kind == GAME:
                return node
        return None

    def add(self, child: "Node") -> "Node":
        child.parent = self
        if not child.source_key:
            child.source_key = self.source_key
        self.children.append(child)
        return child

    def replace_children(self, children: Iterable["Node"]) -> None:
        self.children = []
        for child in children:
            self.add(child)
        self.loaded = True

    def find(self, key: str) -> "Node | None":
        """Depth-first search of what is already loaded."""
        if self.key == key:
            return self
        for child in self.children:
            got = child.find(key)
            if got is not None:
                return got
        return None

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


# --- factories ----------------------------------------------------------------
# Each factory takes one adapter value and returns a node. They are the only
# place a node is built, so a field that is never filled is visible here.

def group_node(key: str, display: str, caption: str) -> Node:
    """A source-pane group header with the one-line caption a first-time user
    reads (Concept C's graft, ARCHITECTURE 2.3)."""
    return Node(kind=GROUP, key=key, display=display, caption=caption,
                policy=WALKABLE, loaded=True)


def divider_node(game: Node, caption: str) -> Node:
    """The rule under a game's shelves, above its own folders. Its text is
    the caption the delegate draws beside the line."""
    return Node(kind=DIVIDER, key="divider:" + game.key, display=caption,
                path=game.path, policy=LEAF, loaded=True,
                source_key=game.source_key)


def pin_node(record: dict) -> Node:
    """One row of *Pinned*, from the record the navigator keeps for a pin:
    ``key`` (the pinned node's), ``display``, ``address``, ``game`` (the path
    of the game it lives in, or ``""``), ``where`` (that game's label), and
    ``kind``. It carries no locator or path of its own, so a search by
    address never lands on the copy instead of the thing."""
    return Node(kind=PIN, key="pin:" + record.get("key", ""),
                display=record.get("display", "") or record.get("key", ""),
                caption=record.get("where", ""),
                detail=KIND_LABEL.get(record.get("kind", ""), ""),
                family=record.get("family", ""),
                policy=LEAF, data=dict(record))


def game_node(source) -> Node:
    """From an ``adapter.GameSource``. The state word is the health measurement
    when one has been taken and ``""`` until then — health is a worker task,
    and its absence is not *not checked* either (ADAPTER_NOTES 4.2)."""
    health = getattr(source, "health", None)
    return Node(
        kind=GAME, key="game:" + source.key, display=source.label,
        name=os.path.basename(source.path.rstrip("\\/")) or source.path,
        state=(health.user_word or "") if health else "",
        sentence=health.sentence if health else "",
        locator=source.path, path=source.path, policy=WALKABLE,
        detail=source.identity_line, source_key=source.key, data=source)


#: The family a shelf, a car, or a track wears: the SDK's own subsystem word
#: for a car's files and for a track's (``core.formats``: *car*, *world*),
#: so the row *Cars* and the files it gathers carry one mark.
ENTITY_FAMILY = {CAR: "car", TRACK: "world"}


#: What a shelf of vehicles says after its count of cars.
APART = {"rival": "the rivals", "traffic": "the traffic"}


def vehicles_said(views) -> str:
    """*22 vehicles and the traffic*: the count is of the cars, because one
    row of the traffic can stand for a file of many vehicles."""
    kinds = {getattr(view, "kind", "") for view in views}
    apart = [said for kind, said in APART.items() if kind in kinds]
    cars = sum(getattr(view, "kind", "") not in APART for view in views)
    return listed([counted(cars, "vehicle"), *apart])


def shelf_node(game: Node, kind: str, entities, note: str,
               unnamed: str = "", others=(), titles=None) -> Node:
    """*Cars* or *Tracks* under a game: one row listing what the SDK
    groups. ``entities`` are the adapter's views; the shelf's children are
    built from them by :func:`entity_node`, already loaded, because the
    census that produced them has them all. ``note`` says where the names on
    the rows come from, and ``unnamed`` what a row that has none shows.

    ``others`` are the rivals and the traffic, each group a row of its own
    after the cars, called by ``titles``; a group of one file is that file."""
    title = "Vehicles" if kind == CAR else "Tracks"
    # The caption is the row's second line in the tree, so it stays short;
    # the note is the pages' (``sentence``), where it has room.
    short = counted(len(entities), "vehicle" if kind == CAR else "track")
    node = Node(kind=SHELF, key="shelf:%s:%s" % (game.key, kind),
                display=title, detail="%d" % len(entities),
                caption=short, sentence=note, path=game.path,
                policy=WALKABLE, family=ENTITY_FAMILY[kind],
                source_key=game.source_key, data=(kind, tuple(entities)),
                loaded=True)
    # Two early Burnout 3 prototypes call eight different cars "Car".
    called = Counter(getattr(view, "name", "") for view in entities)
    for view in entities:
        child = entity_node(view, node)
        if child.display != child.name and called[child.display] > 1:
            child.display += " · " + child.name
        child.sentence = " ".join(filter(None, (
            "" if getattr(view, "name", "") else unnamed,
            getattr(view, "note", ""))))
        node.add(child)
    for word, title in (titles or {}).items():
        held = [view for view in others if view.kind == word]
        group = node if len(held) < 2 else node.add(Node(
            kind=SHELF, key="shelf:%s:%s" % (game.key, word), display=title,
            detail="%d" % len(held), caption=counted(len(held), "vehicle"),
            path=game.path, policy=WALKABLE, family=ENTITY_FAMILY[kind],
            source_key=game.source_key, data=(word, tuple(held)),
            loaded=True))
        for view in held:
            child = entity_node(view, group)
            child.sentence = view.note
            group.add(child)
    return node


def entity_node(view, parent: Node) -> Node:
    """One car or track. The key is the SDK's scoped id, so a reverse and a
    forward track, or the same code in two builds, are never one row."""
    kind = CAR if getattr(view, "kind", "") in ("car", *APART) else TRACK
    name = getattr(view, "name", "") or ""
    code = getattr(view, "code", "")
    if kind == TRACK:
        directions = getattr(view, "directions", ())
        entity_id = "|".join(d.id for d in directions)
        detail = " and ".join(d.direction for d in directions)
    else:
        entity_id = view.id
        detail = counted(len(view.members), "file")
    return Node(kind=kind, key="entity:" + entity_id,
                display=name or code, name=code, detail=detail,
                path=parent.path, policy=LEAF, source_key=parent.source_key,
                family=ENTITY_FAMILY[kind], data=view, parent=parent)


def child_node(row, parent: Node, names: dict[str, str] | None = None) -> Node:
    """From an ``adapter.ChildRow``.

    A directory is walkable; a listed member that does not open is a leaf that
    says so (P4 — a member may be listed and still have no bytes).

    ``names`` is the game's own car names (``Session.names_for``). The adapter
    already applies them when it can; it keys them by the *listed directory*,
    so a game **folder** loses them below its top level while a disc image
    keeps them at every depth (``session.list_children``, observed
    2026-09-04). Passing the game's map here is that one line, not a second
    naming rule: the identity and the name are both the adapter's.
    """
    policy = WALKABLE if row.kind == "dir" else LEAF
    kind = CONTAINER if row.kind == "dir" else ASSET
    display = row.display or row.name
    if names and row.identity and names.get(row.identity):
        display = names[row.identity]
    return Node(
        kind=kind, key=row.locator, display=display,
        name=row.name, locator=row.locator,
        path=row.locator.split("!", 1)[0],
        policy=policy, detail=plain(row.detail), source_key=parent.source_key,
        data=row, parent=parent)


def recent_node(item) -> Node:
    """From an ``adapter.RecentItem``. A missing entry keeps its row and is
    marked, exactly as the current Explorer does (map 4.7)."""
    return Node(
        kind=RECENT, key="recent:" + item.locator, display=item.label,
        name=os.path.basename(item.locator.split("!")[-1]),
        state="" if item.exists else "failed",
        sentence="" if item.exists else
        "SRC could not find this where it was last time.",
        locator=item.locator, path=item.locator.split("!", 1)[0],
        policy=LEAF, detail=item.detail, data=item)


def loose_node(path: str) -> Node:
    """A file that belongs to no game (register RC-C20).

    ARCHITECTURE 3 says this shell reaches a file *through the game it is
    inside*, and that is right for everything the game ships. It is not a
    complete answer: a person can be handed one `.bgv`, or extract one file, or
    keep an exported picture on their desktop, and the failed-source page's
    own third verb — *Open it as a file* — existed as a gray button carrying an
    apology for exactly that case (`documents/failed_source.py`,
    WALKTHROUGH_ERROR §4).

    The node's kind is :data:`ASSET`, so it reaches the same document and the
    same ``Session.open_asset`` route as a file inside a game; what it has
    instead of a game is a **synthetic root**, the *Files* group. The key is
    prefixed so a loose node and the same file reached through a game are two
    rows and not a collision — the container chain of the second one is
    genuinely different, and CONTAINER_LOCATOR's T22 is the assertion that
    opening this one does not touch it.
    """
    address = path.replace("\\", "/")
    return Node(kind=ASSET, key="file:" + address.lower(),
                display=os.path.basename(path.rstrip("\\/")) or path,
                name=os.path.basename(path.rstrip("\\/")) or path,
                locator=path, path=path.split("!", 1)[0], policy=LEAF,
                detail=os.path.dirname(address))


def failed_source_node(path: str, error) -> Node:
    """A source that could not be opened stays in the tree as a node marked
    *failed*, with the refusal it made (Concept B's graft, ARCHITECTURE 2.1).
    Nothing disappears because it went wrong."""
    return Node(kind=FAILED_SOURCE,
                key="failed:" + path.replace("\\", "/").lower(),
                display=os.path.basename(path.rstrip("\\/")) or path,
                name=path, state="failed",
                sentence=getattr(error, "cause", str(error)),
                path=path, locator=path, policy=LEAF, data=error)
