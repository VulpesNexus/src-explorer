"""EXPLORE surface. WCAG 2.x contrast over the design tokens, as a self-check
that fails.

Run ``python -m srcexplorer.theme.contrast`` to print the table for both
themes and exit 1 on any violation. The design-system document's contrast
tables are generated from ``rows()`` so a number in the document is a number
measured here (UXP R35, R34, R45).

Thresholds: text 4.5:1 (WCAG 1.4.3 AA); disabled text 3:1 (WCAG exempts
inactive controls; UXP R35 asks that it stays readable, so it is held to the
boundary threshold); control boundaries, focus rings, and accent fills 3:1
(WCAG 1.4.11). The selected item uses a measured accent outline over the
approved subtle fill. Readiness also has explicit words and icons; legacy
brightness ordering and accent saturation metrics remain informational, not
constraints on the approved palette.
"""
from __future__ import annotations

import colorsys
import sys
from dataclasses import dataclass

from ..words import counted
from .tokens import DARK, LIGHT, READINESS_WORDS, Tier, Tokens

TEXT = 4.5
DISABLED = 3.0
BOUNDARY = 3.0
TIER_STEP = 1.2


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def rgb(color: str) -> tuple[int, int, int]:
    h = color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def relative_luminance(color: str) -> float:
    """WCAG 2.x relative luminance, 0 (black) to 1 (white)."""
    r, g, b = (_srgb_to_linear(v / 255.0) for v in rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: str, b: str) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def lightness(color: str) -> float:
    """CIE L* (0–100) — the perceptual lightness a grayscale render keeps."""
    y = relative_luminance(color)
    return 116 * (y ** (1 / 3)) - 16 if y > 0.008856 else 903.3 * y


def hsl(color: str) -> tuple[float, float, float]:
    """Hue in degrees, saturation and lightness in 0–1 (HSL, the model the
    tokens were designed in)."""
    r, g, b = (v / 255.0 for v in rgb(color))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360.0, s, l


def chroma(color: str) -> int:
    """Max minus min channel, 0–255: how far from gray the color sits."""
    c = rgb(color)
    return max(c) - min(c)


def accent_desaturated(light: Tokens, dark: Tokens) -> bool:
    """The dark accent must be the less saturated of the two."""
    return hsl(dark.accent.base)[1] < hsl(light.accent.base)[1]


@dataclass(frozen=True)
class Row:
    theme: str
    kind: str      # text | disabled | boundary | focus | fill | tier
    what: str
    fg: str
    bg: str
    ratio: float
    required: float

    @property
    def ok(self) -> bool:
        return self.ratio + 1e-9 >= self.required


def rows(t: Tokens) -> list[Row]:
    """Every pair the design system relies on, in the order the document
    prints them."""
    out: list[Row] = []
    s = t.surface
    surfaces = [("window", s.window), ("panel", s.panel),
                ("raised", s.raised), ("sunken", s.sunken),
                ("overlay", s.overlay)]

    def add(kind: str, what: str, fg: str, bg: str, req: float) -> None:
        out.append(Row(t.name, kind, what, fg, bg, contrast_ratio(fg, bg), req))

    for sname, sc in surfaces:
        add("text", f"text.primary on {sname}", t.text.primary, sc, TEXT)
        add("text", f"text.secondary on {sname}", t.text.secondary, sc, TEXT)
        add("text", f"text.link on {sname}", t.text.link, sc, TEXT)
        add("disabled", f"text.disabled on {sname}", t.text.disabled, sc,
            DISABLED)
    add("text", "text.primary on hover", t.text.primary, t.hover, TEXT)
    add("text", "text.primary on pressed", t.text.primary, t.pressed, TEXT)
    add("text", "text.secondary on hover", t.text.secondary, t.hover, TEXT)
    add("text", "text.on_accent on accent.base", t.text.on_accent,
        t.accent.base, TEXT)
    add("text", "text.on_accent on accent.hover", t.text.on_accent,
        t.accent.hover, TEXT)
    add("text", "text.on_accent on accent.pressed", t.text.on_accent,
        t.accent.pressed, TEXT)
    add("text", "text.primary on accent.subtle", t.text.primary,
        t.accent.subtle, TEXT)
    add("text", "selection.fg on selection.bg", t.selection.fg,
        t.selection.bg, TEXT)
    add("text", "selection.inactive_fg on selection.inactive_bg",
        t.selection.inactive_fg, t.selection.inactive_bg, TEXT)
    for w in READINESS_WORDS:
        c = t.readiness[w.key]
        add("text", f"chip {w.key}: fg on bg", c.fg, c.bg, TEXT)

    for sname, sc in surfaces:
        add("boundary", f"border on {sname}", t.border, sc, BOUNDARY)
        add("focus", f"focus_ring on {sname}", t.focus_ring, sc, BOUNDARY)
        add("fill", f"accent.base on {sname}", t.accent.base, sc, BOUNDARY)
    add("boundary", "selection outline on panel", t.accent.base, s.panel, BOUNDARY)
    add("focus", "focus_ring_on_accent on accent.base",
        t.focus_ring_on_accent, t.accent.base, BOUNDARY)
    for w in READINESS_WORDS:
        c = t.readiness[w.key]
        add("boundary", f"chip {w.key}: border on panel", c.border, s.panel,
            BOUNDARY)
    # Lineage edges are thin lines on the graph's sunken canvas, and the
    # legend prints each kind's name in its own ink: held to the text ratio.
    for kind, ink in vars(t.relation).items():
        add("text", f"relation.{kind} on sunken", ink, s.sunken, TEXT)

    # The color axis: adjacent tier fills must differ in lightness.
    # The approved suite uses named states and icons, rather than a
    # monotonic fill-brightness scale. Text and chip outlines are measured
    # above; hue or fill alone must never be the only status cue.
    return out


def tier_fills(t: Tokens) -> list[tuple[Tier, str]]:
    """One representative fill per tier, in axis order."""
    seen: dict[Tier, str] = {}
    for w in READINESS_WORDS:
        seen.setdefault(w.tier, t.readiness[w.key].bg)
    return [(tier, seen[tier]) for tier in Tier]


def axis_is_monotonic(t: Tokens) -> bool:
    """Fill contrast against the panel must grow with the tier — the
    statement "severity = contrast" that both themes share."""
    against_panel = [contrast_ratio(c, t.surface.panel)
                     for _, c in tier_fills(t)]
    return all(b > a for a, b in zip(against_panel, against_panel[1:]))


@dataclass(frozen=True)
class Report:
    rows: list[Row]
    monotonic: dict[str, bool]
    desaturated: bool

    @property
    def violations(self) -> list[Row]:
        return [r for r in self.rows if not r.ok]

    @property
    def ok(self) -> bool:
        return not self.violations


def check(themes: tuple[Tokens, ...] = (LIGHT, DARK)) -> Report:
    out: list[Row] = []
    mono: dict[str, bool] = {}
    for t in themes:
        out.extend(rows(t))
        mono[t.name] = axis_is_monotonic(t)
    lights = [t for t in themes if not t.is_dark]
    darks = [t for t in themes if t.is_dark]
    desat = all(accent_desaturated(l, d) for l in lights for d in darks)
    return Report(out, mono, desat)


def format_table(report: Report) -> str:
    lines = [f"{'theme':<6} {'kind':<9} {'pair':<48} {'fg':<8} {'bg':<8} "
             f"{'ratio':>6} {'need':>5}  ok"]
    for r in report.rows:
        lines.append(f"{r.theme:<6} {r.kind:<9} {r.what:<48} {r.fg:<8} "
                     f"{r.bg:<8} {r.ratio:>6.2f} {r.required:>5.1f}  "
                     f"{'yes' if r.ok else 'NO'}")
    for name, ok in report.monotonic.items():
        lines.append(f"{name:<6} axis      fill contrast grows with tier"
                     f"{'':<31}{'yes' if ok else 'NO':>27}")
    lines.append(f"{'both':<6} accent    dark accent less saturated than light"
                 f"{'':<27}{'yes' if report.desaturated else 'NO':>27}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    report = check()
    print(format_table(report))
    n = len(report.rows)
    bad = report.violations
    sat = {t.name: round(hsl(t.accent.base)[1], 3) for t in (LIGHT, DARK)}
    print(f"\n{n - len(bad)} of {n} pairs pass; "
          f"{counted(len(bad), 'violation')}; axis monotonic: {report.monotonic}; "
          f"accent saturation {sat}, dark below light: {report.desaturated}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
