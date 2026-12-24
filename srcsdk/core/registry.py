"""
srcsdk.core.registry — read the generated build registry, joined on content.

`tools.corpusreg` writes `corpus_registry.json`: one row per build directory with
its canonical name, build type, region, platform, identifier, catalog number,
content anchor and the evidence for each field. Until now only
`knowledge.corpussource` read it, which meant the registry could name a build that
`core` could not — and `core` is what the Explorer's status line, metadata pane
and capability report all go through.

This is a reader, not a builder. It computes nothing and it never raises: a
registry that has not been generated is an absence, and an absence is a normal
state for a fresh checkout.

**An installed copy has no research folder, so it reads the shipped names**
(`knowledge/build_names.json`): the fields that identify a build and nothing
about how that was established. Without them the Explorer called a retail
Burnout 3 disc *"NTSC-U - SLUS-21050 (incomplete: no title, platform)"*
(2026-12-23). `python -m srcsdk.core.registry --write` renews the file from the
registry; `test_registry_names` fails when the two disagree.

Stdlib-only.
"""
import io
import json
import os

REGISTRY = "corpus_registry.json"

#: The names a release carries, projected from the registry.
SHIPPED = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "knowledge", "build_names.json")
SHIPPED_FIELDS = ("title", "canonical", "build_type", "region", "platform",
                  "identifier", "catalog", "serial", "date", "host",
                  "component", "sha256")


def shipped_rows(source):
    """What `SHIPPED` holds for these registry rows."""
    return [{f: r[f] for f in SHIPPED_FIELDS if r.get(f)}
            for r in source if r.get("sha256")]

#: {absolute registry path: [row]} — parsed at most once per process. The file is
#: generated, so re-reading it inside one session cannot tell us anything new.
_CACHE = {}


def path():
    """Where the registry lives, or "" when there is no repository root."""
    from . import db
    try:
        return os.path.join(db.repo_root(), "Reversing", "Documentation",
                            REGISTRY)
    except RuntimeError:
        return ""


def rows(registry_path=None):
    """[row] — every registry row, or [] when the registry is unavailable."""
    p = registry_path or path()
    if registry_path is None and not (p and os.path.isfile(p)):
        p = SHIPPED
    if p in _CACHE:
        return _CACHE[p]
    out = []
    try:
        with io.open(p, encoding="utf-8") as fh:
            doc = json.load(fh)
        if isinstance(doc, list):
            out = [r for r in doc if isinstance(r, dict) and "problem" not in r]
    except (OSError, ValueError):
        out = []
    _CACHE[p] = out
    return out


def forget():
    """Drop the cache. For tests, and for a regeneration inside one process."""
    _CACHE.clear()


def by_sha256(sha256, registry_path=None):
    """The row whose content anchor is this hash, or None.

    **Content, not path.** A row found this way is right even if the user renamed
    the directory a moment ago, which is the whole reason the registry carries a
    hash at all.
    """
    if not sha256:
        return None
    want = sha256.lower()
    for r in rows(registry_path):
        if (r.get("sha256") or "").lower() == want:
            return r
    return None


def by_directory(name, registry_path=None):
    """The row for a directory name, or None. Weaker than `by_sha256`."""
    if not name:
        return None
    base = os.path.basename(name.rstrip("/\\"))
    for r in rows(registry_path):
        if r.get("dir") == base or base in (r.get("aliases") or ()):
            return r
    return None


def by_canonical(name, registry_path=None):
    if not name:
        return None
    for r in rows(registry_path):
        if r.get("canonical") == name:
            return r
    return None


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="The build names a release carries.")
    ap.add_argument("--registry", default=path(), help="the research registry")
    ap.add_argument("--write", action="store_true", help="renew %s" % SHIPPED)
    args = ap.parse_args(argv)
    made = shipped_rows(rows(args.registry))
    if not made:
        print("no registry rows at %r" % args.registry)
        return 1
    with io.open(SHIPPED, encoding="utf-8") if os.path.isfile(SHIPPED) \
            else io.StringIO("[]") as fh:
        same = json.load(fh) == made
    if args.write and not same:
        with io.open(SHIPPED, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(made, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
    print("%d builds, %s" % (len(made), "current" if same else
                            "written" if args.write else "stale"))
    return 0 if same or args.write else 1


if __name__ == "__main__":
    raise SystemExit(main())
