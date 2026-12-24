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
    out = []
    stack = [(root, "")]
    while stack:
        node, parent = stack.pop()
        path = parent + "/" + str(node.label)
        for key, value in (getattr(node, "fields", None) or {}).items():
            if len(out) == limit:
                return RecordView(tuple(out), True, "The first %d values. Contents has the whole structure." % limit)
            if isinstance(value, bool):
                value = "yes" if value else "no"
            out.append(RecordRow(path, str(key), str(value), node.offset, str(node.grade or "")))
        stack.extend((child, path) for child in reversed(node.children))
    return RecordView(tuple(out), reason=("" if out else "SRC reads how this file is built, and no values in it. Contents has the structure."))
