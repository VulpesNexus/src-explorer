"""EXPLORE surface. Diagnostics for a frozen Windows GUI process without
allocating a console.

PyInstaller's windowed bootloader leaves Python streams unset. Preserve an
explicitly inherited pipe or file for CLI automation; ordinary launches use
one private application-state log. No console is attached, created, or hidden.
"""
from __future__ import annotations

import os
import sys

_qt_handler = None


def _inherited_stream(identifier):
    """Duplicate a redirected Windows standard handle; never attach a console."""
    import ctypes
    import msvcrt
    from ctypes import wintypes as W

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetStdHandle.argtypes = [W.DWORD]
    kernel.GetStdHandle.restype = W.HANDLE
    kernel.GetFileType.argtypes = [W.HANDLE]
    kernel.GetFileType.restype = W.DWORD
    kernel.GetCurrentProcess.restype = W.HANDLE
    kernel.DuplicateHandle.argtypes = [W.HANDLE, W.HANDLE, W.HANDLE,
                                      ctypes.POINTER(W.HANDLE), W.DWORD,
                                      W.BOOL, W.DWORD]
    kernel.DuplicateHandle.restype = W.BOOL
    kernel.CloseHandle.argtypes = [W.HANDLE]
    original = kernel.GetStdHandle(identifier & 0xffffffff)
    if not original or original == W.HANDLE(-1).value:
        return None
    # FILE_TYPE_DISK / PIPE. Character handles include an inherited console.
    if kernel.GetFileType(original) not in (1, 3):
        return None
    duplicate = W.HANDLE()
    process = kernel.GetCurrentProcess()
    if not kernel.DuplicateHandle(process, original, process,
                                  ctypes.byref(duplicate), 0, False, 2):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(int(duplicate.value), os.O_WRONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(duplicate)
        raise
    try:
        return os.fdopen(fd, 'w', encoding='utf-8', errors='backslashreplace',
                         buffering=1)
    except BaseException:
        os.close(fd)
        raise


def prepare():
    """Keep subprocess output/exit reporting and normal-launch diagnostics."""
    if sys.platform != 'win32':
        return
    missing = [name for name in ('stdout', 'stderr')
               if getattr(sys, name) is None]
    if not missing:
        return
    log = None
    for name, identifier in (('stdout', -11), ('stderr', -12)):
        if name not in missing:
            continue
        stream = _inherited_stream(identifier)
        if stream is None:
            if log is None:
                from datetime import datetime, timezone
                from ..testing.isolated_env import state_root
                directory = os.path.join(state_root(), 'logs')
                os.makedirs(directory, exist_ok=True)
                stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
                log = open(os.path.join(directory, 'launch-%s-%d.log' %
                                       (stamp, os.getpid())), 'x',
                           encoding='utf-8', errors='backslashreplace', buffering=1)
            stream = log
        setattr(sys, name, stream)
        if getattr(sys, '__%s__' % name) is None:
            setattr(sys, '__%s__' % name, stream)
    if log is not None:
        # Qt's C stderr is not Python's restored stream. Preserve Qt messages
        # in the same log instead of making a console to display them.
        from PySide6.QtCore import qInstallMessageHandler
        from datetime import datetime, timezone
        target = sys.stderr
        def handler(kind, context, message):
            stamp = datetime.now(timezone.utc).isoformat()
            target.write('%s Qt %s: %s\n' % (stamp, kind.name, message))
            target.flush()
        global _qt_handler
        _qt_handler = handler
        qInstallMessageHandler(handler)
