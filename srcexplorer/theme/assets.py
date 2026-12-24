"""EXPLORE surface. Glyphs the stylesheet cannot draw: check marks and
chevrons, per theme.

Qt style sheets paint a check box, radio button, combo box, or spin box
themselves the moment any rule touches the widget, and then the base style's
indicator glyphs vanish; the only way to keep a check mark is an ``image``.
These are generated here from Lucide path data (ISC license, lucide.dev;
paths copied verbatim from the ``check``, ``minus``, ``chevron-down``, and
``chevron-up`` icons) in the token colors of the requested theme, written to
the process temp directory (under ``state/`` when launched through
``tools/isolated_env.py``), and referenced by absolute path. The Phase 3 icon
bundle supersedes these files; the attribution is recorded in
``docs/SRC_EXPLORER_DESIGN_SYSTEM.md``.
"""
from __future__ import annotations

import os
import tempfile

from .tokens import Tokens

LUCIDE_ATTRIBUTION = ("Lucide icons, ISC license, https://lucide.dev — "
                      "paths: check, minus, chevron-down, chevron-up")

_PATHS = {
    "check": "M20 6 9 17l-5-5",
    "minus": "M5 12h14",
    "chevron-down": "m6 9 6 6 6-6",
    "chevron-up": "m18 15-6-6-6 6",
    "chevron-right": "m9 18 6-6-6-6",
}


def _svg(path: str, color: str, size: int) -> str:
    if path == "dot":  # geometry, not an icon: the radio button's center
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" '
                f'height="{size}" viewBox="0 0 24 24">'
                f'<circle cx="12" cy="12" r="6" fill="{color}"/></svg>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" '
            f'height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="{_PATHS[path]}"/></svg>')


def asset_dir() -> str:
    root = os.path.join(tempfile.gettempdir(), "srcexplorer-theme")
    os.makedirs(root, exist_ok=True)
    return root


def glyphs(t: Tokens) -> dict[str, str]:
    """Write (or refresh) the glyph files for one theme and return their
    paths, with forward slashes because that is what ``url()`` wants."""
    wanted = {
        "check-on-accent": ("check", t.text.on_accent, 12),
        "check-disabled": ("check", t.text.disabled, 12),
        "check-primary": ("check", t.text.primary, 12),
        "minus-on-accent": ("minus", t.text.on_accent, 12),
        "minus-disabled": ("minus", t.text.disabled, 12),
        "dot-on-accent": ("dot", t.text.on_accent, 12),
        "dot-disabled": ("dot", t.text.disabled, 12),
        "chevron-down": ("chevron-down", t.text.primary, 12),
        "chevron-up": ("chevron-up", t.text.primary, 12),
        "chevron-right": ("chevron-right", t.text.primary, 12),
        "chevron-down-selected": ("chevron-down", t.selection.fg, 12),
        "chevron-right-selected": ("chevron-right", t.selection.fg, 12),
        "chevron-down-disabled": ("chevron-down", t.text.disabled, 12),
        "chevron-up-disabled": ("chevron-up", t.text.disabled, 12),
    }
    out: dict[str, str] = {}
    root = asset_dir()
    for name, (path, color, size) in wanted.items():
        file = os.path.join(root, f"{t.name}-{name}.svg")
        content = _svg(path, color, size)
        try:
            with open(file, "r", encoding="utf-8") as fh:
                stale = fh.read() != content
        except OSError:
            stale = True
        if stale:
            with open(file, "w", encoding="utf-8") as fh:
                fh.write(content)
        out[name] = file.replace("\\", "/")
    return out
