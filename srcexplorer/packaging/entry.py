"""EXPLORE surface. The frozen executable's entry point.

PyInstaller analyzes a *script*, and a module inside a package is not one:
``srcexplorer/app/main.py`` uses relative imports, which raise when the file
is run as ``__main__``. So the analyzed script is this file, it does the
absolute import the frozen bundle can satisfy, and it delegates immediately.

Only the frozen process stream setup precedes delegation. Every application
decision about starting — the platform, the theme, ``--self-test``, ``--script`` — is :mod:`srcexplorer.app.main`'s, and a
second copy of any of them would be a second product.
"""
from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    """Run the application. The exit code is ``app.main``'s, unchanged."""
    from srcexplorer.app.stdio import prepare
    prepare()
    from srcexplorer.app import main as app_main
    return int(app_main.main(argv) or 0)


if __name__ == "__main__":
    sys.exit(main())
