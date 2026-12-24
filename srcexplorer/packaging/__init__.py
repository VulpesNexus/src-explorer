r"""EXPLORE surface. How this product is frozen, in the tree it is frozen from.

Register row **RC-P4**. The two lines each held half of one product: the
Grand Exhaustion tree shipped a zip of the SDK source plus a launcher that
needs the user's own Python (``srcsdk.tools.explorerpackage``), and Explorer
Next shipped a PyInstaller onedir that needs nothing installed but had no
manifest, no per-file digest, no ``--check`` and no release fence. Brief §36
decides the shape (no external runtime) and the Grand Exhaustion side decides
the discipline (every shipped file named), so the recipe lives here, next to
the shell it freezes, and ``srcsdk.tools.rcbuild`` gathers what it produces.

What this sub-package is
------------------------
* :mod:`srcexplorer.packaging.entry` — the frozen entry point, one function.
* ``explorer.spec`` — the PyInstaller spec: what is analyzed, what rides as
  data, and which Qt files are dropped with the reason written down.
* :mod:`srcexplorer.packaging.build` — the command::

      python -m srcexplorer.packaging.build --out DIR

* ``licenses/`` — the third-party texts this package is obliged to carry,
  copied verbatim from where they were published. ``srcsdk.tools.rcbuild``
  gathers them into a release's ``LICENSES/``; nothing here rewrites one.

What it deliberately is not
---------------------------
It is **not** a second owner of *what the SDK ships*. The source that rides
beside the executable is :func:`srcsdk.tools.explorerpackage.sdk_sources`, the
same walk the zip used, so a file that stops shipping stops shipping in both.

It is not a release either. A frozen directory has no manifest, no digest and
no license folder; those belong to the release ``rcbuild`` assembles, and this
produces the one component it points at.
"""
