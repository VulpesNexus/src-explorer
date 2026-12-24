"""EXPLORE surface. About: what this build is, what it was built on, and whose work is in it.

BRIEF 55 puts About inside Settings, and BRIEF 97 asks the deliverable to be
honest about what it is. So this page answers three questions and nothing else:

* **What am I running?** ``tasks_inspect.product_identity()``, which is
  ``core.version.identity()`` and nothing else. Every row is read when the page
  is built; nothing is compiled in.
* **What engine is underneath?** The same table's ``sdk_version`` row. The
  proof of concept answered this from ``baseline/BASELINE.json``, the record
  written when a frozen RC16 Explorer was copied into its workspace. There is
  no vendored copy here — the SDK *is* the checkout — so the file does not
  exist, and a page that read it would have printed the same apology on every
  run. Where that engine sits is a row on the *Settings* tab
  (``viewmodels.settings_catalog``, *SRC engine*), which is its one owner.
* **Whose work is in it?** SRC's own license first, then the bundled icon
  family with its license file, and the Qt bindings with theirs. BRIEF 43 asks
  that icon licenses be verified, recorded, and bundled; the LGPL asks that its
  notice be given; and the GPL, which SRC is under, asks an interactive program
  to show its own.

Nothing here opens a network connection: the license URLs are printed as text
and the texts that ship are read in the window or shown in the file manager.
"""
from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from ...theme.icons import LUCIDE_COMMIT, LUCIDE_VERSION
from ... import surface
from ..widgets import (body, button, caption, flow_row, kv_table,
                       section_heading)

#: The LGPL notice. Written here because it is a statement this product makes
#: about itself, not a sentence the backend owns (UXRN D22 names the owner —
#: here it is the shell, and this is the one place the words live).
QT_NOTICE = (
    "This window is drawn with Qt through the PySide6 bindings, used under "
    "the GNU Lesser General Public License, version 3. That license gives you "
    "the right to replace the Qt libraries this program ships with: they are "
    "ordinary DLLs beside the executable, and nothing here is statically "
    "linked or stripped of its symbols. No Qt source is modified. Qt is "
    "Copyright (C) The Qt Company Ltd. and other contributors. The license "
    "texts are in the LICENSES folder.")

ICONS_NOTICE = (
    "The icons are Lucide, drawn as SVG and tinted at run time. They are "
    "bundled with their license, and the exact commit they were fetched from "
    "is recorded so the set can be rebuilt.")

#: Sound and movies. Two copies, because Qt Multimedia brings its own.
FFMPEG_NOTICE = (
    "Sounds and movies are decoded with FFmpeg, used under the GNU Lesser "
    "General Public License, version 2.1 or (at your option) any later "
    "version: the ffmpeg.exe in the tools folder, and the libraries that come "
    "with Qt Multimedia. Both can be replaced with your own build.")
FFMPEG_LINKS = ("https://ffmpeg.org",
                "https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html")

WEBVIEW_NOTICE = (
    "The 3D view can draw in a web pane. Microsoft's WebView2 loader, under a "
    "BSD license, finds the one Windows provides.")

#: Why the notices button is off in a copy that lost the file.
MISSING = "%s did not come with this copy of SRC."

QT_LINKS = ("https://doc.qt.io/qtforpython/licenses.html",
            "https://www.gnu.org/licenses/lgpl-3.0.html")
ICON_LINKS = ("https://lucide.dev",
              "https://github.com/lucide-icons/lucide")

#: SRC's own notice (2026-09-11). The page named the Qt and icon licenses and
#: said nothing about the program they ship with, which GPL-3.0 section 5(d)
#: asks an interactive program to state.
SRC_NOTICE = (
    "%s are free software: you may share and change them under the GNU General "
    "Public License, version 3 or (at your option) any later version. They "
    "come with no warranty." % surface.table(
        "LICENSED_PROGRAMS", "SRC Explorer and the SDK it is built on"))

#: What is outside this program, said where a person looks for it.
OUT_OF_SCOPE = (
    "It reads Burnout, Burnout 2, Burnout 3, Burnout Revenge, Burnout Legends, "
    "and Burnout Dominator, with their demos and prototypes. Burnout Paradise "
    "and Burnout CRASH! use other formats, and SRC does not open them.")
SRC_LINKS = ("https://www.gnu.org/licenses/gpl-3.0.html",)

#: Which identity rows are shown, and what each is called on screen. The keys
#: are ``core.version.identity()``'s own and the labels are the ones
#: ``core.version.lines()`` gives them, so the About box, the Developer Log's
#: first line and a support bundle name the same facts the same way.
#:
#: The proof of concept drew a *Proof of concept* row from a ``poc_version``
#: key of its own beside the product's. There is one version of this product
#: and ``core.version`` owns it, so that row is gone and the adapter no longer
#: offers the key (``tasks_inspect.product_identity``).
#: ``test_slice_settings.test_about_is_the_adapters_identity`` reads both
#: sides, so a label invented here would fail rather than merely differ.
IDENTITY_LABELS: tuple[tuple[str, str], ...] = (
    ("product", "Product"),
    ("explorer_version", "Explorer"),
    ("sdk_version", "SRCSDK"),
    *surface.table("IDENTITY_LABELS"),
    ("python", "Python"),
    ("platform", "Platform"),
    ("architecture", "Architecture"),
)


def build(ctx, page_add) -> None:
    """Fill the About tab. ``page_add`` appends one widget to the tab body."""
    page_add(body(
        surface.table("ABOUT", "SRC Explorer opens the Burnout games you own, "
                      "shows what is on the disc, and exports copies of it. "
                      "It never writes to a game.")))
    page_add(body(OUT_OF_SCOPE))
    page_add(_identity(ctx))
    page_add(section_heading("Built with"))
    page_add(_licenses(ctx))


def _identity(ctx) -> QWidget:
    rows: list[tuple[str, str]] = []
    identity: dict[str, str] = {}
    try:
        from ...adapter import tasks_inspect                    # noqa: PLC0415
        identity = dict(tasks_inspect.product_identity())
    except Exception:                                           # noqa: BLE001
        identity = {}
    for key, label in IDENTITY_LABELS:
        if identity.get(key):
            rows.append((label, str(identity[key])))
    if not rows:
        # **The Qt row moved below this test**, which is what makes the test
        # reachable at all: ``_qt_version()`` never returns "", so appending
        # it first left ``rows`` non-empty on every path and this branch could
        # not run -- a fallback that could not fire.
        #
        # The identity table has one owner, so when it cannot be reached the
        # page says the name the window is already drawn under -- the copy
        # ``main.self_test``'s *product-name* proposition compares with
        # ``core.version.EXPLORER_NAME`` on every run -- and states that the
        # rest is missing instead of filling the table with literals.
        from ..shell import WINDOW_TITLE                        # noqa: PLC0415
        rows = [("Product", WINDOW_TITLE),
                ("Identity", "not available in this build")]
    rows.append(("Qt", _qt_version()))
    from .. import graphics                                     # noqa: PLC0415
    rows.append(("Graphics", graphics.line()))
    return kv_table(rows, ctx.tokens)


def _qt_version() -> str:
    try:
        import PySide6                                          # noqa: PLC0415
        from PySide6.QtCore import qVersion                     # noqa: PLC0415
        return "PySide6 %s on Qt %s" % (PySide6.__version__, qVersion())
    except Exception:                                           # noqa: BLE001
        return "PySide6"


def _licenses(ctx) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)

    from ...adapter import extras                               # noqa: PLC0415
    pane = extras.installed()       # a build may come without the web pane
    lay.addWidget(kv_table(
        [("SRC", "GPL-3.0-or-later"),
         ("Qt · PySide6", _pyside_license()),
         ("FFmpeg", "LGPL-2.1-or-later"),
         *([("WebView2 loader", "BSD-3-Clause")] if pane else []),
         ("Icons", "Lucide %s (ISC, and MIT for the drawings derived from "
                   "Feather)" % LUCIDE_VERSION),
         ("Icon version", LUCIDE_COMMIT[:12])], ctx.tokens))
    lay.addWidget(body(SRC_NOTICE))
    lay.addWidget(caption(" · ".join(SRC_LINKS)))
    lay.addWidget(body(QT_NOTICE))
    lay.addWidget(caption(" · ".join(QT_LINKS)))
    lay.addWidget(body(FFMPEG_NOTICE))
    lay.addWidget(caption(" · ".join(FFMPEG_LINKS)))
    if pane:
        lay.addWidget(body(WEBVIEW_NOTICE))
    lay.addWidget(body(ICONS_NOTICE))
    lay.addWidget(caption(" · ".join(ICON_LINKS)))

    lay.addWidget(flow_row(_license_buttons(ctx), ctx.tokens.spacing.sm))
    return box


def _pyside_license() -> str:
    """The license expression the installed package declares — read, not
    remembered, so a different wheel cannot be described by this page."""
    try:
        from importlib import metadata                          # noqa: PLC0415
        meta = metadata.metadata("PySide6")
        value = meta.get("License-Expression") or meta.get("License") or ""
        if value:
            return "PySide6 %s — %s" % (metadata.version("PySide6"), value)
        return "PySide6 %s" % metadata.version("PySide6")
    except Exception:                                           # noqa: BLE001
        return "PySide6 (LGPL v3)"


def _license_buttons(ctx) -> list[QWidget]:
    """The two texts a person reads here, in the window, and the folder with
    every other one."""
    from ...adapter import tasks_learning                       # noqa: PLC0415
    folder = tasks_learning.license_folder()
    rows = [("Show the SRC license", tasks_learning.own_license()),
            ("Show the third-party notices", tasks_learning.notices())]
    out = [button(label, (lambda d=doc: ctx.open_guide(d))
                  if doc.exists and ctx.open_guide else None,
                  variant="quiet", icon_role="file", tokens=ctx.tokens,
                  enabled=doc.exists and bool(ctx.open_guide),
                  reason="" if doc.exists else MISSING % doc.filename)
           for label, doc in rows]
    out.append(button("Open the license folder",
                      (lambda: _reveal(folder)) if folder else None,
                      variant="quiet", icon_role="folder", tokens=ctx.tokens,
                      enabled=bool(folder),
                      reason="The full text of every license here."
                      if folder else MISSING % "The LICENSES folder"))
    return out


def _reveal(folder: str) -> None:
    """Show a folder in the file manager. Never opens a browser."""
    from PySide6.QtCore import QUrl                             # noqa: PLC0415
    from PySide6.QtGui import QDesktopServices                  # noqa: PLC0415
    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
