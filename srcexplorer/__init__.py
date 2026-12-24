"""EXPLORE surface. SRC Explorer — the Qt application shell, a sibling package
of ``srcsdk``.

**What this is.** The graphical product. It draws windows, it does not read
game files: every fact it shows, every refusal it prints, and every word it
puts on screen comes from the checkout's ``srcsdk``, reached through exactly
one door.

**That door is** :mod:`srcexplorer.adapter`. Nothing outside that sub-package
imports ``srcsdk``, and nothing inside it imports Qt. The rule is not
decoration: ``srcsdk`` is stdlib-only by contract (``SDK_SPEC.md`` §1) and
``tools/sdkaudit.py`` enforces the ownership, so a PySide6 shell has to be a
sibling that consumes the SDK rather than a layer inside it. The adapter is
where that consumption is written down, once.

**The sub-packages**

* ``adapter`` — the SDK-facing half: sessions, tasks, values, and the one
  vocabulary that turns a backend word into a word a person reads.
* ``app`` — the window: documents, navigation, widgets, view models.
* ``view3d`` — the viewport, which consumes an SDK scene rather than
  re-deriving one.
* ``theme`` — the design system as data: tokens, a contrast self-check, a
  stylesheet, the icon family.
* ``testing`` — the isolated runtime the tests and captures run under.
* ``tests`` — this package's own tests.

**Where the SDK comes from.** The checkout this package sits in, not a
vendored copy: ``adapter.bootstrap`` makes the directory holding ``srcsdk/``
importable and nothing else. There is no ``baseline/`` here and nothing
climbs out of the reconciliation root.

**The name.** The product is ``srcsdk.core.version.EXPLORER_NAME``. The word
this shell was prototyped under does not ship.
"""

#: The shell's own version is the product's; there is one version, and
#: ``srcsdk.core.version`` owns it. Read lazily so importing this package
#: costs nothing and does not decide where the SDK is — that is
#: ``adapter.bootstrap``'s job, and it has to run first.
__all__ = ["version", "name"]


def version() -> str:
    """``EXPLORER_VERSION`` — the product's version, from the SDK."""
    from .adapter import bootstrap
    bootstrap.ensure()
    from srcsdk.core import version as version_mod
    return version_mod.EXPLORER_VERSION


def name() -> str:
    """``EXPLORER_NAME`` — the product's name, from the SDK."""
    from .adapter import bootstrap
    bootstrap.ensure()
    from srcsdk.core import version as version_mod
    return version_mod.EXPLORER_NAME
