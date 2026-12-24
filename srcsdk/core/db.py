"""
srcsdk.core.db — locate and open the project's canonical SQLite databases.

The DBs ARE the knowledge base (SDK_ARCHITECTURE principle 1). This module is the
only place that knows where they live, so nothing else hardcodes paths.

Paths now come from the **title profile** (`srcsdk.core.title`) rather than from
a table in this file, so a second title is a JSON file rather than a code edit.
Callers ask for a *role* — `types`, `crossbuild-map`, `parameters` — which is
engine-level vocabulary; which file serves that role is per title and per build.

The legacy flat names (`dwarf_ee`, `map_ntscu`, `valuedb_aug5`, ...) are kept as
aliases onto (role, build) pairs, so every existing call site behaves exactly as
before. New code should prefer `path(role, build=...)`.
"""
import os
import sqlite3

from . import title as _title

#: legacy db name → (role, build id or None). Behavior-preserving aliases.
_ALIASES = {
    "dwarf_ee":       ("types", None),           # Aug5 EE main executable
    "dwarf_iop":      ("types-iop", None),       # IOP FS/stream modules
    "superset":       ("types-superset", None),  # cross-build merged entities
    "map_ntscu":      ("crossbuild-map", "ps2-retail-ntscu"),
    "map_pal":        ("crossbuild-map", "ps2-retail-pal"),
    "map_kor":        ("crossbuild-map", "ps2-retail-kor"),
    "map_aug31":      ("crossbuild-map", "ps2-aug31-2002"),
    "map_demo":       ("crossbuild-map", "ps2-demo"),
    "valuedb_retail": ("parameters", "ps2-retail-ntscu"),
    "valuedb_aug5":   ("parameters", "ps2-aug5-2002"),
}


def repo_root():
    return _title.repo_root()


def _profile(t=None):
    return t if t is not None else _title.default()


def path(role, build=None, t=None):
    """Absolute path for a database role, or None when the title has none.

    Unlike `db_path`, an absent role is not an error: a title with no parameter
    system simply has no `parameters` database, and callers degrade instead of
    crashing.
    """
    return _profile(t).database(role, build)


def db_path(name, t=None):
    """Legacy accessor: resolve a flat db name. KeyError if unknown."""
    if name not in _ALIASES:
        raise KeyError("unknown db %r (known: %s)"
                       % (name, ", ".join(sorted(_ALIASES))))
    role, build = _ALIASES[name]
    p = _profile(t).database(role, build)
    if p is None:
        raise KeyError("title %r declares no %r database for build %r"
                       % (_profile(t).id, role, build))
    return p


def available(t=None):
    """Map of db name → bool (present on disk). Lets callers degrade gracefully."""
    out = {}
    for n in _ALIASES:
        try:
            out[n] = os.path.exists(db_path(n, t))
        except KeyError:
            out[n] = False
    return out


def roles(t=None):
    """Database roles the current title declares."""
    return _profile(t).database_roles()


def open_path(p):
    con = sqlite3.connect("file:%s?mode=ro" % p.replace("\\", "/"), uri=True)
    con.row_factory = sqlite3.Row
    return con


def connect(name, t=None):
    """Read-only connection to a named DB (row access by name)."""
    p = db_path(name, t)
    if not os.path.exists(p):
        raise FileNotFoundError("srcsdk: db %r not built yet: %s" % (name, p))
    return open_path(p)


def open_role(role, build=None, t=None):
    """Read-only connection for a role, or None when unavailable."""
    p = path(role, build, t)
    if not p or not os.path.exists(p):
        return None
    return open_path(p)
