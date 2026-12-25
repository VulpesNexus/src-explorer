r"""The release candidate, as a manifest: sources, artifacts, and inputs.

    python -m srcsdk.tools.releasefence --write PIPELINE_FENCE_2026-08-24.json
    python -m srcsdk.tools.releasefence --check PIPELINE_FENCE_2026-08-24.json

**What this adds to `auditbaseline`, and why it is not the same tool.**
`auditbaseline` hashes the *source surface* — it answers *what is this tree*.
It says nothing about the things a user actually receives, and the pipeline
certification's Rule 0 is about exactly those: the add-on zip installed into
Blender, the `BPatcher.exe` that writes discs, the release bundles, and
the retail images every measurement starts from.

The failure this exists to make impossible was measured on 2026-08-23: the
published `BPatcher.exe` was **eleven hours older than the sources it
was certified against**, and every test that pointed at the build output rather
than `dist` agreed with a binary nobody would download. A source digest cannot
see that. An artifact digest can, and `--check` re-derives both.

THREE KINDS OF ROW, KEPT APART
------------------------------
    source      every `.py`, `.cs`, `.csproj` and named contract  (auditbaseline)
    artifact    what a user downloads: the zip, the exe, the bundles
    input       what a measurement starts from: retail disc images

An artifact carries its **version string read from the artifact itself**, never
from the source that claims to have produced it — `bl_info` out of the zip,
`-V` out of the executable. Those are the two places a stale build shows up.

WHAT `--check` PROVES, AND WHAT IT CANNOT
-----------------------------------------
It proves the tree and the artifacts are the ones the manifest names. It cannot
prove the artifacts were *built from* those sources — nothing short of a
reproducible build does that, and `PublishSingleFile` output is not
byte-reproducible across machines. What is available and is done: the add-on
zip records a hash of its own sources (`blenderpackage.source_hash`), so for
that artifact the link is measured rather than asserted; and the patcher's four
embedded contract files are hashed here so a change to one of them is visible
even though it lives in `Reversing/Documentation` rather than in `src/`.

AN ABSENT ARTIFACT IS A REFUSAL
-------------------------------
A row that cannot be hashed stops `--write` and `--check` by name and returns
**2**, distinct from `1` (differences found) and `0` (agrees). It used to fold
the literal `"absent"` into the digest instead, which is a fence that fails
open: the digest stays stable and comparable while saying nothing about the
artifact, and two releases missing the same file agree with each other. The
add-on row spent the whole rename doing exactly that — see `_addon_row`.

Layer 4. Stdlib-only apart from the SDK.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import time
import zipfile

from . import auditbaseline, blenderpackage


def _root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(os.path.dirname(here)))


def _addon_row():
    """The add-on's row, with its path DERIVED rather than spelled.

    `tools.blenderpackage` owns both halves of that path — `PACKAGE` is the
    file name and `dist_dir()` is the folder — and this module used to hold a
    third opinion, `Software/dist/BurnoutAsset.zip`. The archive became
    `BABA.zip` when the add-on became BA², the literal here did not move, and
    the fence has recorded the add-on `{"present": False}` ever since while
    folding the string `"absent"` into every release digest it wrote. So the
    one artifact whose link to its sources is *measured* rather than asserted
    (`blenderpackage.source_hash`, and the docstring above says so) was the one
    artifact the fence had stopped pinning.

    `tools.rcbuild.components` already derives it and says why
    (`rcbuild.py:130-133`): *a name written here as well as in
    `blenderpackage` is two owners of one fact.*
    """
    rel = os.path.relpath(blenderpackage.package_path(), _root())
    return ("addon", rel.replace(os.sep, "/"), "zip")


#: `(label, relative path, kind)`. Explicit, one row per thing a user gets.
#: A glob here would silently start covering whatever somebody drops in the
#: folder next, and a manifest that grows on its own is not a fence.
#:
#: **A published row names the file as published** (register RC-Z7, Stage 9
#: verifier finding V9-5 / lane 9-4 F-1). The two release rows said
#: `BPatcher.exe`; both published folders carry `burnout-patcher.exe`, and
#: have since the executable was renamed. So `--write` and `--check` had
#: refused with exit 2 for every run since, and this tree had **no release
#: digest at all** -- the refusal recorded verbatim in
#: `reconciliation/stage10/10A-1-the-suite-takes-the-qt-shell.md`. It is the
#: `_addon_row` shape in two more rows, and the fence was right to refuse
#: rather than fold an absence in.
#:
#: The name is **not** derived here, the way the add-on's is, and that is the
#: difference between the two cases: the add-on is built out of this tree, so
#: `blenderpackage` can own its name; a published release is frozen (D-6,
#: read-only junctions) and nothing in this tree produces it. What the fence
#: names is what shipped, and the fence renames nothing.
#: `test_releasefence.EveryArtifactRowNamesAFileThatExists` is what keeps
#: these six true.
ARTIFACTS = (
    _addon_row(),
    ("patcher", "Software/bpatcher/dist/BPatcher.exe", "exe"),
    ("release_muscle",
     "Public/releases/MuscleType1Custom_v1.0.0/burnout-patcher.exe", "exe"),
    ("release_muscle_patch",
     "Public/releases/MuscleType1Custom_v1.0.0/"
     "MuscleType1Custom_MSCLCAR11.bpatch", "bpatch"),
    ("release_three_v21",
     "Public/releases/Revenge_to_Takedown_ThreeCars_v2.1.0/"
     "burnout-patcher.exe", "exe"),
    ("release_three_v21_patch",
     "Public/releases/Revenge_to_Takedown_ThreeCars_v2.1.0/"
     "Revenge_to_Takedown_CAR1ABC.bpatch", "bpatch"),
)

#: The retail images every pipeline measurement starts from, declared inside
#: the user's library (`core.library`). A snapshot still records the absolute
#: path it measured; what changed is that the declaration no longer names one
#: machine's drive and folder, which it did in every shipped copy of the SDK
#: (measured on RC17, 2026-09-11).
INPUTS = (
    ("b3_ntscu_iso",
     "{archive}/_PS2/Burnout 3 Takedown/"
     "Burnout 3 (Retail) (NTSC-U) (SLUS-21050) (PS2)/"
     "Burnout 3 (Retail) (NTSC-U) (SLUS-21050) (PS2).iso"),
)


def input_path(label):
    """One input's absolute path on this machine, or `""` when its library is
    not configured."""
    from ..core import library
    for name, declared in INPUTS:
        if name == label:
            return library.expand(declared)
    raise KeyError(label)

#: The six files the patcher compiles into itself (`burnout-patcher.csproj`,
#: `<EmbeddedResource>`). They are measurements the SDK generates, they live
#: outside `src/`, and a change to one changes the binary — so a release fence
#: that did not name them would report an unchanged patcher that behaves
#: differently.
#:
#: **Since 2026-10-23 the roster capability compiled in is the six-build
#: document** (`b3capability.OUT_MULTI`). SUPERSEDED, kept verbatim: the second
#: row was `"Software/bpatcher/evidence/B3_ROSTER_EXPANSION_V1.json"`, which
#: stays in `evidence/` as a published contract but is no longer embedded.
EMBEDDED = (
    "Software/bpatcher/evidence/B3_SERIES_BEHAVIOR.json",
    "Software/bpatcher/evidence/B3_ROSTER_EXPANSION_MULTIBUILD.json",
    "Software/bpatcher/evidence/B3_RESOURCE_VALIDITY.json",
    "Software/bpatcher/evidence/B3_INSTALLED_STATE.json",
    # 2026-10-23: the retail discs' file digests (`RetailDigests.cs`).
    "Software/bpatcher/evidence/RETAIL_FILE_DIGESTS.json",
    # 2026-12-23: the Burnout 2 course templates (`Compose/Courses.cs`).
    "Software/bpatcher/evidence/B2_COURSE_TEMPLATES.json",
)


class FenceIncomplete(Exception):
    """A row the fence cannot hash, so there is no release digest to give.

    **A fence that fails open is not a fence.** `release_digest` used to fold
    the literal `"absent"` in for a row it could not hash, which produces a
    digest that is stable, comparable, and a statement about nothing: two
    releases missing the same artifact agree, and a manifest written with an
    artifact missing `--check`s clean against a tree where it is still
    missing. The whole reason this module exists is a published `BPatcher.exe`
    eleven hours older than its certified sources, and an absent row is that
    failure with the alarm disconnected.

    So an unhashable row stops `--write` and `--check` by name instead. The
    gathered snapshot travels on the exception, so the caller can still render
    every row it did read — a refusal is a diagnosis, not a blank screen.

    `inputs` are deliberately NOT part of this: a retail image path is
    absolute and machine-specific on purpose, it is a record of what was
    measured rather than a configuration somebody else must satisfy, and it
    feeds no digest.
    """

    def __init__(self, rows, snapshot=None):
        self.rows = tuple(rows)
        self.snapshot = snapshot
        Exception.__init__(self, self.sentence())

    def sentence(self):
        return ("the fence cannot hash %d row(s), so there is no release "
                "digest: %s"
                % (len(self.rows),
                   "; ".join("%s %s (%s)" % r for r in self.rows)))


def unhashable(snap):
    """`((section, key, path), …)` — every digest row that carries no hash."""
    out = []
    for section in ("artifacts", "embedded"):
        rows = snap.get(section) or {}
        for key in sorted(rows):
            if not rows[key].get("sha256"):
                out.append((section, key, rows[key].get("path", key)))
    return tuple(out)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def _stamp(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(epoch))


#: `SEM_FAILCRITICALERRORS | SEM_NOOPENFILEERRORBOX` — the two bits that stop
#: Windows raising a modal box for a child process that cannot be started.
#: `0x0001 | 0x8000`, from `SetErrorMode`'s own documentation.
_QUIET_ERROR_MODE = 0x8001


@contextlib.contextmanager
def _no_error_dialog():
    """No modal box from `CreateProcess`, on Windows, restored afterwards.

    **The belt beside `_is_pe`'s braces** (register RC-Z6). The header read is
    the check that should decide; this is what stops the *next* shape of the
    same failure — a PE that is the wrong machine, a driver, a stub — from
    hanging a run that has no console to click. Off Windows it does nothing.

    The setting is per **process**, not per thread, so it is restored: a
    fence run inside a suite must not leave the rest of the run unable to
    report a critical error.
    """
    if os.name != "nt":
        yield
        return
    import ctypes                                             # noqa: PLC0415
    kernel32 = ctypes.windll.kernel32
    previous = kernel32.SetErrorMode(_QUIET_ERROR_MODE)
    try:
        yield
    finally:
        kernel32.SetErrorMode(previous)


def _zip_version(path):
    """`bl_info["version"]` out of the packaged add-on, plus its build stamp.

    Read from the **zip**, not from `srcsdk/blender/__init__.py`: the question
    a release fence asks is what the artifact says about itself.
    """
    out = {}
    try:
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if name.endswith("/BUILD_HASH"):
                    out["source_hash"] = zf.read(name).decode("ascii").strip()
                if name.endswith("/__init__.py"):
                    text = zf.read(name).decode("utf-8", "replace")
                    for line in text.splitlines():
                        s = line.strip()
                        if s.startswith('"version"'):
                            out["version"] = s.split(":", 1)[1].strip(" ,")
                            break
    except Exception as exc:                                   # noqa: BLE001
        out["error"] = str(exc)
    return out


#: What `_exe_version` says about a file it will not execute. A sentence
#: rather than a raised exception, because an artifact row that cannot answer
#: still has to be a row: `release_digest` refuses on a missing **hash**, and
#: a version that could not be read is a different fact from a file that is
#: not there.
NOT_A_PE = ("this file is not a Windows executable (no PE header), so its "
            "version was not asked for")


def _is_pe(path):
    """Does this file carry a PE header — `MZ`, then `PE\\0\\0` at `e_lfanew`.

    **Read before executing** (register RC-Z6). Measured by the Stage 8
    verifier: `subprocess.run([path, "-V"])` on a file that is not a PE image
    makes Windows raise its modal *Unsupported 16-Bit Application* box
    **inside** `CreateProcess`, before the child exists — so the `timeout=`
    below never starts, and a process whose error mode does not carry
    `SEM_NOOPENFILEERRORBOX` waits on a dialog nobody can see. Battery A of
    that verification stalled at **5.05 s of CPU across nine minutes** and was
    killed; the window title was the diagnosis (verify-8 §3, V8-2).

    Two consequences, and the reason this is not only a test fix: the fixture
    `srcsdk/tests/test_releasefence.py` writes for `BPatcher.exe` is 47 bytes
    of ASCII, and a *corrupt or truncated* `BPatcher.exe` at a real fence path
    is the same file to `CreateProcess`. A probe that can hang the certifier
    is not a probe.

    Read, never executed: 4 bytes at 0, a 4-byte offset at 0x3C, 4 bytes
    there. Anything unreadable, short, or malformed answers `False`, because
    the question is *may this be executed*, and *do not know* is not yes.
    """
    try:
        with open(path, "rb") as fh:
            if fh.read(2) != b"MZ":
                return False
            fh.seek(0x3C)
            raw = fh.read(4)
            if len(raw) != 4:
                return False
            offset = int.from_bytes(raw, "little")
            if offset <= 0 or offset > (1 << 20):
                return False
            fh.seek(offset)
            return fh.read(4) == b"PE\0\0"
    except OSError:
        return False


def _exe_version(path):
    if not _is_pe(path):
        return {"error": NOT_A_PE}
    try:
        with _no_error_dialog():
            # `executable=`: from 260 characters the command line alone is
            # refused (error 206; `core.ffmpeg._image` says why).
            r = subprocess.run([path, "-V"], capture_output=True, timeout=60,
                               executable=path if os.path.dirname(path)
                               else None)
        return {"version": r.stdout.decode("utf-8", "replace").strip(),
                "exit": r.returncode}
    except Exception as exc:                                   # noqa: BLE001
        return {"error": str(exc)}


def _bpatch_version(path):
    """`schema` and `version` out of a `.bpatch`'s own `patch.json`."""
    try:
        with zipfile.ZipFile(path) as zf:
            man = json.loads(zf.read("patch.json").decode("utf-8"))
        return {"schema": man.get("schema"), "version": man.get("version"),
                "name": man.get("name"), "blobs": len(zf.namelist()) - 1}
    except Exception as exc:                                   # noqa: BLE001
        return {"error": str(exc)}


_READER = {"zip": _zip_version, "exe": _exe_version, "bpatch": _bpatch_version}


def artifacts(root=None):
    root = root or _root()
    rows = {}
    for label, rel, kind in ARTIFACTS:
        full = os.path.join(root, rel.replace("/", os.sep))
        if not os.path.isfile(full):
            rows[label] = {"path": rel, "present": False}
            continue
        st = os.stat(full)
        row = {"path": rel, "present": True, "kind": kind,
               "sha256": _sha256(full), "bytes": st.st_size,
               "built": _stamp(st.st_mtime)}
        row.update(_READER[kind](full))
        rows[label] = row
    return rows


def embedded(root=None):
    """The contract files compiled into the patcher, hashed one by one."""
    root = root or _root()
    rows = {}
    for rel in EMBEDDED:
        full = os.path.join(root, rel.replace("/", os.sep))
        rows[rel] = ({"sha256": _sha256(full), "bytes": os.stat(full).st_size}
                     if os.path.isfile(full) else {"present": False})
    return rows


def inputs():
    rows = {}
    for label, declared in INPUTS:
        path = input_path(label)
        if not path or not os.path.isfile(path):
            rows[label] = {"path": path or declared, "present": False}
            continue
        st = os.stat(path)
        rows[label] = {"path": path, "present": True, "bytes": st.st_size,
                       "sha256": _sha256(path)}
    return rows


def snapshot(with_inputs=True, root=None):
    src = auditbaseline.snapshot()
    snap = {
        "taken": _stamp(time.time()),
        "source": {"surface_digest": src["surface_digest"],
                   "counts": src["counts"], "files": src["files"]},
        "environment": src["environment"],
        "artifacts": artifacts(root),
        "embedded": embedded(root),
        "inputs": inputs() if with_inputs else {},
    }
    try:
        snap["release_digest"] = release_digest(snap)
    except FenceIncomplete as exc:
        exc.snapshot = snap
        raise
    return snap


def release_digest(snap):
    """One blake2b-8 over source digest + every artifact and embedded hash.

    Raises `FenceIncomplete` when a row carries no hash. There is no filler
    value that would be honest here: `"absent"` is a constant, and folding a
    constant in makes the digest agree with every other release that is
    missing the same file.
    """
    missing = unhashable(snap)
    if missing:
        raise FenceIncomplete(missing, snap)
    h = hashlib.blake2b(digest_size=8)
    h.update(snap["source"]["surface_digest"].encode("ascii"))
    for label in sorted(snap["artifacts"]):
        row = snap["artifacts"][label]
        h.update(label.encode("utf-8") + b"\0")
        h.update(row["sha256"].encode("ascii") + b"\0")
    for rel in sorted(snap["embedded"]):
        h.update(rel.encode("utf-8") + b"\0")
        h.update(snap["embedded"][rel]["sha256"].encode("ascii") + b"\0")
    return h.hexdigest()


def compare(old, new):
    """Every difference between two release manifests, by section."""
    out = {"source": auditbaseline.compare(
        {"files": old["source"]["files"]}, {"files": new["source"]["files"]})}
    for section in ("artifacts", "embedded", "inputs"):
        a, b = old.get(section, {}), new.get(section, {})
        rows = []
        for key in sorted(set(a) | set(b)):
            if key not in a:
                rows.append((key, "ADDED", ""))
            elif key not in b:
                rows.append((key, "REMOVED", ""))
            elif a[key].get("sha256") != b[key].get("sha256"):
                rows.append((key, "CHANGED",
                             "%s -> %s" % ((a[key].get("sha256") or "-")[:16],
                                           (b[key].get("sha256") or "-")[:16])))
        out[section] = rows
    return out


def _render(snap, stream):
    w = stream.write
    w("release digest: %s\n"
      % (snap.get("release_digest") or "NONE -- a row could not be hashed"))
    w("source digest:  %s   (%s)\n"
      % (snap["source"]["surface_digest"],
         ", ".join("%s %d" % (k, v)
                   for k, v in sorted(snap["source"]["counts"].items()))))
    w("\nARTIFACTS\n")
    for label in sorted(snap["artifacts"]):
        r = snap["artifacts"][label]
        if not r.get("present"):
            w("  %-24s ABSENT  %s\n" % (label, r["path"]))
            continue
        ver = r.get("version") or r.get("schema") or ""
        if isinstance(ver, (int, float)):
            ver = "schema %s" % ver
        w("  %-24s %s  %11d B  %-22s %s\n"
          % (label, r["sha256"][:16], r["bytes"], str(ver)[:22], r["built"]))
    w("\nEMBEDDED IN THE PATCHER\n")
    for rel in sorted(snap["embedded"]):
        r = snap["embedded"][rel]
        w("  %s  %s\n" % ((r.get("sha256") or "ABSENT")[:16],
                          rel.split("/")[-1]))
    if snap["inputs"]:
        w("\nRETAIL INPUTS\n")
        for label in sorted(snap["inputs"]):
            r = snap["inputs"][label]
            w("  %-24s %s  %13d B\n"
              % (label, (r.get("sha256") or "ABSENT")[:16], r.get("bytes", 0))
              if r.get("present") else "  %-24s ABSENT\n" % label)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", help="write the manifest here")
    ap.add_argument("--check", help="compare against a written manifest")
    ap.add_argument("--no-inputs", action="store_true",
                    help="skip hashing the retail images (they are gigabytes)")
    a = ap.parse_args(argv)

    try:
        snap = snapshot(with_inputs=not a.no_inputs)
    except FenceIncomplete as exc:
        # Render first: a refusal that shows which rows WERE read is a
        # diagnosis, and the absent rows are named in the table as ABSENT.
        _render(exc.snapshot, sys.stdout)
        sys.stdout.write("\nREFUSED: %s\n" % exc.sentence())
        sys.stdout.write("Nothing was written and nothing was compared. "
                         "Build the missing artifact, or take the row out of "
                         "ARTIFACTS if it is no longer something a user "
                         "gets.\n")
        return 2
    _render(snap, sys.stdout)

    rc = 0
    if a.check:
        with io.open(a.check, encoding="utf-8") as fh:
            old = json.load(fh)
        print("\nagainst %s (%s)" % (a.check, old.get("release_digest")))
        diff = compare(old, snap)
        total = 0
        for label, d in sorted(diff["source"].items()):
            for kind in ("added", "removed", "changed"):
                for rel in d[kind]:
                    total += 1
                    print("  source   %-8s %s" % (kind.upper(), rel))
        for section in ("artifacts", "embedded", "inputs"):
            for key, kind, note in diff[section]:
                total += 1
                print("  %-8s %-8s %s %s" % (section, kind, key, note))
        print("  %d difference(s)" % total)
        rc = 1 if total else 0

    if a.write:
        with io.open(a.write, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(snap, indent=1, sort_keys=True) + "\n")
        print("\nwrote %s" % a.write)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
