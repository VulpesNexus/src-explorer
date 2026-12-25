# -*- mode: python ; coding: utf-8 -*-
r"""PyInstaller spec for the frozen SRC Explorer (register RC-P4, brief §36).

    python -m srcexplorer.packaging.build --out DIR

onedir, never onefile. onefile unpacks into ``%TEMP%`` on every run, which is
slower and is a write outside the folder, and it destroys the LGPL relinking
right that keeps every ``Qt6*.dll`` an ordinary replaceable file (RC-P10).

Four things this spec does that a default spec does not
-------------------------------------------------------
1. **The SDK is NOT analyzed.** ``srcsdk``, ``semantics`` and ``retail`` ride
   beside the executable as *source*, copied by
   :mod:`srcexplorer.packaging.build` from
   :func:`srcsdk.tools.explorerpackage.sdk_sources` — the same walk the source
   zip used — so a release still holds the SDK a person can read and
   ``cleanroomsmoke.py`` can import. They are in ``excludes`` for that reason:
   a copy inside the archive would shadow the copy on disk and there would be
   two SDKs in one package.
2. **Because of (1), everything ``srcsdk`` imports from outside itself has to
   be named.** It is *derived* here by parsing the shipped source with ``ast``
   rather than remembered, so a new import in the SDK cannot silently fail at
   the moment a person presses a button. What is dropped is dropped by name,
   with the reason, into the report below.
3. **Prune Qt to what the shell imports.** ``srcexplorer`` imports ``QtCore``,
   ``QtGui``, ``QtWidgets``, ``QtSvg``, ``QtOpenGL``, ``QtOpenGLWidgets`` and the media bindings;
   everything else PySide6 ships is dropped and the drop is written to
   ``build/prune-report.txt`` with its reason.
4. **Brief §75 by construction.** No test module, no fixture, no research
   directory, no developer font and no unused Qt plugin is collected; the
   ``srcexplorer`` sub-packages are named one by one rather than swept.

**Tcl/Tk ships, and it is measured rather than assumed.** RC-P18 took the
audio panel's Tcl/Tk out of the asset page, but ``adapter/tasks_project`` and
``adapter/tasks_domains`` still import ``srcsdk.tools.vehicleauthorpanel`` for
``FIELDS``, ``STOCK_FIELDS`` and ``PROFILE_BLOCKERS`` — a class attribute of a
Tk widget (lane 10A-1 finding F10A1-2, measured in a fresh interpreter). So
``tkinter`` is in the derived list, the 7.4 MiB is in the package, and
``LICENSES/TCL-TK-LICENSE.txt`` is carried because of it. Taking it out is a
row of its own, not a line here.
"""
import os
import sys

PACKAGE_DIR = os.path.abspath(SPECPATH)                       # noqa: F821
#: ``Software/`` — the directory holding ``srcsdk/`` and ``srcexplorer/``.
ROOT = os.path.dirname(os.path.dirname(PACKAGE_DIR))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from srcsdk.tools import explorerpackage                      # noqa: E402
from srcexplorer import surface                                # noqa: E402
from srcexplorer.packaging import contents, sdkimports         # noqa: E402

#: `packaging.build --surface explore` sets it; anything else freezes both.
EXPLORING = os.environ.get("SRC_FREEZE_SURFACE") == surface.EXPLORE

APP_NAME = explorerpackage.FROZEN_EXE[:-len(".exe")]
FOLDER_NAME = explorerpackage.FROZEN_DIR
ENTRY = os.path.join(PACKAGE_DIR, "entry.py")

_SITE = os.path.join(os.path.dirname(os.path.dirname(sys.executable)),
                     "Lib", "site-packages")


# --- data ------------------------------------------------------------------

def _tree(src, dest, skip_suffixes=(".pyc", ".pyo")):
    """Every file under `src`, mapped to `dest` inside the bundle."""
    out = []
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        rel = os.path.relpath(dirpath, src)
        target = dest if rel == "." else os.path.join(dest, rel)
        for name in sorted(filenames):
            if name.endswith(skip_suffixes):
                continue
            out.append((os.path.join(dirpath, name), target))
    return out


datas = []

# The icon family and its license, read from disk at run time
# (`srcexplorer/theme/icons/icons.py`: `ICON_DIR = Path(__file__).parent`).
#
# **`demo.py` is dropped by name.** It is in `DEVELOPER_ONLY`, so it is out of
# the archive — and it rode in anyway, as *data*, because this directory is
# copied whole: measured 2026-09-07 by lane 10A-3's package-integrity gate,
# `_internal/srcexplorer/theme/icons/demo.py` was in the release. An exclusion
# that covers one of the two routes into a package is an exclusion that does
# not hold; brief §75 and §93 both say *no developer-only module*, and neither
# says *except as data*.
datas += [(src, dest) for src, dest in
          _tree(os.path.join(ROOT, "srcexplorer", "theme", "icons"),
                os.path.join("srcexplorer", "theme", "icons"))
          if os.path.basename(src) != "demo.py"
          # The design notes of the family, for whoever adds a drawing.
          and not (EXPLORING and os.path.basename(src) == "ICONS.md")]


# The program's own icon, for the window here and for the program file below.
# Without the file, PyInstaller gives the program its own.
APP_ICON = os.path.join(ROOT, "srcexplorer", "theme", "app-icon",
                        "SRC-Explorer.ico")
APP_ICON = APP_ICON if os.path.isfile(APP_ICON) else None
if APP_ICON:
    datas.append((APP_ICON, os.path.join("srcexplorer", "theme", "app-icon")))


# The 3D view's web pane: its page and Microsoft's WebView2 loader, read from
# disk at run time (`srcexplorer/view3d/pane/__init__.py`: `HERE`). The modules
# beside them are collected with `srcexplorer.view3d` below; the loader's
# license travels in `LICENSES` (`rcbuild.LICENSE_EXTRAS`), not here.
datas += [(src, dest) for src, dest in
          _tree(os.path.join(ROOT, "srcexplorer", "view3d", "pane"),
                os.path.join("srcexplorer", "view3d", "pane"))
          if not src.endswith((".py", ".txt"))
          and (not EXPLORING or contents.with_pane())]

# The window's own guides, opened from disk
# (`srcexplorer/adapter/tasks_inspect.py`: `GUIDES_ROOT`).
datas += _tree(os.path.join(ROOT, "srcexplorer", "guides"),
               os.path.join("srcexplorer", "guides"))

# The PySide6 distribution metadata, so About reads the license expression out
# of the installed package instead of remembering one
# (`app/documents/about.py: _pyside_license`), and the `licenses` directory
# beside it, so the button that offers to show them opens something.
for _dist in ("pyside6-6.11.2.dist-info", "pyside6_essentials-6.11.2.dist-info",
              "pyside6_addons-6.11.2.dist-info",
              "shiboken6-6.11.2.dist-info"):
    _src = os.path.join(_SITE, _dist)
    if os.path.isdir(_src):
        # `importlib.metadata` wants the canonical spelling beside the package.
        _dest = _dist.replace("pyside6_", "PySide6_").replace("pyside6-",
                                                              "PySide6-")
        datas += _tree(_src, _dest)


# --- hidden imports --------------------------------------------------------

#: Names an import statement in the SDK can produce that this build must NOT
#: try to bundle, each with the reason it is not an omission.
NOT_BUNDLED = {
    # The SDK itself and its two siblings: they ship as source beside the
    # executable, and a second copy inside the archive would shadow them.
    "srcsdk": "ships as source beside the executable",
    "semantics": "ships as source beside the executable",
    "retail": "ships as source beside the executable",
    "srcexplorer": "the shell is analyzed, not hidden-imported",
    # Only exist inside Blender's own interpreter.
    "bpy": "Blender's interpreter provides it",
    "bmesh": "Blender's interpreter provides it",
    "mathutils": "Blender's interpreter provides it",
    "bpy_extras": "Blender's interpreter provides it",
    "idprop": "Blender's interpreter provides it",
    # Optional third-party the SDK guards at every call site.
    "capstone": "optional disassembler, guarded at its call sites",
    "tkinterdnd2": "optional drag-and-drop, guarded at its call site",
    # The workspace's own harness, which is not part of the product.
    "suiterun": "the test fleet, not the product",
    "_suite": "the test fleet, not the product",
    "_env": "a test helper",
    "_corpus": "a test helper",
}

#: Modules only a developer runs. Named so the exclusion is a decision on the
#: page rather than an absence somebody notices later.
DEVELOPER_ONLY = (
    "srcexplorer.tests",
    "srcexplorer.packaging",
    "srcexplorer.testing.profile_startup",
    "srcexplorer.theme.icons.demo",
)


def _sdk_imports():
    """Every module the shipped SDK source imports, parsed not remembered.

    Returns `(kept, dropped)`; `dropped` is `(name, why)` and goes into the
    report, because a list of what a build refused to carry is the only way a
    reader can tell an exclusion from an oversight.

    **The rule lives in :mod:`srcexplorer.packaging.sdkimports`**, not here,
    because a `.spec` cannot be imported and therefore cannot be tested — and
    this derivation was wrong for as long as nothing tested it: it recorded
    `node.module` for a `from X import y` and lost every case where `y` is a
    *submodule*. `from tkinter import filedialog` contributed `tkinter` and
    not `tkinter.filedialog`, so the packaged product raised `ImportError` on
    the project document while the checkout was fine (lane 10A-3, register
    RC-P7; the traceback is in that module's docstring).
    """
    names = sdkimports.candidates_in(
        path for _arcname, path in (
            contents.sdk_files() if EXPLORING
            else explorerpackage.sdk_sources(zips=False)))
    return sdkimports.resolvable(names, NOT_BUNDLED)


_SDK_IMPORTS, _SDK_DROPPED = _sdk_imports()

hiddenimports = list(_SDK_IMPORTS)

from PyInstaller.utils.hooks import collect_submodules        # noqa: E402

# The shell's four product sub-packages, whole: `adapter/__init__` imports its
# task modules lazily by name and the documents are reached through a
# registry, so an analyzer following imports would miss them.
# `authoring` is found by name (`srcexplorer.surface.DOORS`), so no analyzer
# sees it at all: left out here, a full package would silently be an exploring
# one.
for _pkg in ("srcexplorer.adapter", "srcexplorer.app", "srcexplorer.theme",
             "srcexplorer.view3d", "srcexplorer.authoring"):
    hiddenimports += collect_submodules(_pkg)
# `testing/` is not the test suite: `isolated_env` is what resolves the state
# root and `resources` is free memory without the WMI call that hangs, and
# `adapter/bootstrap.py` imports the first at module level. The third module
# in that directory is a developer's profiler and is named above.
hiddenimports += ["srcexplorer.testing", "srcexplorer.testing.isolated_env",
                  "srcexplorer.testing.resources", "srcexplorer.words"]
if EXPLORING:
    # Named one by one from the surface table, never swept from the folders:
    # the author modules sit in the same packages.
    hiddenimports = [m for m in hiddenimports
                     if not m.startswith("srcexplorer")
                     and m not in contents.UNUSED_LIBRARIES
                     and not m.startswith(tuple(
                         n + "." for n in contents.UNUSED_LIBRARIES))]
    hiddenimports += list(contents.exploring_modules())
hiddenimports = sorted({m for m in hiddenimports
                        if not any(m == d or m.startswith(d + ".")
                                   for d in DEVELOPER_ONLY)})

#: The surfaces this package carries (`srcexplorer.surface`): both, or explore
#: alone for `packaging.build --surface explore`. A module of
#: a surface left out is neither named nor allowed in.
_CARRIED = set(surface.modules(surface.EXPLORE if EXPLORING
                               else surface.AUTHOR))
_LEFT_OUT = sorted(set(surface.MODULES) - _CARRIED - {"srcexplorer.packaging"})
hiddenimports = [m for m in hiddenimports if m not in _LEFT_OUT]


# --- exclusions ------------------------------------------------------------

#: Every PySide6 binding the shell does not import. `srcexplorer` imports
#: QtCore, QtGui, QtWidgets, QtSvg and — for the viewport's hardware path —
#: QtOpenGL and QtOpenGLWidgets.
_PYSIDE_KEEP = {"QtCore", "QtGui", "QtWidgets", "QtSvg",
                "QtOpenGL", "QtOpenGLWidgets", "QtMultimedia",
                "QtMultimediaWidgets", "QtNetwork"}
_PYSIDE_ALL = sorted(
    n[: -len(".pyd")] for n in os.listdir(os.path.join(_SITE, "PySide6"))
    if n.endswith(".pyd")) if os.path.isdir(os.path.join(_SITE, "PySide6")) \
    else []

excludes = ["PySide6." + n for n in _PYSIDE_ALL if n not in _PYSIDE_KEEP]
excludes += list(DEVELOPER_ONLY) + _LEFT_OUT
excludes += [k for k in NOT_BUNDLED if k not in ("srcexplorer",)]
excludes += ["PyInstaller", "setuptools", "pip", "numpy", "comtypes",
             "win32ctypes", "pefile", "altgraph"]
if EXPLORING:
    excludes += list(contents.left_out()) + list(contents.UNUSED_LIBRARIES)


# --- analysis --------------------------------------------------------------

a = Analysis(                                                  # noqa: F821
    [ENTRY],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)


# --- pruning ---------------------------------------------------------------

#: Qt libraries the retained bindings need, plus the Microsoft runtime PyInstaller
#: copies. Anything else PySide6 ships is dropped.
#:
#: **`opengl32sw.dll` is Qt's OpenGL for a machine without a driver**, 20 MB,
#: about 8 in the zip. It was dropped until 2026-12-24, on the ground that
#: this product's own rasterizer (`view3d.softview`) draws every scene there.
#: Measured then: cars with cracks and holes, 0.2 to 0.5 s a frame, and 6 to 12
#: for a track. With this library the same machine gets the picture a card
#: draws, in 0.01 and 0.35 s (`app.graphics`).
_QT_DLL_KEEP = {
    "qt6core.dll", "qt6gui.dll", "qt6widgets.dll", "qt6svg.dll",
    "qt6opengl.dll", "qt6openglwidgets.dll", "opengl32sw.dll",
    "qt6multimedia.dll", "qt6multimediawidgets.dll", "qt6network.dll",
    # Qt Multimedia's separate FFmpeg backend, not the SDK FFmpeg executable.
    "avcodec-61.dll", "avformat-61.dll", "avutil-59.dll",
    "swresample-5.dll", "swscale-8.dll",
    "libegl.dll", "libglesv2.dll", "d3dcompiler_47.dll",
    "pyside6.abi3.dll", "shiboken6.abi3.dll",
    "concrt140.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
    "msvcp140_codecvt_ids.dll", "vcruntime140.dll", "vcruntime140_1.dll",
}

#: The Qt shared libraries the LGPL relinking right is about: a person may
#: replace any of them with their own build. `rcbuild --check` lists whatever
#: of these the manifest actually names, so the sentence is a measurement.
QT_RELINKABLE_PREFIXES = ("qt6", "pyside6", "shiboken6")

#: Qt plugins kept, by directory and file name. `qwindows` is the platform
#: (without it there is no window); `qoffscreen` is the platform every gate
#: and every test in this project runs under, so a package that could not be
#: driven headless could not be certified; `qmodernwindowsstyle` is the native
#: style the design system builds on; `qsvg`/`qsvgicon` draw the icon family;
#: `qjpeg` and `qico` read the two raster formats a preview hands back. PNG is
#: built into Qt6Gui.
_PLUGIN_KEEP = {
    "platforms": {"qwindows.dll", "qoffscreen.dll"},
    "styles": {"qmodernwindowsstyle.dll"},
    "imageformats": {"qsvg.dll", "qjpeg.dll", "qico.dll"},
    "iconengines": {"qsvgicon.dll"},
    "multimedia": {"ffmpegmediaplugin.dll", "windowsmediaplugin.dll"},
}

#: Qt ships 305 translation catalogues; this product is English-only.
_TRANSLATION_KEEP = {"qtbase_en.qm"}

#: Dropped by name: a second windowing back end nothing selects.
#:
#: The two OpenSSL libraries are the ones PyInstaller's QtNetwork hook looks
#: for on the PATH: on 2026-12-23 it had taken another program's copy from the
#: machine that froze this. Qt loads them only for its TLS plugin, which is
#: not kept, and nothing here opens a connection.
_NAMED_DROPS = {"qdirect2d.dll", "libcrypto-3-x64.dll", "libssl-3-x64.dll"}

# PyInstaller 6.22.2 collected 42 API-set forwarders and ucrtbase.dll from
# Windows/System32/downlevel. They are OS binaries, not part of the
# interpreter or Qt, and the release supports Windows 10/11 only (CONTRIBUTING).
# The OS resolves those API sets and supplies UCRT itself. Keeping the copies
# made rcbuild's third-party notice fence refuse the RC, correctly: no notice
# in this project grants redistribution of files lifted from System32.
# The packaged start on the hidden desktop is the runtime check for this drop.
def _windows_downlevel_runtime(name):
    return (name.startswith("api-ms-win-") and name.endswith(".dll")) or name == "ucrtbase.dll"


_dropped = []
_kept = []


def _decide(dest):
    """Keep or drop one collected file. Returns `(keep, why)`."""
    parts = dest.replace("\\", "/").split("/")
    lower = parts[-1].lower()
    if lower in _NAMED_DROPS:
        return False, "named in the packaging plan"
    if _windows_downlevel_runtime(lower):
        return False, "Windows supplies the API set and UCRT"
    if "PySide6" not in parts and "shiboken6" not in parts:
        return True, "not Qt"
    if "translations" in parts:
        return (parts[-1] in _TRANSLATION_KEEP,
                "English catalogue" if parts[-1] in _TRANSLATION_KEEP
                else "translation, not English")
    if "plugins" in parts:
        i = parts.index("plugins")
        group = parts[i + 1] if len(parts) > i + 1 else ""
        wanted = _PLUGIN_KEEP.get(group)
        if wanted is None:
            return False, "plugin group %r is not used" % group
        return (lower in wanted,
                "plugin kept" if lower in wanted else "plugin not used")
    if "qml" in parts or "typesystems" in parts or "glue" in parts \
            or "include" in parts or "metatypes" in parts or "doc" in parts \
            or "lib" in parts:
        return False, "development or QML payload"
    if lower.endswith(".dll"):
        return (lower in _QT_DLL_KEEP,
                "linked by the kept bindings" if lower in _QT_DLL_KEEP
                else "no kept binding links it")
    if lower.endswith(".pyd"):
        stem = parts[-1][: -len(".pyd")]
        if stem in _PYSIDE_KEEP or stem.startswith("Shiboken"):
            return True, "an imported binding"
        return False, "binding not imported"
    if lower.endswith((".exe", ".pyi", ".lib", ".json", ".txt", ".qml")) \
            and "dist-info" not in "/".join(parts):
        if lower.endswith(".txt") and "licenses" in parts:
            return True, "license text"
        return False, "developer tool or stub"
    return True, "kept by default"


def _prune(entries):
    out = []
    for entry in entries:
        keep, why = _decide(entry[0])
        (_kept if keep else _dropped).append((entry[0], why))
        if keep:
            out.append(entry)
    return out


a.binaries = _prune(a.binaries)
a.datas = _prune(a.datas)

_report = os.path.join(ROOT, "srcexplorer", "dist", "prune-report.txt")
if os.environ.get("SRC_FREEZE_REPORT"):
    _report = os.environ["SRC_FREEZE_REPORT"]
os.makedirs(os.path.dirname(_report), exist_ok=True)
with open(_report, "w", encoding="utf-8") as _fh:
    _fh.write("kept %d, dropped %d\n\n== SDK IMPORTS NAMED (%d) ==\n"
              % (len(_kept), len(_dropped), len(_SDK_IMPORTS)))
    for name in _SDK_IMPORTS:
        _fh.write("%s\n" % name)
    _fh.write("\n== SDK IMPORTS NOT BUNDLED (%d) ==\n" % len(_SDK_DROPPED))
    for name, why in _SDK_DROPPED:
        _fh.write("%s\t%s\n" % (name, why))
    _fh.write("\n== KEPT ==\n")
    for name, why in sorted(_kept):
        _fh.write("%s\t%s\n" % (name, why))
    _fh.write("\n== DROPPED ==\n")
    for name, why in sorted(_dropped):
        _fh.write("%s\t%s\n" % (name, why))


# --- build -----------------------------------------------------------------

pyz = PYZ(a.pure)                                              # noqa: F821

exe = EXE(                                                     # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    icon=APP_ICON,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # A GUI subsystem prevents Windows from allocating a console at launch.
    # The entry point restores explicitly inherited pipes for headless checks;
    # ordinary launches keep diagnostics in the application state directory.
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    contents_directory="_internal",
)

coll = COLLECT(                                                # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=FOLDER_NAME,
)
