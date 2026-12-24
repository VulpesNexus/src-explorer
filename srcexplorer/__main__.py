"""EXPLORE surface. ``python -m srcexplorer`` — the way this product is
started.

The proof of concept had a launcher script (``tools/run_poc.py``) that picked
an interpreter, applied an isolated environment, and started a child process.
None of that is the product's job:

* **the interpreter** is whichever one has PySide6, and a person who starts
  the wrong one gets the sentence below rather than a bare
  ``ModuleNotFoundError``;
* **the isolation** is a harness property, not a product property (register
  RC-B5). It is applied only when ``SRC_EXPLORER_ISOLATED`` is set or the
  process is running tests — :mod:`srcexplorer.adapter.bootstrap` decides,
  and it decides once;
* **the child process** existed so a capture tool could find a pid. This
  module is the process.

Everything on the command line is passed through to
:func:`srcexplorer.app.main.main`, including ``--self-test``, which builds the
window offscreen, never shows it, and exits 0.
"""
from __future__ import annotations

import sys

#: Said when this checkout carries the adapter and the theme but not yet the
#: window. A sentence, not a traceback: the shell lands in stages and a person
#: running an unfinished checkout should be told which stage is missing.
NO_APP = ("SRC Explorer's application shell (srcexplorer.app) is not in this "
          "build. The adapter and the design system are here; the window is "
          "not. Nothing was started.")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        from .app import main as app_main
    except ImportError as exc:
        print("%s\n(%s)" % (NO_APP, exc), file=sys.stderr)
        return 2
    return int(app_main.main(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
