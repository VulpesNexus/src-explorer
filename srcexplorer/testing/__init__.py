"""EXPLORE surface. The harness this package's tests and captures run under.

Three modules, all of them the proof of concept's ``tools/`` helpers rewritten
for a tree where the SDK is the checkout rather than a vendored copy:

* :mod:`~srcexplorer.testing.isolated_env` — the redirected ``APPDATA``,
  ``LOCALAPPDATA``, ``TEMP`` and bytecode roots, so a test run leaves the
  person's real configuration and this tree byte-identical;
* :mod:`~srcexplorer.testing.resources` — free RAM, so a timing says what the
  machine was doing when it was taken;
* :mod:`~srcexplorer.testing.profile_startup` — where the time before the
  first window goes, timed inside the process that pays for it rather than
  attributed by subtraction.

It ships with the package rather than beside it because
:mod:`srcexplorer.adapter.bootstrap` imports it by name. The proof of concept
loaded ``tools/isolated_env.py`` by path, through ``importlib``, because
``tools`` was not a package; there is nothing to load by path here.
"""

__all__ = ["isolated_env", "profile_startup", "resources"]
