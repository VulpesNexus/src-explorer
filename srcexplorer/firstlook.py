"""EXPLORE surface. What the person chose about the look of the window, read
before its first paint.

The adapter takes a second to load and arrives after the window is on screen,
so a window whose person had chosen the light theme opened dark and turned
light a moment later (2026-12-23). These three answers need only the settings
file, whose reader is one small module of the SDK (30 ms).
"""
from __future__ import annotations

#: The backend's key, and two of the shell's (``adapter.prefs``, whose table
#: owns them; ``tests/test_first_look.py`` compares the spelling).
THEME, DENSITY, TEXT_SCALE = ("theme", "srcexplorer.density",
                              "srcexplorer.text_scale")


def stored() -> tuple[str, str, int]:
    """``(theme, density, text size in percent)``, each empty or 0 where the
    person chose nothing. Never raises: the window opens in any case."""
    try:
        from srcsdk.core import settings                       # noqa: PLC0415
        held = [settings.get(key) for key in (THEME, DENSITY, TEXT_SCALE)]
    except Exception:                                           # noqa: BLE001
        return "", "", 0
    try:
        scale = int(held[2] or 0)
    except (TypeError, ValueError):
        scale = 0
    return str(held[0] or ""), str(held[1] or ""), scale


def system_theme() -> str:
    """The theme Windows is set to, or ``""`` where Qt cannot tell."""
    try:
        from PySide6.QtCore import Qt                           # noqa: PLC0415
        from PySide6.QtWidgets import QApplication              # noqa: PLC0415
        scheme = QApplication.instance().styleHints().colorScheme()
    except Exception:                                           # noqa: BLE001
        return ""
    return {Qt.ColorScheme.Light: "light",
            Qt.ColorScheme.Dark: "dark"}.get(scheme, "")


def tokens(theme: str = "", density: str = ""):
    """The tokens the window opens with: ``theme`` and ``density`` where the
    command line names them, else what is stored, else what Windows is set
    to."""
    from .theme import DARK, LIGHT, Density                    # noqa: PLC0415
    chosen, held, scale = stored()
    if chosen not in ("light", "dark"):
        chosen = system_theme() or "dark"
    name = theme or chosen
    if held not in {d.value for d in Density}:
        held = "default"
    made = (LIGHT if name == "light" else DARK).for_runtime(
        density=Density(density or held))
    return made.with_text_scale(scale) if scale else made
