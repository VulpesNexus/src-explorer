"""EXPLORE surface. Design tokens for SRC Explorer — the only place a visual
value lives.

Two instances, ``LIGHT`` and ``DARK``, share every non-color value (spacing,
radii, control heights, type ramp, motion) and differ only in color. A theme
is therefore a color decision and nothing else, which is what keeps "dark
mode" from becoming inverted backgrounds (BRIEF §41; UXP P42): dark surfaces
are grays that get lighter with elevation, and the accent is desaturated so it
does not vibrate against them.

Readiness — the twelve words of PRODUCT_MODEL §5.2, which live in
``srcexplorer.words`` and are read from there — is drawn on ONE color
axis: severity. Each word belongs to a tier (quiet, good, active, attention,
firm, blocking); every word in a tier shares one hue and one chip style, and
the chip fill's contrast against the panel grows with the tier. A grayscale
render therefore still separates the tiers by lightness, and the word plus the
icon separate the members of a tier (UXRN D6; UXP R35: "no status conveyed by
color alone"). ``contrast.py`` measures this; the numbers in the design-system
document are generated from here, never typed.

Values are device-independent pixels on a 4-px grid (UXP R36). Motion is read
from the OS: when Windows "Animation effects" is off, every duration is 0
(UXP R44).
"""
from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass, field, replace
from enum import Enum

from .. import words


# --- color groups ----------------------------------------------------------

@dataclass(frozen=True)
class Surfaces:
    """The surface ramp. Elevation is a lighter surface in dark, a bordered
    one in light; ``overlay`` is menus and tooltips."""
    window: str
    panel: str
    raised: str
    sunken: str
    overlay: str


@dataclass(frozen=True)
class TextRamp:
    """Text colors. ``disabled`` is held to 3:1 (WCAG exempts it; we do not
    let it vanish), every other member to 4.5:1 on every surface."""
    primary: str
    secondary: str
    disabled: str
    on_accent: str
    link: str


@dataclass(frozen=True)
class Accent:
    """One hue. ``subtle`` is the tint used for checked tool buttons and the
    information banner stripe's background, never for text."""
    base: str
    hover: str
    pressed: str
    subtle: str


@dataclass(frozen=True)
class Selection:
    """Item-view selection. The inactive pair is what an unfocused view shows
    so the keyboard focus is unambiguous (UXP R34)."""
    bg: str
    fg: str
    inactive_bg: str
    inactive_fg: str


@dataclass(frozen=True)
class StateStyle:
    """A readiness chip: text, fill, and outline."""
    fg: str
    bg: str
    border: str


@dataclass(frozen=True)
class RelationInk:
    """The lineage graph's edge colors: one per claim kind, and the color a
    highlighted path takes.

    Drawn on ``surface.sunken`` (the graph's canvas) and held to 4.5:1 there
    in both themes (``contrast.py``), so an edge reads as well as text does.
    **Color is never the only channel** (UXP R35): each kind also has its own
    dash and end marker (``documents/lineage.py``), and the claim list names
    it in words. Redesign preview, 2026-10-24: "Lineage arrows are too
    thick and could genuinely use color coding so we can quickly tell what's
    what."
    """
    code: str
    port: str
    format: str
    semantic: str
    shared: str
    divergence: str
    other: str
    highlight: str


class Tier(Enum):
    """Severity tiers, in increasing order of the attention they ask for.
    The order is the color axis."""
    QUIET = 0
    GOOD = 1
    #: Work in motion — the tool's, or yours. *Building* is the tool running;
    #: *incomplete* is the step that is yours to take. Both are "something is
    #: under way here", which is a calmer claim than the amber tier's "look at
    #: this" (polish pass 1: a brand-new project drew eight amber chips for a
    #: state that is merely new — PRODUCT_MODEL 5.2 calls *incomplete* "here
    #: is the step", not a fault).
    ACTIVE = 2
    ATTENTION = 3
    FIRM = 4
    BLOCKING = 5


@dataclass(frozen=True)
class ReadinessWord:
    """One of the twelve user words: key, chip label, tier, and its meaning in
    one line (PRODUCT_MODEL §5.2).

    **The word, the key and the meaning are not decided here** (register
    RC-C5). They are :mod:`srcexplorer.words`, which the adapter reads too;
    this module owns the one thing that is a design decision — the ``tier``,
    which is the color axis the word sits on. The two tables used to be
    written out twice, in two spellings (``not_checked`` here, *not checked*
    there), and agreed by hand.
    """
    key: str
    word: str
    tier: Tier
    meaning: str


#: The color axis, per word. **The only readiness decision this module makes.**
#:
#: *unverified* joins ATTENTION, which the tier's own definition already
#: describes — *something you would notice or want to know* is exactly what an
#: answer nothing has confirmed is. It shares the amber with *warning* and
#: *modified source* deliberately: words in a tier share a hue and the word
#: and the icon tell them apart (UXRN D6), and the alternative — a seventh
#: tier — would move every chip fill on the monotonic contrast axis for one
#: word. What it must not share is QUIET with *not checked*, which is the
#: collapse the twelfth word exists to undo.
TIER_OF: dict[str, Tier] = {
    "ready": Tier.GOOD,
    "incomplete": Tier.ACTIVE,
    "warning": Tier.ATTENTION,
    "modified_source": Tier.ATTENTION,
    "unverified": Tier.ATTENTION,
    "unsupported": Tier.FIRM,
    "invalid": Tier.BLOCKING,
    "failed": Tier.BLOCKING,
    "building": Tier.ACTIVE,
    "completed": Tier.GOOD,
    "not_checked": Tier.QUIET,
    "inherited": Tier.QUIET,
}

READINESS_WORDS: tuple[ReadinessWord, ...] = tuple(
    ReadinessWord(w.key, w.label, TIER_OF[w.key], w.meaning)
    for w in words.WORDS)

READINESS_KEYS: tuple[str, ...] = tuple(w.key for w in READINESS_WORDS)


# --- non-color groups (shared by both themes) -------------------------------

@dataclass(frozen=True)
class Spacing:
    """The 4-px grid. Gaps between controls use xs–sm, groups md–lg, regions
    xl–xxl."""
    xs: int = 4
    sm: int = 8
    md: int = 12
    lg: int = 16
    xl: int = 24
    xxl: int = 32


@dataclass(frozen=True)
class Radii:
    """Corners: none for panes and rows, small for chips and menu items,
    medium for controls and cards. Nothing is a pill (BRIEF §88)."""
    none: int = 0
    small: int = 4
    medium: int = 6


@dataclass(frozen=True)
class ControlHeights:
    """Control and row heights per density. Rows in trees and tables use the
    same number as controls so the rhythm is one number (UXP R38)."""
    compact: int = 24
    default: int = 28
    comfortable: int = 32


#: Control and row heights at 100 % text size; a scaled set is derived from
#: this one for the same reason ``BASE_TYPE`` exists.
BASE_CONTROL_HEIGHTS = ControlHeights()


class Density(Enum):
    """One switch, applied to control heights, row heights, and vertical
    padding — never to type size (UXRN D19)."""
    COMPACT = "compact"
    DEFAULT = "default"
    COMFORTABLE = "comfortable"


@dataclass(frozen=True)
class TypeStyle:
    """A step of the type ramp, in device-independent pixels."""
    size: int
    weight: int
    line: int


@dataclass(frozen=True)
class TypeRamp:
    """Five steps, two weights, no italic (UXP P36). ``code`` is the mono
    step for IDs, offsets, and filenames (BRIEF §40)."""
    caption: TypeStyle = TypeStyle(11, 400, 16)
    small: TypeStyle = TypeStyle(12, 400, 16)
    body: TypeStyle = TypeStyle(13, 400, 20)
    subtitle: TypeStyle = TypeStyle(15, 600, 20)
    title: TypeStyle = TypeStyle(20, 600, 28)
    code: TypeStyle = TypeStyle(12, 400, 16)


#: The ramp at 100 %. Every scaled ramp is computed from this one and never
#: from the ramp already in use, so 125 % → 150 % → 100 % returns the exact
#: original sizes instead of drifting by a rounding step each time.
BASE_TYPE = TypeRamp()

#: What "Text size" may be set to (design system 17 #3). 150 % is where a
#: 1280x720 window stops fitting three panes, so it is the ceiling.
TEXT_SCALES: tuple[int, ...] = (100, 125, 150)


#: UI font stack. "Segoe UI Variable" ships with Windows 11 (its family names
#: are "Segoe UI Variable Text" / "Display" / "Small"); "Segoe UI" ships with
#: Windows 10; the system default is the last resort. No font is installed.
UI_FONT_FAMILIES: tuple[str, ...] = ("Inter", "Segoe UI Variable Text",
                                     "Segoe UI Variable", "Segoe UI")
#: Mono stack. "Cascadia Mono" ships with Windows Terminal and Windows 11;
#: "Consolas" ships with every Windows since Vista.
MONO_FONT_FAMILIES: tuple[str, ...] = ("JetBrains Mono", "Cascadia Mono", "Consolas")


@dataclass(frozen=True)
class Motion:
    """Durations in milliseconds, from the Windows motion ramp (UXP P43).
    ``off()`` is what the OS reduced-motion setting produces."""
    fast: int = 83
    base: int = 167
    slow: int = 250
    longest: int = 333

    @staticmethod
    def off() -> "Motion":
        return Motion(0, 0, 0, 0)


# --- the token set ---------------------------------------------------------

@dataclass(frozen=True)
class Tokens:
    """Everything the stylesheet, the palette, and the widgets may read.

    Frozen so a theme cannot drift at runtime; ``with_density`` and
    ``for_runtime`` return copies."""
    name: str
    is_dark: bool
    surface: Surfaces
    text: TextRamp
    border: str          # control outline — held to 3:1 on every surface
    divider: str         # decorative separator — no contrast requirement
    accent: Accent
    focus_ring: str      # on surfaces — 3:1 on every surface
    focus_ring_on_accent: str  # on accent fills — 3:1 on accent.base
    selection: Selection
    hover: str
    pressed: str
    readiness: dict[str, StateStyle]
    relation: RelationInk
    spacing: Spacing = field(default_factory=Spacing)
    radius: Radii = field(default_factory=Radii)
    control_height: ControlHeights = field(default_factory=ControlHeights)
    type: TypeRamp = field(default_factory=TypeRamp)
    font_ui: tuple[str, ...] = UI_FONT_FAMILIES
    font_mono: tuple[str, ...] = MONO_FONT_FAMILIES
    motion: Motion = field(default_factory=Motion)
    density: Density = Density.DEFAULT
    #: "Text size", 100-150 %. Qt does not honor the Windows "Make text
    #: bigger" setting (design system 2), so text scaling is a preference the
    #: shell owns. It scales the type ramp and the control and row heights
    #: that must contain it; the 4-px spacing grid is deliberately left alone,
    #: so the layout keeps its rhythm and only the words get bigger.
    text_scale: int = 100
    #: The asset families' marks in the tree, ``{family: color}`` (request
    #: of 2026-10-24: *"color coding assets overall could help so people can
    #: associate mentally with a quick visual scan"*). A second color axis,
    #: kept apart from readiness on purpose: no family shares a readiness
    #: hue's meaning, a mark is a small square beside the name and never a
    #: fill behind it, and the family is also in the row's tooltip, its
    #: accessible text, and the legend, so color is never the only cue
    #: (UXP R35). Each is held to 3:1 on the panel and the window, the
    #: non-text contrast a graphic needs (``test_navigation_fixes``).
    kinds: dict[str, str] = field(default_factory=dict)

    @property
    def height(self) -> int:
        """Control height for the current density."""
        return getattr(self.control_height, self.density.value)

    @property
    def row_height(self) -> int:
        """Tree and table row height — the same number as a control."""
        return self.height

    def chip(self, key: str) -> StateStyle:
        return self.readiness[key]

    def tier_of(self, key: str) -> Tier:
        return _WORD_BY_KEY[key].tier

    def with_density(self, density: Density) -> "Tokens":
        return replace(self, density=density)

    def with_motion(self, motion: Motion) -> "Tokens":
        return replace(self, motion=motion)

    def with_text_scale(self, percent: int) -> "Tokens":
        """A copy whose type ramp and control heights are scaled.

        Always computed from :data:`BASE_TYPE`, never from the current ramp.
        """
        pct = max(100, min(150, int(percent)))
        if pct == 100:
            return replace(self, type=BASE_TYPE, text_scale=100,
                           control_height=BASE_CONTROL_HEIGHTS)
        def step(style: TypeStyle) -> TypeStyle:
            return TypeStyle(max(1, round(style.size * pct / 100)),
                             style.weight,
                             max(1, round(style.line * pct / 100)))
        ramp = TypeRamp(caption=step(BASE_TYPE.caption),
                        small=step(BASE_TYPE.small),
                        body=step(BASE_TYPE.body),
                        subtitle=step(BASE_TYPE.subtitle),
                        title=step(BASE_TYPE.title),
                        code=step(BASE_TYPE.code))
        def row(value: int) -> int:
            return int(round(value * pct / 100 / 4.0)) * 4
        heights = ControlHeights(row(BASE_CONTROL_HEIGHTS.compact),
                                 row(BASE_CONTROL_HEIGHTS.default),
                                 row(BASE_CONTROL_HEIGHTS.comfortable))
        return replace(self, type=ramp, control_height=heights,
                       text_scale=pct)

    def for_runtime(self, density: Density | None = None,
                    animations: bool | None = None) -> "Tokens":
        """The tokens to apply on this machine: OS motion setting honored,
        density chosen. ``animations=None`` asks the OS."""
        enabled = os_animations_enabled() if animations is None else animations
        t = self if enabled else self.with_motion(Motion.off())
        return t.with_density(density) if density else t


_WORD_BY_KEY = {w.key: w for w in READINESS_WORDS}


def _chips(quiet: StateStyle, good: StateStyle, active: StateStyle,
           attention: StateStyle, firm: StateStyle,
           blocking: StateStyle) -> dict[str, StateStyle]:
    """Expand six tier styles into one style per word. Words in one tier are
    the same color on purpose: the word and the icon tell them apart."""
    by_tier = {Tier.QUIET: quiet, Tier.GOOD: good, Tier.ACTIVE: active,
               Tier.ATTENTION: attention, Tier.FIRM: firm,
               Tier.BLOCKING: blocking}
    return {w.key: by_tier[w.tier] for w in READINESS_WORDS}


# --- LIGHT -----------------------------------------------------------------
# Chip fills darken with severity: panel → pale green → light blue → amber →
# gray → solid red. Text is dark on every tint and white only on the solid
# blocking chip.

LIGHT = Tokens(
    name="light",
    is_dark=False,
    surface=Surfaces(window="#f3f4f6", panel="#ffffff", raised="#ffffff",
                     sunken="#e8eaed", overlay="#ffffff"),
    text=TextRamp(primary="#1a1e23", secondary="#4b535c",
                  disabled="#7c848d", on_accent="#ffffff", link="#245f9c"),
    border="#7d858f",
    divider="#dcdfe3",
    accent=Accent(base="#245f9c", hover="#1f5288", pressed="#1a4573",
                  subtle="#e4eefa"),
    focus_ring="#245f9c",
    focus_ring_on_accent="#ffffff",
    selection=Selection(bg="#245f9c", fg="#ffffff",
                        inactive_bg="#dfe3e8", inactive_fg="#1a1e23"),
    hover="#e9ecf0",
    pressed="#dde1e6",
    readiness=_chips(
        quiet=StateStyle(fg="#4b535c", bg="#ffffff", border="#7d858f"),
        good=StateStyle(fg="#12522f", bg="#cdebd7", border="#3f9a66"),
        active=StateStyle(fg="#123a63", bg="#a9c9ee", border="#3f7fc4"),
        attention=StateStyle(fg="#3f2d02", bg="#dcae2c", border="#8a6a10"),
        firm=StateStyle(fg="#1a1e23", bg="#9aa1a9", border="#5a626b"),
        blocking=StateStyle(fg="#ffffff", bg="#a8202e", border="#7a1622"),
    ),
    relation=RelationInk(code="#1f5fa8", port="#9a4d08", format="#0b6e52",
                         semantic="#7034a8", shared="#a8235f",
                         divergence="#b3221c", other="#575f69",
                         highlight="#7a5600"),
    kinds={"car": "#c2410c", "track": "#15803d", "sound": "#7c3aed",
           "texture": "#be185d", "video": "#0e7490", "text": "#a16207",
           "model": "#4338ca", "data": "#80532e",
            "foreign": "#575751"},
)

# --- DARK ------------------------------------------------------------------
# Gray surfaces, lighter with elevation; the accent keeps the light theme's
# hue but is held to a lower HSL saturation (contrast.py measures both and
# fails if dark is not the less saturated one) and carries dark text; chip
# fills lighten with severity, text stays light until the solid blocking chip.

DARK = Tokens(
    name="dark",
    is_dark=True,
    surface=Surfaces(window="#0e0e0d", panel="#1c1c1b", raised="#2d2d2a",
                     sunken="#080808", overlay="#252523"),
    text=TextRamp(primary="#ecebe8", secondary="#a6a69e",
                  disabled="#8a8a80", on_accent="#0e0e0d", link="#d6c59c"),
    border="#77776e",
    divider="#2a2a28",
    accent=Accent(base="#b8ae95", hover="#d6c59c", pressed="#a69c84",
                  subtle="#302e29"),
    focus_ring="#d6c59c",
    focus_ring_on_accent="#0e0e0d",
    selection=Selection(bg="#3d3d39", fg="#ffffff",
                        inactive_bg="#2d2d2a", inactive_fg="#ecebe8"),
    hover="#252523",
    pressed="#3d3d39",
    readiness=_chips(
        quiet=StateStyle(fg="#a6a69e", bg="#1c1c1b", border="#77776e"),
        good=StateStyle(fg="#82ba73", bg="#263125", border="#4d9c6c"),
        active=StateStyle(fg="#d6c59c", bg="#38352e", border="#b8ae95"),
        attention=StateStyle(fg="#dfb15b", bg="#3b3322", border="#b08f2e"),
        firm=StateStyle(fg="#ecebe8", bg="#5d646c", border="#9aa1a9"),
        blocking=StateStyle(fg="#ffffff", bg="#863f3f", border="#e07a7a"),
    ),
    relation=RelationInk(code="#6cb4ee", port="#e59a4f", format="#4fc7a0",
                         semantic="#c398ee", shared="#ee82b4",
                         divergence="#f06a64", other="#a3abb4",
                         highlight="#f5ca64"),
    kinds={"car": "#fb923c", "track": "#4ade80", "sound": "#a78bfa",
           "texture": "#f472b6", "video": "#22d3ee", "text": "#facc15",
           "model": "#808dff", "data": "#b4936e",
            "foreign": "#8c8c86"},
)

THEMES: dict[str, Tokens] = {"light": LIGHT, "dark": DARK}


# --- OS motion setting -----------------------------------------------------

_SPI_GETCLIENTAREAANIMATION = 0x1042


def os_animations_enabled() -> bool:
    """Windows "Animation effects" (SystemParametersInfo
    SPI_GETCLIENTAREAANIMATION). True on any failure or other OS, so a
    missing answer never removes motion the user did not ask to remove;
    a *reported* False removes all of it (UXP R44)."""
    if sys.platform != "win32":
        return True
    try:
        enabled = ctypes.c_int(1)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            _SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0)
        return bool(enabled.value) if ok else True
    except (AttributeError, OSError):  # not a Windows desktop session
        return True
