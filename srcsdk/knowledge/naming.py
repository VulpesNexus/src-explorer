"""
srcsdk.knowledge.naming — one spelling of a function name, across every store.

This module exists because of a measurement. The stores do not agree on how a
method is spelled:

    ELF symbol table    Impact__5CGameFv          (mangled)
    DWARF `function`    Impact                    (unqualified — the compiler
                                                   recorded the name only)
    knowledge graph     CGame::Impact             (qualified)

So `function:Impact` would resolve in DWARF and nowhere else, and a workbench
built on it would silently fail to cross-link the majority of the engine.

The fix is to pick one spelling and normalize into it. **Qualified wins**, for
two reasons: it is the only one of the three that is unambiguous (`Impact` is a
method of several classes), and it is what the knowledge graph already uses, so
choosing it means no store has to be rewritten.

Measured on the August 5 reference build: qualifying DWARF's 2,311 functions
through `bin.cfront` yields 2,300 distinct names, and **2,300 of 2,300 are
present in the graph**. The residue in the other direction — 64 names the graph
has and DWARF does not — is real: those come from the ELF symbol table, which
covers more of the image than the debug information does.
"""
from ..bin import cfront


def qualify(name, mangled=None):
    """The canonical key for a function.

    `mangled` is preferred when present, because it is the only form that
    carries the owning class. Without it the plain name is returned unchanged --
    a C function has no class and correctly stays as it is.
    """
    if mangled:
        sym = cfront.demangle(mangled)
        if sym.cls:
            return "%s::%s" % (sym.cls, sym.method)
        if sym.method:
            return sym.method
    return name or ""


def split(key):
    """`CGame::Impact` → ('CGame', 'Impact'); a free function → ('', name)."""
    if "::" in key:
        owner, method = key.rsplit("::", 1)
        return owner, method
    return "", key


def owner_of(key):
    return split(key)[0]
