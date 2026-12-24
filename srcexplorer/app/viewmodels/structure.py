"""EXPLORE surface. The outline as a tree, as a span table, and as one summary
a person reads.

Three arrangements of the same adapter rows (``tasks_inspect.structure_rows``,
one flattened ``StructureRow`` per outline node, carrying its parent's id):

* :class:`StructureModel` — the Advanced tree, synchronized with the hex view;
* :func:`span_rows` — the Research document's spans table, worst-understood
  first is *not* imposed here: the backend's pre-order is the file's own order
  and re-sorting it would break the correspondence with the hex column;
* :func:`made_of_rows` — *What this asset is made of*, the one summary the
  landing view shows before anything technical: the outline's parts counted by
  kind, then what the previews found.

Nothing here interprets a grade or invents a label. ``StructureRow.grade_text``
is the SDK's own wording for a provenance grade (``explorer_gui.GRADE_TEXT``),
and it travels through untouched.
"""
from __future__ import annotations

from typing import Any, Sequence

from PySide6.QtCore import QAbstractItemModel, QModelIndex, Qt

from ...words import counted

#: The tree's columns. *Part* is the node's own label, *Understanding* the
#: grade in the SDK's words — never the grade code alone, which means nothing
#: to a person reading it for the first time (UXRN D11).
COLUMNS = ("Part", "Offset", "Size", "Understanding")


def _offset_text(row) -> str:
    return "" if row.offset is None else "0x%X" % row.offset


def _size_text(row) -> str:
    return "" if row.size is None else f"{row.size:,}"


class StructureModel(QAbstractItemModel):
    """The outline as a tree over ``StructureRow`` values.

    The rows are already flat and pre-order with parent ids, so this model
    keeps two index maps built once — children per parent id, and each row's
    position among its siblings — and answers ``index``/``parent`` from them.
    A row id is the pre-order index the adapter assigned, which is the same id
    ``tasks_inspect.node_at`` resolves back to an outline node, so a selection
    here can ask the adapter for that node's metadata without the view holding
    a backend object.
    """

    def __init__(self, rows: Sequence[Any] = (), parent=None) -> None:
        super().__init__(parent)
        self._rows: list[Any] = []
        self._children: dict[int, list[int]] = {}
        self._position: dict[int, int] = {}
        self.set_rows(rows)

    # -- building ------------------------------------------------------------
    def set_rows(self, rows: Sequence[Any]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self._children = {}
        self._position = {}
        for row in self._rows:
            siblings = self._children.setdefault(row.parent, [])
            self._position[row.id] = len(siblings)
            siblings.append(row.id)
        self.endResetModel()

    @property
    def rows(self) -> list[Any]:
        return list(self._rows)

    def row_at(self, index: QModelIndex):
        """The ``StructureRow`` an index stands for, or ``None``."""
        if not index.isValid():
            return None
        rid = int(index.internalId())
        return self._rows[rid] if 0 <= rid < len(self._rows) else None

    def index_of(self, row_id: int) -> QModelIndex:
        """The index for a row id — how the hex view drives the tree."""
        if not 0 <= row_id < len(self._rows):
            return QModelIndex()
        return self.createIndex(self._position.get(row_id, 0), 0, row_id)

    def row_for_offset(self, offset: int) -> int:
        """The deepest row whose span contains ``offset``, or -1.

        The *deepest* one on purpose: an outline's root usually spans the whole
        file, so the first match is always the root and would make the sync
        useless. This walks every row and keeps the smallest containing span,
        which is the same answer ``OutlineNode.find_at`` gives — computed here
        only because the view has the rows and not the node.
        """
        best, best_size = -1, None
        for row in self._rows:
            if row.offset is None or row.size is None:
                continue
            if row.offset <= offset < row.offset + row.size:
                if best_size is None or row.size < best_size:
                    best, best_size = row.id, row.size
        return best

    # -- Qt ------------------------------------------------------------------
    def index(self, row: int, column: int, parent=QModelIndex()) -> QModelIndex:
        parent_id = int(parent.internalId()) if parent.isValid() else -1
        kids = self._children.get(parent_id, [])
        if not 0 <= row < len(kids) or column >= len(COLUMNS):
            return QModelIndex()
        return self.createIndex(row, column, kids[row])

    def parent(self, index: QModelIndex) -> QModelIndex:        # noqa: A003
        if not index.isValid():
            return QModelIndex()
        row = self._rows[int(index.internalId())]
        if row.parent < 0:
            return QModelIndex()
        grandparent = self._rows[row.parent].parent
        siblings = self._children.get(grandparent, [])
        try:
            position = siblings.index(row.parent)
        except ValueError:                                     # pragma: no cover
            position = 0
        return self.createIndex(position, 0, row.parent)

    def rowCount(self, parent=QModelIndex()) -> int:            # noqa: N802
        parent_id = int(parent.internalId()) if parent.isValid() else -1
        return len(self._children.get(parent_id, []))

    def columnCount(self, parent=QModelIndex()) -> int:         # noqa: N802
        return len(COLUMNS)

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        row = self.row_at(index)
        if row is None:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return (row.label, _offset_text(row), _size_text(row),
                    row.grade_text)[index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return row.detail or row.claim or row.grade_text
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() in (1, 2):
            return int(Qt.AlignmentFlag.AlignRight
                       | Qt.AlignmentFlag.AlignVCenter)
        return None

    def headerData(self, section, orientation,                  # noqa: N802
                   role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and \
                orientation == Qt.Orientation.Horizontal:
            return COLUMNS[section]
        return None


# ------------------------------------------------------------- flat tables --
#: The spans table's headers (Research, ARCHITECTURE 8).
SPAN_HEADERS = ("Part", "Offset", "Size", "Grade", "Understanding", "Claim")


def span_rows(rows: Sequence[Any]) -> list[tuple[str, ...]]:
    """Every outline node as one span row, in the file's own order.

    The indent is carried in the label because a flat table that drops depth
    turns a tree into a list of equals, and a span table is read next to a hex
    column where nesting is the point.
    """
    out = []
    for row in rows:
        label = ("    " * row.depth) + row.label
        out.append((label, _offset_text(row), _size_text(row), row.grade,
                    row.grade_text, row.claim or row.detail or ""))
    return out


#: ``core.outline``'s node kinds, in the words a person reads. The tokens are
#: the SDK's (``outline.CONTAINER``, ``LEAF``, …) and mean something precise to
#: a codec; *leaf* is not a word anybody says about a car, so this table is
#: presentation and nothing else — an unmapped token is printed as it is,
#: never invented into a nicer one.
KIND_WORD = {
    "container": "groups", "leaf": "parts", "dir": "folders", "file": "files",
    "mesh": "meshes", "texture": "textures", "audio": "sounds",
    "raw": "raw regions",
}


def sounds_text(previews) -> str:
    """*9*, or *9, and 7 of them can be played*."""
    held, playable = previews.audio_tracks, previews.audio_playable
    return str(held) if playable == held else \
        "%d, and %s can be played" % (held, "%d of them" % playable
                                      if playable else "none of them")


def made_of_rows(rows: Sequence[Any], previews: Any) -> list[tuple[str, str]]:
    """*What this asset is made of*: the parts, then what the previews found.

    Two sources, kept apart in the wording because they answer two questions.
    The outline says what the **file** holds and how much of it each part is;
    the previews say what the **codec produced** from it. Both are counts the
    adapter measured — nothing here is rounded, estimated, or inferred.

    A file whose outline is a single root contributes nothing from the first
    source: *one part, the whole file* is not information, and the previews
    below already answer the question that was asked.
    """
    out: list[tuple[str, str]] = []
    kinds: dict[str, list[int]] = {}
    if len(rows) > 1:
        for row in rows:
            if row.parent < 0:
                continue            # the root is the file itself, not a part
            bucket = kinds.setdefault(row.kind or "leaf", [0, 0])
            bucket[0] += 1
            bucket[1] += int(row.size or 0)
    for kind, (count, size) in sorted(kinds.items(),
                                      key=lambda kv: (-kv[1][0], kv[0])):
        out.append((KIND_WORD.get(kind, kind.replace("_", " ")),
                    # The bytes of a group are those of its parts again.
                    "%d · %s bytes" % (count, f"{size:,}")
                    if size and kind != "container" else str(count)))
    if previews is not None:
        if previews.scene_meshes:
            out.append(("model", "%s · %s · %s"
                        % (counted(previews.scene_meshes, "mesh",
                                   "meshes"),
                           counted(previews.scene_vertices, "vertex",
                                   "vertices"),
                           counted(previews.scene_triangles, "triangle"))))
        if previews.image_tracks:
            sizes = ", ".join("%s %d×%d" % (label, w, h)
                              for label, w, h in previews.images[:3])
            more = (" and %d more" % (previews.image_tracks - 3)
                    if previews.image_tracks > 3 else "")
            out.append(("textures", "%d — %s%s"
                        % (previews.image_tracks, sizes, more)))
        if previews.audio_tracks:
            out.append(("sounds", sounds_text(previews)))
        if previews.video_tracks:
            out.append(("video",
                        counted(previews.video_tracks, "track")))
        if previews.extents:
            out.append(("extents",
                        counted(previews.extents, "bounding box", "bounding boxes")))
    return out
