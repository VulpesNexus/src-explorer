"""EXPLORE surface. What imports what, read from the source: the boundary
between the surfaces, and the part of the SDK an exploring build needs.

Two readers, one graph:

* ``tests/test_surface_boundary.py`` asks for :func:`crossings`, the imports
  that lead from an explore module to an author module;
* the packager asks for :func:`sdk`, every SDK module the explore modules
  reach, which is all of the SDK an exploring build carries.

**Every import counts, wherever it stands.** An import inside a function is
still one a person's click can reach, and a build that left the module out
would fail at that click, so nothing here distinguishes lazy from eager except
to say which line it is on. Importing ``a.b.c`` runs ``a`` and ``a.b`` first,
so a package counts with its modules. A module named by a string is followed
only where the string is a literal handed to ``import_module``.

    python -m srcexplorer.packaging.closure            # the SDK closure
    python -m srcexplorer.packaging.closure --why srcsdk.dist.bpatch

Stdlib-only, no Qt, and nothing it reads is imported.
"""
from __future__ import annotations

import ast
import os
from collections import deque
from typing import Iterable, NamedTuple

from .. import surface

#: ``Software/``: the folder that holds the packages below.
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
SHELL = "srcexplorer"
#: The packages that ride beside the shell as source
#: (``srcsdk.tools.explorerpackage.SOURCE_PACKAGES``).
SDK_PACKAGES = ("srcsdk", "semantics", "retail")
SKIPPED = ("tests", "__pycache__")

#: SDK modules an exploring build leaves out although a module it carries
#: imports them: each is imported inside one function, and that function is an
#: authoring route's, or answers without it. The boundary test holds that no
#: import of one is at a module's top; the explore walk
#: (``tests/test_surface_explore.py``) refuses them all and visits everything.
LEFT_OUT = {
    "srcsdk.core.verbs": "what can be written back; "
        "``openasset.capability_line`` is asked by the author backend, and "
        "``knowledge.explain`` adds its rows only when it is there",
    "srcsdk.model.carbuild": "builds a car; "
        "``vehicletagauthor.BodySkin.from_positions`` is a writer's",
    "srcsdk.model.collisionbuild": "builds a track's collision tree, after "
        "RenderWare's own builder; only "
        "``pswrelayout.UnitPlan.replace_collision`` asks for it",
    "srcsdk.model.dsfontimport": "a DS font's way back in "
        "(``fontexport.convert`` with an ARM9)",
    "srcsdk.model.experiment": "emulator experiments planned by "
        "``knowledge.registration`` and ``knowledge.capacities``",
    "srcsdk.model.fontimport": "a font's way back in "
        "(``fontexport.convert`` with an ARM9)",
    "srcsdk.tools.blenderpackage": "packages the Blender add-on; "
        "``core.version`` states no add-on where it is absent",
}


class Import(NamedTuple):
    """One import statement's target, and the line it is on."""

    module: str
    line: int
    lazy: bool


def sources(root: str = ROOT, packages: Iterable[str] = (
        SHELL, *SDK_PACKAGES)) -> dict[str, str]:
    """``{module: path}`` for every ``.py`` under ``packages``."""
    found: dict[str, str] = {}
    for package in packages:
        for folder, folders, names in os.walk(os.path.join(root, package)):
            folders[:] = sorted(f for f in folders if f not in SKIPPED)
            for name in sorted(names):
                if name.endswith(".py"):
                    path = os.path.join(folder, name)
                    module = os.path.relpath(path, root)[:-3].replace(
                        os.sep, ".")
                    if module.endswith(".__init__"):
                        module = module[:-len(".__init__")]
                    found[module] = path
    return found


def imports(module: str, path: str, known: dict[str, str]) -> list[Import]:
    """Every module of ``known`` that ``module`` imports."""
    with open(path, encoding="utf-8-sig") as handle:
        tree = ast.parse(handle.read(), filename=path)
    package = module if os.path.basename(path) == "__init__.py" \
        else module.rpartition(".")[0]
    lazy: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.Lambda)):
            lazy.update(id(inner) for inner in ast.walk(node))
    out: list[Import] = []

    def add(name: str, node) -> None:
        """``name`` if it is a module here, else the package it is a name
        of; nothing for a name outside ``known``."""
        while name and name not in known:
            name = name.rpartition(".")[0]
        if name and name != module:
            out.append(Import(name, node.lineno, id(node) in lazy))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add(alias.name, node)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".")
                parts = parts[:len(parts) - node.level + 1]
                base = ".".join(parts + ([node.module] if node.module
                                         else []))
            for alias in node.names:
                add("%s.%s" % (base, alias.name), node)
        elif isinstance(node, ast.Call) and node.args \
                and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str) \
                and getattr(node.func, "attr", getattr(
                    node.func, "id", "")) == "import_module":
            add(node.args[0].value, node)
    return out


def graph(root: str = ROOT) -> dict[str, list[Import]]:
    """``{module: its imports}`` over the shell and the SDK beside it."""
    known = sources(root)
    return {module: imports(module, path, known)
            for module, path in known.items()}


def crossings(edges: dict[str, list[Import]] | None = None
              ) -> list[tuple[str, int, str]]:
    """``(explore module, line, author module)`` for every import that
    crosses. Empty is the rule."""
    edges = graph() if edges is None else edges
    return sorted(
        (module, found.line, found.module)
        for module in edges
        if surface.MODULES.get(module) == surface.EXPLORE
        for found in edges[module]
        if surface.MODULES.get(found.module) == surface.AUTHOR)


def reached(starts: Iterable[str], edges: dict[str, list[Import]],
            without: Iterable[str] = ()) -> dict[str, str]:
    """``{module: what first led to it}`` from ``starts``, packages of a
    module included and the modules of ``without`` neither named nor
    followed."""
    came: dict[str, str] = {}
    queue: deque[str] = deque()

    def visit(module: str, by: str) -> None:
        parts = module.split(".")
        for size in range(1, len(parts) + 1):
            name = ".".join(parts[:size])
            if name in without:
                return
            if name in edges and name not in came:
                came[name] = by
                queue.append(name)

    for start in starts:
        visit(start, "")
    while queue:
        module = queue.popleft()
        for found in edges[module]:
            visit(found.module, module)
    return came


def explore(edges: dict[str, list[Import]] | None = None) -> dict[str, str]:
    """Everything an exploring build runs: its modules and what they reach."""
    edges = graph() if edges is None else edges
    return reached(surface.modules(surface.EXPLORE), edges, LEFT_OUT)


def sdk(edges: dict[str, list[Import]] | None = None) -> tuple[str, ...]:
    """The SDK modules an exploring build has to carry, sorted."""
    return tuple(sorted(m for m in explore(edges)
                        if m.split(".")[0] in SDK_PACKAGES))


def why(module: str, edges: dict[str, list[Import]] | None = None
        ) -> list[str]:
    """The shortest way from the shell to ``module``, or ``[]``."""
    came = explore(edges)
    chain = []
    while module:
        if module not in came:
            return []
        chain.append(module)
        module = came[module]
    return chain[::-1]


def main(argv=None) -> int:
    import argparse                                            # noqa: PLC0415
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--why", metavar="MODULE", action="append",
                        default=[], help="how the explore modules reach it")
    args = parser.parse_args(argv)
    edges = graph()
    crossed = crossings(edges)
    for module, line, target in crossed:
        print("CROSSES %s:%d -> %s" % (module, line, target))
    for module in args.why:
        print(" -> ".join(why(module, edges)) or "%s is not reached" % module)
    if not args.why:
        names = sdk(edges)
        print("\n".join(names))
        whole = [m for m in edges if m.split(".")[0] in SDK_PACKAGES]
        print("%d of %d SDK modules" % (len(names), len(whole)))
    return 1 if crossed else 0


if __name__ == "__main__":
    raise SystemExit(main())
