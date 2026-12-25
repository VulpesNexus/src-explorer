"""EXPLORE surface. Which half of the program a module belongs to, and which
halves this process has.

SRC Explorer is one codebase with two surfaces:

* **explore** opens, shows, and exports. It writes nothing back into a game.
* **author** changes something: projects, edited copies, mods, patches, the
  Blender round trip.

Three rules, enforced by ``tests/test_surface_boundary.py`` with ``ast``, lazy
imports included:

1. every module of ``srcexplorer`` has a row in :data:`MODULES`, and the first
   line of its docstring starts with the same label;
2. no explore module imports an author module. An explore module that needs
   something from the other half asks :mod:`srcexplorer.app.addon` (a window
   question) or :func:`contributed` (a table or a backend question), and both
   answer "nothing" when the half is absent;
3. an author module may import anything.

**This is the one explore module that names the author package**, as a string,
because somebody has to look for it. A build without authoring leaves out every
module labeled :data:`AUTHOR` (:func:`modules`), and this file then answers
that the process has one surface. ``SRC_EXPLORER_SURFACE=explore`` gives a
checkout the same answer, which is how the tests and a developer run the
exploring build without building it.

No Qt and no SDK: the packager, a gate, and the first line of ``main`` all
read it.
"""
from __future__ import annotations

import importlib
import os
from types import ModuleType

EXPLORE = "explore"
AUTHOR = "author"
SURFACES = (EXPLORE, AUTHOR)

#: ``explore`` runs a full checkout as the exploring build. Anything else, or
#: nothing, runs whatever the installation holds.
VARIABLE = "SRC_EXPLORER_SURFACE"

#: The registration package. Present in a full checkout, absent from an
#: exploring build.
PACKAGE = "srcexplorer.authoring"

#: What the explore side may ask the other half for, by a short name, and the
#: module that answers. Each is asked through :func:`contributed`, never
#: imported.
#:
#: * ``tables`` -- plain data: controls, keys, settings, node kinds, words.
#: * ``backend`` -- the adapter's half, which is where the SDK is reached.
#: * ``window`` -- the window's half: the :class:`~srcexplorer.app.addon.Addon`.
DOORS = {"tables": PACKAGE + ".tables",
         "backend": "srcexplorer.adapter.author_backend",
         "window": PACKAGE + ".window"}

#: Every module of ``srcexplorer``, tests aside, and the surface it is on. A
#: package is named by its own name and labels its ``__init__``.
MODULES: dict[str, str] = {}


def _label(surface: str, package: str, names: str) -> None:
    for name in names.split():
        MODULES[package if name == "." else "%s.%s" % (package, name)] = surface


_label(EXPLORE, "srcexplorer", ". __main__ firstlook kindnames surface words")
_label(AUTHOR, "srcexplorer", "course")

_label(EXPLORE, "srcexplorer.adapter", """
    . bootstrap compose errors extras listing models
    leftovers nativegraphics prefs session tasks_audio_selftest tasks_bulk
    tasks_entities tasks_executable_view tasks_font_preview
    tasks_export tasks_fonts tasks_gltf tasks_inspect tasks_inview tasks_layers
    tasks_learning
    tasks_members tasks_missing tasks_preview tasks_records tasks_scene
    tasks_text tasks_track_scene vocab worker""")
_label(AUTHOR, "srcexplorer.adapter", """
    author_backend discover models_author tasks_b2project tasks_blender tasks_build
    tasks_choices tasks_course tasks_domains tasks_fixes tasks_lineage
    tasks_fonts_import tasks_install tasks_output tasks_project tasks_replace
    tasks_database tasks_skin tasks_text_copy tasks_textures tasks_viewports
    vocab_author""")

_label(EXPLORE, "srcexplorer.app", """
    . addon appearance audio_selftest bridge crossref graphics header keyboard
    kindmarks layout main menus navigation nodes panefold playback shell sourcemodels
    sourcepane stallprobe stdio tabstate workbench""")
_label(AUTHOR, "srcexplorer.app", "drafts")

_label(EXPLORE, "srcexplorer.app.documents", """
    . about asset assetadvanced assetpreview assetverbs base container
    diagnostics entities failed_source game guide home learning placeholders
    registry research settings several workspaces""")
_label(AUTHOR, "srcexplorer.app.documents", """
    carproject course identity lineage mod mod_actions mod_entry output patch project
    project_create project_domains project_fixes project_forms""")

_label(EXPLORE, "srcexplorer.app.inspector", ". asset_sections panel")
_label(AUTHOR, "srcexplorer.app.inspector", "build_sections project_sections")

_label(EXPLORE, "srcexplorer.app.viewmodels", """
    . error_walk log_model refusals rows settings_catalog structure
    validation""")
_label(AUTHOR, "srcexplorer.app.viewmodels",
       "blender_state build install project_state readiness")

_label(EXPLORE, "srcexplorer.app.widgets", """
    . banner basic breadcrumb context_widget datatable executablepreview flow
    fontpreview hexview imagepreview mediacontrols mediapreview progress
    recordpreview research_text room scene_view setting_row textpreview""")
_label(AUTHOR, "srcexplorer.app.widgets", """
    blender_setup blender_status build_share databasepreview draftreader
    reference_scene skin_edit texteditor texture_edit""")

_label(EXPLORE, "srcexplorer.view3d", """
    . backdropmap camera controls flowlayout glview gsbuffer gscoverage
    gsfragment gsinterlock gssampler gstriangle nativevehicle overlays palette
    pane pane.webview2 reflectionfaces reflectionmap reflectionscene
    reflectionwarp skysource softview sunsource tracksource vehiclesource
    viewport""")

_label(EXPLORE, "srcexplorer.theme", """
    . appicon assets contrast docgen icons icons.demo icons.icons qss tokens""")
_label(AUTHOR, "srcexplorer.theme", "gallery gallery_sections")

_label(EXPLORE, "srcexplorer.testing",
       ". filecensus isolated_env profile_startup resources soundcheck "
       "trackparity uicensus videocheck")
_label(AUTHOR, "srcexplorer.testing", "rc_smoke_qt")

_label(EXPLORE, "srcexplorer.packaging",
       ". build closure contents entry release sdkimports")

_label(AUTHOR, "srcexplorer.authoring", """
    . asset_page controls editing error_cases header navigation pages
    settings tables window""")

del _label

#: Modules a developer runs and no build ships, whichever surface they are on.
#: A name covers what is under it.
DEVELOPER = (
    "srcexplorer.tests",
    "srcexplorer.packaging.build",
    "srcexplorer.packaging.closure",
    "srcexplorer.packaging.contents",
    "srcexplorer.packaging.release",
    "srcexplorer.packaging.sdkimports",
    "srcexplorer.testing.filecensus",
    "srcexplorer.testing.profile_startup",
    "srcexplorer.testing.rc_smoke_qt",
    "srcexplorer.testing.soundcheck",
    "srcexplorer.testing.trackparity",
    "srcexplorer.testing.uicensus",
    "srcexplorer.testing.videocheck",
    "srcexplorer.theme.docgen",
    "srcexplorer.theme.gallery",
    "srcexplorer.theme.gallery_sections",
    "srcexplorer.theme.icons.demo",
)


def of(module: str) -> str:
    """The surface ``module`` is on. ``KeyError`` for one with no row."""
    return MODULES[module]


def shipped(module: str) -> bool:
    """Whether a build may carry ``module`` at all."""
    return not any(module == name or module.startswith(name + ".")
                   for name in DEVELOPER)


def modules(surface: str) -> tuple[str, ...]:
    """The modules a build of ``surface`` carries, sorted.

    An exploring build carries the explore modules. A full build carries both.
    """
    if surface not in SURFACES:
        raise ValueError("no surface %r" % (surface,))
    return tuple(sorted(name for name, label in MODULES.items()
                        if shipped(name)
                        and (label == EXPLORE or surface == AUTHOR)))


# -- which halves this process has -------------------------------------------

#: ``{door: module or None}``, so one answer holds for the life of a process.
_ASKED: dict[str, ModuleType | None] = {}


def wanted() -> bool:
    """Whether this process may use the author surface when it is there."""
    return (os.environ.get(VARIABLE) or "").strip().lower() != EXPLORE


def contributed(door: str) -> ModuleType | None:
    """The author package's ``door`` module, or ``None``.

    ``None`` when the process was asked to explore only, or when the package
    is not installed. A package that is installed and broken raises: a module
    missing inside it is a defect, not an exploring build.
    """
    if door not in DOORS:
        raise ValueError("the author surface has no door %r" % (door,))
    if door not in _ASKED:
        _ASKED[door] = _open(door) if wanted() else None
    return _ASKED[door]


def _open(door: str) -> ModuleType | None:
    try:
        importlib.import_module(PACKAGE)
    except ImportError as exc:
        # Absent, or refused by a finder that stands in for an absent one.
        if exc.name in (None, PACKAGE):
            return None
        raise
    return importlib.import_module(DOORS[door])


def table(name: str, default=()):
    """One table of the author surface's ``tables``, or ``default``."""
    tables = contributed("tables")
    return getattr(tables, name) if tables is not None else default


def present() -> tuple[str, ...]:
    """The surfaces this process has."""
    return SURFACES if contributed("tables") is not None else (EXPLORE,)


def authoring() -> bool:
    """Whether this process has the author surface."""
    return AUTHOR in present()
