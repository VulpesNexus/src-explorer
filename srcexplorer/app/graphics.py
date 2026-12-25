"""EXPLORE surface. The graphics driver Qt found, for *About* and a bundle.

A black 3D view is a driver question, and nothing in the program said which
driver was in use. Where no driver draws it, Qt's own OpenGL does, on the
processor (``opengl32sw.dll``: Mesa 11.2.2, llvmpipe).
"""
from __future__ import annotations

import os
from functools import lru_cache

#: ``glGetString``'s own names (GL_VENDOR, GL_RENDERER, GL_VERSION).
ASKED = (("vendor", 0x1F00), ("card", 0x1F01), ("driver", 0x1F02))

#: Mesa holds 3.3 back unless it is asked, and the shaders are written for 3.3.
#: Only Mesa reads these.
MESA = {"MESA_GL_VERSION_OVERRIDE": "3.3", "MESA_GLSL_VERSION_OVERRIDE": "330"}


def application(arguments: list[str]):
    """The one ``QApplication``, with the program's icon on its windows."""
    from ..theme import appicon                                # noqa: PLC0415
    app = _application(arguments)
    icon = appicon.window_icon()
    if icon is not None:
        app.setWindowIcon(icon)
    return app


def _application(arguments: list[str]):
    """The application on an OpenGL that can draw the 3D view.

    Qt turns to the processor by itself where Windows has no OpenGL 2. A
    driver between that and 3.3 it takes, and the view could not use it: so
    the application starts over, before there is a window. ``QT_OPENGL`` in
    the environment is the person's own choice and is left alone.
    """
    from PySide6.QtCore import QCoreApplication, Qt            # noqa: PLC0415
    from PySide6.QtWidgets import QApplication                 # noqa: PLC0415

    from ..view3d.glview import gl_available                   # noqa: PLC0415
    for name, value in MESA.items():
        os.environ.setdefault(name, value)
    app = QApplication.instance()
    if app is not None:
        return app
    app = QApplication(arguments)
    if app.platformName() != "windows" or os.environ.get("QT_OPENGL") \
            or gl_available():
        return app
    app.shutdown()
    QCoreApplication.setAttribute(
        Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)
    return QApplication(arguments)


@lru_cache(maxsize=1)
def facts() -> dict[str, str]:
    """``{vendor, card, driver}``, or ``{}`` where OpenGL does not start."""
    from PySide6.QtGui import QOffscreenSurface, QOpenGLContext  # noqa: PLC0415
    context, surface = QOpenGLContext(), QOffscreenSurface()
    surface.create()
    if not context.create() or not context.makeCurrent(surface):
        return {}
    try:
        ask = context.functions().glGetString
        return {name: str(ask(what) or "") for name, what in ASKED}
    finally:
        context.doneCurrent()


def line() -> str:
    """The card and its driver in one line, for *About*."""
    found = facts()
    if not found.get("card"):
        return "OpenGL does not start here, so the 3D view is a rough picture"
    if "llvmpipe" in found["card"]:
        return ("no driver with OpenGL 3.3, so the processor draws the 3D "
                "view (%s)" % found.get("driver", ""))
    return "%s, OpenGL %s" % (found["card"], found.get("driver", ""))
