"""
srcsdk.core.reachability — which user surface consumes a given SDK module.

**The measurement `core.verbs` was missing, and the reason it could not see its
own blind spot.** `verbs.ledger()` iterates `codecs.base._REGISTRY`, so every
row it can produce is a `(codec, verb)` pair. A subsystem with no codec --
`model.ladder`, `model.parity`, `model.maturity`, `core.symbols` — cannot
appear in that ledger *at all*, not even as `SDK_ONLY`, which is the state that
exists to be actionable. The 2026-08-06 stabilization audit measured **21 of 132
modules** in `core`/`model`/`knowledge` reaching no Explorer surface, and none
of them was reportable by the instrument built to report exactly that.

So this module owns one fact and only one:

    module name  ->  the user-facing surfaces that can reach it

Derived, never declared
-----------------------
A hand-written table of "which panel reads which module" is wrong within a
sprint and wrong in the flattering direction — the argument `verbs.project_
verbs()` already makes about panel introspection. This walks the **import
graph** from the Explorer's entry points instead, so a module becomes reachable
by *being imported*, and a panel that drops an import turns this red by itself.

What it can and cannot see
--------------------------
It over-reports: a panel may import a module and never call it, so a module
reported reachable is a **floor** on the gap, not a proof of use. It under-
reports a module loaded by string name; none in this repository is. Both
directions are stated because a reachability number nobody can bound is a
number nobody should quote.

**And the first implementation of this walk was wrong in a way worth pinning.**
It resolved a relative import inside a package's `__init__.py` against the
package's *parent*, so everything reached through `srcsdk/knowledge/__init__.py`
looked unreachable and it reported 35 gaps instead of 21 — including the whole
knowledge-source layer, which is reachable and correct. For a package
`__init__`, **the package is the module's own name**, not its parent's.
`test_reachability` pins that case directly.

Stdlib-only, `ast` only — nothing here imports the code it measures, so it
works headless and cannot be broken by a GUI import failing.
"""
import ast
import collections
import os

#: Where a user actually is. Everything reachable from one of these is
#: reachable by a person; everything else is reachable by running Python.
#:
#: Derived, not listed: any `srcsdk/tools/*panel.py` is a panel by naming
#: convention, plus the three named surfaces that are not called `*panel`. A
#: new panel joins this set by existing.
SURFACE_SUFFIX = "panel"
EXTRA_SURFACES = ("srcsdk.tools.explorer_gui",
                  "srcsdk.tools.imagepanel",
                  "srcsdk.tools.audiopanel",
                  "srcsdk.tools.videopanel",
                  "srcsdk.tools.viewport",
                  "srcsdk.tools.hexview",
                  "srcsdk.tools.dialogs",
                  "semantics.explorer.panel")

#: The populations this module reports on. `codecs` is deliberately absent:
#: `core.verbs` already covers every codec, per verb, and duplicating it here
#: would give one fact two owners.
POPULATION = ("srcsdk.core.", "srcsdk.model.", "srcsdk.knowledge.")

_CACHE = {}
#: `{root: {surface: modules it reaches}}`. Derived from `_CACHE`, so `forget()`
#: must clear both or a stale inversion outlives the graph it inverted.
_REACH_CACHE = {}


def _software_root(start=None):
    """The directory holding `srcsdk/`, or None."""
    p = os.path.abspath(start or os.path.dirname(__file__))
    for _ in range(8):
        if os.path.isdir(os.path.join(p, "srcsdk")):
            return p
        p = os.path.dirname(p)
    return None


def _modules(root):
    """`{dotted name: (path, is_package_init)}` for the whole tree."""
    out = {}
    for top in ("srcsdk", "semantics"):
        base = os.path.join(root, top)
        if not os.path.isdir(base):
            continue
        for dp, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs
                       if d not in ("__pycache__", "fixtures", "_blender_tmp")]
            for f in files:
                if not f.endswith(".py"):
                    continue
                rel = os.path.relpath(os.path.join(dp, f), root)
                name = rel.replace(os.sep, ".")[:-3]
                is_init = name.endswith(".__init__")
                if is_init:
                    name = name[:-9]
                out[name] = (os.path.join(dp, f), is_init)
    return out


#: Packages that are a **user surface**, i.e. Layer 4 in `tools/layeraudit.py`'s
#: model. An edge *into* one of these from a lower layer is not consumption.
_SURFACE_PACKAGES = ("srcsdk.tools.", "semantics.explorer.")


def _is_surface_edge(src, dst):
    """Is `src -> dst` an *introspection* edge rather than a consumption one?

    **The walk followed a back-edge and reported a lie on its first run.**
    `core.verbs._app_verbs` imports `tools.explorer_gui` in order to *look at*
    it — an argued exception to the layer rule, because measuring GUI exposure
    by introspection is the whole reason that ledger can say `sdk-only` at all.
    But an import that exists to measure a surface is not a surface consuming
    the importer, and following it closes a cycle: the moment `capabilitypanel`
    imported `model.ladder`, every panel in the tree "reached" it through
    `formatspanel -> verbs -> explorer_gui -> capabilitypanel -> ladder`, and
    `consumers()` claimed the Formats tab renders the capability ladder. It
    does not.

    `tools/layeraudit.py` already states the rule this restores: **Layer 4 may
    consume Layer 3 and nothing below it.** So an edge from `core`, `model` or
    `knowledge` *into* `tools` is dropped. The reverse — a panel importing a
    model — is exactly what this instrument is here to count, and is kept.

    Dropping it cannot hide a real gap: it only ever *removes* reachability,
    so a module reported unreachable stays unreachable, and one reported
    reachable now has a genuine panel importing it.
    """
    if not dst.startswith(_SURFACE_PACKAGES):
        return False
    return not src.startswith(_SURFACE_PACKAGES)


def _imports_of(name, mods):
    """Modules in this tree that `name` imports, however it spells it."""
    path, is_init = mods[name]
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            tree = ast.parse(fh.read())
    except (OSError, SyntaxError):
        return set()
    # **For a package `__init__`, the package IS this module's name.** Getting
    # this wrong is the documented failure in the header: it silently detaches
    # every module a package re-exports.
    pkg = name if is_init else name.rsplit(".", 1)[0]
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                out.add(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = pkg.split(".")
                head = (parts[: len(parts) - (node.level - 1)]
                        if node.level > 1 else parts)
                target = ".".join(head + ([node.module] if node.module else []))
            else:
                target = node.module or ""
            out.add(target)
            # `from .x import y` may name a module or a symbol; keeping both
            # and filtering against the tree resolves it without importing.
            for a in node.names:
                out.add(target + "." + a.name)
    return {m for m in out
            if m in mods and not _is_surface_edge(name, m)}


def graph(root=None):
    """`{module: {modules it imports}}` over the whole tree. Cached."""
    root = root or _software_root()
    if root is None:
        return {}
    if root in _CACHE:
        return _CACHE[root]
    mods = _modules(root)
    g = dict((m, _imports_of(m, mods)) for m in mods)
    _CACHE[root] = (g, mods)
    return _CACHE[root]


def forget():
    """Drop the cached walk, so an edit is picked up."""
    _CACHE.clear()
    _REACH_CACHE.clear()


def surfaces(root=None):
    """Every user-facing entry point, by name."""
    cached = graph(root)
    if not cached:
        return []
    _g, mods = cached
    out = {m for m in mods
           if m.startswith("srcsdk.tools.") and m.endswith(SURFACE_SUFFIX)}
    out |= {m for m in EXTRA_SURFACES if m in mods}
    return sorted(out)


def reached(root=None):
    """Every module reachable from any surface, transitively."""
    cached = graph(root)
    if not cached:
        return set()
    g, _mods = cached
    seen, stack = set(), list(surfaces(root))
    while stack:
        m = stack.pop()
        if m in seen:
            continue
        seen.add(m)
        stack.extend(g.get(m, ()))
    return seen


def _reach_by_surface(root=None):
    """`{surface: set of modules it reaches}`, computed once per graph.

    **The answer was already being computed; it was being thrown away.** Each
    `consumers()` call walked the graph afresh from every surface, so asking
    about 544 modules — which is what one Capability page does — ran ~14,000
    traversals of the same 493-node graph to produce a table whose rows are all
    slices of one relation. Inverting it once is the same measurement: a module
    appears under a surface here exactly when the old walk would have found it.
    """
    cached = graph(root)
    if not cached:
        return {}
    key = _software_root() if root is None else root
    hit = _REACH_CACHE.get(key)
    if hit is not None:
        return hit
    g, _mods = cached
    out = {}
    for s in surfaces(root):
        seen, stack = set(), [s]
        while stack:
            m = stack.pop()
            if m in seen:
                continue
            seen.add(m)
            stack.extend(g.get(m, ()))
        out[s] = seen
    _REACH_CACHE[key] = out
    return out


def consumers(module, root=None):
    """Which surfaces reach `module`, by name. `[]` means no user can.

    Answers the ledger's fourth question — *which user surface consumes it?* --
    per surface rather than as a boolean, because *"the Provenance tab"* is
    actionable and *"yes"* is not.
    """
    per = _reach_by_surface(root)
    return [s for s in sorted(per) if module in per[s]]


def population(root=None):
    """The modules this instrument reports on, sorted."""
    cached = graph(root)
    if not cached:
        return []
    _g, mods = cached
    return sorted(m for m, (_p, is_init) in mods.items()
                  if m.startswith(POPULATION) and not is_init
                  and ".tests" not in m)


def unreached(root=None):
    """Modules in the population that **no** user surface can reach."""
    hit = reached(root)
    return [m for m in population(root) if m not in hit]


def report(root=None):
    """`{'surfaces': n, 'reached': n, 'population': n, 'unreached': [...]}`."""
    un = unreached(root)
    return {"surfaces": len(surfaces(root)),
            "reached": len(reached(root)),
            "population": len(population(root)),
            "unreached": un}
