"""
srcsdk.core.theme — every visual decision in the application, in one place.

    from ..core import theme
    theme.colour("text.muted")
    theme.use("dark")               # every live surface repaints
    theme.subscribe(self._repaint)  # be told when it changes

**The SDK defines the theme; the Explorer consumes it.** A panel that knows a
hex value has made a decision that belongs here, and the moment two panels make
it independently they disagree — which is exactly how the Explorer ended up
with an evidence-grade green in `explorer_gui`, a *different* green for the same
concept in `devlogpanel`, and a viewport carrying its own private dark palette
while every other surface was light.

Tokens are named for **meaning, never for widgets**. There is no
`tree.foreground`; there is `text.primary`, and a tree uses it because a tree
shows primary text. That is what makes a new theme a data file rather than a
code change: `status.error` is red-ish in every theme because of what it means,
and no theme has to know that a Treeview exists.

Adding a theme
--------------
Append a `Theme` to `THEMES`. Nothing else. A theme need only define the tokens
it wants to change — everything else resolves through `base`, so a
"Solarized" or "High Contrast" theme is a few dozen lines and touches no
Explorer code. `test_theme` fails if a theme omits a token that has no
inherited value, so an incomplete theme cannot ship silently.

Not a color scheme
-------------------
Fonts, row heights and padding come from here too (`metric()`), because "make
the tree rows taller" is a theme decision and hardcoding `rowheight=20` in six
panels is the same defect as hardcoding `#98a2ad`.
"""
import collections
import io
import json
import os
import sys

Theme = collections.namedtuple("Theme", "name label base dark tokens metrics")

#: Tokens every theme inherits. Values here are the **light** theme; `DARK`
#: overrides what it needs. Grouped by meaning, and the grouping is load-bearing
#: -- `_GROUPS` drives the audit and the settings UI.
_BASE = {
    # -- surfaces ---------------------------------------------------------
    "surface.window":       "#f4f5f7",
    "surface.panel":        "#ffffff",
    "surface.raised":       "#ffffff",
    "surface.sunken":       "#eceef1",
    "surface.alt_row":      "#f7f8fa",
    "surface.tooltip":      "#fdfdf6",

    # -- text -------------------------------------------------------------
    #: **`text.muted` was `#79838f` and measured 3.85:1 on the panel.** It
    #: passed this project's own `QUIET = 3.0` bar and fails WCAG AA for body
    #: text, and it is the highest-traffic color in the application: every
    #: `Muted.TLabel` uses it, which is every hint, every reason a thing is
    #: empty, and every explanation of a limitation — exactly the text a
    #: first-time user reads most and an experienced one reads least. Raised
    #: to 5.18:1.
    #:
    #: The eleven "unknown / absent" tokens below shared that same gray and
    #: were raised **with** it rather than separately. They are one color on
    #: purpose — *nobody has measured this* should look the same wherever it
    #: appears — and splitting the family to fix one member would have been a
    #: redesign rather than a readability fix.
    "text.primary":         "#1b1f23",
    "text.secondary":       "#4a525b",
    "text.muted":           "#646e7a",
    "text.inverse":         "#ffffff",
    "text.link":            "#2f5d8a",
    "text.heading":         "#12161a",

    # -- interaction ------------------------------------------------------
    "state.selected_bg":    "#3a6ea5",
    "state.selected_fg":    "#ffffff",
    "state.hover_bg":       "#e3e8ef",
    "state.pressed_bg":     "#d3dae3",
    "state.focus_ring":     "#2f7fd0",
    "state.disabled_fg":    "#a8b0b8",
    "state.border":         "#c8ccd0",
    "state.separator":      "#dde1e5",
    "state.trough":         "#e2e5e9",

    # -- status -----------------------------------------------------------
    "status.success":       "#2e7d4f",
    "status.warning":       "#8a6410",
    "status.error":         "#b00020",
    "status.info":          "#2f5d8a",

    # -- evidence grades (core.provenance) --------------------------------
    "grade.OBS":            "#2e7d4f",
    "grade.SUP":            "#2f5d8a",
    "grade.INF":            "#8a6410",
    "grade.SPEC":           "#a4501f",
    "grade.UNK":            "#646e7a",

    # -- build classification ---------------------------------------------
    "build.Retail":         "#2e7d4f",
    "build.Prototype":      "#6b3fa0",
    "build.Review":         "#2f5d8a",
    "build.Sample":         "#2f5d8a",
    "build.Demo":           "#8a6410",
    "build.Debug":          "#a4501f",
    "build.Cancelled":      "#b00020",
    "build.Unknown":        "#646e7a",

    # -- authenticity (knowledge.authenticity) ----------------------------
    "authenticity.VERIFIED_ORIGINAL":   "#2e7d4f",
    "authenticity.UNVERIFIED_ORIGINAL": "#2f5d8a",
    "authenticity.FAITHFUL_REPACK":     "#8a6410",
    "authenticity.MODIFIED":            "#a4501f",
    "authenticity.BAD_DUMP":            "#b00020",
    "authenticity.UNKNOWN":             "#646e7a",

    # -- confidence (knowledge.confidence) --------------------------------
    "confidence.PROVEN":     "#2e7d4f",
    "confidence.SUPPORTED":  "#2f5d8a",
    "confidence.LIKELY":     "#8a6410",
    "confidence.UNRESOLVED": "#646e7a",

    # -- research residency (tools.accession) -----------------------------
    "residency.FULL":       "#2e7d4f",
    "residency.SELECTIVE":  "#2f5d8a",
    "residency.EXECUTABLE": "#8a6410",
    "residency.NONE":       "#646e7a",

    # -- capability ledger -------------------------------------------------
    "capability.exposed":   "#2e7d4f",
    "capability.sdk_only":  "#8a6410",
    "capability.absent":    "#646e7a",
    "capability.validated": "#2e7d4f",

    # -- syntax: JSON -------------------------------------------------------
    "syntax.json.key":      "#2f5d8a",
    "syntax.json.string":   "#2e7d4f",
    "syntax.json.number":   "#a4501f",
    "syntax.json.literal":  "#6b3fa0",
    "syntax.json.punct":    "#646e7a",

    # -- syntax: hex --------------------------------------------------------
    "syntax.hex.address":   "#5b6b7c",
    "syntax.hex.ascii":     "#4a525b",
    "syntax.hex.zero":      "#767f8a",
    "syntax.hex.header_bg": "#3a6ea5",
    "syntax.hex.header_fg": "#ffffff",
    "syntax.hex.select_bg": "#2f5d8a",
    "syntax.hex.select_fg": "#ffffff",

    # -- syntax: diff -------------------------------------------------------
    "syntax.diff.added":    "#2e7d4f",
    "syntax.diff.removed":  "#b00020",
    "syntax.diff.changed":  "#8a6410",
    "syntax.diff.context":  "#646e7a",

    # -- syntax: logs -------------------------------------------------------
    "syntax.log.exception": "#b00020",
    "syntax.log.diagnosis": "#8a6410",
    "syntax.log.validate":  "#2f5d8a",
    "syntax.log.identify":  "#2e7d4f",
    "syntax.log.capability": "#2e7d4f",
    "syntax.log.ui":        "#646e7a",

    # -- search -------------------------------------------------------------
    "search.match_bg":      "#ffe9a8",
    "search.match_fg":      "#1b1f23",
    "search.current_bg":    "#eda52a",

    # -- 3D viewport --------------------------------------------------------
    "viewport.background":  "#e8ebee",
    "viewport.grid":        "#c8ccd0",
    "viewport.grid_major":  "#aab2ba",
    "viewport.axis_x":      "#c0392b",
    "viewport.axis_y":      "#27853f",
    "viewport.axis_z":      "#2f5d8a",
    "viewport.wireframe":   "#41586b",
    "viewport.surface":     "#8899aa",
    "viewport.bbox":        "#8a6410",
    "viewport.selection":   "#2f7fd0",
    "viewport.overlay_fg":  "#1b1f23",
    "viewport.overlay_bg":  "#ffffff",
    "viewport.empty_text":  "#646e7a",
    # A collision volume is drawn in its evidence grade's hue, damped so a
    # wireframe of a hundred boxes does not overwhelm the geometry behind it.
    # Same meaning as `grade.*`, different job — hence its own tokens rather
    # than a hardcoded second table in the viewport.
    "viewport.volume.OBS":  "#8a6410",
    "viewport.volume.SUP":  "#7a6220",
    "viewport.volume.INF":  "#6b5a2e",
    "viewport.volume.SPEC": "#5c5238",
    "viewport.volume.UNK":  "#6f6f6f",
    "viewport.edge.normal": "#c8ccd0",
    "viewport.edge.dim":    "#dde1e5",
    "viewport.edge.flag":   "#b00020",
    "viewport.wire.normal": "#2f5d8a",
    "viewport.wire.dim":    "#9aa5b1",
    "viewport.wire.flag":   "#b00020",

    # -- waveform / audio ---------------------------------------------------
    "audio.waveform":       "#3a6ea5",
    "audio.waveform_bg":    "#f7f8fa",
    "audio.centreline":     "#c8ccd0",
    "audio.playhead":       "#b00020",

    # -- image viewer -------------------------------------------------------
    "image.canvas_bg":      "#eceef1",
    "image.checker_a":      "#ffffff",
    "image.checker_b":      "#e2e5e9",

    # -- charts -------------------------------------------------------------
    "chart.axis":           "#646e7a",
    "chart.grid":           "#dde1e5",
    "chart.series.0":       "#2f5d8a",
    "chart.series.1":       "#2e7d4f",
    "chart.series.2":       "#a4501f",
    "chart.series.3":       "#6b3fa0",
    "chart.series.4":       "#8a6410",
}

#: The dark theme is **designed, not inverted**. Backgrounds sit around
#: `#1b1f23`-`#262b31` rather than pure black, text tops out at `#dfe4ea`
#: rather than pure white, and every semantic hue keeps its *identity* while
#: gaining lightness and losing saturation — a dark-mode error must still read
#: as an error, and `grade.OBS` must still be the same green idea it is in
#: light. Accents are deliberately desaturated for long sessions.
_DARK = {
    "surface.window":       "#16191d",
    "surface.panel":        "#1b1f23",
    "surface.raised":       "#22272c",
    "surface.sunken":       "#121417",
    "surface.alt_row":      "#1f242a",
    "surface.tooltip":      "#2a3038",

    "text.primary":         "#dfe4ea",
    "text.secondary":       "#b3bcc6",
    "text.muted":           "#8792a0",
    "text.inverse":         "#12161a",
    "text.link":            "#7fb2d9",
    "text.heading":         "#eef2f6",

    "state.selected_bg":    "#2f5d8a",
    "state.selected_fg":    "#f2f6fa",
    "state.hover_bg":       "#2a3038",
    "state.pressed_bg":     "#323a44",
    "state.focus_ring":     "#7fb2d9",
    "state.disabled_fg":    "#5c6773",
    "state.border":         "#39414a",
    "state.separator":      "#2c333b",
    "state.trough":         "#252b32",

    "status.success":       "#7fd18a",
    "status.warning":       "#e8c06a",
    "status.error":         "#e0607a",
    "status.info":          "#8fc7f0",

    "grade.OBS":            "#7fd18a",
    "grade.SUP":            "#8fc7f0",
    "grade.INF":            "#e8c06a",
    "grade.SPEC":           "#e08a6a",
    "grade.UNK":            "#98a2ad",

    "build.Retail":         "#7fd18a",
    "build.Prototype":      "#c2a5e8",
    "build.Review":         "#8fc7f0",
    "build.Sample":         "#8fc7f0",
    "build.Demo":           "#e8c06a",
    "build.Debug":          "#e08a6a",
    "build.Cancelled":      "#e0607a",
    "build.Unknown":        "#98a2ad",

    "authenticity.VERIFIED_ORIGINAL":   "#7fd18a",
    "authenticity.UNVERIFIED_ORIGINAL": "#8fc7f0",
    "authenticity.FAITHFUL_REPACK":     "#e8c06a",
    "authenticity.MODIFIED":            "#e08a6a",
    "authenticity.BAD_DUMP":            "#e0607a",
    "authenticity.UNKNOWN":             "#98a2ad",

    "confidence.PROVEN":     "#7fd18a",
    "confidence.SUPPORTED":  "#8fc7f0",
    "confidence.LIKELY":     "#e8c06a",
    "confidence.UNRESOLVED": "#98a2ad",

    "residency.FULL":       "#7fd18a",
    "residency.SELECTIVE":  "#8fc7f0",
    "residency.EXECUTABLE": "#e8c06a",
    "residency.NONE":       "#98a2ad",

    "capability.exposed":   "#7fd18a",
    "capability.sdk_only":  "#e8c06a",
    "capability.absent":    "#98a2ad",
    "capability.validated": "#7fd18a",

    "syntax.json.key":      "#8fc7f0",
    "syntax.json.string":   "#7fd18a",
    "syntax.json.number":   "#e08a6a",
    "syntax.json.literal":  "#c2a5e8",
    "syntax.json.punct":    "#8792a0",

    "syntax.hex.address":   "#7f9bb5",
    "syntax.hex.ascii":     "#9aa5b1",
    "syntax.hex.zero":      "#7a8590",
    "syntax.hex.header_bg": "#3a6ea5",
    "syntax.hex.header_fg": "#f2f6fa",
    "syntax.hex.select_bg": "#2f5d8a",
    "syntax.hex.select_fg": "#f2f6fa",

    "syntax.diff.added":    "#7fd18a",
    "syntax.diff.removed":  "#e0607a",
    "syntax.diff.changed":  "#e8c06a",
    "syntax.diff.context":  "#8792a0",

    "syntax.log.exception": "#e08a6a",
    "syntax.log.diagnosis": "#e8c06a",
    "syntax.log.validate":  "#8fc7f0",
    "syntax.log.identify":  "#7fd18a",
    "syntax.log.capability": "#7fd18a",
    "syntax.log.ui":        "#98a2ad",

    "search.match_bg":      "#4e4018",
    "search.match_fg":      "#f2f6fa",
    "search.current_bg":    "#856a27",

    "viewport.background":  "#12161a",
    "viewport.grid":        "#26282b",
    "viewport.grid_major":  "#39414a",
    "viewport.axis_x":      "#c96a6a",
    "viewport.axis_y":      "#5fb37a",
    "viewport.axis_z":      "#7f9bb5",
    "viewport.wireframe":   "#41586b",
    "viewport.surface":     "#8899aa",
    "viewport.bbox":        "#b3792a",
    "viewport.selection":   "#8fd3ff",
    "viewport.overlay_fg":  "#c8ccd0",
    "viewport.overlay_bg":  "#1e2022",
    "viewport.empty_text":  "#6b7580",
    "viewport.volume.OBS":  "#e8c06a",
    "viewport.volume.SUP":  "#c9a95c",
    "viewport.volume.INF":  "#9e7f4a",
    "viewport.volume.SPEC": "#7c6338",
    "viewport.volume.UNK":  "#5c5c5c",
    "viewport.edge.normal": "#12161a",
    "viewport.edge.dim":    "#20262c",
    "viewport.edge.flag":   "#b00020",
    "viewport.wire.normal": "#7fb2d9",
    "viewport.wire.dim":    "#41586b",
    "viewport.wire.flag":   "#e0607a",

    "audio.waveform":       "#7fb2d9",
    "audio.waveform_bg":    "#1b1f23",
    "audio.centreline":     "#39414a",
    "audio.playhead":       "#e0607a",

    "image.canvas_bg":      "#16191d",
    "image.checker_a":      "#2a3038",
    "image.checker_b":      "#20262c",

    "chart.axis":           "#8792a0",
    "chart.grid":           "#2c333b",
    "chart.series.0":       "#8fc7f0",
    "chart.series.1":       "#7fd18a",
    "chart.series.2":       "#e08a6a",
    "chart.series.3":       "#c2a5e8",
    "chart.series.4":       "#e8c06a",
}

#: Not colors, and just as much a theme decision. Hardcoding `rowheight=20`
#: in six panels is the same defect as hardcoding `#98a2ad` in six panels.
_METRICS = {
    "font.ui":              ("Segoe UI", 9),
    "font.ui.bold":         ("Segoe UI", 9, "bold"),
    "font.heading":         ("Segoe UI", 11, "bold"),
    "font.small":           ("Segoe UI", 8),
    "font.mono":            ("Consolas", 10),
    "font.mono.small":      ("Consolas", 9),
    "metric.row_height":    20,
    "metric.pad":           8,
    "metric.pad.small":     4,
    "metric.pad.large":     12,
    "metric.tree_indent":   18,
    "metric.border_width":  1,
    "metric.focus_width":   1,
}

LIGHT = Theme("light", "Light", None, False, dict(_BASE), dict(_METRICS))
DARK = Theme("dark", "Dark", "light", True, dict(_DARK), {})

THEMES = collections.OrderedDict((t.name, t) for t in (LIGHT, DARK))

#: `system` is not a theme; it is a *policy* that selects one.
SYSTEM = "system"

_GROUPS = ("surface", "text", "state", "status", "grade", "build",
           "authenticity", "confidence", "residency", "capability", "syntax",
           "search", "viewport", "audio", "image", "chart")


# ------------------------------------------------------------- resolution ---
def _resolved(theme):
    """Every token for this theme, with `base` inheritance applied."""
    out = {}
    if theme.base:
        out.update(_resolved(THEMES[theme.base]))
    else:
        out.update(_BASE)
    out.update(theme.tokens)
    return out


def _resolved_metrics(theme):
    out = dict(_METRICS)
    if theme.base:
        out.update(_resolved_metrics(THEMES[theme.base]))
    out.update(theme.metrics)
    return out


_active = None          # the Theme in force
_choice = None          # what the user picked: a name, or SYSTEM
_cache = {}
_subscribers = []


def system_prefers_dark():
    """Whether the OS is in dark mode. False when it cannot be determined.

    Windows records this in the registry as `AppsUseLightTheme`; macOS in
    `AppleInterfaceStyle`. Neither is worth an exception, so an unreadable
    setting means light — the safe answer, since a light theme on a dark
    desktop is merely unfashionable while the reverse can be unreadable.
    """
    try:
        if sys.platform.startswith("win"):
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            try:
                value, _t = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return value == 0
            finally:
                winreg.CloseKey(key)
        if sys.platform == "darwin":
            import subprocess
            out = subprocess.check_output(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                stderr=subprocess.DEVNULL)
            return b"dark" in out.lower()
        return os.environ.get("SRC_THEME_DARK", "") == "1"
    except Exception:
        return False


def resolve(choice):
    """The `Theme` a choice selects. `system` consults the OS each time."""
    if choice == SYSTEM or not choice:
        return THEMES["dark"] if system_prefers_dark() else THEMES["light"]
    return THEMES.get(choice, THEMES["light"])


def active():
    """The theme in force, loading the saved preference on first use."""
    global _active, _choice
    if _active is None:
        _choice = load_choice()
        _active = resolve(_choice)
        _rebuild()
    return _active


def choice():
    """What the user selected — a theme name, or `system`."""
    active()
    return _choice


def _rebuild():
    _cache.clear()
    _cache["colours"] = _resolved(_active)
    _cache["metrics"] = _resolved_metrics(_active)


def colour(token, default=None):
    """The color for a semantic token.

    A missing token is a **bug in the caller**, not a reason to draw nothing,
    so it falls back to `text.primary` and is recorded. `test_theme` asserts
    that every token any module asks for exists in every theme, which is what
    keeps this from becoming a silent default.
    """
    active()
    value = _cache["colours"].get(token)
    if value is None:
        _missing.add(token)
        if default is not None:
            return default
        return _cache["colours"]["text.primary"]
    return value


#: Tokens asked for that no theme defines. Surfaced by `audit()` and by the
#: Developer Log rather than swallowed.
_missing = set()


def missing_tokens():
    return set(_missing)


def metric(name, default=None):
    active()
    value = _cache["metrics"].get(name)
    return default if value is None else value


def font(name):
    """A metric that is a font tuple, ready for Tk."""
    return metric(name, ("TkDefaultFont", 9))


def tokens():
    """Every token name the active theme defines."""
    active()
    return sorted(_cache["colours"])


def groups():
    """`{group: [token]}` for the audit and any settings UI."""
    out = collections.OrderedDict((g, []) for g in _GROUPS)
    for t in tokens():
        out.setdefault(t.split(".")[0], []).append(t)
    return out


def is_dark():
    return bool(active().dark)


# ------------------------------------------------------------ switching -----
def subscribe(callback):
    """Call `callback(theme)` whenever the theme changes. Returns an unsubscribe.

    Held **weakly by convention**: every subscriber must unsubscribe when its
    window closes, or a destroyed Tk widget is repainted on the next switch and
    raises `TclError` from a callback nobody can see. `ThemedMixin` does this
    for you and is what panels should use.
    """
    _subscribers.append(callback)

    def _drop():
        if callback in _subscribers:
            _subscribers.remove(callback)
    return _drop


def use(choice_name, persist=True):
    """Switch theme. Every subscriber repaints; no restart, no reload."""
    global _active, _choice
    active()
    _choice = choice_name
    _active = resolve(choice_name)
    _rebuild()
    if persist:
        save_choice(choice_name)
    broadcast()
    return _active


def broadcast():
    """Notify every subscriber. One failing subscriber never blocks the rest."""
    failures = []
    for cb in list(_subscribers):
        try:
            cb(_active)
        except Exception as exc:                            # pragma: no cover
            failures.append((cb, exc))
            if cb in _subscribers:
                _subscribers.remove(cb)
    return failures


def refresh_system():
    """Re-resolve if following the OS and the OS has changed. True if switched."""
    global _active
    if choice() != SYSTEM:
        return False
    want = resolve(SYSTEM)
    if want.name == _active.name:
        return False
    _active = want
    _rebuild()
    broadcast()
    return True


# ---------------------------------------------------------- persistence -----
# **`core.settings` owns the file; this owns the theme.** These three used to
# read and write `settings.json` themselves, and so did `core.recent` and the
# Explorer's viewer preferences — three writers, three read-modify-writes, one
# fact. Nothing had lost a setting yet, which was luck: two writers that both
# read before either writes lose the first write, and the sprint that added a
# recent-files list and a rendering toggle would have made it five.
def settings_path():
    from . import settings as _settings
    return _settings.path()


def load_choice():
    from . import settings as _settings
    value = _settings.get("theme")
    if value == SYSTEM or value in THEMES:
        return value
    return SYSTEM


def save_choice(value):
    from . import settings as _settings
    return _settings.update({"theme": value})


# ------------------------------------------------------------------ ttk -----
def apply_ttk(root, style=None):
    """Configure ttk so unstyled widgets inherit the theme.

    Tk's own themes hardcode colors that no `configure` call reaches — most
    painfully `Treeview`'s field background and the notebook tab strip. The
    `clam` theme is used as the base because it is the one built-in theme that
    honors every `configure` used here; `vista`/`xpnative` silently ignore
    background changes and would leave a dark application with white tables.
    """
    import tkinter.ttk as ttk
    style = style or ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:                                        # pragma: no cover
        pass

    c, m = colour, metric
    ui, mono = font("font.ui"), font("font.mono")

    root.configure(background=c("surface.window"))
    style.configure(".", background=c("surface.panel"),
                    foreground=c("text.primary"),
                    fieldbackground=c("surface.panel"),
                    bordercolor=c("state.border"),
                    darkcolor=c("surface.raised"),
                    lightcolor=c("surface.raised"),
                    troughcolor=c("state.trough"),
                    focuscolor=c("state.focus_ring"),
                    selectbackground=c("state.selected_bg"),
                    selectforeground=c("state.selected_fg"),
                    insertcolor=c("text.primary"),
                    font=ui)
    style.configure("TFrame", background=c("surface.panel"))
    style.configure("TLabelframe", background=c("surface.panel"),
                    bordercolor=c("state.border"))
    style.configure("TLabelframe.Label", background=c("surface.panel"),
                    foreground=c("text.secondary"))
    style.configure("TLabel", background=c("surface.panel"),
                    foreground=c("text.primary"))
    style.configure("Heading.TLabel", foreground=c("text.heading"),
                    font=font("font.heading"))
    style.configure("Muted.TLabel", foreground=c("text.muted"))
    # **`surface.tooltip` was declared in both palettes and drawn by nothing.**
    # It has been in this file since the theme was written; the product had no
    # tooltip, so the token sat unused while a `?` in the vehicle form promised
    # an explanation the Explorer could not show. `tools.tooltip` draws it now.
    style.configure("Tip.TFrame", background=c("surface.tooltip"),
                    relief="solid", borderwidth=1)
    style.configure("Tip.TLabel", background=c("surface.tooltip"),
                    foreground=c("text.primary"))
    style.configure("Link.TLabel", foreground=c("text.link"))
    style.configure("Error.TLabel", foreground=c("status.error"))
    style.configure("Warning.TLabel", foreground=c("status.warning"))
    style.configure("Success.TLabel", foreground=c("status.success"))

    style.configure("TButton", background=c("surface.raised"),
                    foreground=c("text.primary"),
                    bordercolor=c("state.border"),
                    focusthickness=m("metric.focus_width"),
                    padding=(m("metric.pad"), m("metric.pad.small")))
    style.map("TButton",
              background=[("pressed", c("state.pressed_bg")),
                          ("active", c("state.hover_bg")),
                          ("disabled", c("surface.panel"))],
              foreground=[("disabled", c("state.disabled_fg"))])

    for widget in ("TCheckbutton", "TRadiobutton"):
        style.configure(widget, background=c("surface.panel"),
                        foreground=c("text.primary"),
                        indicatorcolor=c("surface.raised"))
        style.map(widget,
                  background=[("active", c("state.hover_bg"))],
                  foreground=[("disabled", c("state.disabled_fg"))],
                  indicatorcolor=[("selected", c("state.selected_bg"))])

    style.configure("TEntry", fieldbackground=c("surface.raised"),
                    foreground=c("text.primary"),
                    bordercolor=c("state.border"),
                    insertcolor=c("text.primary"),
                    padding=m("metric.pad.small"))
    style.map("TEntry",
              fieldbackground=[("disabled", c("surface.sunken"))],
              foreground=[("disabled", c("state.disabled_fg"))],
              bordercolor=[("focus", c("state.focus_ring"))])

    style.configure("TCombobox", fieldbackground=c("surface.raised"),
                    background=c("surface.raised"),
                    foreground=c("text.primary"),
                    arrowcolor=c("text.secondary"),
                    bordercolor=c("state.border"))
    style.map("TCombobox",
              fieldbackground=[("readonly", c("surface.raised"))],
              foreground=[("disabled", c("state.disabled_fg"))])
    # The dropdown list is a Tk listbox the ttk style cannot reach.
    root.option_add("*TCombobox*Listbox.background", c("surface.raised"))
    root.option_add("*TCombobox*Listbox.foreground", c("text.primary"))
    root.option_add("*TCombobox*Listbox.selectBackground",
                    c("state.selected_bg"))
    root.option_add("*TCombobox*Listbox.selectForeground",
                    c("state.selected_fg"))

    style.configure("TNotebook", background=c("surface.window"),
                    bordercolor=c("state.border"), tabmargins=(2, 4, 2, 0))
    # Tab padding is deliberately modest: the Explorer carries thirteen tabs
    # and generous padding clips their labels rather than widening the strip.
    style.configure("TNotebook.Tab", background=c("surface.sunken"),
                    foreground=c("text.secondary"),
                    bordercolor=c("state.border"),
                    padding=(m("metric.pad.small"), m("metric.pad.small")))
    style.map("TNotebook.Tab",
              background=[("selected", c("surface.panel")),
                          ("active", c("state.hover_bg"))],
              foreground=[("selected", c("text.primary")),
                          ("disabled", c("state.disabled_fg"))])

    style.configure("Treeview", background=c("surface.panel"),
                    fieldbackground=c("surface.panel"),
                    foreground=c("text.primary"),
                    bordercolor=c("state.border"),
                    rowheight=m("metric.row_height"), font=ui)
    style.map("Treeview",
              background=[("selected", c("state.selected_bg"))],
              foreground=[("selected", c("state.selected_fg"))])
    style.configure("Treeview.Heading", background=c("surface.sunken"),
                    foreground=c("text.secondary"),
                    bordercolor=c("state.border"), font=font("font.ui.bold"),
                    padding=m("metric.pad.small"))
    style.map("Treeview.Heading",
              background=[("active", c("state.hover_bg"))])
    style.configure("Mono.Treeview", font=font("font.mono.small"))

    style.configure("TScrollbar", background=c("surface.raised"),
                    troughcolor=c("state.trough"),
                    bordercolor=c("state.border"),
                    arrowcolor=c("text.secondary"))
    style.map("TScrollbar",
              background=[("active", c("state.hover_bg"))])
    style.configure("TProgressbar", background=c("status.info"),
                    troughcolor=c("state.trough"),
                    bordercolor=c("state.border"))
    style.configure("TSeparator", background=c("state.separator"))
    style.configure("TPanedwindow", background=c("surface.window"))
    style.configure("Sash", sashthickness=6,
                    background=c("state.separator"))
    style.configure("TScale", background=c("surface.panel"),
                    troughcolor=c("state.trough"))
    style.configure("TSpinbox", fieldbackground=c("surface.raised"),
                    foreground=c("text.primary"),
                    arrowcolor=c("text.secondary"))

    # Classic Tk widgets — Text, Canvas, Listbox, Menu, Toplevel — take no
    # ttk style at all. `option_add` is the only mechanism that reaches them
    # before they are created, and `retint` handles the ones already alive.
    root.option_add("*Text.background", c("surface.panel"))
    root.option_add("*Text.foreground", c("text.primary"))
    root.option_add("*Text.insertBackground", c("text.primary"))
    root.option_add("*Text.selectBackground", c("state.selected_bg"))
    root.option_add("*Text.selectForeground", c("state.selected_fg"))
    root.option_add("*Listbox.background", c("surface.panel"))
    root.option_add("*Listbox.foreground", c("text.primary"))
    root.option_add("*Canvas.background", c("surface.panel"))
    root.option_add("*Menu.background", c("surface.raised"))
    root.option_add("*Menu.foreground", c("text.primary"))
    root.option_add("*Menu.activeBackground", c("state.selected_bg"))
    root.option_add("*Menu.activeForeground", c("state.selected_fg"))
    root.option_add("*Menu.selectColor", c("text.primary"))
    root.option_add("*Toplevel.background", c("surface.window"))
    return style


#: Which token a classic Tk widget's options should take. Keyed by the Tk class
#: name, because that is what `winfo_class()` reports and it is the only thing
#: available when walking a live widget tree.
_RETINT = {
    "Text":     {"background": "surface.panel", "foreground": "text.primary",
                 "insertbackground": "text.primary",
                 "selectbackground": "state.selected_bg",
                 "selectforeground": "state.selected_fg",
                 "highlightbackground": "state.border"},
    "Listbox":  {"background": "surface.panel", "foreground": "text.primary",
                 "selectbackground": "state.selected_bg",
                 "selectforeground": "state.selected_fg"},
    "Canvas":   {"background": "surface.panel",
                 "highlightbackground": "state.border"},
    "Frame":    {"background": "surface.panel"},
    "Toplevel": {"background": "surface.window"},
    "Tk":       {"background": "surface.window"},
    "Label":    {"background": "surface.panel", "foreground": "text.primary"},
    "Menu":     {"background": "surface.raised", "foreground": "text.primary",
                 "activebackground": "state.selected_bg",
                 "activeforeground": "state.selected_fg"},
}


def retint(widget, overrides=None):
    """Re-color a **live** classic-Tk widget tree in place.

    `option_add` only affects widgets created *after* it runs, so switching
    theme with windows open needs this. Options a widget does not support are
    skipped rather than raising — a `Canvas` has no `foreground`, and probing
    is cheaper than maintaining a per-class option list that drifts.

    `overrides` lets a panel keep a deliberate non-default, e.g. a viewport
    canvas that wants `viewport.background` rather than `surface.panel`.
    """
    import tkinter as tk
    mapping = dict(_RETINT.get(widget.winfo_class(), {}))
    mapping.update(overrides or {})
    for option, token in mapping.items():
        try:
            widget.configure(**{option: colour(token)})
        except tk.TclError:
            pass
    for child in widget.winfo_children():
        retint(child)


# ---------------------------------------------------------------- audit -----
def audit():
    """`{theme: [token missing a value]}` — the completeness check.

    A theme inheriting from `light` cannot be incomplete, which is the point of
    `base`. This exists so a future theme declaring `base=None` cannot ship
    with holes.
    """
    out = {}
    reference = set(_BASE)
    for name, t in THEMES.items():
        have = set(_resolved(t))
        gap = sorted(reference - have)
        if gap:
            out[name] = gap
    return out
