"""EXPLORE surface. Which color mark a row wears in the tree, and what the
legend says.

2026-10-24: *"Maybe color coding assets overall could help so people
can associate mentally with a quick visual scan 'okay, this is track files,
this is car files, etc.'"*

The adapter supplies the SDK's subsystem word from ``core.formats.describe``
for Burnout assets, or ``foreign`` from the build-scoped census table and
``core.role`` for other games' data and stray non-game files. This module
groups those words into nine marks. Words left out (*system*, *container*,
*executable*) draw no mark. The colors are the theme's (``Tokens.kinds``).

Color is never the only cue: the family's word is in the row's tooltip and
accessible text, the legend names every mark, and *By kind* lists the
format by name.
"""
from __future__ import annotations

#: The marks, in the legend's order: (family, the word the legend prints).
FAMILIES: tuple[tuple[str, str], ...] = (
    ("car", "Vehicles"),
    ("track", "Tracks"),
    ("sound", "Sound"),
    ("texture", "Textures"),
    ("model", "Models"),
    ("video", "Video"),
    ("text", "Text"),
    ("data", "Game data"),
    ("foreign", "Not Burnout"),
)

#: The SDK's subsystem word -> the mark it wears.
SUBSYSTEMS: dict[str, str] = {
    "car": "car", "traffic": "car",
    "world": "track", "camera": "track", "replay": "track",
    "audio": "sound",
    "texture": "texture",
    "geometry": "model",
    "video": "video",
    "text": "text", "font": "text",
    "parameters": "data", "frontend": "data",
    "foreign": "foreign",
}

LABELS: dict[str, str] = dict(FAMILIES)


def family_of(word: str) -> str:
    """The mark for a subsystem word, or ``""`` for none."""
    return SUBSYSTEMS.get((word or "").lower(), "")


def label_of(word: str) -> str:
    """What the legend calls the mark a subsystem word wears, or ``""``."""
    return LABELS.get(family_of(word), "")


def color_of(tokens, word: str) -> str:
    """The theme's color for a subsystem word's mark, or ``""``."""
    kinds = getattr(tokens, "kinds", None) or {}
    return kinds.get(family_of(word), "")
