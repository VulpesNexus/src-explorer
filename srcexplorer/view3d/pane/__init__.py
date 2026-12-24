"""EXPLORE surface. A web pane shown over the 3D view, and closed back to it.

The page is drawn by the system's WebView2 (``webview2.py``) in a window of
its own that follows the view's rectangle: nothing is added to the package
for it but Microsoft's loader, and nothing of it is loaded until it is asked
for. Closing the pane closes the page and lets go of the runtime, whose
processes then end; its working folder is removed once they have.
"""

from __future__ import annotations

import json
import logging
import os
import shutil

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtWidgets import QApplication, QWidget

from . import webview2

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "web", "host.html")
CLOSE_TIMEOUT_MS = 1500
FOLLOW_MS = 100
#: The runtime's working folder is removed after its processes have gone;
#: this is how often, and how many times, that is tried.
SWEEP_MS, SWEEP_TRIES = 500, 20
MUTED_ENV = "SRC_PANE_MUTED"
PANE_FLAGS = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
_MOVES = (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show,
          QEvent.Type.Hide, QEvent.Type.WindowStateChange)

log = logging.getLogger("srcexplorer.pane")


def available() -> bool:
    """Whether this machine can draw the pane at all."""
    return bool(webview2.runtime_version()) and os.path.isfile(PAGE)


def _theme(tokens) -> dict:
    try:
        return {
            "--burnout-bg": tokens.surface.window,
            "--burnout-toolbar": tokens.surface.panel,
            "--burnout-matte": tokens.surface.sunken,
            "--burnout-fg": tokens.text.primary,
            "--burnout-muted": tokens.text.secondary,
            "--burnout-border": tokens.border,
            "--burnout-accent": tokens.focus_ring,
            "--burnout-hover": tokens.hover,
            "--burnout-selected": tokens.selection.bg,
            "--burnout-active-fg": tokens.selection.fg,
        }
    except AttributeError:
        return {}


class _Saves:
    """What the page keeps between visits: one small file, written whole."""

    def __init__(self, path: str) -> None:
        self._path = path
        self.values = self._read()

    def _read(self) -> dict:
        try:
            with open(self._path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self) -> None:
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            temp = self._path + ".writing"
            with open(temp, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(self.values, handle, sort_keys=True)
            os.replace(temp, self._path)
        except OSError as exc:
            log.warning("could not store pane data: %s", exc)

    def store(self, key: str, value: str) -> None:
        if self.values.get(key) != value:
            self.values[key] = value
            self._write()

    def remove(self, key: str) -> None:
        if self.values.pop(key, None) is not None:
            self._write()


def _sweep(folder: str, tries: int = SWEEP_TRIES) -> None:
    """Remove the runtime's working folder once nothing holds it open."""
    if not folder or not os.path.isdir(folder):
        return
    shutil.rmtree(folder, ignore_errors=True)
    if os.path.isdir(folder) and tries > 0 \
            and QApplication.instance() is not None:
        QTimer.singleShot(SWEEP_MS, lambda: _sweep(folder, tries - 1))


class Pane(QWidget):
    """Covers its view until it is closed."""

    closed = Signal()
    started = Signal(bool)

    def __init__(self, view: QWidget, tokens, saves_path: str) -> None:
        # A window of its own, kept over the view: the page is drawn by
        # another process into a native window, which cannot be a child of
        # an OpenGL-composited one.
        super().__init__(view.window(), PANE_FLAGS)
        self._view = view
        self._top = view.window()
        self._closing = False
        self._done = False
        self._full = False
        self._view_gone = False
        self._web = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAutoFillBackground(True)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)

        self._saves = _Saves(saves_path)
        self._folder = os.path.join(os.path.dirname(saves_path),
                                    "viewport-pane-data")
        view.installEventFilter(self)
        self._top.installEventFilter(self)
        view.destroyed.connect(self._view_destroyed)
        self._follow = QTimer(self)
        self._follow.setInterval(FOLLOW_MS)
        self._follow.timeout.connect(self._sync)
        self._follow.start()
        self._sync()
        self.activateWindow()

        init = "window.__paneInit = %s;" % json.dumps(
            {"saves": self._saves.values, "theme": _theme(tokens)})
        try:
            self._web = webview2.WebView(
                int(self.winId()), QUrl.fromLocalFile(PAGE).toString(),
                self._folder, self._message, self._ready, init_script=init,
                muted=bool(os.environ.get(MUTED_ENV)))
        except Exception as exc:                            # noqa: BLE001
            log.warning("the pane did not start: %s", exc)
            QTimer.singleShot(0, self._finish)

    @property
    def browser_pid(self) -> int:
        return self._web.browser_pid if self._web is not None else 0

    # -- what the page says -------------------------------------------------
    def _ready(self, ok: bool) -> None:
        if not ok:
            self.started.emit(False)
            QTimer.singleShot(0, self._finish)

    def _message(self, message: dict) -> None:
        kind = message.get("t")
        if kind == "store":
            self._saves.store(str(message.get("k", "")),
                              str(message.get("v", "")))
        elif kind == "remove":
            self._saves.remove(str(message.get("k", "")))
        elif kind == "fullscreen":
            self._set_fullscreen(bool(message.get("on")))
        elif kind == "report":
            log.warning("pane: %s", message.get("text", ""))
        elif kind == "started":
            self.started.emit(bool(message.get("ok")))
            self._focus_page()
        elif kind == "finished":
            self._finish()

    # -- staying over the view ----------------------------------------------
    def _target(self) -> QRect | None:
        """Where the view is on screen, or ``None`` while it cannot be seen."""
        view = self._view
        if (self._view_gone or not view.isVisible()
                or self._top.isMinimized() or view.visibleRegion().isEmpty()):
            return None
        return QRect(view.mapToGlobal(QPoint(0, 0)), view.size())

    def _sync(self) -> None:
        if self._done or self._full:
            return
        rect = self._target()
        if rect is None:
            if self.isVisible():
                self.hide()
            return
        if self.geometry() != rect:
            self.setGeometry(rect)
        if not self.isVisible():
            self.show()

    def _view_destroyed(self) -> None:
        self._view_gone = True
        self._finish()

    def eventFilter(self, obj, event):                       # noqa: N802
        if (obj is self._view or obj is self._top) \
                and event.type() in _MOVES:
            QTimer.singleShot(0, self._sync)
        return False

    def resizeEvent(self, event):                            # noqa: N802
        super().resizeEvent(event)
        if self._web is not None:
            self._web.resize()

    def showEvent(self, event):                              # noqa: N802
        super().showEvent(event)
        if self._web is not None:
            self._web.set_visible(True)
            self._web.resize()

    def hideEvent(self, event):                              # noqa: N802
        super().hideEvent(event)
        if self._web is not None:
            self._web.set_visible(False)

    def changeEvent(self, event):                            # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange \
                and self.isActiveWindow():
            self._focus_page()

    def mousePressEvent(self, event):                        # noqa: N802
        self._focus_page()
        event.accept()

    def keyPressEvent(self, event):                          # noqa: N802
        event.accept()

    def wheelEvent(self, event):                             # noqa: N802
        event.accept()

    def _focus_page(self) -> None:
        if self._web is not None and not self._done:
            self._web.focus()
            self._web.run("window.paneFocus && window.paneFocus();")

    # -- fullscreen ---------------------------------------------------------
    def _set_fullscreen(self, on: bool) -> None:
        if self._done or on == self._full:
            return
        self._full = on
        if on:
            self.showFullScreen()
        else:
            self.showNormal()
            self._sync()
        self.activateWindow()
        self._focus_page()

    # -- closing ------------------------------------------------------------
    def close_pane(self) -> None:
        """Ask the page to stop, and stop regardless if it does not answer."""
        if self._closing:
            return
        self._closing = True
        if self._web is not None:
            self._web.run("window.paneClose && window.paneClose();")
        QTimer.singleShot(CLOSE_TIMEOUT_MS, self._finish)

    def _finish(self) -> None:
        if self._done:
            return
        self._done = True
        self._closing = True
        self._follow.stop()
        if self._web is not None:
            self._web.close()
        self._full = False
        self.hide()
        _sweep(self._folder)
        if not self._view_gone:
            self._view.removeEventFilter(self)
            self._top.removeEventFilter(self)
            self.closed.emit()
            self._top.activateWindow()
            self._view.setFocus(Qt.FocusReason.OtherFocusReason)
        self.deleteLater()


def open_pane(view: QWidget, tokens, saves_path: str) -> Pane:
    return Pane(view, tokens, saves_path)
