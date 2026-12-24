"""EXPLORE surface. What this run keeps somewhere for a while, and what a run
that ended early left there (2026-12-24).

A run has one folder in Temp. In it are the movies and the sounds it plays,
and a list of the export folders that are not finished. One file of it stays
open while the program runs, and Windows removes no open file: where that file
can be removed the run is over, whether its window was closed, or it was ended
from outside. What it left is then removed with it, and what another window of
the program is using is never touched.

Before this a movie stayed in Temp whenever its player still held it at the
end, and an export that was closed halfway stayed under its own name with 80 of
its 348 files.
"""
from __future__ import annotations

import atexit
import contextlib
import json
import os
import tempfile
import threading
import time

from . import bootstrap

PREFIX = "src-run-"
RUNNING, LIST = "running", "unfinished.json"
#: What the name of an export folder ends in until it is whole.
UNFINISHED = " (unfinished)"
#: What versions before this one left loose in Temp, and how old it has to be:
#: one of them may be running.
STRAYS, STRAY_AGE = ("src-video-", "srcexplorernext-"), 86400.0

_LOCK = threading.RLock()
_room = ""
_held = None
_folders: set[str] = set()


def _base() -> str:
    env = bootstrap.environment()
    return os.path.join(env.state, "temp") if env.isolated \
        else tempfile.gettempdir()


def room() -> str:
    """This run's own folder in Temp."""
    global _room, _held
    with _LOCK:
        if not _room:
            os.makedirs(_base(), exist_ok=True)
            _room = tempfile.mkdtemp(prefix=PREFIX, dir=_base())
            _held = open(os.path.join(_room, RUNNING), "w")  # noqa: SIM115
        return _room


def remove(folder: str) -> bool:
    """Remove a folder this program made, and what is in it. A link in it is
    not followed and stays, and so does the folder then."""
    for at, folders, names in os.walk(folder, topdown=False):
        for name in names:
            with contextlib.suppress(OSError):
                os.remove(os.path.join(at, name))
        for name in folders:
            path = os.path.join(at, name)
            if not (os.path.islink(path) or os.path.isjunction(path)):
                with contextlib.suppress(OSError):
                    os.rmdir(path)
    with contextlib.suppress(OSError):
        os.rmdir(folder)
    return not os.path.lexists(folder)


def _list() -> None:
    with open(os.path.join(room(), LIST), "w", encoding="utf-8") as fh:
        json.dump(sorted(_folders), fh)


@contextlib.contextmanager
def unfinished(folder: str):
    """Around an export that writes ``folder``: whatever ends it before it is
    whole, a fault, *Stop*, or the end of the program, takes the folder back,
    the last of these at the next start."""
    folder = os.path.abspath(folder)
    with _LOCK:
        _folders.add(folder)
        _list()
    try:
        yield
    except BaseException:
        remove(folder)
        raise
    finally:
        with _LOCK:
            if not os.path.lexists(folder):
                _folders.discard(folder)
                _list()


def _clear_room(path: str) -> None:
    running = os.path.join(path, RUNNING)
    try:
        os.remove(running)
    except FileNotFoundError:
        if time.time() - os.path.getmtime(path) < 60.0:
            return                              # it is being made right now
    except OSError:
        return                                  # that run is still going
    try:
        with open(os.path.join(path, LIST), encoding="utf-8") as fh:
            folders = json.load(fh)
    except (OSError, ValueError):
        folders = []
    left = [folder for folder in folders if os.path.isdir(folder)
            and not remove(folder)]
    if left:            # a drive that is away, for one: the next start again
        with open(os.path.join(path, LIST), "w", encoding="utf-8") as fh:
            json.dump(left, fh)
        return
    remove(path)


def clear() -> None:
    """Remove what runs that are over left. For a worker, at the start."""
    base = _base()
    with contextlib.suppress(OSError):
        for name in os.listdir(base):
            path = os.path.join(base, name)
            with contextlib.suppress(OSError):
                if name.startswith(PREFIX) and path != _room \
                        and os.path.isdir(path):
                    _clear_room(path)
                elif name.startswith(STRAYS) and os.path.isfile(path) and \
                        time.time() - os.path.getmtime(path) > STRAY_AGE:
                    os.remove(path)


def close(wait: float = 0.0) -> None:
    """The run is over: its folder goes, or at the next start if something
    holds a file of it longer than ``wait`` seconds."""
    global _room, _held
    with _LOCK:
        if not _room:
            return
        end = time.monotonic() + wait
        names = [n for n in os.listdir(_room) if n not in (RUNNING, LIST)]
        while names:
            for name in names[:]:
                with contextlib.suppress(OSError):
                    os.remove(os.path.join(_room, name))
                    names.remove(name)
            if time.monotonic() >= end:
                break
            time.sleep(0.05)
        if names or any(os.path.isdir(folder) for folder in _folders):
            return
        _held.close()
        remove(_room)
        _room, _held = "", None


atexit.register(close)

__all__ = ["UNFINISHED", "clear", "close", "remove", "room", "unfinished"]
