r"""EXPLORE surface. Freeze the Explorer into a portable directory (register
RC-P4).

    python -m srcexplorer.packaging.build --out DIR
    python -m srcexplorer.packaging.build --out DIR --python PATH --json

What it produces
----------------
``<DIR>/SRCExplorer/`` — one directory a person can copy to another machine::

    SRC Explorer.exe        the entry point; needs no Python installed
    _internal/              PyInstaller's: the archive, CPython, Qt, plugins
    srcsdk/  semantics/  retail/
                            the SDK, as SOURCE, exactly what the zip shipped

The SDK rides as source rather than inside the archive for two reasons that
are both measurements, not preferences: ``cleanroomsmoke.py`` and
``rc_smoke.py`` put ``<RC>/explorer/SRCExplorer`` on ``sys.path`` and import
``srcsdk`` from it — 238 Lane A checks — and a reader who wants to know what
the product does can read it. It is the same walk the source zip used
(:func:`srcsdk.tools.explorerpackage.sdk_sources`), so nothing here decides
what the SDK ships.

One change to what PyInstaller collects: every DLL's isolation manifest
(RT_MANIFEST id 2) is moved to id 17, because Windows will not load such a DLL
from a path of 251 characters or more, and the product then could not start
when unpacked deep (see "isolation manifests" below; 2026-12-04).

What it does NOT produce
------------------------
No manifest, no digest, no ``LICENSES/``, no ``README.txt``. Those belong to a
release, ``srcsdk.tools.rcbuild`` writes them, and a second copy written here
would be a second answer to *what is in this package*. This writes a directory
and a census; the census is printed, never stored beside the output, because a
file inside a package that describes the package is a file the package's own
digest then has to explain.

The interpreter
---------------
Named, never inherited by luck. The freeze needs PySide6 **and** PyInstaller;
the fleet's interpreter has neither (measured 2026-09-07, lane 10A-1: 3.12.0
has neither, the PATH 3.14.6 has capstone only, the shell venv has PySide6).
``--python`` wins, then ``SRC_FREEZE_PYTHON``, then this interpreter if it can
import both, and then nothing: a refusal that names the exact command, because
a build that quietly picks a different interpreter ships a different product.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ElementTree

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.dirname(HERE)
#: ``Software/`` — the directory holding ``srcsdk/`` and ``srcexplorer/``.
ROOT = os.path.dirname(PACKAGE)
SPEC = os.path.join(HERE, "explorer.spec")

if ROOT not in sys.path:                                    # a direct `python
    sys.path.insert(0, ROOT)                                # build.py` run

from srcexplorer import surface                              # noqa: E402
from srcexplorer.packaging import contents                   # noqa: E402
from srcexplorer.theme import appicon                        # noqa: E402
from srcsdk.tools import explorerpackage                    # noqa: E402

#: What the freeze interpreter must be able to import, with what each is for.
REQUIRED_IMPORTS = (("PySide6", "the toolkit the shell is written against"),
                    ("PyInstaller", "the freezer"))

#: Named in the refusal below so a person is told what to run, not that
#: something is missing. Not installed by this module: nothing here installs.
INSTALL_HINT = ('"<interpreter>" -m pip install PyInstaller PySide6')


class FreezeRefused(RuntimeError):
    """A freeze this module will not attempt, carrying the reason."""


# --- isolation manifests ---------------------------------------------------
#
# **Why a frozen product must not carry them** (measured 2026-12-04, long-path
# lane; receipts in the frozen-release acceptance folder, `longpath-20261204/`).
# Windows refuses to load a DLL whose resources hold an RT_MANIFEST with id 2
# (ISOLATIONAWARE_MANIFEST_RESOURCE_ID) once the DLL's full path reaches 251
# characters: `LoadLibraryW` and `LoadLibraryExW` fail with
# ERROR_FILENAME_EXCED_RANGE (206) even in a longPathAware process with long
# paths enabled, while the same DLL without that resource loads at 300, and so
# does the same DLL with the resource under any other id. Every Qt, PySide6,
# shiboken6 and CPython binary this freeze collects carries one (46 files, two
# distinct manifests: Qt's trustInfo only, CPython's trustInfo, supportedOS,
# longPathAware and a Common-Controls dependency). Unpacked where
# `_internal\PySide6\plugins\platforms\qoffscreen.dll` reaches 251 characters,
# Qt could not load its platform plugin and stopped in a fatal message box --
# invisible on the gates' hidden desktop, so the product "hung" -- and deeper
# still Shiboken, then the bootloader's own python314.dll, failed to load.
#
# A DLL's own manifest only builds the activation context its static imports
# are resolved in. These declare nothing the executable's manifest does not
# already activate for the whole process (checked below, per file), so moving
# them to an id the loader never consults changes what the product loads into
# nothing, and removes the length limit. The move is four bytes in the
# resource directory; the manifest text stays in the file, readable.
# **It invalidates those files' Authenticode signatures** (and leaves their PE
# checksums stale), which the Windows loader does not check for an ordinary
# load; a machine whose WDAC or Smart App Control policy demands signed DLLs
# would refuse them -- and refuses the unsigned bootloader executable already.

#: Resource type of a side-by-side manifest.
RT_MANIFEST = 24
#: The id the loader looks up in a DLL to build the DLL's activation context.
ISOLATION_MANIFEST_ID = 2
#: Where the manifest is moved: the first id above
#: MAXIMUM_RESERVED_MANIFEST_RESOURCE_ID (16), which no loader and no
#: isolation-aware code looks up.
PARKED_MANIFEST_ID = 17
#: What a parked manifest may depend on: the assemblies the executable's own
#: manifest activates process-wide (PyInstaller's bootloader declares
#: Common-Controls 6), so a DLL loses no binding by losing its own context.
PROCESS_ASSEMBLIES = ("Microsoft.Windows.Common-Controls",)
#: Manifest elements that would give a DLL's context a meaning of its own
#: (private files, COM or window-class redirection); a manifest holding one is
#: refused rather than parked.
_CONTEXT_ELEMENTS = ("file", "comClass", "typelib", "windowClass", "clrClass",
                     "clrSurrogate", "comInterfaceExternalProxyStub",
                     "comInterfaceProxyStub")


def _pe_resources(data: bytes):
    """`(rsrc_offset, rva_to_offset)` for a PE image, or None if it has none."""
    if data[:2] != b"MZ" or len(data) < 0x40:
        return None
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        return None
    sections, opt_size = struct.unpack_from("<H12xH", data, pe + 6)
    opt = pe + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    if magic not in (0x10B, 0x20B):
        raise ValueError("optional header magic 0x%x is neither PE32 nor PE32+"
                         % magic)
    count_at, dirs_at = {0x10B: (92, 96), 0x20B: (108, 112)}[magic]
    if struct.unpack_from("<I", data, opt + count_at)[0] <= 2:
        return None
    rva, size = struct.unpack_from("<II", data, opt + dirs_at + 2 * 8)
    if not rva or not size:
        return None
    table = []
    for i in range(sections):
        vsize, va, raw_size, raw = struct.unpack_from(
            "<IIII", data, opt + opt_size + 40 * i + 8)
        table.append((va, max(vsize, raw_size), raw))

    def to_offset(r):
        for va, span, raw in table:
            if va <= r < va + span:
                return r - va + raw
        raise ValueError("RVA 0x%x is in no section" % r)
    return to_offset(rva), to_offset


def _directory(data: bytes, rsrc: int, at: int):
    """The `(id_or_None, is_dir, target, entry_offset)` rows of one directory."""
    named, ids = struct.unpack_from("<HH", data, at + 12)
    rows = []
    for i in range(named + ids):
        entry = at + 16 + 8 * i
        name, target = struct.unpack_from("<II", data, entry)
        rows.append((None if name & 0x80000000 else name,
                     bool(target & 0x80000000),
                     rsrc + (target & 0x7FFFFFFF), entry))
    return rows


def manifest_resources(data: bytes) -> list:
    """Every RT_MANIFEST in a PE image: `(id, entry_offset, manifest bytes)`.

    `entry_offset` is the file offset of the directory entry naming the id,
    so the id can be rewritten in place. An image with no resources has none.
    """
    found = _pe_resources(data)
    if not found:
        return []
    rsrc, to_offset = found
    out = []
    for rid, is_dir, sub, _entry in _directory(data, rsrc, rsrc):
        if rid != RT_MANIFEST or not is_dir:
            continue
        for mid, mdir, langs, entry in _directory(data, rsrc, sub):
            if not mdir:
                continue
            for _lang, ldir, leaf, _e in _directory(data, rsrc, langs):
                if ldir:
                    continue
                rva, size = struct.unpack_from("<II", data, leaf)
                body = data[to_offset(rva):to_offset(rva) + size]
                out.append((mid, entry, body))
    return out


def _manifest_directory_size(data: bytes) -> int:
    """Raw entries (named and id, empty or not) under RT_MANIFEST.

    Parking rewrites one id in place, which keeps the directory sorted only
    when that id is the directory's only entry; this counts what
    :func:`manifest_resources` skips (empty or malformed subdirectories)."""
    found = _pe_resources(data)
    if not found:
        return 0
    rsrc = found[0]
    return sum(len(_directory(data, rsrc, sub))
               for rid, is_dir, sub, _e in _directory(data, rsrc, rsrc)
               if rid == RT_MANIFEST and is_dir)


def _manifest_claims(body: bytes) -> tuple:
    """`(dependent assembly names, context elements)` a manifest declares."""
    root = ElementTree.fromstring(body)
    names, elements = set(), set()
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "dependentAssembly":
            for ident in el.iter():
                if ident.tag.rsplit("}", 1)[-1] == "assemblyIdentity":
                    names.add(ident.get("name", ""))
        elif tag in _CONTEXT_ELEMENTS:
            elements.add(tag)
    return names, elements


def isolation_manifest_census(root: str) -> list:
    """Every DLL/PYD under `root` still carrying an id-2 manifest, relative."""
    out = []
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(dirs)
        for name in sorted(names):
            if not name.lower().endswith((".dll", ".pyd")):
                continue
            path = os.path.join(base, name)
            with open(path, "rb") as fh:
                data = fh.read()
            try:
                rows = manifest_resources(data)
            except (ValueError, struct.error) as exc:
                raise FreezeRefused("%s is not a PE image this build can read "
                                    "(%s)" % (path, exc)) from exc
            if any(mid == ISOLATION_MANIFEST_ID for mid, _e, _b in rows):
                out.append(os.path.relpath(path, root).replace(os.sep, "/"))
    return out


def park_isolation_manifests(root: str, exe: str = "") -> list:
    """Move every DLL/PYD's id-2 manifest under `root` to id 17. Returns them.

    Refuses (FreezeRefused), changing nothing, if any manifest depends on an
    assembly outside :data:`PROCESS_ASSEMBLIES`, declares an element in
    :data:`_CONTEXT_ELEMENTS`, sits beside another manifest id, or if `exe`
    (the product's executable) does not itself declare every assembly in
    :data:`PROCESS_ASSEMBLIES` -- each would make the move change what loads.
    """
    if exe:
        with open(exe, "rb") as fh:
            own = [b for mid, _e, b in manifest_resources(fh.read()) if mid == 1]
        try:
            declared = set().union(*(_manifest_claims(b)[0] for b in own)) if own else set()
        except ElementTree.ParseError as exc:
            raise FreezeRefused("%s: its own manifest does not parse (%s)"
                                % (os.path.basename(exe), exc)) from exc
        missing = [n for n in PROCESS_ASSEMBLIES if n not in declared]
        if missing:
            raise FreezeRefused(
                "%s does not declare %s in its own manifest, so a DLL "
                "manifest that depends on it cannot be parked"
                % (os.path.basename(exe), ", ".join(missing)))
    plan, problems = [], []
    for rel in isolation_manifest_census(root):
        path = os.path.join(root, rel.replace("/", os.sep))
        with open(path, "rb") as fh:
            data = fh.read()
        rows = manifest_resources(data)
        size = _manifest_directory_size(data)
        if len(rows) != 1 or size != 1:
            problems.append("%s carries %d manifests in %d directory entries"
                            % (rel, len(rows), size))
            continue
        _mid, entry, body = rows[0]
        try:
            names, elements = _manifest_claims(body)
        except ElementTree.ParseError as exc:
            problems.append("%s: its manifest does not parse (%s)" % (rel, exc))
            continue
        extra = sorted(names - set(PROCESS_ASSEMBLIES))
        if extra or elements:
            problems.append("%s: its manifest declares %s"
                            % (rel, ", ".join(extra + sorted(elements))))
            continue
        plan.append((rel, path, entry))
    if problems:
        raise FreezeRefused("isolation manifests that cannot be parked "
                            "without changing what loads:\n  "
                            + "\n  ".join(problems))
    for rel, path, entry in plan:
        with open(path, "r+b") as fh:
            fh.seek(entry)
            if struct.unpack("<I", fh.read(4))[0] != ISOLATION_MANIFEST_ID:
                raise FreezeRefused("%s changed while it was parked" % rel)
            fh.seek(entry)
            fh.write(struct.pack("<I", PARKED_MANIFEST_ID))
    return [rel for rel, _p, _e in plan]


def _can_import(python: str) -> list[str]:
    """Which of :data:`REQUIRED_IMPORTS` `python` is missing. Measured."""
    probe = ("import importlib.util,sys;"
             "print(' '.join(n for n,_ in %r "
             "if importlib.util.find_spec(n) is None))" % (REQUIRED_IMPORTS,))
    try:
        done = subprocess.run([python, "-c", probe], capture_output=True,
                              timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        return ["%s (%s)" % (n, exc) for n, _why in REQUIRED_IMPORTS]
    if done.returncode != 0:
        return [n for n, _why in REQUIRED_IMPORTS]
    return done.stdout.decode("utf-8", "replace").split()


def freeze_python(explicit: str = "") -> str:
    """The interpreter the freeze runs under, or a refusal that names one."""
    tried = []
    for candidate in (explicit, os.environ.get("SRC_FREEZE_PYTHON") or "",
                      sys.executable):
        if not candidate:
            continue
        missing = _can_import(candidate)
        if not missing:
            return candidate
        tried.append("%s: cannot import %s" % (candidate, ", ".join(missing)))
    raise FreezeRefused(
        "no interpreter here can freeze this product. It needs %s.\n"
        "Tried:\n  %s\nName one with --python, or install into it:\n  %s"
        % (", ".join("%s (%s)" % (n, why) for n, why in REQUIRED_IMPORTS),
           "\n  ".join(tried) or "nothing", INSTALL_HINT))


def _census(root: str) -> dict:
    """Every file under `root`: count, bytes, and a census by extension."""
    total = 0
    files = 0
    kinds: collections.Counter = collections.Counter()
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(dirs)
        for name in sorted(names):
            path = os.path.join(base, name)
            files += 1
            kinds[os.path.splitext(name)[1].lower() or "(none)"] += 1
            try:
                total += os.path.getsize(path)
            except OSError:
                pass
    return {"files": files, "bytes": total,
            "mib": round(total / 2.0 ** 20, 1),
            "by_extension": dict(sorted(kinds.items(),
                                        key=lambda r: (-r[1], r[0])))}


def pycache_dirs(root: str) -> set:
    """Every ``__pycache__`` under `root`, absolute. One walk, two uses."""
    out = set()
    for base, dirs, _files in os.walk(root):
        for name in list(dirs):
            if name == "__pycache__":
                out.add(os.path.join(base, name))
    return out


def sweep_bytecode(before: set, root: str) -> list:
    """Remove the ``__pycache__`` directories this build created. Returns them.

    **PyInstaller's analysis imports what it collects**, in child processes it
    starts itself, and those children do not inherit this module's intention
    not to write bytecode: MEASURED 2026-09-07, one freeze left **171
    ``.pyc``** in 11 ``__pycache__`` directories under ``srcsdk/`` and
    ``srcexplorer/`` — inside the tree ``suiterun`` hashes and the tree
    ``test_zz_guard`` requires to be clean. ``PYTHONPYCACHEPREFIX`` is set for
    the child below and this is the belt beside it, exactly as
    ``srcsdk.tests._blender`` sweeps after Blender's own interpreter, which
    ignores the same variable.

    Only what appeared during this build is removed. A directory that was
    already there is somebody else's and is left alone and reported.
    """
    added = sorted(pycache_dirs(root) - before)
    for path in added:
        shutil.rmtree(path, ignore_errors=True)
    return added


def copy_sdk_source(product: str, exploring: bool = False) -> dict:
    """Copy `srcsdk/`, `semantics/` and `retail/` beside the executable.

    The names come from :func:`srcsdk.tools.explorerpackage.sdk_sources`, with
    the add-on zip left out (`zips=False`): in a release the add-on is a
    component of its own, and one artifact carried twice is two things that
    have to be kept equal.
    """
    written = 0
    for arcname, path in (contents.sdk_files() if exploring else
                          explorerpackage.sdk_sources(prefix="", zips=False)):
        dst = os.path.join(product, arcname.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(path, dst)
        written += 1
    return {"files": written,
            "packages": list(explorerpackage.SOURCE_PACKAGES)}


def carries_icon(exe: str, ico: str = "") -> bool:
    """Whether every picture of the icon file is in the program file.

    ``True`` without an icon file: PyInstaller's own icon is then what was asked for.
    """
    try:
        with open(ico or appicon.ICO, "rb") as fh:
            wanted = appicon.pictures(fh.read())
    except FileNotFoundError:
        return True
    with open(exe, "rb") as fh:
        held = fh.read()
    return all(png in held for png in wanted)


def build(out: str, python: str = "", clean: bool = False,
          exploring: bool = False) -> dict:
    """Freeze into `out` and return the summary. `out` is created.

    `exploring` leaves out every module on the author surface and every SDK
    module no explore module reaches (:mod:`srcexplorer.packaging.contents`).
    """
    if not exploring:
        # The Progress Atlas ships only with the full build.
        from srcsdk.tools import progress
        try:
            progress.require_fresh()
        except ValueError as exc:
            raise FreezeRefused(str(exc)) from exc
    interpreter = freeze_python(python)
    out = os.path.abspath(out)
    product = explorerpackage.frozen_path(out)
    work = os.path.join(out, "_build")
    if os.path.isdir(product):
        shutil.rmtree(product)
    os.makedirs(out, exist_ok=True)
    cmd = [interpreter, "-m", "PyInstaller", "--noconfirm",
           "--distpath", out, "--workpath", work, SPEC]
    if clean:
        cmd.insert(3, "--clean")
    env = dict(os.environ)
    # The caller's modules are not the program's. A hidden run of the tests puts
    # a silent `winsound` first (`_suite/quiet`), and 1.18.0, built in one,
    # carried it in place of Python's own.
    env.pop("PYTHONPATH", None)
    env["SRC_FREEZE_REPORT"] = os.path.join(out, "prune-report.txt")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["SRC_FREEZE_SURFACE"] = surface.EXPLORE if exploring else ""
    # Where any bytecode the analysis writes goes instead of beside the
    # source: `sys.pycache_prefix` is honored even by a process that was not
    # told to skip bytecode, which is the half `PYTHONDONTWRITEBYTECODE`
    # cannot cover for a child somebody else starts. See `sweep_bytecode`.
    env["PYTHONPYCACHEPREFIX"] = os.path.join(work, "pycache")
    before = pycache_dirs(ROOT)
    print("$ " + " ".join(cmd), flush=True)
    code = subprocess.call(cmd, cwd=ROOT, env=env)
    swept = sweep_bytecode(before, ROOT)
    if code != 0:
        raise FreezeRefused("PyInstaller exited %d; nothing was assembled"
                            % code)
    if not os.path.isdir(product):
        raise FreezeRefused(
            "PyInstaller reported success and %s does not exist" % product)
    exe = os.path.join(product, explorerpackage.FROZEN_EXE)
    if not os.path.isfile(exe):
        raise FreezeRefused(
            "the freeze produced no %s, so this directory has no entry point"
            % explorerpackage.FROZEN_EXE)
    if not carries_icon(exe):
        raise FreezeRefused("the program file does not carry the icon in "
                            "srcexplorer/theme/app-icon")
    # Before anything is counted: a product that carries an isolation
    # manifest cannot start where its DLL paths reach 251 characters (see
    # "isolation manifests" above). Refused, not shipped, if one cannot move.
    parked = park_isolation_manifests(product, exe)
    left = isolation_manifest_census(product)
    if left:
        raise FreezeRefused("isolation manifests left after parking: %s"
                            % ", ".join(left[:8]))
    summary = {"interpreter": interpreter, "product": product,
               "exe": explorerpackage.FROZEN_EXE,
               "isolation_manifests_parked": parked,
               "bytecode_swept": [os.path.relpath(p, ROOT).replace(os.sep, "/")
                                  for p in swept],
               "surface": surface.EXPLORE if exploring else surface.AUTHOR,
               "sdk": copy_sdk_source(product, exploring)}
    summary["frozen"] = _census(product)
    summary["top_level"] = sorted(os.listdir(product))
    # The build directory is PyInstaller's scratch and is not the product.
    shutil.rmtree(work, ignore_errors=True)
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=explorerpackage.frozen_dist_dir(),
                    help="where the product directory lands "
                         "(default: %(default)s)")
    ap.add_argument("--python", default="",
                    help="the interpreter to freeze with")
    ap.add_argument("--surface", choices=surface.SURFACES,
                    default=surface.AUTHOR,
                    help="explore: a build that opens, shows, and exports, "
                         "with no authoring module in it (default: both)")
    ap.add_argument("--clean", action="store_true",
                    help="pass --clean to PyInstaller")
    ap.add_argument("--json", action="store_true",
                    help="print the summary as JSON and nothing else")
    args = ap.parse_args(list(sys.argv[1:] if argv is None else argv))
    try:
        summary = build(args.out, args.python, args.clean,
                        args.surface == surface.EXPLORE)
    except FreezeRefused as exc:
        sys.stderr.write("REFUSED: %s\n" % exc)
        return 2
    if args.json:
        json.dump(summary, sys.stdout, indent=1, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    print("%s\n  %d file(s), %.1f MiB\n  sdk source %d file(s)\n"
          "  bytecode swept from the checkout: %d directory(ies)"
          % (summary["product"], summary["frozen"]["files"],
             summary["frozen"]["mib"], summary["sdk"]["files"],
             len(summary["bytecode_swept"])))
    for name in summary["top_level"]:
        print("  %s" % name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
