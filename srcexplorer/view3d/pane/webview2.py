"""EXPLORE surface. A page in the system's WebView2, hosted in a window of
ours.

Windows 10 and 11 carry the WebView2 runtime, so a page can be shown with
nothing added to the package but Microsoft's loader (``WebView2Loader.dll``,
beside this file, with its license). Where the runtime is absent
:func:`runtime_version` answers ``""`` and nothing here is used.

The interface is COM, called through ``ctypes``. Method positions are those
of ``WebView2.h`` in SDK 1.0.4370.26, and only methods of the first released
interfaces are used (plus ``ICoreWebView2_8`` for mute, asked for by
``QueryInterface`` and skipped when refused), so an older runtime answers
the same calls. 64-bit only, as the product is.

Everything runs on the thread that owns the window: WebView2 delivers its
callbacks through that thread's message loop, which is Qt's.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
from ctypes import POINTER, WINFUNCTYPE, byref, c_int, c_int64, c_long, \
    c_uint32, c_ulong, c_void_p, c_wchar_p, wintypes

log = logging.getLogger("srcexplorer.pane")

HERE = os.path.dirname(os.path.abspath(__file__))
LOADER = os.path.join(HERE, "WebView2Loader.dll")

S_OK = 0
E_NOINTERFACE = -2147467262          # 0x80004002
MOVE_FOCUS_PROGRAMMATIC = 0


class GUID(ctypes.Structure):
    _fields_ = [("d1", c_ulong), ("d2", ctypes.c_ushort),
                ("d3", ctypes.c_ushort), ("d4", ctypes.c_ubyte * 8)]

    @classmethod
    def of(cls, text: str) -> "GUID":
        h = text.strip("{}").replace("-", "")
        return cls(int(h[0:8], 16), int(h[8:12], 16), int(h[12:16], 16),
                   (ctypes.c_ubyte * 8)(*bytes.fromhex(h[16:32])))

    def same(self, other: "GUID") -> bool:
        return bytes(self) == bytes(other)


IID_IUNKNOWN = GUID.of("00000000-0000-0000-C000-000000000046")
IID_ENVIRONMENT_DONE = GUID.of("4e8a3389-c9d8-4bd2-b6b5-124fee6cc14d")
IID_CONTROLLER_DONE = GUID.of("6c4819f3-c9b7-4260-8127-c9f5bde7f68c")
IID_MESSAGE_RECEIVED = GUID.of("57213f19-00e6-49fa-8e07-898ea01ecbd2")
IID_WEBVIEW_8 = GUID.of("E9632730-6E1E-43AB-B7B8-7B2C9E62E094")

# -- method positions (WebView2.h) -------------------------------------------
ENV_CREATE_CONTROLLER = 3
CTL_PUT_VISIBLE, CTL_PUT_BOUNDS, CTL_MOVE_FOCUS = 4, 6, 12
CTL_CLOSE, CTL_GET_WEBVIEW = 24, 25
WV_GET_SETTINGS, WV_NAVIGATE = 3, 5
WV_ADD_DOCUMENT_SCRIPT, WV_EXECUTE = 27, 29
WV_ADD_MESSAGE_RECEIVED, WV_BROWSER_PID = 34, 37
WV8_PUT_MUTED = 84
SET_STATUS_BAR, SET_DEV_TOOLS, SET_CONTEXT_MENUS, SET_ZOOM = 10, 12, 14, 18
ARGS_MESSAGE_AS_STRING = 5

_loader = None
_version = None


def _load():
    global _loader
    if _loader is None:
        _loader = ctypes.WinDLL(LOADER)
        _loader.GetAvailableCoreWebView2BrowserVersionString.argtypes = [
            c_wchar_p, POINTER(c_void_p)]
        _loader.GetAvailableCoreWebView2BrowserVersionString.restype = c_long
        _loader.CreateCoreWebView2EnvironmentWithOptions.argtypes = [
            c_wchar_p, c_wchar_p, c_void_p, c_void_p]
        _loader.CreateCoreWebView2EnvironmentWithOptions.restype = c_long
    return _loader


def _free(pointer) -> None:
    ctypes.windll.ole32.CoTaskMemFree(c_void_p(pointer))


def runtime_version() -> str:
    """The installed WebView2 runtime's version, or ``""`` when there is
    none (or no loader). Asked once per process."""
    global _version
    if _version is None:
        _version = ""
        try:
            if os.name == "nt" and os.path.isfile(LOADER):
                out = c_void_p()
                hr = _load().GetAvailableCoreWebView2BrowserVersionString(
                    None, byref(out))
                if hr == S_OK and out.value:
                    _version = ctypes.wstring_at(out.value)
                    _free(out.value)
        except Exception as exc:                            # noqa: BLE001
            log.info("no web runtime: %s", exc)
    return _version


def _method(pointer: int, index: int, *argtypes):
    """One method of a COM object, by its position in the interface."""
    table = ctypes.cast(pointer, POINTER(c_void_p))[0]
    address = ctypes.cast(table, POINTER(c_void_p))[index]
    function = WINFUNCTYPE(c_long, c_void_p, *argtypes)(address)
    return lambda *args: function(pointer, *args)


def _add_ref(pointer: int) -> None:
    _method(pointer, 1)()


def _release(pointer) -> None:
    if pointer:
        try:
            _method(pointer, 2)()
        except Exception:                                   # noqa: BLE001
            pass


class _Handler:
    """A COM callback object with one ``Invoke``, kept alive by its owner."""

    _QUERY = WINFUNCTYPE(c_long, c_void_p, POINTER(GUID), POINTER(c_void_p))
    _COUNT = WINFUNCTYPE(c_ulong, c_void_p)

    def __init__(self, iid: GUID, argtypes, callback) -> None:
        self._iid = iid
        self._callback = callback
        invoke_type = WINFUNCTYPE(c_long, c_void_p, *argtypes)
        self._query = self._QUERY(self._on_query)
        self._add = self._COUNT(lambda _this: 2)
        self._drop = self._COUNT(lambda _this: 1)
        self._invoke = invoke_type(self._on_invoke)

        class Table(ctypes.Structure):
            _fields_ = [("query", self._QUERY), ("add", self._COUNT),
                        ("drop", self._COUNT), ("invoke", invoke_type)]

        class Object(ctypes.Structure):
            _fields_ = [("table", POINTER(Table))]

        self._table = Table(self._query, self._add, self._drop, self._invoke)
        self._object = Object(ctypes.pointer(self._table))
        self.pointer = ctypes.addressof(self._object)

    def _on_query(self, this, riid, out):
        if riid.contents.same(IID_IUNKNOWN) or riid.contents.same(self._iid):
            out[0] = this
            return S_OK
        out[0] = None
        return E_NOINTERFACE

    def _on_invoke(self, _this, *args):
        try:
            self._callback(*args)
        except Exception as exc:                            # noqa: BLE001
            log.warning("pane callback failed: %s", exc)
        return S_OK


class WebView:
    """One page in one window. ``on_message`` receives each object the page
    posts; ``on_ready(ok)`` is called once the page has been asked to load,
    or with ``False`` when the runtime would not start."""

    def __init__(self, hwnd: int, url: str, data_folder: str,
                 on_message, on_ready, init_script: str = "",
                 muted: bool = False) -> None:
        self._hwnd = hwnd
        self._url = url
        self._init = init_script
        self._muted = muted
        self._on_message = on_message
        self._on_ready = on_ready
        self._environment = None
        self._controller = None
        self._webview = None
        self._closed = False
        self.browser_pid = 0
        self._environment_done = _Handler(
            IID_ENVIRONMENT_DONE, (c_long, c_void_p), self._got_environment)
        self._controller_done = _Handler(
            IID_CONTROLLER_DONE, (c_long, c_void_p), self._got_controller)
        self._message = _Handler(
            IID_MESSAGE_RECEIVED, (c_void_p, c_void_p), self._got_message)
        os.makedirs(data_folder, exist_ok=True)
        hr = _load().CreateCoreWebView2EnvironmentWithOptions(
            None, data_folder, None, self._environment_done.pointer)
        if hr != S_OK:
            raise OSError("the web runtime did not start (0x%08X)"
                          % (hr & 0xFFFFFFFF))

    # -- start-up, in the order the runtime answers ---------------------------
    def _fail(self, what: str, hr: int) -> None:
        log.warning("pane: %s (0x%08X)", what, hr & 0xFFFFFFFF)
        self._on_ready(False)

    def _got_environment(self, hr, environment) -> None:
        if self._closed:
            return
        if hr != S_OK or not environment:
            return self._fail("no environment", hr)
        _add_ref(environment)
        self._environment = environment
        hr = _method(environment, ENV_CREATE_CONTROLLER, wintypes.HWND,
                     c_void_p)(self._hwnd, self._controller_done.pointer)
        if hr != S_OK:
            self._fail("no controller", hr)

    def _got_controller(self, hr, controller) -> None:
        if hr != S_OK or not controller:
            return self._fail("no controller", hr)
        _add_ref(controller)
        self._controller = controller
        if self._closed:
            return self._release_all()
        webview = c_void_p()
        _method(controller, CTL_GET_WEBVIEW, POINTER(c_void_p))(byref(webview))
        self._webview = webview.value
        if not self._webview:
            return self._fail("no view", -1)
        self._settle()
        pid = c_uint32()
        _method(self._webview, WV_BROWSER_PID, POINTER(c_uint32))(byref(pid))
        self.browser_pid = pid.value
        token = c_int64()
        _method(self._webview, WV_ADD_MESSAGE_RECEIVED, c_void_p,
                POINTER(c_int64))(self._message.pointer, byref(token))
        if self._init:
            _method(self._webview, WV_ADD_DOCUMENT_SCRIPT, c_wchar_p,
                    c_void_p)(self._init, None)
        self.resize()
        self.set_visible(True)
        hr = _method(self._webview, WV_NAVIGATE, c_wchar_p)(self._url)
        self._on_ready(hr == S_OK)

    def _settle(self) -> None:
        """A page of ours, not a browser: no tools, menus, status, or zoom."""
        settings = c_void_p()
        _method(self._webview, WV_GET_SETTINGS,
                POINTER(c_void_p))(byref(settings))
        if settings.value:
            for index in (SET_STATUS_BAR, SET_DEV_TOOLS, SET_CONTEXT_MENUS,
                          SET_ZOOM):
                _method(settings.value, index, wintypes.BOOL)(False)
            _release(settings.value)
        if self._muted:
            newer = c_void_p()
            hr = _method(self._webview, 0, POINTER(GUID), POINTER(c_void_p))(
                byref(IID_WEBVIEW_8), byref(newer))
            if hr == S_OK and newer.value:
                _method(newer.value, WV8_PUT_MUTED, wintypes.BOOL)(True)
                _release(newer.value)

    def _got_message(self, _sender, args) -> None:
        if not args:
            return
        out = c_void_p()
        hr = _method(args, ARGS_MESSAGE_AS_STRING,
                     POINTER(c_void_p))(byref(out))
        if hr != S_OK or not out.value:
            return
        text = ctypes.wstring_at(out.value)
        _free(out.value)
        try:
            message = json.loads(text)
        except ValueError:
            return
        if isinstance(message, dict):
            self._on_message(message)

    # -- while it runs ---------------------------------------------------------
    def resize(self) -> None:
        """Fill the window's client area."""
        if not self._controller or self._closed:
            return
        rect = wintypes.RECT()
        ctypes.windll.user32.GetClientRect(wintypes.HWND(self._hwnd),
                                           byref(rect))
        _method(self._controller, CTL_PUT_BOUNDS, wintypes.RECT)(rect)

    def set_visible(self, on: bool) -> None:
        if self._controller and not self._closed:
            _method(self._controller, CTL_PUT_VISIBLE, wintypes.BOOL)(bool(on))

    def focus(self) -> None:
        if self._controller and not self._closed:
            _method(self._controller, CTL_MOVE_FOCUS,
                    c_int)(MOVE_FOCUS_PROGRAMMATIC)

    def run(self, script: str) -> None:
        if self._webview and not self._closed:
            _method(self._webview, WV_EXECUTE, c_wchar_p, c_void_p)(
                script, None)

    # -- the end ------------------------------------------------------------
    def close(self) -> None:
        """Close the page and let go of the runtime. Its processes end once
        nothing holds them, which this is the last of."""
        if self._closed:
            return
        self._closed = True
        if self._controller:
            try:
                _method(self._controller, CTL_CLOSE)()
            except Exception as exc:                        # noqa: BLE001
                log.warning("pane: close failed: %s", exc)
        self._release_all()

    def _release_all(self) -> None:
        for name in ("_webview", "_controller", "_environment"):
            pointer = getattr(self, name)
            setattr(self, name, None)
            _release(pointer)
