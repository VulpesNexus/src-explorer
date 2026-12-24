"""EXPLORE surface. Optional additions to the 3D view.

Nothing here is required: where the pieces are absent, every function
answers "no" and the view behaves as it always has.
"""

from __future__ import annotations

import importlib
import logging
import os
import time

from . import prefs as prefs_mod

log = logging.getLogger("srcexplorer.extras")

#: Stored as ``"on"`` or ``"off"``; anything else reads as on.
KEY = prefs_mod.SEQUENCES_KEY
ON, OFF = "on", "off"

SAVES_NAME = "viewport-pane.json"
_MODULE = "srcexplorer.view3d.pane"
#: Data files only: in a frozen build the modules beside them are in the
#: archive and not on disk.
_NEEDED = ("WebView2Loader.dll", os.path.join("web", "host.html"),
           os.path.join("web", "burnout-data.js"))

#: How long a typed sequence may pause between two keys, in seconds.
GAP = 2.0
_CODE = "1313"


class Sequence:
    """Remembers the last few digits typed, and says when they match."""

    def __init__(self, code: str = _CODE, gap: float = GAP) -> None:
        self._code = code
        self._gap = gap
        self._typed = ""
        self._last = 0.0

    def feed(self, text: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if len(text) != 1 or not text.isdigit():
            self._typed = ""
            return False
        if now - self._last > self._gap:
            self._typed = ""
        self._last = now
        self._typed = (self._typed + text)[-len(self._code):]
        if self._typed == self._code:
            self._typed = ""
            return True
        return False


def root() -> str:
    """The folder the pane ships in, beside the 3D view's own modules."""
    return os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "view3d", "pane")


def installed() -> bool:
    """Whether this build holds the pane's files."""
    base = root()
    return all(os.path.isfile(os.path.join(base, name)) for name in _NEEDED)


def available() -> bool:
    """Whether the pane can be drawn here: its files, and the system
    component that draws it. Asked of the system once per process."""
    if not installed():
        return False
    try:
        return bool(importlib.import_module(_MODULE).available())
    except Exception as exc:                                # noqa: BLE001
        log.info("the viewport pane is not available: %s", exc)
        return False


def enabled() -> bool:
    return available() and prefs_mod.Preferences.get(KEY, ON) != OFF


def saves_path() -> str:
    return os.path.join(os.path.dirname(prefs_mod.Preferences.settings_path()),
                        SAVES_NAME)


def open_over(view, tokens):
    """The pane, shown over ``view``; ``None`` when there is none to show."""
    if not available():
        return None
    try:
        module = importlib.import_module(_MODULE)
        return module.open_pane(view, tokens, saves_path())
    except Exception as exc:                                # noqa: BLE001
        log.warning("the viewport pane did not open: %s", exc)
        return None
