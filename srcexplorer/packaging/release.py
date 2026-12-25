r"""EXPLORE surface. Assemble the exploring build into something to download.

    python -m srcexplorer.packaging.release --product DIR/SRCExplorer --out DIR

``--product`` is what ``packaging.build --surface explore`` froze. The result,
in ``--out``::

    SRC-Explorer-<version>-win64/        the folder a person extracts
        SRC Explorer.exe                 start here
        README.txt  LICENSE.txt  MANIFEST.json
        LICENSES/                        third-party notices and texts
        _internal/  srcsdk/  semantics/  retail/  tools/ffmpeg/
    SRC-Explorer-<version>-win64.zip     that folder
    SRC-Explorer-<version>-source.zip    the source of this very build
    SHA256SUMS.txt

**It refuses, and never warns.** A package is not written when it would hold

* a module of the author surface, an SDK module no explore module reaches, or
  a word of the window that belongs to authoring in the guides;
* game data, or the game's own loading pictures;
* a third-party file its notices do not name, or a notice whose license text
  is missing;
* anything that names the machine or the person that built it.

The checks are ``srcsdk.tools.rcbuild``'s, asked of this layout; the notices
are the full build's, cut down to what this build carries, so there is one
place where a component's version and license are written.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import zipfile

from .. import surface
from . import closure, contents

ROOT = closure.ROOT
PROJECT = os.path.dirname(ROOT)
LICENSES = os.path.join(ROOT, "srcexplorer", "packaging", "licenses")
#: rcbuild's rules read paths under the full release's folder for the product.
AS_FULL = "explorer/SRCExplorer/"
#: One date for every zip entry, so the same build gives the same archive.
ZIP_DATE = (2026, 1, 1, 0, 0, 0)

#: License texts only the full build needs.
NOT_NEEDED = ("DOTNET-LICENSE.txt", "DOTNET-THIRD-PARTY-NOTICES.txt",
              "TCL-TK-LICENSE.txt", "THIRD_PARTY_NOTICES.md")


class Refused(RuntimeError):
    """This package may not be written, and the message says why."""


def version() -> str:
    from srcsdk.core import version as version_mod
    return version_mod.EXPLORER_VERSION


def stem() -> str:
    return "SRC-Explorer-%s" % version()


# ------------------------------------------------------------------ notices --
def notices(text: str, planned: list[str], sources: dict[str, str]) -> str:
    """The full build's notices, cut to what ``planned`` carries."""
    from srcsdk.tools import rcbuild
    held: dict[str, list[str]] = {}
    changed: dict[str, list[str]] = {}
    for rel in planned:
        for key in rcbuild.third_party_of(AS_FULL + rel):
            held.setdefault(key, []).append(rel)
        if rel.lower().endswith(rcbuild.BINARY_SUFFIXES):
            ids = rcbuild.manifest_ids(sources[rel])
            if ids and rcbuild.PARKED_MANIFEST_ID in ids:
                keys = rcbuild.third_party_of(AS_FULL + rel)
                key = "cpython" if "cpython" in keys else sorted(keys)[0]
                changed.setdefault(key, []).append(rel)
    text = text.replace(AS_FULL, "")
    sections = re.split(r"(?m)^(?=## )", text)
    part = {s.splitlines()[0][3:]: s for s in sections[1:]}

    names = {}
    table = []
    for line in part["Components"].splitlines()[1:]:
        if line.startswith("| `"):
            key = line.split("`")[1]
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            names[key] = "%s %s" % (cells[1].split(" (")[0], cells[2])
            if key not in held:
                continue
        table.append(line)
    missing = sorted(set(held) - set(names))
    if missing:
        raise Refused("the notices have no row for %s" % ", ".join(missing))

    explained = [line for line in part["Modified binaries"].splitlines()
                 if re.match(r"- \*\*(What changed|Why|What it costs|"
                             r"Their source)\.\*\*", line)]
    if len(explained) != 4:
        raise Refused("the notices' Modified binaries section changed shape")
    count = sum(map(len, changed.values()))
    lines = ["- **%s** (`%s`): %s." % (
        names[key], key, ", ".join("`%s`" % r for r in sorted(rels)))
        for key, rels in sorted(changed.items())]

    def about_held(line: str) -> bool:
        """Keep a remark unless it is about something this build lacks."""
        absent = {".NET": "dotnet-runtime", "BPatcher": "dotnet-runtime",
                  "XZ Utils": "xz", "Tcl": "tcl-tk"}
        head = line.split(":**")[0].split(".**")[0]
        return not any(word in head and key not in held
                       for word, key in absent.items())

    facts = [line for line in part["Where each fact comes from"].splitlines()[1:]
             if about_held(line)]
    out = [
        "# Third-party notices", "",
        "SRC Explorer carries the third-party components below. Each row names "
        "the component's version, its license, where its source is published, "
        "and the file in this package that holds its license text. Paths are "
        "relative to the folder that holds *SRC Explorer.exe*.", "",
        "SRC Explorer itself is this project's own work, under the GNU General "
        "Public License, version 3 or (at your option) any later version "
        "(`LICENSE.txt`). Its source is published beside every download.", "",
        "## Components", *table, "",
        "## Modified binaries", "",
        "%d of the binaries above are not byte-identical to the copies their "
        "projects publish. In each, one resource identifier was changed by the "
        "step that builds SRC Explorer (`park_isolation_manifests` in "
        "`srcexplorer/packaging/build.py`), and nothing else:" % count, "",
        *explained, "",
        "The PSF license asks a work based on Python to include a brief summary "
        "of the changes made to it, and the LGPL, through section 5a of the GPL "
        "it incorporates, asks a modified work to carry prominent notices "
        "stating that it was modified, with a relevant date. This section is "
        "that summary and that notice; the change was first made on 2026-12-10. "
        "The files:", "", *lines, "",
        "## Where each fact comes from", *facts, ""]
    open_points = part.get("What is not settled")
    if open_points:
        rest = [line for line in open_points.splitlines()[1:]
                if line.startswith("- ") and about_held(line)]
        if rest:
            out += ["## What is not settled", "", *rest, ""]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


# ------------------------------------------------------------------- checks --
def frozen_modules(exe: str) -> set[str]:
    """The names in the executable's module archive, read with PyInstaller's
    own reader, so the answer is about the file and not about the spec."""
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(exe)
    names: set[str] = set()
    for name, entry in archive.toc.items():
        if entry[4] == "z":
            names |= set(archive.open_embedded_archive(name).toc)
    return names


def wrong_modules(names: set[str]) -> list[str]:
    """Author modules and unused libraries found in a frozen archive."""
    return sorted(n for n in names
                  if n in contents.left_out()
                  or n.split(".")[0] in contents.UNUSED_LIBRARIES
                  or n in contents.UNUSED_LIBRARIES)


def check_product(product: str) -> list[tuple[str, str]]:
    """``[(path in the package, path on disk)]`` of a good product."""
    from srcsdk.tools import explorerpackage, rcbuild
    exe = os.path.join(product, explorerpackage.FROZEN_EXE)
    if not os.path.isfile(exe):
        raise Refused("%s holds no %s" % (product, explorerpackage.FROZEN_EXE))
    modules = frozen_modules(exe)
    bad = wrong_modules(modules)
    if bad:
        raise Refused("the executable holds what an exploring build leaves "
                      "out: %s" % ", ".join(bad[:20]))
    lost = sorted(set(contents.exploring_modules()) - modules
                  - {"srcexplorer.__main__", "srcexplorer.packaging",
                     "srcexplorer.packaging.entry"})
    if lost:
        raise Refused("the executable lacks explore modules: %s"
                      % ", ".join(lost[:20]))
    files = []
    for base, dirs, names in os.walk(product):
        dirs.sort()
        for name in sorted(names):
            path = os.path.join(base, name)
            files.append((os.path.relpath(path, product).replace(os.sep, "/"),
                          path))
    held = {rel for rel, _p in files
            if rel.split("/")[0] in closure.SDK_PACKAGES}
    wanted = dict(contents.sdk_files())
    if held != set(wanted):
        raise Refused("the SDK beside the executable is not this tree's: %s"
                      % ", ".join(sorted(held ^ set(wanted))[:12]))
    for rel, path in wanted.items():
        with open(path, "rb") as a, open(os.path.join(product, rel), "rb") as b:
            if a.read() != b.read():
                raise Refused("%s differs from this tree: freeze again" % rel)
    for rel, path in files:
        if "/loading/" in rel and rel.endswith(".png"):
            raise Refused("%s is the game's own picture" % rel)
        rcbuild.refuse_game_data(path, rel, enumerated=True)
    rcbuild.refuse_development_material([(p, r) for r, p in files])
    return files


# ----------------------------------------------------------------- assembly --
def _copy(files, folder) -> None:
    for rel, src in files:
        dst = os.path.join(folder, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)


def _write(folder: str, rel: str, text: str) -> tuple[str, str]:
    path = os.path.join(folder, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return rel, path


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 22), b""):
            digest.update(block)
    return digest.hexdigest()


def _zip(folder: str, target: str, top: str) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED,
                         compresslevel=9) as out:
        for base, dirs, names in os.walk(folder):
            dirs.sort()
            for name in sorted(names):
                path = os.path.join(base, name)
                rel = os.path.relpath(path, folder).replace(os.sep, "/")
                info = zipfile.ZipInfo("%s/%s" % (top, rel), ZIP_DATE)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                with open(path, "rb") as fh:
                    out.writestr(info, fh.read())


def readme() -> str:
    with open(os.path.join(ROOT, "srcexplorer", "packaging", "README.txt"),
              encoding="utf-8") as fh:
        text = fh.read()
    from srcsdk.core import version as version_mod
    return text.replace("{version}", version_mod.explorer_version())


def license_files() -> list[tuple[str, str]]:
    from srcsdk.tools import rcbuild
    out = [("LICENSES/" + name, os.path.join(LICENSES, name))
           for name in sorted(os.listdir(LICENSES)) if name not in NOT_NEEDED]
    # Found from this tree and not from a folder named ``Software``: the
    # source archive has another name wherever it is unpacked.
    out += [("LICENSES/" + name, os.path.join(ROOT, *rel.split("/")[1:]))
            for rel, name in rcbuild.LICENSE_EXTRAS
            if contents.with_pane() or contents.PANE_FOLDER not in rel]
    return out


def ffmpeg_files() -> list[tuple[str, str]]:
    from srcsdk.tools import rcbuild
    folder = os.path.join(ROOT, "tools", "ffmpeg")
    rcbuild.refuse_unshippable_ffmpeg(os.path.join(folder, rcbuild.FFMPEG_EXE))
    return [("tools/ffmpeg/" + name, os.path.join(folder, name))
            for name in rcbuild.FFMPEG_PARTS]


def source_files() -> list[tuple[str, str]]:
    """The source of this build and of how it is made: the explore modules,
    the SDK they reach, the packaging, the guides, the theme's drawings."""
    known = closure.sources()
    edges = closure.graph()
    out = dict(contents.sdk_files(edges))
    packaging = {m for m in surface.MODULES
                 if m.startswith("srcexplorer.packaging")}
    # The two scripts lean on the SDK's own release checks, which the
    # program itself never runs.
    modules = set(contents.exploring_modules()) | set(
        closure.reached(packaging, edges))
    for module in modules:
        path = known.get(module)
        if path:
            out[os.path.relpath(path, ROOT).replace(os.sep, "/")] = path
    for folder in ("srcexplorer/guides", "srcexplorer/theme",
                   *([contents.PANE_FOLDER] if contents.with_pane() else []),
                   "srcexplorer/packaging",
                   "tools/ffmpeg", "tools/qt-ffmpeg"):
        base = os.path.join(ROOT, *folder.split("/"))
        for here, dirs, names in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for name in sorted(names):
                rel = os.path.relpath(os.path.join(here, name), ROOT)
                rel = rel.replace(os.sep, "/")
                # The package's own modules came from the surface table above;
                # the tools' scripts are not modules and come from here.
                module = name.endswith(".py") and rel.startswith("srcexplorer/")
                if module or name.endswith((".pyc", ".exe")) \
                        or name == "ICONS.md" or "/loading/" in rel:
                    continue
                out[rel] = os.path.join(here, name)
    out["LICENSE"] = os.path.join(ROOT, "LICENSE")
    out["BUILDING.md"] = os.path.join(ROOT, "srcexplorer", "packaging",
                                      "BUILDING.md")
    return sorted(out.items())


def assemble(product: str, out: str) -> dict:
    """Write the package, its source, and their digests into ``out``."""
    from srcsdk.tools import rcbuild
    base = stem()
    folder = os.path.join(out, base + "-win64")
    if os.path.exists(folder):
        raise Refused("%s exists; name an empty folder" % folder)
    files = check_product(product)
    # The guides are inside the frozen package; the source of truth is here.
    files += ffmpeg_files() + license_files()
    files.append(("LICENSE.txt", os.path.join(ROOT, "LICENSE")))
    sources = dict(files)
    if len(sources) != len(files):
        raise Refused("two files claim one path in the package")

    with open(os.path.join(LICENSES, "THIRD_PARTY_NOTICES.md"),
              encoding="utf-8") as fh:
        text = notices(fh.read(), sorted(sources), sources)
    source_folder = os.path.join(out, base + "-source")
    try:
        return _written(out, folder, source_folder, files, sources, text)
    except BaseException:
        # A refused package must not be lying there looking like one.
        for path in (folder, source_folder):
            shutil.rmtree(path, ignore_errors=True)
        raise


def _reviewed(folder: str, found: list[dict]) -> list[dict]:
    """``found`` without what ``rcauditmarkers`` accepts: Qt's network library
    holds the four texts that open a key file, and no key. That rule names one
    exact file by its digest, at its place in the full release."""
    from srcsdk.tools import rcauditmarkers
    rest = []
    for rel in sorted({f["path"] for f in found}):
        rows = [dict(f, path=AS_FULL + rel) for f in found if f["path"] == rel]
        with open(os.path.join(folder, *rel.split("/")), "rb") as fh:
            kept, _receipt = rcauditmarkers.adjudicate(
                AS_FULL + rel, fh.read(), rows)
        rest += [dict(f, path=rel) for f in kept]
    return rest


def _written(out, folder, source_folder, files, sources, text) -> dict:
    from srcsdk.tools import rcbuild
    os.makedirs(folder)
    _copy(files, folder)
    sources.update([
        _write(folder, "LICENSES/THIRD_PARTY_NOTICES.md", text),
        _write(folder, "README.txt", readme())])

    def as_full(rel: str) -> str:
        return rel if rel.startswith("LICENSES/") else AS_FULL + rel

    planned = {as_full(rel): path for rel, path in sources.items()}
    # The rules know the full release's layout, one folder deeper.
    problems = rcbuild.third_party_problems(
        sorted(planned), text.replace("`tools/ffmpeg/",
                                      "`%stools/ffmpeg/" % AS_FULL), planned)
    if problems:
        raise Refused("the notices do not describe this package: %s"
                      % "; ".join(problems[:12]))

    manifest = {
        "name": "SRC Explorer", "version": version(),
        "surface": surface.EXPLORE,
        "files": [{"path": rel, "bytes": os.path.getsize(path),
                   "sha256": _sha256(path)}
                  for rel, path in sorted(
                      (rel, os.path.join(folder, *rel.split("/")))
                      for rel in sources)]}
    _write(folder, "MANIFEST.json", json.dumps(manifest, indent=1) + "\n")

    _copy(source_files(), source_folder)
    # The scanner belongs to the project's own publishing, and a person who
    # builds from the source archive has no builder's name to look for.
    scanner = os.path.join(ROOT, "publication", "publicaudit.py")
    for path in (folder, source_folder) if os.path.isfile(scanner) else ():
        found = _reviewed(path, rcbuild.personal_data(path, PROJECT))
        if found:
            raise Refused("this package says who or what built it: %s" % "; ".join(
                "%s [%s] %s" % (f["path"], f["rule"], f["detail"])
                for f in found[:12]))

    made = []
    for path in (folder, source_folder):
        target = path + ".zip"
        _zip(path, target, os.path.basename(path))
        made.append(target)
    with open(os.path.join(out, "SHA256SUMS.txt"), "w", encoding="ascii",
              newline="\n") as fh:
        for target in made:
            fh.write("%s  %s\n" % (_sha256(target), os.path.basename(target)))
    return {"folder": folder, "files": len(manifest["files"]),
            "bytes": sum(f["bytes"] for f in manifest["files"]),
            "archives": {os.path.basename(t): os.path.getsize(t) for t in made}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--product", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    from srcsdk.tools import rcbuild
    try:
        made = assemble(os.path.abspath(args.product), os.path.abspath(args.out))
    except (Refused, rcbuild.RCRefused) as exc:
        sys.stderr.write("REFUSED: %s\n" % exc)
        return 2
    json.dump(made, sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
