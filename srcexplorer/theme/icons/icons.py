"""EXPLORE surface. The icon family: product roles mapped onto bundled Lucide
SVGs.

Why this module exists
----------------------
The window uses **one** coherent icon family, bundled with its license and
attribution, with no font-icon dependency and no mixture of Unicode, emoji, or
homemade marks. It is a design rule. The bundled family is
Lucide (ISC; see ``LICENSE-lucide.txt`` and ``ICONS.md``).

Why roles and not Lucide names
------------------------------
The rest of the application must never spell a Lucide name. It asks for what a
thing *is* in the product's own vocabulary — ``"car"``, ``"ready"``,
``"provenance"`` — and this module is the only place that knows the drawing
that stands for it. Swapping ``car-front`` for ``car``, or the whole family, is
then a one-line edit here instead of a search across the shell. Every SVG on
disk is named by its role for the same reason: the file *is* the role.

Why the recolor is textual
--------------------------
Lucide ships ``stroke="currentColor"``. Qt's SVG renderer has no CSS cascade to
resolve that against, so it falls back to the SVG default — **black**. It does
not fail loudly; it draws a black icon, which is invisible on the dark surface
and wrong on every surface whose text is not ``#000000``. [measured 2026-09-04,
PySide6 6.11.2: an untouched ``check.svg`` rendered 314 opaque pixels, all
``#000000``.] Substituting the literal color into the markup before handing it
to :class:`QSvgRenderer` is the cheapest correct answer, and it keeps the
shipped SVGs verbatim — the bytes on disk are the upstream bytes, which is what
makes the license claim checkable. Because the untinted fallback is a *visible*
black rather than nothing, a regression here would be silent on a light theme;
``tests/test_icon_family.py`` therefore asserts the rendered pixels carry the
requested color, not merely that something was drawn.

Rendering is done at the target device pixel ratio, so an icon is sharp at
125 % and 150 % scaling, and every rendered pixmap is cached by
``(role, size, color, device pixel ratio)``.
"""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

__all__ = [
    "ICON_DIR",
    "LUCIDE_COMMIT",
    "LUCIDE_VERSION",
    "ROLE_TO_LUCIDE",
    "SUBSTITUTIONS",
    "available_roles",
    "disabled",
    "load",
    "missing_files",
    "svg_path",
]

# ---------------------------------------------------------------------------
# Provenance of the bundled assets. ICONS.md carries the prose version.
# ---------------------------------------------------------------------------

LUCIDE_VERSION = "1.40.0"
LUCIDE_COMMIT = "d771617ede97385fe4c15c11df4290e74d7585f8"

ICON_DIR = Path(__file__).resolve().parent

# ---------------------------------------------------------------------------
# The mapping table. Left column: what the product calls the thing. Right
# column: the Lucide icon that draws it, verified present at the pinned commit.
# ---------------------------------------------------------------------------

ROLE_TO_LUCIDE: dict[str, str] = {
    # Jobs and shell surfaces
    "home": "house",
    "browse": "compass",
    "inspect": "scan-search",
    "modify": "pencil",
    "create": "sparkles",
    "build": "hammer",
    "install": "download",
    "research": "microscope",
    "learn": "book-open",
    "report": "flag",
    "advanced": "flask-conical",
    "settings": "settings",
    "help": "circle-question-mark",
    "about": "info",
    "diagnostics": "bug",
    "log": "scroll-text",
    # Commands
    "open-game": "folder-open",
    "search": "search",
    "filter": "funnel",
    "sort": "arrow-up-down",
    "copy": "copy",
    "undo": "rotate-ccw",
    "redo": "rotate-cw",
    "external": "external-link",
    "refresh": "refresh-cw",
    "pin": "pin",
    "unpin": "pin-off",
    "recent": "clock",
    "play": "play",
    "pause": "pause",
    "restart": "rotate-ccw-clock",
    "stop": "square",
    # Navigation (the breadcrumb never loses level 0)
    "chevron-left": "chevron-left",
    "chevron-right": "chevron-right",
    "chevron-up": "chevron-up",
    "chevron-down": "chevron-down",
    "expand": "chevrons-up-down",
    "collapse": "chevrons-down-up",
    "up-level": "corner-left-up",
    "breadcrumb-separator": "chevron-right",
    # Primitive marks
    "check": "check",
    "close": "x",
    "plus": "plus",
    "minus": "minus",
    # Appearance
    "theme-light": "sun",
    "theme-dark": "moon",
    "theme-system": "monitor",
    "density-comfortable": "rows-3",
    "density-compact": "rows-4",
    # Entities
    "game": "gamepad-2",
    "game-folder": "folder",
    "disc": "disc-3",
    "disc-image": "disc",
    "folder": "folder",
    "file": "file",
    "car": "car-front",
    "track": "route",
    "texture": "image",
    "audio": "audio-lines",
    "video": "film",
    "executable": "cpu",
    "model": "box",
    "package": "package",
    "patch": "file-diff",
    "blender": "cuboid",
    # Vehicle authoring domains
    "wheel": "circle-dot",
    "paint": "palette",
    "materials": "layers",
    "handling": "gauge",
    "sound": "volume-2",
    "muted": "volume-x",
    "anchors": "anchor",
    "identity": "id-card",
    # Inspection surfaces (these are the Advanced disclosure)
    "hex": "binary",
    "structure": "list-tree",
    "metadata": "info",
    "validation": "badge-check",
    "evidence": "scale",
    "provenance": "rotate-ccw-clock",
    # The 3D view's controls (DESIGN.md, December 12: one icon per control,
    # its name and key in the tooltip)
    "frame-all": "maximize",
    "frame-selected": "scan",
    "center-view": "locate-fixed",
    "reset-center": "locate",
    "isolate": "square-dashed",
    "hide": "eye-off",
    "show": "eye",
    "grid": "grid-3x3",
    "sidecars": "layers",
    "detachable": "unplug",
    "object-list": "list-tree",
    "view-options": "sliders-horizontal",
    "fullscreen": "maximize-2",
    "fullscreen-exit": "minimize-2",
    "controls": "panel-top",
    "fold-left": "chevrons-left",
    "fold-right": "chevrons-right",
    # The readiness vocabulary. One icon per
    # word, and no other icon may be used for these states.
    "ready": "circle-check",
    "incomplete": "circle-dashed",
    "warning": "triangle-alert",
    "modified": "file-pen",
    "unsupported": "ban",
    "invalid": "circle-alert",
    "failed": "circle-x",
    "building": "loader-circle",
    "completed": "check-check",
    "not-checked": "circle-question-mark",
    "inherited": "git-branch",
    "error": "octagon-x",
}

#: Roles whose first-choice Lucide name does not exist at the pinned version,
#: with the name actually used and why. ICONS.md prints this table.
SUBSTITUTIONS: dict[str, tuple[str, str, str]] = {
    # role: (name asked for, name used, reason)
    "provenance": (
        "history",
        "rotate-ccw-clock",
        "'history' is not present at 1.40.0; upstream renamed it.",
    ),
    "filter": (
        "filter",
        "funnel",
        "'filter' is not present at 1.40.0; upstream renamed it. "
        "'list-filter' exists but draws a sorted list, not a filter.",
    ),
    "help": (
        "circle-help",
        "circle-question-mark",
        "'circle-help' is not present at 1.40.0; upstream renamed it.",
    ),
    "not-checked": (
        "circle-help",
        "circle-question-mark",
        "Same rename; 'not checked' shares the mark with help by design.",
    ),
    "failed": (
        "x-circle",
        "circle-x",
        "Lucide's shape-first naming; 'x-circle' is not present at 1.40.0.",
    ),
    "error": (
        "octagon-x",
        "octagon-x",
        "Chosen over 'circle-x' so that error and failed stay distinguishable.",
    ),
    "modified": (
        "file-warning",
        "file-pen",
        "'file-warning' is not present at 1.40.0, and a warning triangle would "
        "contradict the readiness words — a modified source is a fact, not a warning.",
    ),
    "stop": (
        "stop",
        "square",
        "Lucide has no bare 'stop'; 'square' is its transport stop mark.",
    ),
    "home": ("home", "house", "'home' is not present at 1.40.0; upstream renamed it."),
    "blender": (
        "box or cuboid",
        "cuboid",
        "A neutral 3D mark. Blender's own logo is a trademark and is not used. "
        "'box' is taken by the model role, so the two stay distinguishable.",
    ),
    "build": (
        "package or hammer",
        "hammer",
        "'package' is taken by the package role; build is the act, not the output.",
    ),
    "create": (
        "sparkles or plus-square",
        "sparkles",
        "'plus-square' is not present at 1.40.0 ('square-plus' is), and plus "
        "already has its own role.",
    ),
}

# ``stroke="currentColor"`` and, defensively, a fill form; Lucide uses the
# former on every icon at 1.40.0.
_CURRENT_COLOR = re.compile(r'(stroke|fill)="currentColor"')

#: **Readiness word key -> icon role, where the two are spelled differently.**
#:
#: One table, here, because it was two: ``app/widgets/basic.py`` and
#: ``theme/gallery_sections.py`` each carried their own copy, so the gallery
#: could draw a chip the shell does not (register RC-C5's *one owner, one
#: spelling*, applied to the icon side of the same vocabulary).
#:
#: ``unverified`` shares the ``evidence`` mark — Lucide's balance scale —
#: which is the same kind of deliberate sharing ``not-checked`` already makes
#: with ``help``: `evidence` is an inspection *surface*, not a state, so the
#: rule that no two readiness states may collapse onto one drawing still
#: holds, and a scale beside the word *unverified* says the thing the word
#: says — SRC has an answer and nothing has weighed it. It is a reuse and not
#: a new icon because a twelfth readiness drawing would have to be a genuine
#: Lucide 1.40.0 file with its real digest in ``ICONS.md``, and inventing one
#: would put a false provenance in a table that is checked byte for byte.
STATE_ROLE: dict[str, str] = {
    "modified_source": "modified",
    "not_checked": "not-checked",
    "unverified": "evidence",
}


def state_role(key: str) -> str:
    """The icon role for a readiness word key."""
    return STATE_ROLE.get(key, key)


# (role, size, color name, device pixel ratio) -> QIcon
_cache: dict[tuple[str, int, str, float], QIcon] = {}

# role -> raw SVG bytes as shipped
_source_cache: dict[str, str] = {}


def available_roles() -> list[str]:
    """Return every product role this family answers, sorted."""
    return sorted(ROLE_TO_LUCIDE)


def svg_path(role: str) -> Path:
    """Return the on-disk path of ``role``'s SVG, which is named by the role."""
    if role not in ROLE_TO_LUCIDE:
        raise KeyError(
            f"unknown icon role {role!r}; add it to ROLE_TO_LUCIDE and bundle its SVG"
        )
    return ICON_DIR / f"{role}.svg"


def missing_files() -> list[str]:
    """Return the roles whose SVG is absent, for a start-up self-check.

    A role in the table with no file on disk is a packaging fault, not a
    runtime condition, so callers should treat a non-empty list as a build
    error rather than drawing a placeholder.
    """
    return [role for role in available_roles() if not svg_path(role).is_file()]


def _source(role: str) -> str:
    """Return the shipped SVG text for ``role``, read once per process."""
    text = _source_cache.get(role)
    if text is None:
        text = svg_path(role).read_text(encoding="utf-8")
        _source_cache[role] = text
    return text


def _pixmap(role: str, size: int, color: QColor, dpr: float) -> QPixmap:
    """Render ``role`` to a pixmap of ``size`` logical pixels in ``color``."""
    tinted = _CURRENT_COLOR.sub(lambda m: f'{m.group(1)}="{color.name()}"', _source(role))
    renderer = QSvgRenderer(tinted.encode("utf-8"))
    if not renderer.isValid():
        raise ValueError(f"icon {role!r} did not parse as SVG")

    pixels = max(1, round(size * dpr))
    pixmap = QPixmap(pixels, pixels)
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    try:
        renderer.render(painter, QRectF(0, 0, pixels, pixels))
    finally:
        painter.end()

    # An opacity below 1.0 would be applied here rather than in the markup, so
    # that the disabled variant shares this cache path and this renderer.
    return pixmap


def load(
    role: str,
    size: int = 16,
    color: QColor | str | None = None,
    dpr: float = 1.0,
) -> QIcon:
    """Return ``role`` drawn at ``size`` logical pixels in ``color``.

    ``color`` defaults to the theme's body text color at call sites; this
    module takes it as an argument rather than importing the palette so that
    the icon family stays independent of the token module and testable without
    a running application.

    ``dpr`` is the device pixel ratio to rasterize at — pass
    ``widget.devicePixelRatioF()`` so the icon is sharp at 125 % and 150 %
    display scaling. Results are cached per ``(role, size, color, dpr)``.
    """
    if color is None:
        color = QColor("#1a1d21")
    elif not isinstance(color, QColor):
        color = QColor(color)

    key = (role, int(size), color.name(), float(dpr))
    icon = _cache.get(key)
    if icon is None:
        icon = QIcon(_pixmap(role, int(size), color, float(dpr)))
        _cache[key] = icon
    return icon


def disabled(
    role: str,
    size: int = 16,
    color: QColor | str | None = None,
    dpr: float = 1.0,
    opacity: float = 0.40,
) -> QIcon:
    """Return the disabled variant of ``role``.

    The variant is the same drawing at reduced opacity rather than a grayed
    color, because the disabled color would otherwise have to be legible
    against both themes; opacity composites correctly against either. The
    disabled *control* still names its blocker in text — a faded
    icon is not an explanation.
    """
    if color is None:
        color = QColor("#1a1d21")
    elif not isinstance(color, QColor):
        color = QColor(color)

    key = (f"{role}@disabled{opacity:.2f}", int(size), color.name(), float(dpr))
    icon = _cache.get(key)
    if icon is not None:
        return icon

    base = _pixmap(role, int(size), color, float(dpr))
    faded = QPixmap(base.size())
    faded.setDevicePixelRatio(base.devicePixelRatio())
    faded.fill(Qt.GlobalColor.transparent)
    painter = QPainter(faded)
    painter.setOpacity(opacity)
    painter.drawPixmap(0, 0, base)
    painter.end()

    icon = QIcon(faded)
    _cache[key] = icon
    return icon
