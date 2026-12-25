"""EXPLORE surface. Decoded outline fields as a bounded, Qt-free record
viewport.

This is a projection of the codec's decoded values, never a heuristic string
scan or a writer. Localization keys, placeholders, offsets and unknown field
names are retained exactly as their owner reports them.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RecordRow:
    path: str
    field: str
    value: str
    offset: int | None
    grade: str


@dataclass(frozen=True)
class RecordView:
    rows: tuple[RecordRow, ...]
    truncated: bool = False
    reason: str = ""


#: What a structure says of a part of the file and not of a value in it.
SPANS = frozenset(("", "read", "carried"))


def records(asset, *, limit: int = 50000) -> RecordView:
    """Return at most ``limit`` decoded fields without reopening the source.

    A raw opaque node with no fields is not a semantic text preview. Return
    an explicit absence instead of presenting a hex dump as decoded content.
    """
    if limit < 1 or limit > 50000:
        raise ValueError("Record limit must be between 1 and 50000")
    root = getattr(asset, "outline", None)
    if root is None:
        return RecordView((), reason="SRC reads no values in this file.")
    held = any(getattr(node, "fields", None) for node, _depth in root.walk())
    out = []
    stack = [(root, "")]
    while stack:
        node, parent = stack.pop()
        path = parent + "/" + str(node.label)
        fields = getattr(node, "fields", None) or {}
        said = str(getattr(node, "detail", "") or "")
        if held and not fields and not node.children and said not in SPANS:
            # One value under its own name: the 1,900 texts of an assert table
            # and the 31 points of a car stood in *Contents* alone, and the
            # page showed how many there are (2026-12-24).
            path, fields = parent, {node.label: said}
        for key, value in fields.items():
            if len(out) == limit:
                return RecordView(tuple(out), True, "The first %d values. Contents has the whole structure." % limit)
            if isinstance(value, bool):
                value = "yes" if value else "no"
            out.append(RecordRow(path, str(key), str(value), node.offset, str(node.grade or "")))
        stack.extend((child, path) for child in reversed(node.children))
    return RecordView(tuple(out), reason=("" if out else "SRC reads how this file is built, and no values in it. Contents has the structure."))
