r"""EXPLORE surface. What the shipped SDK source imports from outside itself,
derived.

``explorer.spec`` does not analyze ``srcsdk``: the SDK rides beside the
executable as *source*, so PyInstaller never follows its imports, and
**everything it needs from outside itself has to be named as a hidden
import**. That list is derived from the shipped source with ``ast`` rather
than remembered, so a new import in the SDK cannot silently fail at the moment
a person presses a button.

Why this is a module and not eight lines in the spec
----------------------------------------------------
A ``.spec`` is executed by PyInstaller with its own globals; nothing can
import it, so nothing could test it, and the derivation is exactly the kind of
rule that is wrong in a way no reader notices. **It was.** Measured
2026-09-07 by lane 10A-3's Lane A gate driving the packaged product:

    Traceback (most recent call last):
      …
      File "srcexplorer\adapter\tasks_domains.py", line 43, in <module>
      File "…\srcsdk\tools\vehicleauthorpanel.py", line 54, in <module>
        from tkinter import filedialog, ttk
    ImportError: cannot import name 'filedialog' from 'tkinter'

The old walk recorded ``node.module`` for an ``ImportFrom`` and nothing else,
so ``from tkinter import filedialog`` contributed ``tkinter`` and lost
``tkinter.filedialog``. ``tkinter.ttk`` survived only because another module
happens to write ``import tkinter.ttk``. The packaged product could open a
game, a container and an asset, and **raised on the project document** — one
of the four PUBLIC tasks — because a stdlib submodule was not in the archive.
That is brief §113's *"a previously supported public workflow becomes
impossible"*, found by the gate the same day the gate existed.

The rule this module implements
-------------------------------
``from X import a, b`` names **three** candidates — ``X``, ``X.a`` and
``X.b`` — and the caller keeps the ones that resolve to real modules in the
freeze interpreter. ``from typing import Any`` therefore contributes
``typing`` and drops ``typing.Any`` with a reason, and ``from tkinter import
filedialog`` contributes both. Over-naming is safe (a name that is not a
module is dropped by ``find_spec``); under-naming is the defect above.

Stdlib-only, no PyInstaller import, no Qt: it is read by the spec and by
``srcexplorer/tests/test_packaging.py``.
"""
from __future__ import annotations

import ast
import importlib.util
import io
import os


def candidates(source: str, filename: str = "<source>") -> set[str]:
    """Every module name this source could be importing.

    ``import a.b`` → ``{"a.b"}``. ``from a.b import c, d`` → ``{"a.b",
    "a.b.c", "a.b.d"}``. A relative import (``from . import x``) names
    nothing here: the SDK's own modules ride as source and are excluded by
    the caller anyway.
    """
    names: set[str] = set()
    tree = ast.parse(source, filename=filename)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module:
                continue
            names.add(node.module)
            for alias in node.names:
                if alias.name == "*":
                    continue
                names.add("%s.%s" % (node.module, alias.name))
    return names


def candidates_in(paths) -> set[str]:
    """:func:`candidates` over every readable ``.py`` in *paths*."""
    names: set[str] = set()
    for path in paths:
        if not str(path).endswith(".py"):
            continue
        try:
            with io.open(path, encoding="utf-8") as fh:
                names |= candidates(fh.read(), os.fspath(path))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
    return names


def resolvable(names, not_bundled=None):
    """``(kept, dropped)`` — the names that are modules here, and why not.

    *dropped* is ``[(name, reason)]`` and goes into the freeze's own report,
    because a list of what a build refused to carry is the only way a reader
    can tell an exclusion from an oversight.
    """
    not_bundled = dict(not_bundled or {})
    kept, dropped = [], []
    for name in sorted(names):
        top = name.split(".")[0]
        if top in not_bundled:
            dropped.append((name, not_bundled[top]))
            continue
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, AttributeError, ValueError):
            found = False
        except Exception:                                      # noqa: BLE001
            # A package whose ``__init__`` raises on import is not a module
            # this build can carry, and it is not a reason to stop freezing.
            found = False
        if found:
            kept.append(name)
        else:
            dropped.append((name, "not a module in the freeze interpreter"))
    return kept, dropped
