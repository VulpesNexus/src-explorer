"""EXPLORE surface. The Qt stylesheet and palette, generated from a Tokens
instance.

Why generated: the current Explorer's ``theme.py`` reaches its widgets through
forty lines of ``s.configure`` per theme, and the audit found a viewport with
its own private palette. Here a widget never sees a hex value — it declares a
role (``variant="primary"``, ``role="banner"``, ``state="ready"``) and this
module decides what that looks like, for every theme and density at once.

Widgets are styled on the Fusion base style so unstyled parts (check marks,
arrows, branch indicators) are painted from the palette, which ``palette()``
also builds from the tokens; native dialogs therefore match without a
stylesheet of their own. Focus is a 2-px ring drawn as a border with padding
compensation so a focused control does not change size (UXP R34).

Simulated states: the gallery sets ``sim="hover"`` or ``sim="focus"`` on a
widget to show the state in a screenshot; the selectors here treat those
exactly like ``:hover`` and ``:focus``. Nothing in the product sets them.
"""
from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from .assets import glyphs
from .tokens import READINESS_WORDS, Tokens


def build(t: Tokens) -> str:
    """The complete stylesheet for one theme at one density."""
    g = glyphs(t)
    parts = [
        _base(t), _buttons(t), _inputs(t, g), _checks(t, g), _views(t),
        _tabs(t), _toolbar(t), _menus(t, g), _statusbar(t), _splitter(t),
        _scrollbars(t), _tooltip(t), _progress(t), _groupbox(t), _frames(t),
        _labels(t), _workbench(t),
    ]
    return "\n".join(parts)


# --- pieces ----------------------------------------------------------------

def mono_family(t: Tokens) -> str:
    """The fixed-width family to name in a sheet or in HTML.

    One that is here. A name that is not sends Qt through every installed font
    for another name of it, 3.8 s with 2,950 of them, and the first page with
    a code label waited for that (2026-12-24)."""
    return resolve_family(tuple(t.font_mono), fixed=True)


def _base(t: Tokens) -> str:
    return f"""
QWidget {{ font-size: {t.type.body.size}px; }}
QMainWindow, QDialog {{ background: {t.surface.window}; }}
QAbstractScrollArea {{ background: {t.surface.panel}; }}
QScrollArea {{ border: none; background: {t.surface.window}; }}
QScrollArea > QWidget > QWidget {{ background: {t.surface.window}; }}
"""


def _buttons(t: Tokens) -> str:
    h = t.height - 4  # content height: 1-px border and 1-px padding each side
    a = t.accent
    return f"""
QPushButton {{
    background: {t.surface.panel}; color: {t.text.primary};
    border: 1px solid {t.border}; border-radius: {t.radius.medium}px;
    padding: 1px {t.spacing.md}px; min-height: {h}px; max-height: {h}px;
    min-width: 64px;
}}
QPushButton:hover, QPushButton[sim="hover"] {{ background: {t.hover}; }}
QPushButton:pressed {{ background: {t.pressed}; }}
QPushButton:focus, QPushButton[sim="focus"] {{
    border: 2px solid {t.focus_ring}; padding: 0 {t.spacing.md - 1}px;
}}
QPushButton:disabled {{
    background: {t.surface.sunken}; color: {t.text.disabled};
    border-color: {t.divider};
}}
QPushButton[variant="primary"] {{
    background: {a.base}; color: {t.text.on_accent}; border-color: {a.base};
}}
QPushButton[variant="primary"]:hover, QPushButton[variant="primary"][sim="hover"] {{
    background: {a.hover}; border-color: {a.hover};
}}
QPushButton[variant="primary"]:pressed {{
    background: {a.pressed}; border-color: {a.pressed};
}}
QPushButton[variant="primary"]:focus, QPushButton[variant="primary"][sim="focus"] {{
    border: 2px solid {t.focus_ring_on_accent}; padding: 0 {t.spacing.md - 1}px;
}}
QPushButton[variant="primary"]:disabled {{
    background: {t.surface.sunken}; color: {t.text.disabled};
    border-color: {t.divider};
}}
QPushButton[variant="quiet"] {{
    background: transparent; border-color: transparent;
}}
QPushButton[variant="quiet"]:hover, QPushButton[variant="quiet"][sim="hover"] {{
    background: {t.hover};
}}
QPushButton[variant="quiet"]:pressed {{ background: {t.pressed}; }}
QPushButton[variant="quiet"]:focus, QPushButton[variant="quiet"][sim="focus"] {{
    border: 2px solid {t.focus_ring}; padding: 0 {t.spacing.md - 1}px;
}}
QPushButton[variant="quiet"]:disabled {{
    background: transparent; color: {t.text.disabled}; border-color: transparent;
}}
"""


#: How many rows a drop-down list may show before it scrolls. Set on every
#: ``QComboBox`` from the stylesheet, so no call site has to remember it.
#:
#: Redesign preview, 2026-10-24: "Dropdowns are kinda weird and shift
#: when reaching the bottom instead of just showing the whole list." Measured
#: on the Lineage *Subsystem* list (22 rows): the stylesheet left Qt's
#: Mac-like popup in charge, which lines the list up over the current item,
#: ignores ``maxVisibleItems``, and clipped the 22nd row behind a scroll arrow
#: that shifts the list on hover. ``combobox-popup: 0`` asks for a plain
#: drop-down instead; that one honors ``maxVisibleItems`` and opens upward when
#: the space below is short, and it scrolls only when neither side of the
#: screen holds the list. 128 rows is more than any screen holds at 100 %
#: text size, so the cap never decides — the screen does.
COMBO_MAX_VISIBLE = 128


def _inputs(t: Tokens, g: dict[str, str]) -> str:
    h = t.height - 4
    return f"""
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QAbstractSpinBox {{
    background: {t.surface.panel}; color: {t.text.primary};
    border: 1px solid {t.border}; border-radius: {t.radius.medium}px;
    padding: 1px {t.spacing.sm}px; min-height: {h}px; max-height: {h}px;
    selection-background-color: {t.selection.bg};
    selection-color: {t.selection.fg};
}}
QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover,
QLineEdit[sim="hover"] {{ border-color: {t.text.secondary}; }}
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus,
QLineEdit[sim="focus"], QComboBox[sim="focus"], QAbstractSpinBox[sim="focus"] {{
    border: 2px solid {t.focus_ring}; padding: 0 {t.spacing.sm - 1}px;
}}
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled {{
    background: {t.surface.sunken}; color: {t.text.disabled};
    border-color: {t.divider};
}}
QComboBox {{
    padding-right: 24px; combobox-popup: 0;
    qproperty-maxVisibleItems: {COMBO_MAX_VISIBLE};
}}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right;
    width: 24px; border: none; background: transparent;
}}
QComboBox::down-arrow {{ image: url("{g['chevron-down']}"); width: 12px; height: 12px; }}
QComboBox::down-arrow:disabled {{ image: url("{g['chevron-down-disabled']}"); }}
QComboBox QAbstractItemView {{
    background: {t.surface.overlay}; color: {t.text.primary};
    border: 1px solid {t.border}; outline: 0; padding: {t.spacing.xs}px;
    selection-background-color: {t.hover}; selection-color: {t.text.primary};
}}
QComboBox QAbstractItemView::item {{ min-height: {t.height - 4}px; padding: 0 {t.spacing.sm}px; }}
QAbstractSpinBox {{ padding-right: 20px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    subcontrol-origin: padding; width: 18px; border: none;
    background: transparent;
}}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {t.hover}; }}
QAbstractSpinBox::up-arrow {{ image: url("{g['chevron-up']}"); width: 10px; height: 10px; }}
QAbstractSpinBox::down-arrow {{ image: url("{g['chevron-down']}"); width: 10px; height: 10px; }}
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off {{ image: url("{g['chevron-up-disabled']}"); }}
QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off {{ image: url("{g['chevron-down-disabled']}"); }}
"""


def _checks(t: Tokens, g: dict[str, str]) -> str:
    """Check boxes and radio buttons drawn from tokens: a 16-px box or
    circle, the accent fill with a Lucide check or a dot when on. Fusion's
    own frame measured about 2.2:1 on the light window, so the base style
    could not be left to draw it; a thick rounded border cannot make a ring
    in Qt style sheets (the outer radius is clamped), hence the dot image."""
    a = t.accent
    return f"""
QCheckBox, QRadioButton {{
    spacing: {t.spacing.sm}px; color: {t.text.primary}; background: transparent;
    min-height: 20px;
}}
QCheckBox:disabled, QRadioButton:disabled {{ color: {t.text.disabled}; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px; height: 16px; border: 2px solid {t.border};
    background: {t.surface.panel};
}}
QCheckBox::indicator {{ border-radius: {t.radius.small}px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {t.text.secondary}; }}
QCheckBox::indicator:focus, QRadioButton::indicator:focus {{ border: 2px solid {t.focus_ring}; }}
QCheckBox::indicator:checked {{
    background: {a.base}; border-color: {a.base}; image: url("{g['check-on-accent']}");
}}
QCheckBox::indicator:indeterminate {{
    background: {a.base}; border-color: {a.base}; image: url("{g['minus-on-accent']}");
}}
QCheckBox::indicator:checked:hover, QCheckBox::indicator:indeterminate:hover {{
    background: {a.hover}; border-color: {a.hover};
}}
QCheckBox::indicator:disabled {{ background: {t.surface.sunken}; border-color: {t.divider}; }}
QCheckBox::indicator:checked:disabled {{ image: url("{g['check-disabled']}"); }}
QCheckBox::indicator:indeterminate:disabled {{ image: url("{g['minus-disabled']}"); }}
QRadioButton::indicator:checked {{
    background: {a.base}; border-color: {a.base}; image: url("{g['dot-on-accent']}");
}}
QRadioButton::indicator:checked:hover {{ background: {a.hover}; border-color: {a.hover}; }}
QRadioButton::indicator:disabled {{ background: {t.surface.sunken}; border-color: {t.divider}; }}
QRadioButton::indicator:checked:disabled {{ image: url("{g['dot-disabled']}"); }}
QCheckBox::indicator:checked:focus, QCheckBox::indicator:indeterminate:focus, QRadioButton::indicator:checked:focus {{ border-color: {t.focus_ring}; }}
"""


def _views(t: Tokens) -> str:
    sel = t.selection
    return f"""
QTreeView, QTableView, QListView {{
    background: {t.surface.panel}; alternate-background-color: {t.surface.panel};
    color: {t.text.primary}; border: none; outline: 0;
    selection-background-color: {sel.bg}; selection-color: {sel.fg};
    show-decoration-selected: 1;
}}
QTreeView::item, QTableView::item, QListView::item {{
    min-height: {t.row_height}px; padding: 0 {t.spacing.xs}px; border: none;
}}
QTreeView::item:hover, QTableView::item:hover, QListView::item:hover {{
    background: {t.hover}; color: {t.text.primary};
}}
QTreeView::item:selected, QTableView::item:selected, QListView::item:selected {{
    background: {sel.bg}; color: {sel.fg};
}}
QTreeView::item:selected:!active, QTableView::item:selected:!active,
QListView::item:selected:!active {{
    background: {sel.inactive_bg}; color: {sel.inactive_fg};
}}
QTreeView::branch:selected {{ background: {sel.bg}; }}
QTreeView::branch:selected:!active {{ background: {sel.inactive_bg}; }}
QTreeView::branch:hover {{ background: {t.hover}; }}
QTableView {{ gridline-color: {t.divider}; }}
QTableCornerButton::section {{ background: {t.surface.window}; border: none; border-bottom: 1px solid {t.divider}; }}
QHeaderView {{ background: {t.surface.window}; }}
QHeaderView::section {{
    background: {t.surface.window}; color: {t.text.primary}; font-weight: 600;
    padding: 0 {t.spacing.sm}px; min-height: {t.row_height - 1}px; border: none;
    border-bottom: 1px solid {t.divider}; border-right: 1px solid {t.divider};
}}
QHeaderView::section:hover {{ background: {t.hover}; }}
QHeaderView::section:last {{ border-right: none; }}
"""


def _tabs(t: Tokens) -> str:
    return f"""
QTabWidget::pane {{
    border: 1px solid {t.divider}; background: {t.surface.panel}; top: -1px;
}}
QTabWidget::tab-bar {{ left: 0; }}
QTabBar {{ qproperty-drawBase: 0; background: transparent; }}
QTabBar::scroller {{ width: 40px; }}
QTabBar::tab {{
    background: transparent; color: {t.text.secondary}; border: none;
    border-bottom: 2px solid transparent; padding: 0 {t.spacing.md}px;
    min-height: {t.height + 2}px; margin-right: {t.spacing.xs}px;
}}
QTabBar::tab:hover {{ color: {t.text.primary}; border-bottom-color: {t.border}; }}
QTabBar::tab:selected {{ color: {t.text.primary}; border-bottom-color: {t.accent.base}; }}
QTabBar::tab:focus {{ border-bottom-color: {t.focus_ring}; }}
QTabBar::tab:disabled {{ color: {t.text.disabled}; }}
"""


def _toolbar(t: Tokens) -> str:
    h = t.height - 4
    return f"""
QToolBar {{
    background: {t.surface.window}; border: none;
    border-bottom: 1px solid {t.divider}; padding: {t.spacing.xs}px {t.spacing.sm}px;
    spacing: {t.spacing.xs}px;
}}
QToolBar::separator {{ width: 1px; background: {t.divider}; margin: {t.spacing.xs}px {t.spacing.xs}px; }}
QToolBar QLabel {{ background: transparent; color: {t.text.secondary}; padding: 0 {t.spacing.xs}px; }}
QToolButton {{
    background: transparent; color: {t.text.primary};
    border: 1px solid transparent; border-radius: {t.radius.medium}px;
    padding: 1px {t.spacing.sm}px; min-height: {h}px;
}}
QToolButton:hover, QToolButton[sim="hover"] {{ background: {t.hover}; }}
QToolButton:pressed {{ background: {t.pressed}; }}
QToolButton:checked {{ background: {t.accent.subtle}; border-color: {t.accent.base}; }}
QToolButton:focus, QToolButton[sim="focus"] {{ border: 2px solid {t.focus_ring}; padding: 0 {t.spacing.sm - 1}px; }}
QToolButton:disabled {{ color: {t.text.disabled}; }}
"""


def _menus(t: Tokens, g: dict[str, str]) -> str:
    return f"""
QMenuBar {{
    background: {t.surface.window}; color: {t.text.primary};
    padding: 2px {t.spacing.xs}px; border-bottom: 1px solid {t.divider};
}}
QMenuBar::item {{ padding: {t.spacing.xs}px {t.spacing.sm}px; border-radius: {t.radius.medium}px; background: transparent; }}
QMenuBar::item:selected {{ background: {t.hover}; }}
QMenuBar::item:pressed {{ background: {t.pressed}; }}
QMenu {{
    background: {t.surface.overlay}; color: {t.text.primary};
    border: 1px solid {t.border}; padding: {t.spacing.xs}px;
}}
QMenu::item {{
    padding: {t.spacing.xs + 2}px {t.spacing.xl}px {t.spacing.xs + 2}px {t.spacing.xl + 4}px;
    border-radius: {t.radius.small}px; background: transparent;
    border-left: 2px solid transparent;
}}
QMenu::item:selected {{ background: {t.hover}; border-left-color: {t.accent.base}; }}
QMenu::item:disabled {{ color: {t.text.disabled}; }}
QMenu::separator {{ height: 1px; background: {t.divider}; margin: {t.spacing.xs}px {t.spacing.sm}px; }}
QMenu::indicator {{ width: 16px; height: 16px; left: {t.spacing.sm}px; }}
QMenu::indicator:non-exclusive:checked {{ image: url("{g['check-primary']}"); }}
QMenu::indicator:exclusive:checked {{ image: url("{g['check-primary']}"); }}
"""


def _statusbar(t: Tokens) -> str:
    # **The bar is one control row tall from the start** (redesign
    # preview, 2026-10-24: "Stop button cuts off at the bottom when loading a
    # track"). The task row and its *Stop* are hidden while idle, so the bar
    # used to size itself to a label (25 px) and was never re-laid out when
    # the row appeared: measured offscreen, ``QStatusBar.sizeHint`` rose to
    # 33 px and its geometry stayed 25 px, so a 28-px button drawn at y 3 lost
    # its bottom 6 px at 640x480, 1280x720 and 1920x1080 alike. Reserving the
    # height here, from the same ``t.height`` the button is drawn at, holds
    # at every density and text size (``test_shell_progress``).
    return f"""
QStatusBar {{
    background: {t.surface.window}; color: {t.text.secondary};
    border-top: 1px solid {t.divider}; min-height: {t.height + 4}px;
}}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ background: transparent; color: {t.text.secondary}; padding: 0 {t.spacing.sm}px; }}
"""


def _splitter(t: Tokens) -> str:
    return f"""
QSplitter::handle {{ background: {t.divider}; }}
QSplitter::handle:horizontal {{ width: 5px; margin: 0 2px; }}
QSplitter::handle:vertical {{ height: 5px; margin: 2px 0; }}
QSplitter::handle:hover {{ background: {t.border}; }}
"""


def _scrollbars(t: Tokens) -> str:
    return f"""
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: {t.border}; border-radius: 3px; margin: 2px; }}
QScrollBar::handle:vertical {{ min-height: 24px; }}
QScrollBar::handle:horizontal {{ min-width: 24px; }}
QScrollBar::handle:hover {{ background: {t.text.secondary}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; background: none; border: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
"""


def _tooltip(t: Tokens) -> str:
    return f"""
QToolTip, QFrame[role="tooltip"] {{
    background: {t.surface.overlay}; color: {t.text.primary};
    border: 1px solid {t.border}; padding: {t.spacing.xs + 2}px {t.spacing.sm}px;
}}
QFrame[role="tooltip"] QLabel {{ background: transparent; color: {t.text.primary}; }}
"""


def _progress(t: Tokens) -> str:
    return f"""
QProgressBar {{
    background: {t.surface.sunken}; border: none; border-radius: 3px;
    min-height: 6px; max-height: 6px; text-align: center;
}}
QProgressBar::chunk {{ background: {t.accent.base}; border-radius: 3px; }}
"""


def _groupbox(t: Tokens) -> str:
    return f"""
QGroupBox {{
    border: 1px solid {t.divider}; border-radius: {t.radius.medium}px;
    margin-top: {t.spacing.lg + 4}px; padding: {t.spacing.md}px {t.spacing.sm}px {t.spacing.sm}px {t.spacing.sm}px;
    background: transparent;
}}
QGroupBox::title {{
    subcontrol-origin: margin; left: {t.spacing.sm}px; padding: 0 {t.spacing.xs}px;
    color: {t.text.primary};
}}
"""


def _frames(t: Tokens) -> str:
    """Cards, banners, chips, and surface swatches — the only place a widget
    role turns into a color."""
    r = t.readiness
    stripe = {"info": t.accent.base,
              "blocker": r["incomplete"].border,
              "error": r["invalid"].bg}
    out = [f"""
QFrame[role="card"] {{
    background: {t.surface.raised}; border: 1px solid {t.divider};
    border-radius: {t.radius.medium}px; padding: {t.spacing.lg}px;
}}
QFrame[role="card"] QLabel {{ background: transparent; }}
QFrame[role="pane"] {{ background: {t.surface.panel}; border: 1px solid {t.divider}; border-radius: 0; }}
QFrame[role="band"] {{ background: {t.surface.panel}; border: 0; border-bottom: 1px solid {t.divider}; border-radius: 0; }}
QFrame[role="band"][mode="project"] {{ background: {t.accent.subtle}; border-bottom: 1px solid {t.accent.base}; }}
QFrame[role="band"] QLabel {{ background: transparent; }}
QLabel[role="tag"] {{
    border: 1px solid {t.border}; border-radius: {t.radius.medium}px;
    padding: 2px {t.spacing.sm}px; color: {t.text.secondary};
}}
QLabel[role="tag"][mode="project"] {{
    background: {t.accent.base}; border-color: {t.accent.base};
    color: {t.text.on_accent}; font-weight: 600;
}}
QFrame[role="banner"] {{
    background: {t.surface.raised}; border: 1px solid {t.divider};
    border-radius: {t.radius.medium}px; padding: {t.spacing.md}px {t.spacing.lg}px;
}}
QFrame[role="banner"] QLabel {{ background: transparent; }}
"""]
    for kind, color in stripe.items():
        out.append(f'QFrame[role="banner"][kind="{kind}"] {{ border-left: 3px solid {color}; }}\n')
    out.append(f"""
QFrame[role="chip"] {{
    border: 1px solid {t.border}; border-radius: {t.radius.small}px;
    padding: 0 {t.spacing.sm - 1}px; min-height: {round(.18 * t.text_scale)}px; max-height: {round(.18 * t.text_scale)}px;
    background: {t.surface.panel};
}}
QFrame[role="chip"] QLabel {{ background: transparent; font-size: {t.type.small.size}px; }}
""")
    for w in READINESS_WORDS:
        c = r[w.key]
        out.append(
            f'QFrame[role="chip"][state="{w.key}"] {{ background: {c.bg}; '
            f'border-color: {c.border}; }}\n'
            f'QFrame[role="chip"][state="{w.key}"] QLabel {{ color: {c.fg}; }}\n')
    for name in ("window", "panel", "raised", "sunken", "overlay"):
        out.append(
            f'QFrame[role="swatch"][surface="{name}"] {{ background: '
            f'{getattr(t.surface, name)}; border: 1px solid {t.divider}; '
            f'border-radius: {t.radius.medium}px; }}\n')
    return "".join(out)


def _labels(t: Tokens) -> str:
    ty = t.type
    return f"""
QLabel {{ background: transparent; color: {t.text.primary}; }}
QLabel:disabled {{ color: {t.text.disabled}; }}
QLabel[tone="secondary"] {{ color: {t.text.secondary}; }}
QLabel[tone="disabled"] {{ color: {t.text.disabled}; }}
QLabel[type="title"] {{ font-size: {ty.title.size}px; font-weight: {ty.title.weight}; }}
QLabel[type="subtitle"] {{ font-size: {ty.subtitle.size}px; font-weight: {ty.subtitle.weight}; }}
QLabel[type="body"] {{ font-size: {ty.body.size}px; font-weight: {ty.body.weight}; }}
QLabel[type="small"] {{ font-size: {ty.small.size}px; font-weight: {ty.small.weight}; }}
QLabel[type="caption"] {{ font-size: {ty.caption.size}px; font-weight: {ty.caption.weight}; color: {t.text.secondary}; }}
QLabel[type="code"] {{ font-family: "{mono_family(t)}"; font-size: {ty.code.size}px; }}
"""


# --- palette and application -------------------------------------------------

def palette(t: Tokens) -> QPalette:
    """A palette that agrees with the stylesheet, so Fusion-painted parts and
    native dialogs match without their own rules."""
    p = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    q = QColor
    for group in (G.Active, G.Inactive, G.Disabled):
        p.setColor(group, R.Window, q(t.surface.window))
        p.setColor(group, R.WindowText, q(t.text.primary))
        p.setColor(group, R.Base, q(t.surface.panel))
        p.setColor(group, R.AlternateBase, q(t.surface.panel))
        p.setColor(group, R.Text, q(t.text.primary))
        p.setColor(group, R.Button, q(t.surface.panel))
        p.setColor(group, R.ButtonText, q(t.text.primary))
        p.setColor(group, R.BrightText, q(t.text.on_accent))
        p.setColor(group, R.ToolTipBase, q(t.surface.overlay))
        p.setColor(group, R.ToolTipText, q(t.text.primary))
        p.setColor(group, R.PlaceholderText, q(t.text.secondary))
        p.setColor(group, R.Link, q(t.text.link))
        p.setColor(group, R.LinkVisited, q(t.text.link))
        p.setColor(group, R.Highlight, q(t.selection.bg))
        p.setColor(group, R.HighlightedText, q(t.selection.fg))
        p.setColor(group, R.Light, q(t.surface.raised))
        p.setColor(group, R.Midlight, q(t.divider))
        p.setColor(group, R.Mid, q(t.border))
        p.setColor(group, R.Dark, q(t.border))
        p.setColor(group, R.Shadow, q(t.text.secondary))
    p.setColor(G.Inactive, R.Highlight, q(t.selection.inactive_bg))
    p.setColor(G.Inactive, R.HighlightedText, q(t.selection.inactive_fg))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(G.Disabled, role, q(t.text.disabled))
    p.setColor(G.Disabled, R.Base, q(t.surface.sunken))
    p.setColor(G.Disabled, R.Button, q(t.surface.sunken))
    p.setColor(G.Disabled, R.Highlight, q(t.selection.inactive_bg))
    if hasattr(R, "Accent"):  # Qt 6.6+
        p.setColor(R.Accent, q(t.accent.base))
    return p


#: One resolved family name per token stack, for the life of the process.
#: Keyed by the stack itself, so light and dark share an answer and a theme
#: change costs nothing.
_RESOLVED: dict[tuple, str] = {}


def resolve_family(stack: tuple[str, ...], fixed: bool = False) -> str:
    """The first family in ``stack`` this machine actually has, as **one name**.

    **Why one name and not the stack.** Qt will happily take a fallback list
    through ``QFont.setFamilies``, and setting the *application* font to such a
    list costs **1.4 seconds** on the first text layout of the process --
    measured here, five runs each, on a machine with 2,916 installed families:

        setFont with the families list   2,284 ms
        setFont with a single family       873 ms
        no setFont at all                  892 ms

    So the fallback chain is not free where it is declared; it is paid, once,
    by whoever first asks Qt to measure a string — which is the first label of
    the first window, on the critical path to showing anything at all. That is
    **47 % of this program's entire time to window**, spent choosing between
    fonts that are all present.

    Resolving it here instead costs one ``QFontDatabase.families()`` call,
    which pays the same font-system initialisation the first layout would have
    paid anyway (~880 ms, and unavoidable) and then answers from a set.

    The semantics are unchanged: the first available family wins, exactly as
    Qt's own fallback would have chosen, and a machine with none of them still
    gets the OS's own UI or fixed face. Only the *cost* moves.
    """
    key = (stack, fixed)
    got = _RESOLVED.get(key)
    if got is not None:
        return got
    role = (QFontDatabase.SystemFont.FixedFont if fixed
            else QFontDatabase.SystemFont.GeneralFont)
    system = QFontDatabase.systemFont(role).family()
    try:
        have = set(QFontDatabase.families())
    except Exception:                                    # noqa: BLE001
        have = set()
    chosen = next((name for name in stack if name in have), system)
    _RESOLVED[key] = chosen
    return chosen


def ui_font(t: Tokens) -> QFont:
    """The body font: the first token family present, else the OS's UI font,
    so a machine without Segoe still gets a proportional face."""
    f = QFont(resolve_family(tuple(t.font_ui)))
    f.setPixelSize(t.type.body.size)
    f.setWeight(QFont.Weight.Normal)
    # Inter draws the x of ``l1.4x4`` as a multiplication sign, and other
    # pairs as arrows. What this window shows is mostly the names of files,
    # and a name is read as it is on the disc.
    f.setFeature(QFont.Tag("calt"), 0)
    return f


def mono_font(t: Tokens) -> QFont:
    f = QFont(mono_family(t))
    f.setPixelSize(t.type.code.size)
    return f


class _Notices(QObject):
    """Holds back the notice of a new style while a sheet goes on.

    Every tab strip, scroll area, and splitter measures all that is inside it
    when it hears one, and each of those widgets was still to be styled.
    """

    def __init__(self) -> None:
        super().__init__()
        self.held: dict = {}

    def eventFilter(self, watched, event) -> bool:            # noqa: N802
        if event.type() != QEvent.Type.StyleChange \
                or not isinstance(watched, QWidget):
            return False
        self.held[watched] = None
        return True


def _tell(widgets) -> None:
    """The notice, once each, and to the inner ones first: what an outer one
    then measures has been measured."""
    def depth(widget) -> int:
        n = 0
        while widget is not None:
            widget, n = widget.parentWidget(), n + 1
        return n
    for widget in sorted(widgets, key=depth, reverse=True):
        QCoreApplication.sendEvent(widget, QEvent(QEvent.Type.StyleChange))


def apply(app: QApplication, t: Tokens, asleep=()) -> None:
    """Style the whole application from one Tokens instance: Fusion base,
    palette, font, stylesheet. Call again to change theme or density.

    ``asleep`` are pages that are not on screen: they keep what they have
    until :func:`wake`.

    **The sheet is taken off before the next one goes on.** Changing it in
    place, Qt walks down from every widget it has styled and not only from the
    windows, so a widget is styled once for each one it is inside: 28,900
    times for 2,074 widgets, and 2.5 s with eight pages open (2026-12-23).
    Taken off and put on, each is done once: 0.2 s.
    """
    # A stylesheet wraps Fusion in QStyleSheetStyle, whose object name is
    # empty. Testing that name on every change reinstalls the base style and
    # repolishes every cached document before applying the actual stylesheet.
    if not app.property("srcFusionApplied"):
        app.setStyle("Fusion")
        app.setProperty("srcFusionApplied", True)
    next_palette, next_font, stylesheet = palette(t), ui_font(t), build(t)
    sleeping = set()
    if app.styleSheet() != stylesheet:
        for page in asleep:
            sleeping.update((page, *page.findChildren(QWidget)))
    for widget in sleeping:
        # Qt styles again what has this mark, and nothing else.
        widget.setAttribute(Qt.WidgetAttribute.WA_WState_Polished, False)
    notices = _Notices()
    app.installEventFilter(notices)
    try:
        if app.styleSheet() and app.styleSheet() != stylesheet:
            app.setStyleSheet("")
        if app.palette() != next_palette:
            app.setPalette(next_palette)
        # Windows hands Qt a font for menus, lists, and tables apart, each
        # time its theme is read: they were in another typeface than the
        # rest. Setting the one font clears them.
        if app.font() != next_font or \
                QApplication.font("QAbstractItemView") != next_font:
            app.setFont(next_font)
        if app.styleSheet() != stylesheet:
            app.setStyleSheet(stylesheet)
    finally:
        app.removeEventFilter(notices)
    _tell(w for w in notices.held if w not in sleeping)


def wake(page: QWidget) -> None:
    """Style a page that slept through :func:`apply`, before it is shown."""
    widgets = [w for w in (page, *page.findChildren(QWidget))
               if not w.testAttribute(Qt.WidgetAttribute.WA_WState_Polished)]
    for widget in widgets:
        QCoreApplication.sendEvent(widget, QEvent(QEvent.Type.Polish))
    _tell(widgets)


def repolish(widget: QWidget) -> None:
    """Re-evaluate dynamic-property selectors after a property changed."""
    st = widget.style()
    st.unpolish(widget)
    st.polish(widget)
    widget.update()


# --- Windows title bar ---------------------------------------------------------

_DWMWA_USE_IMMERSIVE_DARK_MODE = 20        # Windows 10 20H1 and later
_DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19    # Windows 10 1809–1909
_DWMWA_CAPTION_COLOR = 35                  # Windows 11 22000 and later
_DWMWA_TEXT_COLOR = 36


def apply_window_frame(window: QWidget, t: Tokens) -> bool:
    """Match the non-client frame to the theme through DWM. Dark-mode
    attribute on Windows 10 and 11; caption color additionally on Windows 11.
    Returns whether the dark-mode attribute took; every failure is silent
    because the frame is decoration and the OS may simply not offer it
    (BRIEF §48: no Windows 11-only API without a fallback)."""
    if sys.platform != "win32":
        return False
    try:
        hwnd = int(window.winId())
        dwm = ctypes.windll.dwmapi
        flag = ctypes.c_int(1 if t.is_dark else 0)
        ok = dwm.DwmSetWindowAttribute(hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE,
                                       ctypes.byref(flag), ctypes.sizeof(flag))
        if ok != 0:
            ok = dwm.DwmSetWindowAttribute(
                hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE_OLD,
                ctypes.byref(flag), ctypes.sizeof(flag))
        for attr, color in ((_DWMWA_CAPTION_COLOR, t.surface.window),
                            (_DWMWA_TEXT_COLOR, t.text.primary)):
            c = QColor(color)
            colorref = ctypes.c_uint32(c.red() | (c.green() << 8) | (c.blue() << 16))
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(colorref),
                                      ctypes.sizeof(colorref))  # Win11 only; ignored elsewhere
        return ok == 0
    except (AttributeError, OSError, ValueError):
        return False


def _workbench(t: Tokens) -> str:
    """The approved suite's shell, surfaces and task controls."""
    g = glyphs(t)
    return f"""
QFrame#workbenchBar {{ background: {t.surface.window}; border-bottom: 1px solid {t.divider}; }}
QLabel#workbenchBrand {{ color: {t.text.primary}; font-size: {round(.14 * t.text_scale)}px; font-weight: 600; }}
QWidget#workspaceNav {{ background: {t.surface.panel}; border: 1px solid {t.divider}; border-radius: 6px; }}
QWidget#workspaceNav QToolButton {{ font-size: {t.type.small.size}px; padding: 2px 8px; min-height: {max(22, t.height - 6)}px; color: {t.text.secondary}; }}
QWidget#workspaceNav QToolButton:checked {{ background: {t.accent.subtle}; color: {t.text.link}; border: 1px solid transparent; border-bottom: 2px solid {t.accent.base}; border-bottom-left-radius: 0; border-bottom-right-radius: 0; }}
QFrame[role="divider"] {{ background: {t.divider}; color: {t.divider}; border: none; }}
QPushButton[namesASubject="true"] {{ text-align: left; }}
QLineEdit {{ placeholder-text-color: {t.text.secondary}; }}
QScrollArea#workspaceScroll {{ background: transparent; min-height: 36px; }}
QPushButton#commandTrigger {{ background: {t.surface.panel}; color: {t.text.secondary}; border-color: {t.divider}; font-size: {t.type.small.size}px; }}
QFrame#documentStrip {{ background: {t.surface.window}; border-bottom: 1px solid {t.divider}; }}
QTabBar#documentTabs::tab {{ font-size: {t.type.small.size}px; min-height: {max(34, t.height + 6)}px; padding: 0 12px; margin: 3px 1px 0 1px; border: 1px solid transparent; border-top-left-radius: 6px; border-top-right-radius: 6px; color: {t.text.secondary}; }}
QTabBar#documentTabs::tab:!selected {{ border-right: 1px solid {t.divider}; }}
QTabBar#documentTabs::tab:hover {{ background: {t.hover}; color: {t.text.primary}; }}
QTabBar#documentTabs::tab:selected {{ background: {t.surface.raised}; color: {t.text.primary}; border-color: {t.divider}; border-bottom-color: {t.surface.raised}; }}
QToolButton#documentTabClose {{ border: none; background: transparent; border-radius: 4px; padding: 0; min-width: 22px; min-height: 22px; }}
QToolButton#documentTabClose:hover, QToolButton#documentTabClose:focus {{ background: {t.hover}; border: none; padding: 0; }}
QTabBar#documentTabs QToolButton#ScrollLeftButton, QTabBar#documentTabs QToolButton#ScrollRightButton {{ padding: 0; min-width: 20px; max-width: 20px; border: none; background: {t.surface.window}; }}
QTabBar#documentTabs QToolButton#ScrollLeftButton:hover, QTabBar#documentTabs QToolButton#ScrollRightButton:hover {{ background: {t.hover}; }}
QLineEdit#sourceFilter QToolButton {{ border: none; background: transparent; padding: 0; min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; }}
QToolButton#sceneViewOptions {{ padding-right: 24px; }}
QToolButton#sceneViewOptions::menu-indicator {{ image: url("{g['chevron-down']}"); width: 12px; height: 12px; subcontrol-origin: padding; subcontrol-position: center right; right: 6px; }}
QProgressBar#burnoutProgress {{ min-height: 26px; max-height: 26px; background: transparent; border: none; }}
QLabel#documentContext {{ font-size: {t.type.caption.size}px; color: {t.text.secondary}; }}
QPushButton[variant="primary"] {{ background: {t.text.primary}; color: {t.surface.window}; border-color: {t.text.primary}; }}
QTreeView::item:selected, QTableView::item:selected, QListView::item:selected {{ border: 1px solid {t.accent.base}; }}
QTreeView::branch:has-children:closed {{ image: url("{g['chevron-right']}"); }}
QTreeView::branch:has-children:open {{ image: url("{g['chevron-down']}"); }}
QTreeView::branch:has-children:closed:hover {{ image: url("{g['chevron-right']}"); }}
QTreeView::branch:has-children:open:hover {{ image: url("{g['chevron-down']}"); }}
QTreeView::branch:has-children:closed:selected:active {{ image: url("{g['chevron-right-selected']}"); }}
QTreeView::branch:has-children:open:selected:active {{ image: url("{g['chevron-down-selected']}"); }}
QToolButton#breadcrumbLevel[hasSiblings="true"] {{ padding-right: 26px; min-height: 28px; }}
QToolButton#breadcrumbLevel[hasSiblings="true"]:focus {{ padding-right: 25px; }}
QToolButton#breadcrumbLevel::menu-button {{ width: 20px; border: none; border-right: 1px solid {t.divider}; }}
QToolButton#breadcrumbLevel::menu-arrow {{ image: url("{g['chevron-down']}"); width: 12px; height: 12px; }}
QToolButton#viewTool {{ padding: 0; border: 1px solid transparent; border-radius: {t.radius.small}px; background: transparent; }}
QToolButton#viewTool:hover {{ background: {t.hover}; border-color: {t.divider}; }}
QToolButton#viewTool:checked {{ background: {t.selection.bg}; border-color: {t.accent.base}; }}
QToolButton#viewTool:disabled {{ background: transparent; border-color: transparent; color: {t.text.disabled}; }}
QToolButton#viewTool::menu-indicator {{ image: none; }}
QToolButton#sceneViewOptions {{ padding: 0; border: 1px solid transparent; border-radius: {t.radius.small}px; background: transparent; }}
QToolButton#sceneViewOptions:hover {{ background: {t.hover}; border-color: {t.divider}; }}
QToolButton#sceneViewOptions::menu-indicator {{ image: none; }}
QToolButton#onlyThisFile {{ padding: 0; border: 1px solid transparent; border-radius: {t.radius.small}px; background: transparent; }}
QToolButton#onlyThisFile:hover {{ background: {t.hover}; border-color: {t.divider}; }}
QToolButton#onlyThisFile:checked {{ background: {t.selection.bg}; border-color: {t.accent.base}; }}
QLabel#viewLacks {{ color: {t.text.primary}; background: {t.surface.overlay}; border-left: 3px solid {t.chip("warning").fg}; padding: 6px 10px; }}
QWidget#viewNotice {{ background: {t.surface.overlay}; border: 1px solid {t.border}; border-radius: {t.radius.medium}px; }}
QLabel#viewNoticeWords {{ color: {t.text.secondary}; background: transparent; }}
QWidget#paneRail {{ background: {t.surface.panel}; }}
QToolButton#paneFold {{ padding: 0; border: 1px solid transparent; border-radius: {t.radius.small}px; background: transparent; }}
QToolButton#paneFold:hover {{ background: {t.hover}; border-color: {t.divider}; }}
QFrame#viewToolGap {{ color: {t.divider}; background: {t.divider}; border: none; }}
QToolButton#viewOverlay {{ background: {t.surface.overlay}; border: 1px solid {t.border}; border-radius: {t.radius.medium}px; padding: 0; }}
QToolButton#viewOverlay:hover {{ border-color: {t.text.secondary}; }}
QWidget#compactAudioPlayer {{ background: {t.surface.panel}; border-top: 1px solid {t.divider}; }}
QWidget#workSurface {{ background: {t.surface.panel}; }}
QWidget#documentHeading {{ border-bottom: 1px solid {t.divider}; background: {t.surface.panel}; }}
QWidget#previewSurface {{ background: {t.surface.sunken}; }}
QTabWidget#taskTabs::pane {{ border: none; border-top: 1px solid {t.divider}; }}
QTabWidget#taskTabs QTabBar::tab {{ min-height: {max(36, t.height + 8)}px; font-size: {t.type.small.size}px; padding: 0 11px; margin: 0; }}
QTabWidget#taskTabs QScrollArea {{ background: {t.surface.panel}; }}
QPushButton {{ border-color: {t.divider}; }}
QPushButton:hover {{ border-color: {t.text.secondary}; }}
QLineEdit, QComboBox, QAbstractSpinBox {{ background: {t.surface.overlay}; border-color: {t.border}; }}
"""
