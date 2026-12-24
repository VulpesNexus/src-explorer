r"""Hash the whole product surface, so a sprint's every change is attributable.

    python -m srcsdk.tools.auditbaseline --write ADVERSARIAL_BASELINE_2026-08-23.json
    python -m srcsdk.tools.auditbaseline --against ADVERSARIAL_BASELINE_2026-08-23.json

**This is not the fence and does not replace it.** The fence answers *did the
tree move while a suite ran*, over the Python files that suite imported. It
covers neither the C# patcher, nor the generated contract the C# embeds, nor
the documents that state the contract — and its digest is a *stability*
witness, not an identity for the product.

This tool answers the other question: *what exactly is this tree, right now*.
Every file of the product surface, sha256, size and mtime, with the tool
versions and the platform beside them. Taken before a sprint and again after,
the difference IS the sprint's change list, and anything in it that the sprint
cannot account for is a finding.

There is no git here (measured 2026-08-23: the project root has no `.git`), so
"the certified commit" names nothing a checkout could reproduce. A manifest is
what this tree can actually offer, so it is what this tool writes.
"""
import argparse
import hashlib
import io
import json
import os
import platform
import subprocess
import sys

#: `(label, root, suffixes)` — the surface a Master Patcher release consists
#: of. Ordered widest-first so a reader sees the code before the artifacts.
SURFACE = (
    ("sdk", os.path.join("Software", "srcsdk"), (".py",)),
    ("patcher", os.path.join("Software", "bpatcher"),
     (".cs", ".csproj", ".json", ".md")),
    ("contract", os.path.join("Reversing", "Documentation"),
     (".json", ".csv")),
)

#: Directories that hold build output or caches: theirs is not our content.
#: **Per surface, never global.** The first version skipped `bin` and `dist`
#: everywhere and silently dropped `srcsdk/bin` (25 modules) and `srcsdk/dist`
#: (4) — real source whose folder happens to share a name with MSBuild's
#: output. A blind spot in a baseline is worse than no baseline: it reports
#: "no change" over files it never read.
SKIP = {
    "sdk": ("__pycache__", ".vs", "fence-logs"),
    "patcher": ("__pycache__", "obj", "bin", ".vs"),
    "contract": ("__pycache__",),
}



def _version_host():
    from ..core.version import _host
    return _host()

def _root():
    """The project root, from this file: srcsdk/tools/x.py → ../../.."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(os.path.dirname(here)))


def _interesting(rel, suffixes, skip=()):
    parts = rel.replace("\\", "/").split("/")
    if any(p in skip for p in parts):
        return False
    return rel.lower().endswith(tuple(s.lower() for s in suffixes))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def files(root=None, surface=SURFACE):
    """`{label: {relpath: {sha256, bytes, mtime}}}` over the product surface.

    Only the named documentation artifacts are taken, not the whole folder:
    that directory holds hundreds of research documents belonging to every
    workstream in the project, and a manifest of those would report another
    team's writing as this sprint's drift.
    """
    root = root or _root()
    out = {}
    for label, sub, suffixes in surface:
        base = os.path.join(root, sub)
        rows = {}
        skip = SKIP.get(label, ())
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in skip]
            for name in filenames:
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, root).replace("\\", "/")
                if label == "contract" and not _contract_artifact(name):
                    continue
                if not _interesting(rel, suffixes, skip):
                    continue
                st = os.stat(full)
                rows[rel] = {"sha256": _sha256(full), "bytes": st.st_size,
                             "mtime": int(st.st_mtime)}
        out[label] = rows
    return out


#: The generated artifacts this product ships or is certified against. Named
#: one by one on purpose — see `files`.
CONTRACT = (
    "B3_INSTALLED_STATE_MATRIX.csv",
    "B3_INSTALLED_STATE_DIFFERENTIAL.json",
    "B3_EXPORT_CHAIN_MATRIX.csv",
    "BPATCH_V3_SCHEMA.json",
    "PRODUCT_RUNTIME_EVIDENCE.json",
    # The four documents compiled INTO BPatcher.exe by `burnout-patcher.csproj`'s
    # `<EmbeddedResource>` list were named here from 2026-08-24, when three of
    # them sat outside every surface. Since 2026-09-11 they live in
    # `Software/bpatcher/evidence/`, inside the `patcher` surface above, and
    # `tests/test_pipelinecert.py` pins `tools.releasefence.EMBEDDED` to it.
)


def _contract_artifact(name):
    return name in CONTRACT


def _cmd(argv):
    try:
        r = subprocess.run(argv, capture_output=True, timeout=60)
        return r.stdout.decode("utf-8", "replace").strip().splitlines()[0]
    except Exception:                                          # noqa: BLE001
        return "unavailable"


def environment():
    return {
        "python": sys.version.split()[0],
        "python_exe": sys.executable,
        "dotnet": _cmd(["dotnet", "--version"]),
        # Through `core.version._host`: `platform.platform()`/`machine()`
        # can block on WMI (see that function). A baseline that cannot be
        # taken is worse than one whose OS string is terser.
        "platform": _version_host()[0],
        "machine": _version_host()[1],
        "cwd": os.getcwd(),
        "root": _root(),
        "is_git": os.path.isdir(os.path.join(_root(), ".git")),
    }


def digest(manifest):
    """One blake2b-8 over the whole surface, in sorted order."""
    h = hashlib.blake2b(digest_size=8)
    for label in sorted(manifest):
        for rel in sorted(manifest[label]):
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            h.update(manifest[label][rel]["sha256"].encode("ascii"))
            h.update(b"\0")
    return h.hexdigest()


def snapshot():
    m = files()
    return {"environment": environment(), "surface_digest": digest(m),
            "counts": {k: len(v) for k, v in sorted(m.items())},
            "files": m}


def compare(old, new):
    """`{label: {added, removed, changed}}` between two snapshots."""
    out = {}
    for label in sorted(set(old["files"]) | set(new["files"])):
        a, b = old["files"].get(label, {}), new["files"].get(label, {})
        out[label] = {
            "added": sorted(set(b) - set(a)),
            "removed": sorted(set(a) - set(b)),
            "changed": sorted(k for k in set(a) & set(b)
                              if a[k]["sha256"] != b[k]["sha256"]),
        }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--write")
    ap.add_argument("--against")
    a = ap.parse_args(argv)
    snap = snapshot()
    print("surface digest: %s" % snap["surface_digest"])
    for k, v in sorted(snap["counts"].items()):
        print("  %-10s %d file(s)" % (k, v))
    for k, v in sorted(snap["environment"].items()):
        print("  %-10s %s" % (k, v))
    if a.against:
        with io.open(a.against, encoding="utf-8") as fh:
            old = json.load(fh)
        print("\nagainst %s (%s)" % (a.against, old["surface_digest"]))
        diff = compare(old, snap)
        total = 0
        for label, d in sorted(diff.items()):
            for kind in ("added", "removed", "changed"):
                for rel in d[kind]:
                    total += 1
                    print("  %-8s %-8s %s" % (label, kind.upper(), rel))
        print("  %d difference(s)" % total)
    if a.write:
        with io.open(a.write, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(snap, indent=1, sort_keys=True) + "\n")
        print("wrote", a.write)
    return 0


if __name__ == "__main__":
    sys.exit(main())
