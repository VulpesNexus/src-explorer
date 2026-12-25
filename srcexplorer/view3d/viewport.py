"""EXPLORE surface. The viewport: a live, reusable spatial view for cars,
tracks and anything
else that produces a scene.

This is the component the first proof of concept did not have. What it replaced
was a pair of fixed orthographic projections labelled *preview*, with no camera,
no selection, no filter and no way to look at the far side of anything. The
label was honest about being a diagram; the problem is that a diagram is not
what the incumbent offered, and shipping one in its place is a downgrade
dressed as a design decision.

Three properties make this reusable rather than a car widget:

* it takes :class:`adapter.tasks_scene.SceneData` and nothing else, so a track,
  a car, a collision mesh or a lane graph all arrive the same way;
* roles, part types, LOD and materials come from the SDK; this module has
  no format knowledge. The explicitly documented collision inspection
  overlay changes only its display color and opacity, never exported data;
* the renderer behind it is swappable. A GPU path and a software path implement
  one small protocol, and the viewport does not know which it got.

The gesture vocabulary is the incumbent's, deliberately unchanged: **drag
orbits, wheel zooms, right-drag pans, F reframes.** Added on top, none of them
replacing anything: click to select, double-click to isolate, and the standard
six view directions.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Callable

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QIcon, QKeySequence, QPainter, QPixmap,
                           QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox,
                               QComboBox,
                               QHBoxLayout, QLabel, QLayout, QPushButton,
                               QRubberBand, QSizePolicy, QSplitter,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from shiboken6 import isValid

from ..adapter import extras as _extras
from ..words import broken_words, counted
from . import controls, palette

#: The role of a track's inspection layers, as the shared role model names it.
LOGICAL_ROLE = "logical"

#: How the roles of what lies around a track begin: drawn, and not framed.
SURROUNDINGS = ("backdrop", "sky", "water", LOGICAL_ROLE)
from .camera import Camera
from .flowlayout import FlowLayout
from .softview import SoftView

#: How long after the last gesture the view returns to full quality. The
#: incumbent settles at 220 ms; the same number keeps the two feeling alike.
SETTLE_MS = 220

#: The one-line hint drawn under the view. The incumbent draws its own inside
#: the canvas; here it is a real label so a screen reader can read it.
#:
#: The key is **filled in from the binding table** rather than typed, because
#: a hint that named a key the window no longer installs is worse than no
#: hint: it is the same lie the four scattered key literals were, one layer
#: further from the code (register row **C-4**).
CONTROLS = ("drag orbit · wheel zoom · right-drag pan · click select · "
            "Shift+drag box select · %s frame")

#: The viewport commands that carry a key. Spelled once, because the
#: label is the join between the button in the toolbar, the row in
#: ``menus.BINDINGS``, and the row on the settings page -- three places that
#: have to agree on a string.
FRAME_ALL = "Frame all"
FRAME_SELECTED = "Frame selected"
CENTER_ON_SELECTION = "Center on selection"
RESET_CENTER = "Reset view center"
ISOLATE = "Isolate"
HIDE_SELECTED = "Hide selected"
SHOW_HIDDEN = "Show hidden"
GRID = "Grid"
OBJECT_LIST = "Object list"
FULL_SCREEN = "Full screen"
HIDE_CONTROLS = "Hide controls"
#: These act while the 3D view itself has the focus, and nowhere else: a
#: letter typed in the object list or a drop-down is that control's.
VIEW_KEYS = (CENTER_ON_SELECTION, RESET_CENTER, ISOLATE, HIDE_SELECTED,
             SHOW_HIDDEN, GRID, OBJECT_LIST, FULL_SCREEN)
#: A drag shorter than this is a click.
CLICK_SLOP = 4

#: What a person who stopped the reading of a scene can do.
LOAD_AGAIN = "Load it again"
#: The window a view goes to for full screen.
STAGE = "viewFullScreen"

#: The switch that draws the parts that come off paler.
MARK_LOOSE = "Mark loose parts"

#: Accessible names for the three controls that carry no text of their own.
#: Measured: a ``QComboBox``, a ``QTreeWidget`` and a ``QLineEdit`` all report
#: ``accessibleName() == ""`` on construction, and a placeholder is not a
#: name -- so without these a screen reader reaches them as "combo box",
#: "tree" and nothing else.
MODE_NAME = "How the model is drawn"
LOOK_NAME = "Look from"
OBJECT_LIST_NAME = "Objects in this scene"

#: How a row that is not drawn plainly is marked in the object list. The
#: incumbent's own badges (`semantics/explorer/panel.py`), kept word for word:
#: an object the filter is hiding must be visibly hidden, not missing.
MARK = {"shown": "", "dimmed": "  (dimmed)", "hidden": "  (hidden)",
        "flagged": "  \u26a0 unclassified"}

#: What the viewport says between being placed and being given a scene.
#:
#: The flatten moved to a worker (register row D-3), so the widget is now on
#: screen before the answer exists and something has to be there. It is a
#: statement and never a fraction: the flatten reports its own stages through
#: the status row (``tasks_scene.scene_data`` polls and reports per
#: placement), and this line only says the picture is on its way. An empty
#: rectangle with no words is the shape this project keeps finding —
#: a surface that says nothing where the backend is saying something.
PREPARING = "Reading the model\u2026"

#: ``{asset path: Camera}``, for this process and no longer.
#:
#: **Reopening an asset must not throw away where you were looking** --
#: register row RC-V9, and before it the incumbent's own reason: "a track is
#: 47 units across and reframing puts the camera above all of them, so a user
#: who had zoomed into one junction lost it every time they clicked another
#: file and came back" (`srcsdk/tools/viewport.py` `_remember_camera`).
#:
#: **Module level, not an attribute, because the widget does not survive the
#: switch.** The incumbent keeps one long-lived canvas and can hold the
#: dictionary on it; this shell replaces the whole document on every open
#: (`srcexplorer/app/shell.py` `_set_document` removes the previous widget and
#: discards it) and builds a fresh `Viewport` in
#: `srcexplorer/app/documents/assetpreview.py` `_scene_view`. A dictionary on
#: the widget would be discarded with the widget and would remember nothing,
#: which is the shape of a feature that looks present in the code and is
#: absent on screen.
#:
#: **Keyed by path**, because a re-decode produces a new `SceneData` for the
#: same asset and that is precisely the case this exists for. Deliberately not
#: persisted: a camera is session state, and a remembered view over an asset
#: whose decode has since changed would mislead rather than help -- the
#: incumbent argues the same and this module writes nothing to disc at all.
SESSION_CAMERAS: dict = {}
#: The paint a person chose for a car, the same way: its own page and the page
#: of its model file show one car.
SESSION_PAINTS: dict = {}
# Shared proportions describe the work surface, not a particular asset.
SESSION_SPLIT: tuple[int, int] | None = None


#: The track switch of the bar, and the way back it offers over an empty view.
ONLY_THIS_FILE = "Only this file"
ONLY_THIS_FILE_WHAT = ("draws what the opened file holds by itself, without "
                       "the track's other files")
WHOLE_TRACK = "Show the whole track"

#: *View options*, where the scene has light baked into its vertices.
BRIGHTEN_LIGHT = "Brighten baked light"

#: The first of the standard views on a track whose start grid is known.
START_LINE = "Start line"
#: The same in the room the menus show their cars in (``SceneData.start_name``).
INSIDE = "Inside"
BRIGHTEN_LIGHT_WHAT = ("Lift the light stored in the surfaces, as Blender's "
                       "display does. Off, the colors are drawn exactly as "
                       "the file stores them.")


def leave_full_screen() -> None:
    """Put back whatever view covers the screen, before the window ends: its
    window would stay behind, and the program with it."""
    for stage in QApplication.topLevelWidgets():
        if stage.objectName() == STAGE:
            for view in stage.findChildren(Viewport):
                if view.is_full_screen():
                    view.toggle_full_screen()


def key_for(label: str) -> str:
    """The key ``menus.BINDINGS`` gives one of this component's commands.

    **The keys come from the table, not from here** (register row **C-4**).
    ``menus.BINDINGS`` is the one place a key this product binds is spelled,
    and *F* and *Shift+F* were literals in a file the menu bar never looks at
    -- which is how a third of the product's keys came to exist without being
    written down anywhere a person, or a test, could read them.

    ``app.menus`` is imported here rather than at module scope for two
    reasons. It pulls in the shell's whole document layer, and this component
    is deliberately usable without the shell, so the import is the price of
    two lookups at construction and not a dependency of the module; and
    ``app.menus`` imports ``app.documents``, which imports the viewport, so
    at module scope the three would close an import cycle.

    ``menus.key_for`` raises ``KeyError`` on a label the table does not
    carry, and that is on purpose: a key that quietly stopped being declared
    would otherwise become a shortcut that quietly stopped working.
    """
    from ..app.menus import key_for as _key_for                 # noqa: PLC0415
    return _key_for(label)


def forget_cameras() -> None:
    """Empty the session's camera memory.

    For a test that needs the fresh-session state, since "a new session
    starts fresh" is otherwise only observable by starting one.
    """
    SESSION_CAMERAS.clear()
    SESSION_PAINTS.clear()


#: The wrapping row lives in ``flowlayout``; the old private name stays bound.
_FlowLayout = FlowLayout


class Viewport(QWidget):
    """A live 3D view of a :class:`SceneData`, with its object list."""

    #: Emitted with the placement index a person selected, or -1 for none.
    selectionChanged = Signal(int)

    def __init__(self, tokens: Any, parent: QWidget | None = None,
                 show_tree: bool = True, renderer: Any = None) -> None:
        """``renderer`` overrides the automatic GPU/software choice.

        It exists for the tests. A test that silently takes whichever renderer
        the machine happens to have is a test that measures a different thing
        on a build server than on this desk, so the interaction suite pins the
        software path and the GPU path is checked separately.
        """
        super().__init__(parent)
        self._tokens = tokens
        self._data = None
        self._base_rasters: dict = {}
        #: The paint on screen and every one offered (``tasks_scene.
        #: PaintChoice``), and the parts as the file colors them.
        self._paint_choice = None
        self._paint_choices = ()
        self._base_parts = ()
        self._camera = Camera()
        #: The first look at a file of many vehicles, which is fitted to the
        #: shape of the view and fitted again while nobody has moved it.
        self._fitted = None
        #: The path the scene on screen came from, and the key its camera is
        #: remembered under. ``""`` until a caller names one, so a scene
        #: opened without a path -- a fixture, a synthetic case -- remembers
        #: nothing and disturbs nobody else's memory.
        self._source = ""
        self._place = ""
        #: The source this viewport is *waiting* for, or ``""``. Set by
        #: :meth:`await_scene` before the worker starts and cleared by the
        #: scene that answers it; a :meth:`set_scene` naming a different
        #: source while it is set is a result about an asset this widget has
        #: moved on from, and is dropped.
        self._awaiting = ""
        self._selected: set[int] = set()
        self._isolate = False
        self._isolated_parts: set[int] = set()
        self._hidden_parts: set[int] = set()
        self._group_reveal: set[int] = set()
        from ..adapter import tasks_layers as _layers_mod
        self._layers = _layers_mod.LayerModel()
        self._states: dict = {}
        self._role_boxes: dict = {}
        self._drag: tuple[str, float, float] | None = None
        #: True from the first frame of a gesture until the settle timer
        #: stops it. The sampling note (RC-V10) is about a gesture in flight,
        #: and the renderer's counters still hold the last sampled frame's
        #: numbers for a moment after the gesture ends — so the note is
        #: gated on this rather than on the counters alone, or it would
        #: linger over a picture that is once again complete.
        self._moving = False
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(SETTLE_MS)
        self._settle.timeout.connect(self._stop_interactive)

        self._view = renderer(tokens, self) if renderer is not None \
            else _make_renderer(tokens, self)
        self._view.setMouseTracking(True)
        self._view.installEventFilter(self)
        self._view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._view.setAccessibleName("3D view")
        self._sequence = _extras.Sequence()
        self._pane = None

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["Object", "Role", "Triangles"])
        # A view carries no text of its own, so Qt has nothing to announce it
        # by and a screen reader reaches it as an unnamed table (measured:
        # ``QTreeWidget().accessibleName()`` is ``""``). The items are
        # already announced -- the labels below and ``MARK`` -- so this is
        # the last unnamed thing in the component.
        self._tree.setAccessibleName(OBJECT_LIST_NAME)
        self._tree.installEventFilter(self)
        self._tree.setMinimumWidth(180)
        # The initial 3:1 split keeps the scene primary; a user may expand the
        # object catalog to read long identities. Never impose a drag ceiling.
        self._view.setMinimumWidth(240)
        self._tree.setRootIsDecorated(True)
        self._tree.setUniformRowHeights(True)
        self._tree.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self._tree.itemSelectionChanged.connect(self._tree_selected)
        self._tree.itemDoubleClicked.connect(lambda *_: self.isolate_selected())
        self._tree.setColumnWidth(0, 210)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.spacing.sm)
        lay.addWidget(self._toolbar())
        lay.addLayout(self._role_bar())
        #: What the file goes without here (``tasks_missing``), over the picture.
        self._lacks = QLabel("")
        self._lacks.setObjectName("viewLacks")
        self._lacks.setWordWrap(True)
        self._lacks.hide()
        lay.addWidget(self._lacks)
        #: Said over a file that holds many vehicles, or damaged ones.
        self._several = QLabel("")
        self._several.setWordWrap(True)
        self._several.setProperty("tone", "secondary")
        self._several.setContentsMargins(tokens.spacing.sm, 0, 0, 0)
        self._several.hide()
        lay.addWidget(self._several)

        if show_tree:
            split = controls.ListSplitter(Qt.Orientation.Horizontal)
            split.handleDoubleClicked.connect(self._fold_object_list)
            split.addWidget(self._view)
            split.addWidget(self._tree)
            split.setStretchFactor(0, 3)
            split.setStretchFactor(1, 1)
            split.setChildrenCollapsible(False)
            self._split = split
            split.setSizes(list(SESSION_SPLIT or (720, 280)))
            split.splitterMoved.connect(self._remember_split)
            lay.addWidget(split, 1)
        else:
            self._tree.hide()
            lay.addWidget(self._view, 1)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setStyleSheet("color: %s; font-size: %dpx;"
                                   % (tokens.text.secondary,
                                      tokens.type.caption.size))
        lay.addWidget(self._status)
        self._hint = QLabel(CONTROLS % key_for(FRAME_ALL))
        self._hint.setStyleSheet("color: %s; font-size: %dpx;"
                                 % (tokens.text.disabled,
                                    tokens.type.caption.size))
        lay.addWidget(self._hint)
        self._details_visible = False
        self._light_lift = False
        self._details = QLabel(self._view)
        self._details.setObjectName("sceneDetailsOverlay")
        self._details.setWordWrap(True)
        self._details.setAccessibleName("Scene details and controls")
        self._details.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._details.setStyleSheet("background: %s; color: %s; padding: 8px; font-size: %dpx;"
                                    % (tokens.surface.sunken, tokens.text.secondary, tokens.type.caption.size))
        self._details.hide()

        QShortcut(QKeySequence(key_for(FRAME_ALL)), self,
                  activated=self.frame_all)
        QShortcut(QKeySequence(key_for(FRAME_SELECTED)), self,
                  activated=self.frame_selected)
        # The rest belong to the 3D view alone (``VIEW_KEYS``).
        for label, slot in (
                (CENTER_ON_SELECTION, self.center_on_selection),
                (RESET_CENTER, self.reset_center),
                (ISOLATE, lambda: self._chk_isolate.isEnabled()
                 and self._chk_isolate.toggle()),
                (HIDE_SELECTED, self.hide_selected),
                (SHOW_HIDDEN, self.show_hidden),
                (GRID, lambda: self._chk_grid.isEnabled()
                 and self._chk_grid.toggle()),
                (OBJECT_LIST, self._toggle_object_list)):
            QShortcut(QKeySequence(key_for(label)), self._view,
                      activated=slot,
                      context=Qt.ShortcutContext.WidgetShortcut)
        # F11 needs no click into the picture first: a page opened from the
        # search or the tree leaves the keyboard there (2026-12-24). With two
        # pictures side by side Qt calls the key ambiguous and names one.
        full = QShortcut(QKeySequence(key_for(FULL_SCREEN)), self,
                         activated=self.toggle_full_screen)
        full.activatedAmbiguously.connect(self.toggle_full_screen)

        # Over the picture: full screen at the bottom right, as on a video,
        # and -- only while the bar is put away -- the way to bring it back.
        self._controls_shown = True
        self._reached_by_tab = False
        #: Whether a switch also says what its role rests on (*Advanced*).
        self.evidence = True
        #: What the page connected to ``selectionChanged``.
        self.linked = None
        #: Reads the scene again, once :meth:`let_go` has given it back.
        self.reload = None
        self.gone = False
        #: What *Stop* left to be said, and the file it was about.
        self._halted = self._wanted = ""
        self._full_origin = None
        self._full_stage = None
        self._band = None
        # Children of this widget, laid over the view, rather than of the
        # view: a picture taken of the view (a test, an export) is then the
        # scene and not the scene with two buttons on it.
        self._btn_full = controls.Overlay(tokens, "fullscreen", FULL_SCREEN,
                                          key_for(FULL_SCREEN), self)
        self._btn_full.clicked.connect(self.toggle_full_screen)
        self._btn_controls = controls.Overlay(
            tokens, "controls", "Show controls", key_for(HIDE_CONTROLS),
            self)
        self._btn_controls.clicked.connect(
            lambda: self.set_controls_shown(True))
        self._btn_controls.hide()
        # The axes as the camera sees them, at the bottom left.
        self._gizmo = controls.Gizmo(self)
        self._gizmo.set_camera(self._camera)
        # Which vehicle is which, in a file of many.
        self._names = controls.NameTags(self, tokens)
        self._names.hide()
        # What a view with nothing to draw says, in the middle of it.
        self._notice = controls.Notice(self)
        self._notice.action.clicked.connect(self._notice_pressed)
        self.apply_captions()
        self._place_overlays()
        self._sync_buttons()

    # -- toolbar -----------------------------------------------------------
    def set_workbench_mode(self) -> None:
        """Keep the subject large; disclose view controls without removing them.

        Counts and role explanations remain available on request. This only
        changes presentation; visibility defaults and selection are intact.
        """
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import QMenu, QToolButton
        if getattr(self, "_workbench_mode", False):
            return
        self._workbench_mode = True
        # The workbench splitter owns height. A 240px renderer minimum can
        # otherwise overflow its smaller parent and clip both scene and HUD.
        self._view.setMinimumHeight(0)
        self._tree.setMinimumHeight(0)
        toolbar = self.layout().itemAt(0).widget()
        extra = QWidget(toolbar)
        extra.hide()
        for control in (self._btn_showall,):
            toolbar.layout().removeWidget(control)
            control.setParent(extra)
        roles = self.layout().itemAt(1)
        role_box = QWidget(self)
        role_box.setLayout(self.layout().takeAt(1).layout())
        role_box.hide()
        self._status.hide()
        self._hint.hide()
        self._tree.hide()
        self._inline_roles = toolbar.layout()
        for box in self._role_boxes.values():
            self._role_slot.removeWidget(box)
            self._inline_roles.addWidget(box)
        self._chk_detach.setVisible(True)
        self._inline_roles.addWidget(controls.gap())
        self._chk_objects = controls.Tool(
            self._tokens, "object-list", OBJECT_LIST, key_for(OBJECT_LIST),
            checkable=True, caption="Objects")
        self._chk_objects.setToolTip(
            "The scene's objects, beside the view. Double-click the divider "
            "between them to put the list away.")
        self._chk_objects.toggled.connect(self._show_object_tree)
        self._tools.append(self._chk_objects)
        self._inline_roles.addWidget(self._chk_objects)
        options = controls.Tool(self._tokens, "view-options", "View options",
                                caption="Options")
        options.setObjectName("sceneViewOptions")
        self._options = options
        self._tools.append(options)
        options.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(options)
        options.setMenu(menu)
        def fill():
            menu.clear()
            for box in self._role_boxes.values():
                if box.property("folded"):
                    act = menu.addAction(box.text())
                    act.setCheckable(True)
                    act.setChecked(box.isChecked())
                    act.setToolTip(box.toolTip())
                    act.toggled.connect(box.setChecked)
            if not menu.isEmpty():
                menu.addSeparator()
            hide_all = menu.addAction("Switch all off", self.hide_all_roles)
            hide_all.setEnabled(any(box.isChecked() for box in self._role_boxes.values()))
            show_all = menu.addAction("Switch all on", self.show_all_roles)
            show_all.setEnabled(any(not box.isChecked() for box in self._role_boxes.values()))
            menu.addSeparator()
            if any(getattr(p, "prelit", False) for p in getattr(self._data, "parts", ())):
                light = menu.addAction(BRIGHTEN_LIGHT)
                light.setToolTip(BRIGHTEN_LIGHT_WHAT)
                light.setCheckable(True)
                light.setChecked(self._light_lift)
                light.toggled.connect(self.set_light_lift)
            details = menu.addAction("Scene details and controls")
            details.setCheckable(True)
            details.setChecked(self._details_visible)
            details.toggled.connect(self._show_details)
            words = menu.addMenu(controls.CAPTIONS_MENU)
            for mode, label in controls.CAPTION_CHOICES:
                choice = words.addAction(label)
                choice.setCheckable(True)
                choice.setChecked(mode == getattr(self, "_captions", ""))
                choice.triggered.connect(
                    lambda _=False, m=mode: self.choose_captions(m))
            menu.addSeparator()
            menu.addAction("%s (%s)" % (HIDE_CONTROLS, key_for(HIDE_CONTROLS)),
                           lambda: self.set_controls_shown(False))
            menu.addAction(
                "%s (%s)" % ("Leave full screen" if self.is_full_screen()
                             else FULL_SCREEN, key_for(FULL_SCREEN)),
                self.toggle_full_screen)
        menu.aboutToShow.connect(fill)
        toolbar.layout().addWidget(options)
        self.apply_captions()

    #: The most of the view's height its bar takes before the switches of
    #: what is drawn go into *View options*. At 1024 × 700 and 150 % text the
    #: bar was 139 px and the picture 99. At 100 % the bar takes 0.41 of the
    #: view on the common small screens, 1366 × 768 and 1024 × 768, and the
    #: switches stay (0.3 until 2026-12-25, when a new scene was not measured
    #: at all, and a folded switch counted as nothing).
    BAR_SHARE = 0.5

    def _fold_switches(self) -> None:
        if not getattr(self, "_workbench_mode", False) or not self.isVisible():
            return
        bar = self._inline_roles
        fold = bool(self._role_boxes) and bar.unfolded_height(
            self.width()) > self.BAR_SHARE * self.height()
        for box in self._role_boxes.values():
            if bool(box.property("folded")) != fold or box.isHidden() != fold:
                box.setProperty("folded", fold)
                box.setVisible(not fold)

    def resizeEvent(self, event) -> None:                    # noqa: N802
        super().resizeEvent(event)
        self._fold_switches()

    def apply_captions(self, mode: str | None = None) -> None:
        """Draw the bar's short words as the stored choice says: none, on
        the switches only, or on every button."""
        if mode is None:
            from ..adapter import prefs as prefs_mod            # noqa: PLC0415
            mode = str(prefs_mod.Preferences.get(
                prefs_mod.VIEW_CAPTIONS_KEY, controls.CAPTIONS_OFF))
        self._captions = mode
        for button in self._tools:
            button.set_captions(mode)

    def choose_captions(self, mode: str) -> None:
        """Keep the choice made from the bar's own menu, and draw it."""
        from ..adapter import prefs as prefs_mod                # noqa: PLC0415
        prefs_mod.Preferences.update({prefs_mod.VIEW_CAPTIONS_KEY: mode})
        self.apply_captions(mode)

    def set_tokens(self, tokens) -> None:
        """Recolor the retained diagnostics without replacing scene or camera."""
        self._tokens = tokens
        for button in (*self._tools, self._btn_full, self._btn_controls,
                       self._names):
            button.set_tokens(tokens)
        self._status.setStyleSheet("color: %s; font-size: %dpx;" % (tokens.text.secondary, tokens.type.caption.size))
        self._hint.setStyleSheet("color: %s; font-size: %dpx;" % (tokens.text.disabled, tokens.type.caption.size))
        self._details.setStyleSheet("background: %s; color: %s; padding: 8px; font-size: %dpx;"
                                    % (tokens.surface.sunken, tokens.text.secondary, tokens.type.caption.size))
        self._update_details()

    def set_light_lift(self, on: bool) -> None:
        """Draw baked light brightened, or exactly as the file stores it."""
        self._light_lift = bool(on)
        self._view.set_light_lift(self._light_lift)

    def light_brightened(self) -> bool | None:
        """How the baked light is drawn, for an export; None with no scene."""
        return None if self._data is None else self._light_lift

    def _show_details(self, on: bool) -> None:
        """Keep diagnostics at the canvas edge without interrupting navigation."""
        self._details_visible = bool(on)
        self._update_details()

    def _set_scene_status(self, text: str) -> None:
        self._status.setText(text)
        self._update_details()

    def _update_details(self) -> None:
        if not hasattr(self, "_details"):
            return
        self._details.setVisible(self._details_visible)
        if not self._details_visible:
            return
        self._details.setText(self._status.text() + "\n" + self._hint.text())
        width = max(1, self._view.width() - 16)
        height = min(self._details.heightForWidth(width), max(1, self._view.height() * 2 // 3))
        self._details.setGeometry(8, max(0, self._view.height() - height - 8), width, height)
        self._details.setToolTip(self._details.text())
        self._details.raise_()

    def _toolbar(self) -> QWidget:
        """The eight controls, in a row that wraps rather than truncates.

        A widget rather than a bare layout because the wrapping is
        :class:`_FlowLayout`'s ``heightForWidth``, and Qt propagates that
        through a widget's size policy -- a nested sub-layout's is not
        honoured by the column above it.
        """
        t = self._tokens
        box = QWidget()
        bar = _FlowLayout(box, t.spacing.sm)
        policy = box.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Preferred)
        policy.setVerticalPolicy(QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        box.setSizePolicy(policy)

        self._mode = QComboBox()
        for label, mode in (("Textured", "textured"), ("Solid", "solid"),
                            ("Wireframe", "wireframe"), ("Points", "points")):
            self._mode.addItem(label, mode)
        # A combo box announces its current item as its *value*; without a
        # name a screen reader reads "Shaded" and never says what is shaded.
        self._mode.setAccessibleName(MODE_NAME)
        self._mode.currentIndexChanged.connect(self._mode_changed)
        bar.addWidget(self._mode)

        self._paint = QComboBox()
        self._paint.setAccessibleName("Paint scheme")
        self._paint.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._paint.setToolTip("Show the vehicle in another of its paints. "
                               "Exports use the one shown.")
        self._paint.currentIndexChanged.connect(self._pick_paint)
        self._paint.hide()
        bar.addWidget(self._paint)

        self._group = QComboBox()
        self._group.setAccessibleName("Scene object group")
        self._group.setMinimumContentsLength(12)
        self._group.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._group.setToolTip("Choose a vehicle or a group of objects to see it alone.")
        self._group.currentIndexChanged.connect(self._choose_group)
        self._group.activated.connect(self._activate_group)
        self._group.hide()
        bar.addWidget(self._group)

        self._look = QComboBox()
        self._look.addItems(["Home", "Front", "Back", "Left", "Right",
                             "Top", "Bottom"])
        # `_offer_the_start` adds a longer name after the first show.
        self._look.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._look.setAccessibleName(LOOK_NAME)
        self._look.currentTextChanged.connect(self._look_at)
        # Chosen again, it takes the eye back there.
        self._look.textActivated.connect(self._look_at)
        bar.addWidget(self._look)

        # One icon per control from here on (review of 2026-12-12): its name
        # and key are the tooltip's first line, and the name stays the
        # button's text for a screen reader and for whatever lists controls.
        # Four groups, a line between each: where the camera looks, what is
        # drawn of the selection, and what is drawn with the scene.
        self._tools: list = []

        def tool(role, label, slot=None, key="", checkable=False,
                 caption=""):
            button = controls.Tool(t, role, label,
                                   key_for(key) if key else "", checkable,
                                   caption)
            if slot is not None:
                (button.toggled if checkable else button.clicked).connect(slot)
            self._tools.append(button)
            bar.addWidget(button)
            return button

        self._btn_frame = tool("frame-all", FRAME_ALL,
                               lambda: self.frame_all(), FRAME_ALL,
                               caption="Frame")
        self._btn_frame_sel = tool("frame-selected", FRAME_SELECTED,
                                   lambda: self.frame_selected(),
                                   FRAME_SELECTED, caption="Selected")
        self._btn_center = tool("center-view", CENTER_ON_SELECTION,
                                lambda: self.center_on_selection(),
                                CENTER_ON_SELECTION, caption="Center")
        self._btn_recenter = tool("reset-center", RESET_CENTER,
                                  lambda: self.reset_center(), RESET_CENTER,
                                  caption="Reset")
        self._btn_recenter.setToolTip(
            "Turn about the middle of the whole scene again. The zoom and "
            "the direction of view stay as they are.")
        bar.addWidget(controls.gap())

        self._chk_isolate = tool("isolate", ISOLATE, self._toggle_isolate,
                                 ISOLATE, checkable=True,
                                 caption="Isolate")
        self._btn_hide = tool("hide", HIDE_SELECTED,
                              lambda: self.hide_selected(), HIDE_SELECTED,
                              caption="Hide")
        self._btn_show_hidden = tool("show", SHOW_HIDDEN,
                                     lambda: self.show_hidden(), SHOW_HIDDEN,
                                     caption="Show")
        bar.addWidget(controls.gap())

        self._chk_grid = tool("grid", GRID, key=GRID, checkable=True,
                              caption="Grid")
        self._chk_grid.setChecked(True)
        self._chk_grid.toggled.connect(
            lambda on: self._view.set_overlays(grid=on, axes=on))
        # A track file is drawn as its whole track; this switch narrows the
        # view to the file that was opened. Shown for track files only.
        self._only_file_callback = None
        self._chk_only_file = tool("sidecars", ONLY_THIS_FILE,
                                   checkable=True, caption="This file")
        self._chk_only_file.setObjectName("onlyThisFile")
        self._chk_only_file.toggled.connect(
            lambda on: self._only_file_callback(on)
            if self._only_file_callback else None)
        self._chk_only_file.hide()
        self._chk_detach = tool("detachable", MARK_LOOSE,
                                self._set_marking, checkable=True,
                                caption="Loose parts")

        self._btn_showall = QPushButton("Show all")
        self._btn_showall.setToolTip(
            "Switch everything back on.")
        self._btn_showall.clicked.connect(self.show_all_roles)
        self._btn_showall.hide()
        bar.addWidget(self._btn_showall)

        # No trailing stretch: a flow layout already leaves the tail of each
        # row empty, and a stretch item would be given a place in the wrap.
        return box

    def showEvent(self, event):
        super().showEvent(event)
        # The stored choice may have changed on the Settings page since
        # this view was last on screen.
        self.apply_captions()
        if hasattr(self, "_split") and SESSION_SPLIT is None and not self._tree.isHidden():
            self._show_object_tree(True)
        self._fold_switches()
        self._follow_paint()
        self._come_back()

    def _show_object_tree(self, on: bool) -> None:
        self._tree.setVisible(on)
        if on and hasattr(self, "_split"):
            if SESSION_SPLIT is None:
                width = self._split.width()
                catalog = min(320, max(180, width // 4))
                self._split.setSizes([max(240, width - catalog), catalog])
            else:
                self._split.setSizes(list(SESSION_SPLIT))

    def _remember_split(self, *_args) -> None:
        global SESSION_SPLIT
        sizes = self._split.sizes()
        if len(sizes) == 2 and all(sizes):
            SESSION_SPLIT = tuple(sizes)

    def set_paint_variants(self, variants) -> None:
        """Every paint of this vehicle, in the adapter's order (default first).

        ``variants`` are ``tasks_scene.PaintChoice`` rows, or the
        ``(raster label, pixels)`` pairs an edited copy is refreshed with. The
        paint already on screen stays when the new list still has it.
        """
        from ..adapter.tasks_scene import PaintChoice           # noqa: PLC0415
        chosen = self._paint_choice
        kept = SESSION_PAINTS.get(self._source)
        self._paint_choices = tuple(
            row if isinstance(row, PaintChoice) else
            PaintChoice(row[0], at, at == 0, {"paint": row[1]},
                        {"paint": row[0]})
            for at, row in enumerate(variants))
        self._paint.blockSignals(True)
        self._paint.clear()
        for choice in self._paint_choices:
            self._paint.addItem(choice.title)
            if choice.swatch is not None:
                self._paint.setItemIcon(self._paint.count() - 1,
                                        self._swatch(choice.swatch))
            if choice.note and self.evidence:
                self._paint.setItemData(self._paint.count() - 1, choice.note,
                                        Qt.ItemDataRole.ToolTipRole)
        self._paint.blockSignals(False)
        self._paint.setVisible(len(self._paint_choices) > 1)
        wanted = chosen.name if chosen is not None else kept
        at = next((k for k, c in enumerate(self._paint_choices)
                   if c.name == wanted), None)
        if at is None:
            at = next((k for k, c in enumerate(self._paint_choices)
                       if c.default), 0)
        self._paint_choice = None
        self._choose_paint(at)

    def _swatch(self, rgb) -> QIcon:
        """A square of one color with a rim, so white and black both show."""
        pixmap = QPixmap(14, 14)
        pixmap.fill(QColor(self._tokens.text.secondary))
        painter = QPainter(pixmap)
        painter.fillRect(1, 1, 12, 12, QColor.fromRgbF(*rgb))
        painter.end()
        return QIcon(pixmap)

    def _pick_paint(self, index: int) -> None:
        """The person's own choice, which the other pages of this car take
        over when they are shown."""
        self._choose_paint(index)
        if self._source and self._paint_choice is not None:
            SESSION_PAINTS[self._source] = self._paint_choice.name

    def _follow_paint(self) -> None:
        name = SESSION_PAINTS.get(self._source)
        if self._paint_choice is not None and name != self._paint_choice.name:
            self._choose_paint(next((k for k, c in enumerate(
                self._paint_choices) if c.name == name), -1))

    def _choose_paint(self, index: int) -> None:
        if not 0 <= index < len(self._paint_choices):
            return
        self._paint_choice = self._paint_choices[index]
        if self._paint.currentIndex() != index:
            self._paint.blockSignals(True)
            self._paint.setCurrentIndex(index)
            self._paint.blockSignals(False)
        self._apply_paint()
        self._refresh_status()

    def chosen_paint(self) -> str | None:
        """The name of the paint on screen, for an export; None when the
        vehicle comes in one."""
        return (self._paint_choice.name
                if self._paint_choice is not None
                and len(self._paint_choices) > 1 else None)

    def left_out(self):
        """What a person changed in this view, for an export of it. Out went
        what the switches turned off, what *Hide selected* hid, and all but
        what is isolated; and in came what they switched on. What the view
        starts without is each export's own to treat."""
        from ..adapter.tasks_export import LeftOut              # noqa: PLC0415
        if self._data is None:
            return LeftOut()
        visible = self._visible_parts()
        labels = {part.index: part.label for part in self._data.parts}
        began = self._layers.opening_parts(self._data)
        out = (set(labels) if self._isolate else began) - visible
        off, one_by_one = [], set(out)
        for row in self._layers.rows:
            box = self._role_boxes.get(row.role)
            if box is not None and not box.isChecked():
                mine = {i for i in out
                        if self._layers.part_role.get(i) == row.role}
                if mine:
                    off.append(row.label.partition(" (")[0])
                    one_by_one -= mine
        if self._isolate:
            off = ["everything but what is isolated"]
        elif one_by_one:
            off.append(counted(len(one_by_one), "object"))
        return LeftOut(self._source, {i: labels[i] for i in out}, tuple(off),
                       {i: labels[i] for i in visible - began})

    def _activate_group(self, index: int) -> None:
        # Re-selecting the current entry is still an explicit reveal request.
        parts = self._group.itemData(index)
        if parts and set(parts) - self._visible_parts():
            self._choose_group(index)

    def _choose_group(self, index: int) -> None:
        parts = self._group.itemData(index)
        if parts is None:  # A partial/mixed tree selection is descriptive only.
            return
        if parts:
            self._group_reveal = set(parts)
            self.select(parts)
            self.isolate_selected()
        else:
            self._chk_isolate.setChecked(False)
            self.select(())
            if getattr(self._data, "lineup", None):
                self._move_camera(self._first_look())
            else:
                self.frame_all()

    def _role_bar(self) -> QHBoxLayout:
        """One switch per role **present in this file**, built per scene.

        The incumbent's rule, and the reason it is per scene rather than a
        fixed list: a `.pss` never offers *LOD*, and a row for a role a file
        does not have is a control for something absent. What replaced it in
        the first proof of concept was a single *Shadow proxy* switch keyed on
        the string ``shadow`` -- which, on the tree that audit measured, no SDK
        producer put on a drawn mesh, so the one filter it had matched nothing
        on any real asset. **That is history now** (register row RC-V2):
        `codecs/rcx.py` attaches `srcsdk.object_role` in `place()`, retail
        `CLASSIC.RCX` states `shadow` on 5 of its 34 placements, and the
        taxonomy's HIDDEN default reaches them through this bar. The lesson
        the sentence records still stands -- a filter keyed on a string the
        data never carries reports that nothing is hidden and is right for the
        wrong reason -- and what fixed it was making the data carry it.
        """
        row = QHBoxLayout()
        row.setSpacing(self._tokens.spacing.sm)
        row.setContentsMargins(0, 0, 0, 0)
        self._role_label = QLabel("Roles:")
        self._role_label.setStyleSheet(
            "color: %s; font-size: %dpx;" % (self._tokens.text.secondary,
                                             self._tokens.type.caption.size))
        row.addWidget(self._role_label)
        self._role_slot = QHBoxLayout()
        self._role_slot.setSpacing(self._tokens.spacing.sm)
        self._role_slot.setContentsMargins(0, 0, 0, 0)
        row.addLayout(self._role_slot)
        row.addStretch(1)
        return row

    # -- the role filter ---------------------------------------------------
    def _build_roles(self, *, preserve=False) -> None:
        """Rebuild the switches for the scene now on screen.

        Rebuilt rather than reused, and the filter **resets to the taxonomy's
        defaults on every asset**, which is what the incumbent does: a new file
        has different roles and carrying a *shadow off* choice onto a file
        whose shadows are its only geometry would hide the whole asset for a
        reason nobody could see.
        """
        previous = dict(self._states) if preserve else {}
        marked = self._chk_detach.isChecked() if preserve else False
        for widget in self._role_boxes.values():
            self._role_slot.removeWidget(widget)
            if getattr(self, "_inline_roles", None) is not None:
                self._inline_roles.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        self._role_boxes = {}
        self._states = dict(self._layers.default_states())
        from ..adapter.tasks_layers import VISIBLE_STATES
        rows = self._layers.rows
        self._states.update({role: state for role, state in previous.items() if role in self._states})
        has = bool(rows)
        self._role_label.setVisible(has)
        self._btn_showall.setVisible(has)
        for row in rows:
            box = QCheckBox(row.label)
            box.setChecked(self._states[row.role] in VISIBLE_STATES)
            box.setToolTip(self._why_role(row.role))
            box.setStatusTip(row.tooltip.partition("\n")[0])
            box.toggled.connect(
                lambda on, r=row: self._set_role(r.role, on))
            target = getattr(self, "_inline_roles", self._role_slot)
            box.setProperty("folded", False)
            target.addWidget(box)
            self._role_boxes[row.role] = box
        # ``Mark detachable`` is the taxonomy's DIMMED state made switchable.
        # Marking is an optional inspection overlay and starts off.
        dim_default = any(r.dimmed for r in rows)
        self._chk_detach.setVisible(dim_default or getattr(self, "_workbench_mode", False))
        self._chk_detach.setChecked(marked)
        # `setChecked` only emits when the value moves, and a second file with
        # the same default moves nothing -- so the set is pushed explicitly.
        self._apply_dimming()
        if getattr(self, "_inline_roles", None) is not None:
            # Keep secondary actions after the changing set of role switches.
            self._inline_roles.removeWidget(self._options)
            self._inline_roles.addWidget(self._options)
            self._fold_switches()

    def _set_role(self, role: str, on: bool) -> None:
        """Switch one role. **View state only** -- nothing in the scene moves.

        A hidden object stays in the tree, stays selectable, stays in the file
        and comes back when the switch does. That is the incumbent's contract
        and it is what makes the filter safe to leave in any state before an
        export.
        """
        from ..adapter import tasks_layers as layers_mod       # noqa: PLC0415
        if role not in self._states:
            return
        was = self._layers.state_of(role)
        self._states[role] = (was if on and was in layers_mod.VISIBLE_STATES
                              else layers_mod.SHOWN if on
                              else layers_mod.HIDDEN)
        mine = {index for index, assigned in self._layers.part_role.items()
                if assigned == role}
        # The far form of a car starts hidden as well as switched off, and its
        # switch did nothing.
        far = {part.index for part in getattr(self._data, "parts", ())
               if part.distant and part.index in mine}
        if on:
            self._hidden_parts -= far
        else:
            self._hidden_parts |= far
            self._group_reveal -= mine
        self._apply_visibility()
        self._build_tree()
        self._sync_tree_selection()

    def show_all_roles(self) -> None:
        """Every role back on, at its own enabled state."""
        for role, box in getattr(self, "_role_boxes", {}).items():
            from ..adapter import tasks_layers as layers_mod
            default = self._layers.state_of(role)
            self._states[role] = default if default in layers_mod.VISIBLE_STATES else layers_mod.SHOWN
            box.blockSignals(True)
            box.setChecked(True)
            box.blockSignals(False)
        self._hidden_parts -= {part.index for part in getattr(
            self._data, "parts", ()) if part.distant}
        self._apply_visibility()
        self._build_tree()
        self._sync_tree_selection()

    def hide_all_roles(self) -> None:
        """Hide every role while retaining selection and parsed scene data."""
        self._group_reveal.clear()
        for box in self._role_boxes.values():
            box.setChecked(False)

    def set_role_check(self, census: dict) -> None:
        """Corroborate the role assignment against the file's own projection.

        Arrives on the worker, because it costs a second parse. It cannot
        change an assignment — the two readers do not share mesh identity — but
        it can say that the file names a role this filter could not attach to
        anything, which is the honest half of a narrower filter.
        """
        from ..adapter import tasks_layers as layers_mod        # noqa: PLC0415
        if self._data is None:
            return
        self._layers = layers_mod.layers_for(self._data, census)
        self._refresh_status()

    @property
    def needs_role_check(self) -> bool:
        """Would a corroborating parse of this file be able to say anything?"""
        return bool(self._layers.needs_check)

    @property
    def layers(self):
        """The role model for the scene on screen. Read by the tests."""
        return self._layers

    def role_states(self) -> dict:
        """What each role is set to right now. View state, never the file."""
        return dict(self._states)

    @property
    def source(self) -> str:
        """The path the scene on screen came from, or ``""``."""
        return self._source

    def remembered_camera(self):
        """This viewport's remembered camera, or ``None``.

        A read, for the tests and for a caller that wants to know whether an
        asset has been looked at before opening it.
        """
        return SESSION_CAMERAS.get(self._source + self._place) if self._source else None

    # -- content -----------------------------------------------------------
    def await_scene(self, source: str) -> str:
        """Name the asset whose scene is being prepared on a worker.

        **The identity half of moving the flatten off the UI thread** (D-3).
        A responsive surface is not a correct one: once the answer arrives
        later than the widget, the widget can be handed an answer about a file
        the person has already left. This declares which answer is still
        wanted, and :meth:`set_scene` drops any other — the widget-level
        complement to the lane cancellation the session does, which stops work
        that has not started and cannot stop a result already in flight.

        Returns the source it will accept, so a caller does not spell the path
        twice.
        """
        self._close_pane()
        self._awaiting = self._wanted = source or ""
        self._halted = ""
        self._say(PREPARING)
        self._sync_notice()
        return self._awaiting

    def awaiting(self) -> str:
        """The source this viewport is still waiting for, or ``""``."""
        return self._awaiting

    def set_scene(self, data, keep_view: bool = False,
                  source: str | None = None, keep_objects: bool = True,
                  place: str = "") -> None:
        """Show a scene. Framing is reset, because a new subject is a new view.

        ``keep_view`` is for the one case where it is not a new subject: the
        same asset re-read after an edit (the live refresh a texture write
        triggers). Throwing the camera away there would punish a person for
        looking at what they just wrote -- they framed a wheel arch, applied a
        texture, and would be pushed back to the whole car to see whether it
        worked.

        ``source`` is the asset's path, and it is the key the camera is
        remembered under (:data:`SESSION_CAMERAS`, register row RC-V9). A
        scene the caller names is framed from memory when this session has
        seen that path and framed fresh when it has not. ``None`` leaves the
        current key alone, which is what the ``keep_view`` refresh wants; a
        caller that passes nothing at all remembers nothing.

        ``place`` names a drawing of the same file that stands elsewhere: the
        shapes of a ``STATIC.DAT`` alone lie around their own origin, and the
        camera of the whole track would show an empty view. It has a camera of
        its own, and the way back finds the other one where it was left.

        **The path arrives with the scene rather than through a second
        setter.** The incumbent has `set_source` and `set_scene` and had to
        write down that the order matters -- "reading `source` here would file
        the outgoing camera under the incoming asset's name ... the next asset
        then opens at the previous one's zoom instead of being framed"
        (`srcsdk/tools/viewport.py` `_remember_camera`). One call has no order
        to get wrong.

        **A scene for an asset this widget has moved on from is dropped**
        (register row D-3). When :meth:`await_scene` has named a source, a
        call naming a different one is a late answer about a previous
        selection and is refused here rather than drawn for a moment and
        replaced — which is what *stale* looks like on screen. A call that
        names no source at all (the refresh after a texture write, every test
        fixture) is about whatever is already shown and is never refused.
        """
        if (source is not None and self._awaiting
                and source != self._awaiting):
            return
        back, self.gone = self.gone, False
        lift = self._light_lift
        if back:                # the same subject, as it was left
            keep_view = keep_objects = True
        self._close_pane()
        self._awaiting = self._halted = ""
        if source is not None and source != self._source:
            self._paint_choice = None
            self._paint_choices = ()
        self._base_rasters = {}
        self._data = data
        self._base_parts = data.parts if data is not None else ()
        if source is not None:
            self._source = source
            keep_view = keep_view and place == self._place
            self._place = place
        keep = set(self._selected) if keep_view and keep_objects else set()
        valid={part.index for part in data.parts} if data is not None else set()
        keep.intersection_update(valid)
        self._hidden_parts.intersection_update(valid)
        self._isolated_parts.intersection_update(valid)
        if not self._isolated_parts:
            self._isolate=False
        self._selected = keep
        if not keep_view or not keep_objects:
            self._isolate = False
            self._isolated_parts.clear()
            self._hidden_parts = {part.index for part in
                                  (data.parts if data is not None else ())
                                  if getattr(part, "alternate", "")}
            self._group_reveal.clear()
        self._group_reveal.intersection_update(valid)
        self._view.set_scene(data)
        # The role model first: the framing, the tree badges, and the
        # visibility read it. Built from the scene the SDK handed over, never
        # from a list of roles this module holds.
        from ..adapter import tasks_layers as layers_mod        # noqa: PLC0415
        self._layers = layers_mod.layers_for(data)
        self.set_light_lift(lift if back else
                            getattr(data, "lift_light", False))
        # How near the eye may come belongs to the scene, whoever framed it.
        self._camera = replace(self._camera, closest=float(getattr(data, "closest", 0.0) or 0.0))
        self._offer_the_start(data)
        if data is not None and not data.empty and not keep_view:
            recalled = self.remembered_camera()
            if recalled is not None:
                self._move_camera(recalled)
            else:
                self._move_camera(self._first_look())
        elif keep_view:
            self._view.set_camera(self._camera)
        if data is not None and not data.empty and not keep_view:
            # A car stands on the grid; through a whole track it draws lines
            # across lakes and floors.
            self._chk_grid.setChecked(not getattr(data, "start", ()))
        self._build_roles(preserve=keep_view)
        self._build_tree()
        self._build_groups()
        self._sync_selection_controls()
        if keep_view:
            self._sync_tree_selection()
        self._apply_visibility()
        self._refresh_status()
        self._sync_buttons()
        self._sync_notice()

    def set_materials(self, rows) -> None:
        """Attach the resolved materials to a scene already on screen.

        The second half of a two-phase open. Geometry is flattened in about
        10 ms and materials take 1.3 s, because one of a car's three lives in
        ``Data/Global.txd`` and that dictionary has to be opened and decoded —
        so the view appears immediately, untextured, and repaints when the
        colours arrive. The camera, the selection and the isolation survive:
        a person who has already framed a wheel arch must not be thrown back
        to the whole car because a texture finished loading.
        """
        import dataclasses                                    # noqa: PLC0415
        if self._data is None:
            return
        self._data = dataclasses.replace(self._data, materials=tuple(rows))
        self._view._data = self._data
        self._view._colors = palette.material_colors(self._data)
        self._view.update()
        self._refresh_status()

    def set_appearance(self, rows, rasters) -> None:
        """Apply one resolution result to the palette and texture sampler."""
        if self._data is None:
            return
        self.set_materials(rows)
        self._base_rasters = dict(rasters)
        self._apply_paint()
        self._refresh_status()

    def set_paint_variant(self, name: str, pixels: tuple) -> bool:
        """Show the paint whose raster is called ``name``, for a click in the
        raster list. False when the raster is not one of the vehicle's paints.

        ``pixels`` are used for a paint the view has not been given yet, or
        one that was just edited.
        """
        if self._data is None:
            return False
        for index, choice in enumerate(self._paint_choices):
            if name in choice.labels.values():
                if self._paint_choice is not choice:
                    self._choose_paint(index)
                return True
        if (self._data.container not in (".bgv", ".btv") or
                not (name == "paint" or name.startswith("paint colour "))
                or len(pixels) != 3 or not pixels[2]):
            return False
        from ..adapter.tasks_scene import PaintChoice           # noqa: PLC0415
        self._paint_choice = PaintChoice(name, rasters={"paint": pixels},
                                         labels={"paint": name})
        self._apply_paint()
        self._refresh_status()
        return True

    def _apply_paint(self) -> None:
        """Draw the chosen paint: its pictures over the resolved ones, or its
        color on the surfaces that take one."""
        import dataclasses                                    # noqa: PLC0415
        from ..adapter import tasks_scene                       # noqa: PLC0415
        rasters = self._base_rasters
        if self._data is not None:
            data, rasters = tasks_scene.with_paint(
                dataclasses.replace(self._data, parts=self._base_parts),
                rasters, self._paint_choice)
            if data.parts is not self._data.parts:
                self._data = self._view._data = data
        # After the variant, so the colour a person picks is drawn under the
        # same rule as the base: a vehicle atlas's alpha is not coverage.
        materials = self._data.materials if self._data is not None else ()
        self._view.set_rasters(palette.drawn_rasters(rasters, materials,
            getattr(self._data, "parts", ()), getattr(self._data, "batches", ())))

    def _bounds(self):
        """The box to frame: geometry **and** extents, else the markers.

        Unioned, because an asset whose surfaces did not decode still has
        volumes, and framing only the (empty) geometry would leave them off
        screen. The incumbent unions the same two for the same reason.

        **Markers are framed only when they are all there is** (register row
        RC-V21). ``SceneData.empty`` now counts them, so a markers-only asset
        reaches the framing branch — and it arrives with ``lo``/``hi`` at the
        zero box, because ``data_for_asset`` builds those from vertices and
        that asset decoded none. They are *not* unioned into a scene that has
        geometry: a vehicle carries both, and 1 tag in 37 sits outside its own
        car's `mBBox` (`codecs.bgvmodel.TAG_POINTER_BASE`, 84 of 3,148
        measured), so unioning them everywhere would pull the camera back on
        every car to include a point the file itself puts outside the body.
        """
        data = self._data
        if getattr(data, "home", ()):
            return data.home
        markers = len(getattr(data, "markers", ()) or ())
        if not data.parts and (data.volumes or markers):
            lo = [float("inf")] * 3
            hi = [float("-inf")] * 3
        else:
            lo = list(data.lo)
            hi = list(data.hi)
            # What starts hidden does not decide how far back to stand.
            # The shadow of a Nintendo DS car reaches four times its height
            # into the ground, and the car opened as a small one near the top.
            lead = [p for p in data.parts
                    if not p.alternate and p.vertices and not p.damaged]
            lead = [p for p in lead if p.role != "shadow"] or lead
            # Nor does what lies around a track: with the sky and the hills
            # drawn from the start, the road itself opened as a small patch in
            # the dark (2026-12-23: 1.8 km of road in 4.9 km of backdrop).
            lead = [p for p in lead
                    if not p.role.startswith(SURROUNDINGS)] or lead
            if len(lead) < len(data.parts) and lead:
                lo = [min(p.lo[k] for p in lead) for k in range(3)]
                hi = [max(p.hi[k] for p in lead) for k in range(3)]
        boxes = data.volumes
        if boxes and not self._layers.volumes_visible():
            boxes = ()
        for vol in boxes:
            vlo, vhi = vol.bounds()
            for i in range(3):
                lo[i] = min(lo[i], vlo[i])
                hi[i] = max(hi[i], vhi[i])
        if markers and not data.parts and not data.volumes:
            mlo, mhi = data.markers.bounds()
            for i in range(3):
                lo[i] = min(lo[i], mlo[i])
                hi[i] = max(hi[i], mhi[i])
        if lo[0] == float("inf"):
            return (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
        return tuple(lo), tuple(hi)

    # -- the object list ---------------------------------------------------
    def _build_groups(self) -> None:
        self._group.blockSignals(True)
        self._group.clear()
        # A file of vehicles says how many it has: *All objects* stood over
        # them (2026-12-23).
        parts = getattr(self._data, "parts", ())
        held = counted(len(self._stands()), "vehicle") \
            if getattr(self._data, "lineup", None) else ""
        self._group.addItem("All %s" % held if held else "All objects", ())
        said = ["This file holds %s, shown side by side. Choose one in the "
                "list above to see it alone." % held] if held else []
        if getattr(self._data, "broken", 0):
            said.append(broken_words(self._data.broken) + ".")
        self._several.setText(" ".join(said))
        self._several.setVisible(bool(said))
        object_groups = {}
        headings = {}
        for part in parts:
            object_groups.setdefault(_object_group_key(part), []).append(part.index)
            headings.setdefault(_said(part)[0], []).append(part.index)
        self._object_groups = object_groups
        for name, parts in headings.items():
            self._group.addItem(name, tuple(parts))
        self._group.blockSignals(False)
        self._group.setVisible(len(headings) > 1)

    def _build_tree(self) -> None:
        """One row per placement, grouped by what the SDK called it.

        Grouped rather than flat because a car has 45 placements and a flat
        list of ``lod3/bodypart[0]/mesh0`` is an address book, not an object
        list. The group is the SDK's own (``srcsdk.group``), the row title is
        its part type where it named one, and a mesh drawn more than once says
        so — the incumbent's Objects tab prints ``x4`` for the same reason.
        """
        was_blocked = self._tree.blockSignals(True)
        self._tree.clear()
        data = self._data
        if data is None:
            self._tree.blockSignals(was_blocked)
            return
        from ..adapter import tasks_layers as layers_mod        # noqa: PLC0415
        groups: dict[str, QTreeWidgetItem] = {}
        counts: dict[int, int] = {}
        for part in data.parts:
            counts[part.mesh_index] = counts.get(part.mesh_index, 0) + 1
        for part in data.parts:
            key, title = _said(part)
            parent = groups.get(key)
            if parent is None:
                parent = QTreeWidgetItem(self._tree, [key, "", ""])
                parent.setFirstColumnSpanned(False)
                groups[key] = parent
            if counts.get(part.mesh_index, 1) > 1:
                title = "%s  ×%d" % (title, counts[part.mesh_index])
            base_title = title
            role = self._layers.part_role.get(part.index, "")
            state = self._states.get(role, layers_mod.SHOWN)
            # **A filtered-out object stays in the tree, and says so.** The
            # incumbent badges hidden, dimmed and flagged rows rather than
            # removing them, because a filter is a rendering control: the
            # object is still parsed, still selectable and still in the file.
            if state == layers_mod.DIMMED and not self._chk_detach.isChecked():
                state = layers_mod.SHOWN
            title += MARK.get(state, "")
            item = QTreeWidgetItem(parent, [title, role,
                                            f"{part.triangles:,}"])
            item.setData(0, Qt.ItemDataRole.UserRole, part.index)
            item.setData(0, int(Qt.ItemDataRole.UserRole) + 1, base_title)
            bits = [b for b in (part.mesh_role, part.label) if b]
            if part.displaced > 0.005:
                bits.append("placed %.2f m from its own origin" % part.displaced)
            if part.opacity < 1.0:
                bits.append("opacity %d%%" % round(part.opacity * 100))
            item.setToolTip(0, " · ".join(bits))
            item.setToolTip(1, self._why_role(role))
        for parent in groups.values():
            parent.setExpanded(True)
            total = sum(int(parent.child(i).text(2).replace(",", "") or 0)
                        for i in range(parent.childCount()))
            parent.setText(2, f"{total:,}")
        self._tree.blockSignals(was_blocked)
        self._update_tree_visibility(self._visible_parts())

    def let_go(self) -> bool:
        """Give the scene back while the page is out of sight, and keep all a
        person did with it: the camera, the paint, what is selected, hidden,
        and isolated, the switches, and the brightness. It is asked for again
        when the view is shown (:attr:`reload`). ``False`` when there is
        nothing to give, or no way to have it again."""
        if self._data is None or self.reload is None or self.isVisible() \
                or self.is_full_screen():
            return False
        self.gone = True
        self._data = None
        self._base_parts, self._base_rasters = (), {}
        if hasattr(self._view, "let_go"):
            self._view.let_go()
        else:
            self._view.set_scene(None)
        return True

    def come_along(self, evidence: bool) -> None:
        """Move to the page built in the place of this one's: the scene and
        all that was done with it stay, and the words follow *Advanced*."""
        if self.linked is not None:
            self.selectionChanged.disconnect(self.linked)
            self.linked = None
        self.evidence = evidence
        if self._data is None:
            return
        self._build_roles(preserve=True)
        self._apply_visibility()
        self.set_paint_variants(self._paint_choices)
        self._refresh_status()

    def take_after(self, other) -> None:
        """Stand as ``other`` does, a view of the same file that is about to
        go: the next scene keeps the camera, the paint, what is hidden, and
        the switches."""
        for name in ("_source", "_place", "_camera", "_isolate",
                     "_light_lift", "_paint_choice"):
            setattr(self, name, getattr(other, name))
        for name in ("_hidden_parts", "_isolated_parts", "_selected",
                     "_group_reveal"):
            setattr(self, name, set(getattr(other, name)))
        self._states = dict(other._states)
        self._mode.setCurrentIndex(other._mode.currentIndex())
        for name in ("_chk_grid", "_chk_detach", "_chk_objects"):
            getattr(self, name).setChecked(getattr(other, name).isChecked())
        self.gone = True

    def _come_back(self) -> None:
        if self.gone and self.reload is not None and not self._halted \
                and self.isVisible() and self._awaiting != self._source:
            self.await_scene(self._source)
            self.reload()

    def weight(self) -> int:
        """How many triangles this view holds in memory, copies counted."""
        return sum(p.triangles for p in self._data.parts) \
            if self._data is not None else 0

    def _why_role(self, role: str) -> str:
        for row in self._layers.rows:
            if row.role == role:
                return "\n".join([row.tooltip] + (
                    [row.basis] if self.evidence else []))
        return ""

    def _tree_selected(self) -> None:
        picked = set()
        for item in self._tree.selectedItems():
            value = item.data(0, Qt.ItemDataRole.UserRole)
            if value is not None:
                picked.add(int(value))
            else:
                for i in range(item.childCount()):
                    child = item.child(i).data(0, Qt.ItemDataRole.UserRole)
                    if child is not None:
                        picked.add(int(child))
        self._selected = picked
        if picked and picked != self._group_reveal:
            self._group_reveal.clear()
        if self._isolate and picked and not picked <= self._isolated_parts:
            self._isolated_parts = set(picked)
        self._sync_selection_controls()
        self._apply_visibility()
        self._sync_buttons()
        self._refresh_status()
        self.selectionChanged.emit(min(picked) if picked else -1)

    def select(self, parts, *, preserve_isolation=False) -> None:
        """Select by placement index, from outside (a document, a search)."""
        self._selected = {int(p) for p in parts}
        if self._selected and self._selected != self._group_reveal:
            self._group_reveal.clear()
        # Selecting inside an isolation leaves the isolation as it is: one
        # mesh of an isolated unit can be picked without the rest of the
        # unit vanishing. A selection that reaches outside it (a search, a
        # document, another unit chosen by name) is what is now wanted, so
        # the isolation follows it, as it always has.
        if self._isolate and self._selected \
                and not self._selected <= self._isolated_parts:
            self._isolated_parts = set(self._selected)
        elif not self._selected and not preserve_isolation:
            self._isolate = False
            self._isolated_parts.clear()
        self._sync_selection_controls()
        self._sync_tree_selection()
        self._apply_visibility()
        self._sync_buttons()
        self._refresh_status()

    def _sync_selection_controls(self) -> None:
        """One visible group/isolation state for picks, tree and external selection."""
        if not self._selected and not self._isolated_parts:
            self._isolate = False
        self._chk_isolate.blockSignals(True)
        self._chk_isolate.setChecked(self._isolate)
        self._chk_isolate.blockSignals(False)
        self._group.blockSignals(True)
        custom = self._group.findText("Custom selection")
        if custom >= 0:
            self._group.removeItem(custom)
        selected = 0
        members = self._selected or (self._isolated_parts if self._isolate else set())
        if members:
            selected = next((i for i in range(1, self._group.count())
                             if set(self._group.itemData(i) or ()) == members), -1)
            if selected < 0:
                self._group.addItem("Custom selection", None)
                selected = self._group.count() - 1
        self._group.setCurrentIndex(selected)
        self._group.blockSignals(False)

    def materials_of(self, part_index: int) -> tuple[str, ...]:
        """Which materials one placement draws with, in batch order.

        A placement can span several -- a door is paint plus glass -- so this
        returns all of them rather than picking one, and the caller decides
        what to do with a mesh that wears two textures.
        """
        data = self._data
        if data is None:
            return ()
        out: list[str] = []
        for batch in data.batches:
            if batch.part == part_index and batch.material not in out:
                out.append(batch.material)
        return tuple(out)

    def parts_using(self, material: str) -> tuple[int, ...]:
        """Every placement drawn with ``material``. The other direction."""
        data = self._data
        if data is None or not material:
            return ()
        return tuple(sorted({b.part for b in data.batches
                             if b.material == material}))

    def parts_wearing(self, texture: str) -> tuple[int, ...]:
        """Every placement whose material resolved to the raster ``texture``.

        Through :attr:`MaterialRow.texture`, never by matching the two names:
        a car's ``paint`` material happens to bind a track called ``paint``,
        and its ``VehicleUnderside`` material binds nothing while a track of
        that name exists elsewhere in the build.
        """
        data = self._data
        if data is None or not texture:
            return ()
        shown = self._paint_choice.labels if self._paint_choice else {}
        wanted = {m.name for m in data.materials
                  if shown.get(m.name, m.texture) == texture}
        if not wanted:
            return ()
        return tuple(sorted({b.part for b in data.batches
                             if b.material in wanted}))

    def texture_of(self, part_index: int) -> str:
        """The raster the first textured material of a placement resolved to."""
        data = self._data
        if data is None:
            return ""
        by_name = {m.name: m for m in data.materials}
        for name in self.materials_of(part_index):
            row = by_name.get(name)
            if row is not None and row.texture:
                shown = self._paint_choice.labels if self._paint_choice else {}
                return shown.get(row.name, row.texture)
        return ""

    def _sync_tree_selection(self) -> None:
        self._tree.blockSignals(True)
        for i in range(self._tree.topLevelItemCount()):
            top = self._tree.topLevelItem(i)
            for j in range(top.childCount()):
                child = top.child(j)
                value = child.data(0, Qt.ItemDataRole.UserRole)
                child.setSelected(value is not None
                                  and int(value) in self._selected)
        self._tree.blockSignals(False)

    # -- visibility --------------------------------------------------------
    def _visible_parts(self) -> set[int]:
        if self._data is None:
            return set()
        visible = (self._layers.visible_parts(self._states) if self._layers.rows
                   else {part.index for part in self._data.parts})
        visible |= self._group_reveal
        if self._isolate:
            visible &= self._isolated_parts
        return visible - (self._hidden_parts - self._group_reveal)

    def _update_tree_visibility(self, visible) -> None:
        dimmed = self._layers.dimmed_parts(self._states) if self._chk_detach.isChecked() else set()
        # While something is isolated the list holds what is isolated and
        # nothing else: 1,100 rows marked hidden around the two dozen drawn
        # is a list of what is not there (review of 2026-12-12).
        only = self._isolated_parts if self._isolate else None
        for i in range(self._tree.topLevelItemCount()):
            top = self._tree.topLevelItem(i)
            listed = 0
            for j in range(top.childCount()):
                item = top.child(j)
                index = item.data(0, Qt.ItemDataRole.UserRole)
                keep = only is None or index in only
                item.setHidden(not keep)
                listed += keep
            top.setHidden(not listed)
            for j in range(top.childCount()):
                item = top.child(j)
                index = item.data(0, Qt.ItemDataRole.UserRole)
                base = item.data(0, int(Qt.ItemDataRole.UserRole) + 1)
                if base is None:
                    continue
                role = self._layers.part_role.get(index, "")
                state = ("hidden" if index not in visible else "dimmed" if index in dimmed
                         else "flagged" if self._states.get(role) == "flagged" else "shown")
                item.setText(0, base + MARK.get(state, ""))

    def _apply_visibility(self) -> None:
        """What is drawn: the role defaults, then the shadow switch, then
        isolation. Isolation is applied here rather than at draw time so a
        hidden object costs nothing — isolating one part of a 350,000-triangle
        track must not still sample the track."""
        data = self._data
        if data is None:
            return
        visible = self._visible_parts()
        self._view.set_visible(visible)
        self._update_tree_visibility(visible)
        # The named points are a role like any other, so they switch here and
        # not on a checkbox of their own (register row RC-V17). Isolation does
        # not narrow them: a marker has no placement index to intersect with,
        # and hiding a car's headlights because a door is isolated would be a
        # rule nothing asked for.
        self._view.set_overlays(
            markers=self._layers.markers_visible(self._states),
            volumes=self._layers.volumes_visible(self._states))
        self._apply_dimming()
        self._refresh_status()
        self._name_what_is_seen(visible)
        # The mark on a selection is a tint, and over all there is to see it
        # only hides the colors.
        alone = self._isolate and self._isolated_parts <= self._selected
        self._view.set_selection(set() if alone else self._selected)

    def _set_marking(self, _on: bool) -> None:
        self._apply_dimming()
        self._build_tree()
        self._sync_tree_selection()

    def _apply_dimming(self) -> None:
        """Which placements draw dimmed -- **the role model's answer**.

        Register row RC-V7. The renderers used to decide this themselves,
        through `palette.is_detachable`'s list of three raw names, while
        ``LayerModel.dimmed_parts`` -- the taxonomy's own answer, and the one
        the object tree badges from -- had no consumer at all. Two vocabularies
        for one question, agreeing on every corpus file today and free to
        drift tomorrow.

        The set is recomputed from the *current* switch states rather than
        from the defaults, so turning a dimmed role off stops dimming it as
        well as stops drawing it, and *Mark detachable* gates the whole set
        rather than a predicate inside the renderer.
        """
        dimmed = (self._layers.dimmed_parts(self._states)
                  if self._chk_detach.isChecked() else set())
        self._view.set_dimmed(dimmed)

    def _toggle_isolate(self, on: bool) -> None:
        if on and not self._selected:
            self._chk_isolate.setChecked(False)
            self._say("Isolate: nothing is selected. Pick an object first.")
            return
        self._isolate = on
        self._isolated_parts = set(self._selected) if on else set()
        self._apply_visibility()
        # The control is available while there is a selection *or* an
        # isolation to leave; switching isolation off with nothing selected
        # ends both, and the control has to say so (review of 2026-12-12).
        self._sync_buttons()

    def isolate_selected(self) -> None:
        if self._selected:
            self._group_reveal = set(self._selected)
            self._chk_isolate.setChecked(True)
            self._isolate = True
            self._isolated_parts = set(self._selected)
            self._apply_visibility()
            self.frame_selected()

    def hide_selected(self) -> None:
        """Hide chosen placements without changing role filters or isolation."""
        self._group_reveal.difference_update(self._selected)
        self._hidden_parts.update(self._selected)
        self.select((), preserve_isolation=True)

    def set_only_this_file(self, callback, *, checked=False, reason="") -> None:
        """Offer the *Only this file* switch of a track file's view.

        ``callback(True)`` asks for the opened file alone, ``callback(False)``
        for the whole track it belongs to, which is what is drawn first.
        """
        self._only_file_callback = callback
        self._chk_only_file.blockSignals(True)
        self._chk_only_file.setChecked(bool(checked))
        self._chk_only_file.blockSignals(False)
        self.say_only_this_file(reason)
        self._chk_only_file.setVisible(callback is not None)
        self._sync_notice()

    def say_lacks(self, words: str) -> None:
        """Name the files this one wanted and did not find, or be silent."""
        self._lacks.setText(words)
        self._lacks.setVisible(bool(words))

    def allow_only_this_file(self, on: bool) -> None:
        """Off while the other picture is being read. *Show the whole track*,
        over a view with nothing in it, does what the switch does and waits
        with it; it stayed gray once the picture had come (2026-12-24)."""
        self._chk_only_file.setEnabled(on)
        self._sync_notice()

    def say_only_this_file(self, reason: str) -> None:
        self._chk_only_file.setToolTip(
            "\n".join(line for line in (ONLY_THIS_FILE + " — " + ONLY_THIS_FILE_WHAT,
                                        reason) if line))

    def show_hidden(self) -> None:
        self._hidden_parts.clear()
        self._apply_visibility()
        self._sync_buttons()

    # -- camera ------------------------------------------------------------
    def _move_camera(self, camera: Camera) -> None:
        """The one place the camera changes: hold it, remember it, draw it.

        **Remembered on every change rather than on the way out** (register
        row RC-V9). The incumbent files the outgoing camera when the next
        asset arrives, which it can because its canvas outlives the switch.
        This widget does not: the shell discards the whole document, so a
        *store on leaving* would never run and the memory would always be
        empty. Writing through costs one dictionary assignment per frame of a
        drag.
        """
        self._camera = camera
        if self._source:
            SESSION_CAMERAS[self._source + self._place] = camera
        self._view.set_camera(camera)
        if hasattr(self, "_gizmo"):
            self._gizmo.set_camera(camera)
            self._names.set_camera(camera)

    def _offer_the_start(self, data) -> None:
        """*Start line* leads the list of views on a track that has one."""
        has = self._look.itemText(0) if self._look.itemText(0) in (START_LINE, INSIDE) else ""
        wants = (getattr(data, "start_name", "") or START_LINE) if getattr(data, "start", ()) else ""
        if has == wants:
            return
        self._look.blockSignals(True)
        if has:
            self._look.removeItem(0)
        if wants:
            self._look.insertItem(0, wants)
            self._look.setCurrentIndex(0)
        self._look.blockSignals(False)

    def _first_look(self) -> Camera:
        """A track from its start line, as one stands in the game; a track
        whose start is not known and everything else, from outside."""
        start = getattr(self._data, "start", ())
        if start:
            return self._camera.standing(*start, *self._bounds())
        if getattr(self._data, "home", ()):
            return self._overview()
        stands = self._stands()
        if len(stands) > 1:
            self._fitted = self._camera.around(
                [box for _name, *box in stands], self._aspect(), False)
            return self._fitted
        return self._camera.frame(*self._bounds(), keep_orientation=False)

    def _aspect(self) -> float:
        return self._view.width() / max(1, self._view.height())

    def _stands(self, among=None) -> list:
        """``[(vehicle, lo, hi)]`` of a file of many: those with a part in
        ``among``, or that the view opens with. Empty for any other file."""
        data = self._data
        if not getattr(data, "lineup", None):
            return []
        if among is None:
            among = self._isolated_parts if self._isolate \
                else self._layers.opening_parts(data)
        boxes: dict = {}
        for part in data.parts:
            if part.index in among and part.vertices and part.vehicle \
                    and not part.damaged:
                lo, hi = boxes.setdefault(
                    part.vehicle, (list(part.lo), list(part.hi)))
                for k in range(3):
                    lo[k] = min(lo[k], part.lo[k])
                    hi[k] = max(hi[k], part.hi[k])
        return [(name, tuple(lo), tuple(hi))
                for name, (lo, hi) in boxes.items()]

    def _name_what_is_seen(self, visible) -> None:
        """The name over each vehicle, while more than one is to be seen and
        the bar is not put away: the picture is then wanted bare."""
        from ..adapter import tasks_layers                      # noqa: PLC0415
        stands = self._stands(visible) if self._controls_shown else []
        self._names.set_rows([(tasks_layers.vehicle_name(name), lo, hi)
                              for name, lo, hi in stands]
                             if len(stands) > 1 else [])

    def _overview(self) -> Camera:
        return self._camera.over(*self._bounds(), self._aspect())

    def frame_all(self) -> None:
        if self._data is None or self._data.empty:
            return
        stands = [box for _name, *box in self._stands()]
        self._move_camera(
            self._camera.around(stands, self._aspect()) if len(stands) > 1
            else self._camera.frame(*(stands[0] if stands else self._bounds())))

    def frame_selected(self) -> None:
        """Frame the selection, or **say why not**.

        A refusal with a sentence, not a silent no-op and not a quiet fallback
        to framing everything — the incumbent refuses the same way, and the
        reason is that a person who pressed this and saw the whole car would
        conclude the button is broken rather than that nothing was selected.
        """
        data = self._data
        if data is None:
            return
        if not self._selected:
            self._say("Frame selected: nothing is selected. Pick an object "
                      "in the list, or click one in the view.")
            return
        chosen = [p for p in data.parts if p.index in self._selected
                  and p.vertices]
        if not chosen:
            self._say("Frame selected: what is selected has no vertices to "
                      "frame.")
            return
        chosen = [p for p in chosen if not p.damaged]
        if not chosen:
            self._say("Frame selected: what is selected reaches far beyond "
                      "any model. The file is damaged there.")
            return
        lo = [min(p.lo[i] for p in chosen) for i in range(3)]
        hi = [max(p.hi[i] for p in chosen) for i in range(3)]
        self._move_camera(self._camera.frame(tuple(lo), tuple(hi)))
        self._refresh_status()

    def center_on_selection(self) -> None:
        """Turn about the selection from now on, at the zoom it is at.

        *Frame selected* without the zoom: the selection comes to the middle
        of the picture and the camera orbits it, which is what looking round
        one building of a track needs. Refused in words, like its neighbour.
        """
        data = self._data
        if data is None:
            return
        chosen = [p for p in data.parts if p.index in self._selected
                  and p.vertices]
        if not chosen:
            self._say("Center on selection: nothing with vertices is "
                      "selected. Pick an object in the list, or click one in "
                      "the view.")
            return
        middle = [(min(p.lo[i] for p in chosen)
                   + max(p.hi[i] for p in chosen)) / 2.0 for i in range(3)]
        self._move_camera(self._camera.centered_on(middle))
        self._refresh_status()

    def reset_center(self) -> None:
        """Turn about the middle of the whole scene again."""
        if self._data is None or self._data.empty:
            return
        lo, hi = self._bounds()
        self._move_camera(self._camera.centered_on(
            [(lo[i] + hi[i]) / 2.0 for i in range(3)]))
        self._refresh_status()

    # -- the bar, the list, and the screen ------------------------------------
    def _toggle_object_list(self) -> None:
        box = getattr(self, "_chk_objects", None)
        if box is not None and box.isEnabled():
            box.toggle()
        elif box is None and hasattr(self, "_split"):
            self._show_object_tree(self._tree.isHidden())

    def _fold_object_list(self) -> None:
        """A double click on the divider puts the list away; its button, or
        its key, brings it back."""
        box = getattr(self, "_chk_objects", None)
        if box is not None:
            box.setChecked(False)
        else:
            self._show_object_tree(False)

    def controls_shown(self) -> bool:
        return self._controls_shown

    def set_controls_shown(self, on: bool) -> None:
        """Put the bar away, or bring it back. Only the bar: the picture, the
        list, and the status line are what is being looked at."""
        self._controls_shown = bool(on)
        self._name_what_is_seen(self._visible_parts())
        self.layout().itemAt(0).widget().setVisible(self._controls_shown)
        self._btn_controls.setVisible(not self._controls_shown)
        self._place_overlays()
        self._view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _place_overlays(self) -> None:
        if not hasattr(self, "_btn_full"):
            return
        edge = 10
        view = self._view
        corner = view.mapTo(self, QPoint(0, 0))
        right = corner.x() + view.width() - edge
        self._btn_full.move(
            right - self._btn_full.width(),
            corner.y() + view.height() - self._btn_full.height() - edge)
        self._btn_controls.move(right - self._btn_controls.width(),
                                corner.y() + edge)
        self._btn_full.setVisible(view.isVisibleTo(self))
        self._gizmo.move(corner.x() + edge,
                         corner.y() + view.height() - self._gizmo.height()
                         - edge)
        self._gizmo.setVisible(view.isVisibleTo(self)
                               and view.height() > 3 * self._gizmo.height())
        self._notice.move(
            corner.x() + max(0, (view.width() - self._notice.width()) // 2),
            corner.y() + max(0, (view.height() - self._notice.height()) // 2))
        self._names.setGeometry(corner.x(), corner.y(), view.width(),
                                view.height())
        self._names.raise_()
        self._gizmo.raise_()
        self._notice.raise_()
        self._btn_full.raise_()
        self._btn_controls.raise_()

    def halt(self, words: str) -> None:
        """The person pressed *Stop* while the scene, or its textures, were
        being read: say it over the view, with the way to go on."""
        self._halted = words
        self._awaiting = ""
        self._say("")
        self._sync_notice()

    def _notice_pressed(self) -> None:
        if self._halted and self.reload is not None:
            self._halted = ""
            self.await_scene(self._wanted or self._source)
            self.reload()
        else:
            self._chk_only_file.setChecked(False)

    def _sync_notice(self) -> None:
        """Say, over the view, that there is nothing to draw and why.

        Review of 2026-12-13: a Burnout 3 ``STATIC.DAT`` opened to a black
        view. Its scene is real and has no parts (measured on ``AS/C1_V1``:
        0 parts alone, 1,516 in ``STREAMED.DAT``), and the sentence that
        says so was in the details panel, which is closed by default.
        """
        if not hasattr(self, "_notice"):
            return
        if self._halted:
            self._notice.say(self._halted, LOAD_AGAIN if self.reload else "")
            self._notice.action.setEnabled(True)
            self._place_overlays()
            return
        data = self._data
        if (data is None or not getattr(data, "empty", False)
                or self._awaiting):
            self._notice.say("")
            return
        text = data.note or "This file holds no geometry of its own."
        action = ""
        if (self._only_file_callback is not None
                and self._chk_only_file.isChecked()):
            if not data.note:
                text += " It is part of a track."
            action = WHOLE_TRACK
        self._notice.say(text, action)
        self._notice.action.setEnabled(self._chk_only_file.isEnabled())
        self._place_overlays()

    def is_full_screen(self) -> bool:
        return self._full_origin is not None

    def toggle_full_screen(self) -> None:
        """The whole viewport over the whole screen, and back where it was.

        The widget is lifted out of its place and a blank of the same size
        policy is left there, so the page does not reflow under it and the
        way back is exact. Not offered while something else is drawn over
        the view: that has a full screen of its own.
        """
        if self._pane is not None:
            return
        if self._full_origin is None:
            parent = self.parentWidget()
            if parent is None:
                return
            blank = QWidget()
            blank.setSizePolicy(self.sizePolicy())
            blank.setMinimumSize(self.minimumSize())
            if isinstance(parent, QSplitter):
                index = parent.indexOf(self)
                sizes = parent.sizes()
                parent.replaceWidget(index, blank)
                origin = ("splitter", parent, index, sizes, blank)
            elif parent.layout() is not None \
                    and parent.layout().indexOf(self) >= 0:
                parent.layout().replaceWidget(self, blank)
                origin = ("layout", parent, None, None, blank)
            else:
                blank.deleteLater()
                self._say("Full screen is not available where this view is "
                          "placed.")
                return
            self._full_origin = origin
            self._view.hide()                   # see the way back
            # Review of 2026-12-13: this widget used to become the window
            # itself, and kept that window's place on the screen after it
            # was put back, so every list and menu of the bar opened where
            # the bar had been in full screen (measured: the first trip
            # left the mode list 11 pixels off in a bare host, and at the
            # screen's corner in the application). It is now a guest of a
            # window made for the trip and never a window itself.
            stage = QWidget(None, Qt.WindowType.Window
                            | Qt.WindowType.FramelessWindowHint)
            stage.setObjectName(STAGE)
            stage.setWindowTitle(self.window().windowTitle())
            stage_lay = QVBoxLayout(stage)
            stage_lay.setContentsMargins(0, 0, 0, 0)
            stage_lay.addWidget(self)
            self._view.show()
            stage.installEventFilter(self)
            self._full_stage = stage
            self.show()
            stage.showFullScreen()
        else:
            kind, parent, index, sizes, blank = self._full_origin
            self._full_origin = None
            stage, self._full_stage = self._full_stage, None
            if not (isValid(parent) and isValid(blank)):
                stage.removeEventFilter(self)   # its page is gone
                stage.hide()
                stage.deleteLater()
                return
            # Between two visible windows Qt makes the new drawing context
            # inside the event that ends the old one, where `GLView.event`
            # cannot ask for smooth edges again. So it moves hidden.
            self._view.hide()
            if kind == "splitter":
                parent.replaceWidget(parent.indexOf(blank), self)
                parent.setSizes(sizes)
            else:
                parent.layout().replaceWidget(blank, self)
                parent.layout().activate()
            blank.deleteLater()
            if stage is not None:
                stage.removeEventFilter(self)
                stage.hide()
                stage.deleteLater()
            self._view.show()
            self.show()
        self._btn_full.set_role(
            self._tokens,
            "fullscreen-exit" if self.is_full_screen() else "fullscreen",
            "Leave full screen" if self.is_full_screen() else FULL_SCREEN)
        self._place_overlays()
        self._view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _box_select(self, rect, whole_units: bool) -> None:
        """Select what a box drawn across the view touches.

        A placement is touched when the box crosses the outline of its
        bounds on screen; only what is drawn can be picked. With Ctrl the
        selection grows to the whole unit of each mesh touched.
        """
        data = self._data
        if data is None:
            return
        visible = self._visible_parts()
        width, height = self._view.width(), self._view.height()
        picked = set()
        for part in data.parts:
            if part.index not in visible or not part.vertices:
                continue
            outline = controls.screen_rect(self._camera, part.lo, part.hi,
                                           width, height)
            if outline is not None and outline.intersects(rect):
                picked.add(part.index)
        if whole_units and picked:
            picked = self._units_of(picked)
        self.select(picked, preserve_isolation=True)
        self.selectionChanged.emit(min(picked) if picked else -1)

    def _units_of(self, parts) -> set:
        """Every placement of every unit that holds one of ``parts``."""
        out = set(parts)
        for members in getattr(self, "_object_groups", {}).values():
            if out.intersection(members):
                out.update(members)
        return out

    def _look_at(self, name: str) -> None:
        if self._data is not None and not self._data.empty and name in (START_LINE, INSIDE):
            self._move_camera(self._first_look())
            return
        if getattr(self._data, "home", ()):
            if name == "Home":
                self._move_camera(self._overview())
                return
            # From the road, a face of the track is not where it was left.
            self._move_camera(self._camera.frame(*self._bounds()))
        if len(self._stands()) > 1:
            if name == "Home":
                self._move_camera(self._first_look())
                return
            self._camera = self._camera.looking_at(name.lower())
            self.frame_all()
            return
        self._move_camera(self._camera.looking_at(name.lower()))

    # -- gestures ----------------------------------------------------------
    def eventFilter(self, obj, event):                       # noqa: N802
        if obj is not None and obj is getattr(self, "_full_stage", None):
            # Closing the full-screen window (Alt+F4) is leaving full
            # screen: the view goes back rather than away with the window.
            if event.type() == event.Type.Close and self.is_full_screen():
                event.ignore()
                self.toggle_full_screen()
                return True
            # A key nothing in the window took arrives here, whatever has the
            # focus: the paint list, the object list, or a button of the bar.
            if event.type() == event.Type.KeyPress and QKeySequence(
                    event.keyCombination()) in (
                        QKeySequence(Qt.Key.Key_Escape),
                        QKeySequence(key_for(FULL_SCREEN))):
                self.toggle_full_screen()
                return True
            return False
        if obj in (self._view, self._tree) and event.type() == event.Type.KeyPress:
            if event.key() == Qt.Key.Key_Delete and self._selected:
                self.hide_selected()
                event.accept()
                return True
            if (obj is self._view and self._sequence.feed(event.text())
                    and self._data is not None and self._pane is None
                    and _extras.enabled()):
                self._pane = _extras.open_over(self._view, self._tokens)
                if self._pane is not None:
                    self._pane.closed.connect(self._pane_closed)
        if obj is not self._view:
            return super().eventFilter(obj, event)
        kind = event.type()
        if kind == event.Type.FocusIn:
            self._reached_by_tab = event.reason() in (
                Qt.FocusReason.TabFocusReason,
                Qt.FocusReason.BacktabFocusReason)
        if kind == event.Type.KeyPress and not event.modifiers():
            # Tab, while the 3D view has the focus, puts the bar away and
            # brings it back; everywhere else Tab still moves the focus, and
            # so it does here for a person who came with it, or they could
            # not leave (2026-12-23).
            if event.key() == Qt.Key.Key_Tab and not self._reached_by_tab:
                self.set_controls_shown(not self._controls_shown)
                event.accept()
                return True
            if event.key() == Qt.Key.Key_Escape and self.is_full_screen():
                self.toggle_full_screen()
                event.accept()
                return True
        if kind in (event.Type.Resize, event.Type.Move, event.Type.Show):
            self._update_details()
            if kind == event.Type.Resize and not self._isolate \
                    and self._camera == self._fitted:
                self._move_camera(self._first_look())
            # After the layout has settled: the view's place in this widget
            # is not final until the row above it has wrapped.
            QTimer.singleShot(0, self._place_overlays)
        if kind == event.Type.MouseButtonPress:
            self._view.setFocus(Qt.FocusReason.MouseFocusReason)
            pos = event.position()
            if event.button() == Qt.MouseButton.LeftButton:
                shift = bool(event.modifiers()
                             & Qt.KeyboardModifier.ShiftModifier)
                self._drag = ("box" if shift else "orbit", pos.x(), pos.y())
                self._press = (pos.x(), pos.y())
            elif event.button() in (Qt.MouseButton.RightButton,
                                    Qt.MouseButton.MiddleButton):
                self._drag = ("pan", pos.x(), pos.y())
            return True
        if kind == event.Type.MouseMove and self._drag \
                and self._drag[0] == "box":
            # Shift+drag draws a box; what it touches is selected on release.
            pos = event.position()
            if self._band is None:
                self._band = QRubberBand(QRubberBand.Shape.Rectangle,
                                         self._view)
            self._band.setGeometry(QRect(
                QPoint(int(self._press[0]), int(self._press[1])),
                QPoint(int(pos.x()), int(pos.y()))).normalized())
            self._band.show()
            return True
        if kind == event.Type.MouseMove and self._drag:
            mode, lx, ly = self._drag
            pos = event.position()
            dx, dy = pos.x() - lx, pos.y() - ly
            if abs(dx) + abs(dy) > 0:
                self._view.set_interactive(True)
                self._settle.start()
                if mode == "orbit":
                    self._move_camera(self._camera.orbit(dx, dy))
                else:
                    self._move_camera(
                        self._camera.pan(dx, dy, self._view.height()))
                self._drag = (mode, pos.x(), pos.y())
                self._moving = True
                # **Per frame, during the gesture** (RC-V10). The counters
                # read here are the last frame the renderer actually
                # finished, which is one frame behind what is about to be
                # painted and is a number that was measured rather than
                # predicted. Refreshing after the paint instead would mean
                # emitting from `paintEvent` into a label whose size hint can
                # change, and a relayout inside a paint is how repaint loops
                # start.
                self._refresh_status()
            return True
        if kind == event.Type.MouseButtonRelease:
            was = self._drag
            self._drag = None
            self._settle.start()
            ctrl = bool(event.modifiers()
                        & Qt.KeyboardModifier.ControlModifier)
            if (was and was[0] in ("orbit", "box")
                    and event.button() == Qt.MouseButton.LeftButton):
                pos = event.position()
                moved = (abs(pos.x() - self._press[0])
                         + abs(pos.y() - self._press[1]))
                if self._band is not None:
                    self._band.hide()
                if moved < CLICK_SLOP:           # a click, not a drag
                    self._click_select(pos.x(), pos.y(), whole_unit=ctrl)
                elif was[0] == "box":
                    self._box_select(QRect(
                        QPoint(int(self._press[0]), int(self._press[1])),
                        QPoint(int(pos.x()), int(pos.y()))).normalized(),
                        whole_units=ctrl)
            return True
        if kind == event.Type.Wheel:
            notches = event.angleDelta().y() / 120.0
            self._view.set_interactive(True)
            self._settle.start()
            self._moving = True
            self._move_camera(self._camera.zoom(notches))
            self._refresh_status()                            # RC-V10
            return True
        if kind == event.Type.MouseButtonDblClick:
            self._view.setFocus(Qt.FocusReason.MouseFocusReason)
            pos = event.position()
            ctrl = bool(event.modifiers()
                        & Qt.KeyboardModifier.ControlModifier)
            if self._click_select(pos.x(), pos.y(), whole_unit=ctrl):
                self.isolate_selected()
            else:
                self._chk_isolate.setChecked(False)
                self.select(())
            return True
        return super().eventFilter(obj, event)

    def _pane_closed(self) -> None:
        self._pane = None
        self._view.update()

    def _close_pane(self) -> None:
        """Whatever sits over the view goes when the view is given another
        scene: it was shown over what is no longer there. A view that is
        only out of sight for a moment (another tab) keeps it, hidden and
        paused, and has it back when it is shown again."""
        pane, self._pane = self._pane, None
        if pane is not None:
            try:
                pane.closed.disconnect(self._pane_closed)
            except (RuntimeError, TypeError):
                pass
            pane.close_pane()

    def _click_select(self, x: float, y: float,
                      whole_unit: bool = False) -> bool:
        """A click picks the one mesh under it; with Ctrl, that mesh's whole
        unit. (Until 2026-12-12 a click always took the unit, so a single
        mesh of a track unit could only be reached through the list.) Among
        several vehicles it picks the vehicle, and its pieces once it is seen
        alone."""
        part = self._view.pick(x, y)
        if part is None:
            self.select((), preserve_isolation=True)
            self.selectionChanged.emit(-1)
            return False
        whole_unit = whole_unit or len(self._stands(self._visible_parts())) > 1
        parts = self._units_of({part}) if whole_unit else {part}
        self.select(parts, preserve_isolation=True)
        self.selectionChanged.emit(part)
        return True

    def _stop_interactive(self) -> None:
        self._view.set_interactive(False)
        self._moving = False
        self._refresh_status()

    # -- status ------------------------------------------------------------
    def _sync_buttons(self) -> None:
        """Explain a disabled control rather than only disabling it."""
        have = bool(self._selected)
        self._btn_frame_sel.setEnabled(have)
        self._btn_center.setEnabled(have)
        self._btn_center.setToolTip(
            "Turn about the selection from now on. The zoom stays as it is."
            if have else
            "Select an object in the list, or click one in the view.")
        self._chk_isolate.setEnabled(have or self._isolate)
        self._btn_hide.setEnabled(have)
        self._btn_show_hidden.setEnabled(bool(self._hidden_parts))
        self._btn_show_hidden.setText("Show hidden (%d)" % len(self._hidden_parts) if self._hidden_parts else "Show hidden")
        self._btn_hide.setToolTip("Hide what is selected. The switches stay as they are.")
        self._btn_show_hidden.setToolTip("Show again what Hide selected took away.")
        can_dim = bool(self._layers.dimmed_parts())
        self._chk_detach.setEnabled(can_dim)
        self._chk_detach.setToolTip(
            "Draw the parts that come off in a crash paler: doors, hood, "
            "trunk, and bumpers." if can_dim else
            "There are no loose parts here.")
        has_scene = bool(self._data is not None and not self._data.empty)
        self._btn_frame.setEnabled(has_scene)
        self._btn_frame.setToolTip("Fit everything that is drawn to the view.")
        self._btn_recenter.setEnabled(has_scene)
        self._look.setEnabled(has_scene)
        self._chk_grid.setEnabled(has_scene)
        if hasattr(self, "_chk_objects"):
            self._chk_objects.setEnabled(bool(self._data and self._data.parts))
        why = ("" if have else
               "Select an object in the list, or click one in the view.")
        self._btn_frame_sel.setToolTip(why or "Fit the selection to the view.")
        self._chk_isolate.setToolTip(why or "Draw only what is selected.")

    def _mode_changed(self, _index: int) -> None:
        self._view.set_mode(self._mode.currentData())
        self._refresh_status()

    def _view_mode(self) -> str:
        """The drawing mode the toolbar has selected."""
        mode = getattr(self, "_mode", None)
        return (mode.currentData() if mode is not None else None) or "textured"

    def _say(self, text: str) -> None:
        self._set_scene_status(text)

    def sampling_note(self) -> str:
        """What a gesture is showing, in the unit the budget drops things in.

        **The second half of the incumbent's rule** (register RC-V10, amended
        by decision question Q-1, Stage 4 finding F-9). The rule the sampler
        follows is quoted whole in ``softview.py``: *what is drawn is drawn
        completely, what is missing is missing completely, and the status line
        names the count.* Only the first two clauses were implemented —
        ``last_objects`` and ``objects_total`` were measured, exposed, and
        tested, and nothing ever printed them, so a drag silently showed a
        third of a track with the status line still describing all of it.

        Said in **objects**, which is the unit the budget spends, for the
        incumbent's own reason: *"38,051 of 76,102 triangles" reads as damaged
        geometry; "1 in 7 objects" reads as a budget, which is what it is*
        (``srcsdk/tools/viewport.py:1699-1702``).

        ``getattr`` rather than an attribute access: a renderer that does not
        count placements says nothing here rather than raising —
        :class:`~srcexplorer.view3d.glview.GLView` exposes ``last_drawn`` and
        no object counters, and the viewport must work with either.
        """
        if not self._moving:
            return ""
        drawn = getattr(self._view, "last_objects", 0)
        total = getattr(self._view, "objects_total", 0)
        if not total or drawn >= total:
            return ""
        return ("showing %s of %s objects while you move (1 in %d) — all of "
                "them again when you stop"
                % (f"{drawn:,}", f"{total:,}",
                   max(1, round(total / max(1, drawn)))))

    def _plain_status(self, data) -> list[str]:
        """What is drawn and what is not, for a player. How SRC knows it is
        said with *Advanced* on."""
        bits = ["%s triangles in %s objects" % (
            f"{data.triangle_count:,}", f"{data.placement_count:,}")]
        for words in sorted({part.alternate for part in data.parts
                             if getattr(part, "alternate", "")
                             and part.index in self._hidden_parts}):
            bits.append("%s hidden, choose one in the list of objects to "
                        "see it" % words)
        if getattr(data, "broken", 0):
            bits.append(broken_words(data.broken))
        if self._paint_choice is not None and not self._paint_choice.default:
            bits.append("in %s" % self._paint_choice.name)
        bits.append(self.sampling_note())
        if palette.paint_report(data)[1] and not self._base_rasters:
            bits.append(getattr(data, "material_note", "") or
                        "drawn without textures")
        off = self._layers.switched_off(self._states)
        if off and not self._group_reveal:
            bits.append("switched off: " + ", ".join(off))
        if isinstance(self._view, SoftView):
            bits.append("OpenGL does not start here, so this is a rough "
                        "picture: darker, with fine cracks, and some surfaces "
                        "in the wrong order")
        if data.point_indices and not data.indices:
            bits.append("this file holds positions, not surfaces, so they "
                        "are drawn as points")
        if data.truncated:
            bits.append(data.note)
        return [b for b in bits if b]

    def _refresh_status(self) -> None:
        data = self._data
        if data is None:
            self._set_scene_status("")
            return
        if data.empty:
            self._set_scene_status(data.note or "This file holds no geometry.")
            return
        if not self.evidence:
            self._set_scene_status("  ·  ".join(self._plain_status(data)))
            return
        bits = [data.summary()]
        for words in sorted({part.alternate for part in data.parts
                             if getattr(part, "alternate", "")
                             and part.index in self._hidden_parts}):
            bits.append("%s hidden; choose one in the list of objects to see "
                        "it" % words)
        if getattr(data, "broken", 0):
            bits.append(broken_words(data.broken))
        if self._paint_choice is not None and not self._paint_choice.default:
            bits.append("previewing %s" % self._paint_choice.name)
        sampled = self.sampling_note()
        if sampled:
            # Second, right after the scene's own summary: it is the one bit
            # here that says the picture is incomplete, and a person reading
            # left to right must meet it before the colour report.
            bits.append(sampled)
        painted, total = palette.paint_report(data)
        if total:
            # A part the file says is drawn untextured (Burnout 2 glass)
            # samples nothing, whatever its UVs and material say.
            untextured = {p.index for p in data.parts
                          if not palette.samples_texture(p)}
            sampled_faces = sum(b.count // 3 for b in data.batches
                                if b.kind == "tri" and b.has_uvs and
                                b.material in self._base_rasters and
                                b.part not in untextured)
            if sampled_faces:
                bits.append("%s of %s faces sample decoded texture pixels%s"
                            % (f"{sampled_faces:,}", f"{total:,}",
                               "; the rest use material colors"
                               if sampled_faces < total else ""))
            elif painted == total:
                bits.append("every face wears its own texture's color")
            elif painted:
                bits.append("%s of %s faces from their own texture, the rest "
                            "a placeholder hue" % (f"{painted:,}", f"{total:,}"))
            elif getattr(data, "material_note", ""):
                # The codec said why (a DS vehicle's liveries): its sentence,
                # not the generic one, is what a person reads first.
                bits.append(data.material_note)
            else:
                bits.append("no material resolved a texture — every color "
                            "here is a placeholder")
        if self._view_mode() in ("textured", "shaded"):
            # The vehicle glass overlay states what it draws and what it
            # cannot: the reflection image itself is not decoded.
            bits.append(palette.reflection_note(data, self._visible_parts()))
        if isinstance(self._view, SoftView) and palette.overlay_batches(data, self._visible_parts()):
            # A real difference from the GPU path: no depth buffer, so the
            # logical layers cannot take their depth bias here.
            bits.append(palette.SOFTWARE_LOGICAL_NOTE)
        if isinstance(self._view, SoftView) and palette.unwritten_ranked_blend(data, self._visible_parts()):
            # The other software/GPU difference: no depth buffer for the
            # authored blended depth writes (palette.blended_depth_write).
            bits.append(palette.SOFTWARE_BLEND_NOTE)
        if self._layers.markers_visible(self._states) and data.markers.note:
            # **The SDK's sentence, printed whole** (register row RC-V17).
            # These points are skinned to the rig exactly as the geometry is,
            # so they are the anchors of the undamaged car; a viewport that
            # drew them without saying so would be making a claim the file
            # does not. The words are `core.preview.MarkersTrack`'s producer's
            # and this widget composes none of them.
            bits.append("%d markers · %s"
                        % (len(data.markers), data.markers.note))
        if self._group_reveal:
            bits.append("group preview temporarily reveals %d placements; role settings are retained"
                        % len(self._group_reveal))
        else:
            withheld = self._layers.withheld(self._states)
            if withheld:
                bits.append(withheld)
        if self._layers.warning:
            bits.append(self._layers.warning)
        absent = self._layers.absent()
        if absent:
            bits.append(absent)
        if self._layers.rows and not self._layers.switchable:
            bits.append(self._layers.note)
        if data.point_indices and not data.indices:
            bits.append("this file holds positions, not surfaces — drawn as "
                        "points")
        if data.truncated:
            bits.append(data.note)
        self._set_scene_status("  ·  ".join(b for b in bits if b))


def _group_key(part) -> str:
    """Which heading a placement sits under.

    **One stance, and it is the SDK's** (register row RC-V13): *a name may
    answer where something is; only an attached fact answers what it is.*
    Nothing here classifies. The heading is, in order of how much it means,
    the SDK's own group (``body_parts``, ``wheels``, from
    ``srcsdk.group``), then the object role the codec attached
    (``srcsdk.object_role`` — ``body``, ``shadow``, ``instance``), and only
    where the SDK stated neither, :func:`_address_key`.

    The order matters and was wrong once. With the address ahead of the role,
    a car's twelve shell meshes grouped under ``lod3`` — where they are —
    instead of under ``body``, which is what they are.

    The recon (`reconciliation/recon/conflicts_viewport_roles.md` §2.3 V4)
    recorded this as a contradiction: this function reads a label while
    ``tasks_layers._role_of`` refuses to. Both halves are now settled and
    they are not the same half.
    ``_role_of`` reads no name at all, and after RC-V2 it does not need to:
    every container the register names attaches its role. What is left here
    answers a different question, and the SDK answers it the same way in two
    places — ``model/gltf.py`` ``_role`` groups glTF nodes by the head of a
    codec's own ``role[index]`` label ("using a decoded fact rather than
    inventing a classifier") and ``blender/scenebuild.py`` ``_role_name``
    files an imported object into a collection by it, *"read once, at import,
    from the label the exporter's own codec wrote"*. A shell rule forbidding
    what the SDK does twice would be a third opinion, not one stance.
    """
    if part.group:
        return part.group
    if part.role:
        return part.role
    return _address_key(part)


def _object_group_key(part) -> str:
    """A container member is a selectable whole before its role subdivisions.

    The prefix is an address emitted by the codec, not an inferred vehicle
    class. In a traffic library CAR_COMPACT/lod[0] through lod[3] belong to
    the same source member; grouping them all under `lod` lost that whole.
    Its distant model is an entry of its own: the game draws one or the other,
    so choosing the vehicle must not lay one over the other.
    """
    label = part.label or ""
    if "/" in label:
        head = label.split("/", 1)[0]
        if head not in ("body", "bodyparts", "wheels") and not head.startswith("lod"):
            return ("%s, distant model" % head
                    if part.distant and head != "body_lod" else head)
    return _group_key(part)


def _said(part) -> tuple[str, str]:
    """The heading and the name of one placement, as the list has them: a
    track's from ``tasks_track_scene.named``, where the parts of one unit are
    a unit still (``Ctrl`` selects by the key above), and a car's here."""
    if getattr(part, "heading", ""):
        return part.heading, part.title
    from ..adapter import tasks_layers                          # noqa: PLC0415
    return tasks_layers.said_of(_object_group_key(part), part.label or "",
                                part.title)


def _address_key(part) -> str:
    """The heading for a placement the SDK gave neither a group nor a role.

    **An address, and it is named one so nobody reads it as a role.** The
    codec's own label carries where the placement came from — a streamed
    world calls its meshes ``unit0/mesh0`` … ``unit77/mesh11`` — and the head
    of it is the unit. A flat list is an address book, not an object list.

    Measured on this tree, after RC-V2 gave `.rcx`, `.rcf`, `.pss`, `.bgv` and
    `.tra` their roles, this is reached by **`.psw` alone**: retail
    ``TRACKS/FORWARD/APTL/APTL.PSW`` on 2,270 of 3,243 placements, in 78 unit
    headings (its 973 resident placements carry ``srcsdk.group`` and group as
    ``instance`` and ``prop``), and Burnout 1 ``TRACKS/EU2/EU2.PSW`` on 993 of
    993, in 47. Deleting this branch would put those 3,263 placements under
    one ``geometry`` heading.

    **Register row RC-V24 asked whether giving `.psw` a role would remove the
    need for this branch, and the answer was measured rather than argued.** It
    would not: a unit is an address, not a role, so the only word available is
    one word for every mesh in the file, and because this function takes the
    role ahead of the address it would land every one of them under it.
    Measured 2026-09-07 with the role attached, then reverted:

        TRACKS/EU2/EU2.PSW            48 headings -> 2
        TRACKS/FORWARD/APTL/APTL.PSW  81 headings -> 4

    ``codecs.psw.SCENE_ROLES`` carries the decision and the rest of the
    numbers. The branch stays, and it is now stated to stay rather than
    reported as a follow-up.
    """
    label = part.label or ""
    if "/" in label:
        return label.split("/", 1)[0]
    return "geometry"


def _make_renderer(tokens, parent):
    """OpenGL if it starts, else the ``QPainter`` one.

    OpenGL is the card's or, without one, Qt's own on the processor
    (``app.graphics``), so the second is for a copy that lacks both.

    Chosen at runtime rather than configured, because the answer differs per
    machine and a person should not have to know which one they have. Both
    implement the same protocol, so nothing above this line changes.
    """
    try:
        from .glview import GLView, gl_available          # noqa: PLC0415
        if gl_available():
            return GLView(tokens, parent)
    except Exception:                                     # noqa: BLE001
        pass
    return SoftView(tokens, parent)
