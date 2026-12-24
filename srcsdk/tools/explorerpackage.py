r"""
srcsdk.tools.explorerpackage — build the legacy SDK source archive.

    python -m srcsdk.tools.explorerpackage            # build if stale
    python -m srcsdk.tools.explorerpackage --force    # always rebuild
    python -m srcsdk.tools.explorerpackage --check    # stale? exit 1 if so

**Closes L-2's last clause.** A version constant, an About box and a log line
say which build a tester is running; they do not make a build exist. Until
this module there was no artifact to hand anybody, so *"the released
Explorer"* meant whatever source checkout was on the machine — and two
testers reporting the same bug could be running different code with no way to
find out.

What it is, and what it deliberately is not
-------------------------------------------
This module builds an SDK source zip and measures its packaged source.
The archive contains the importable SDK packages and the Blender add-on,
without the Qt application or its checkout launcher. The Explorer release
uses the frozen product and separate SDK components through `tools.rcbuild`.
The source zip remains available for source inspection and package checks.

Determinism, and why it is not decoration
-----------------------------------------
Unchanged source produces a **byte-identical** zip: entries are sorted, mtimes
are fixed, and compression is fixed. That is what lets `tools.releasefence`
pin the artifact by digest — a release fence over a zip whose bytes move with
the clock pins nothing — and what makes `is_stale()` a measurement rather
than a habit, exactly as `tools.blenderpackage` already does for the add-on.

What is left out, and why
-------------------------
`tests/`, `fixtures/` and `experiments/` are development material: a tester
neither runs them nor benefits from downloading them, and `fixtures/` in
particular can carry game-derived bytes. **No game data of any kind is
packaged**. Package sources admit `.py`, `.mjs`, `.md`, `.cmd`, `.json`,
`.txt` and `.toml`; generated text views and release metadata are explicitly
enumerated separately.

Stdlib-only.
"""
import hashlib
import io
import os
import sys
import zipfile

from ..core import version as version_mod

#: Fixed timestamp for every entry. Any real date makes the artifact's bytes a
#: function of when it was built.
ZIP_DATE = (1980, 1, 1, 0, 0, 0)

#: Directories under the package that never ship.
EXCLUDE_DIRS = ("__pycache__", "tests", "fixtures", "experiments", ".git")

#: Suffixes that may appear in the archive. Anything else is a defect, not a
#: silent inclusion — this is what keeps game data out.
ALLOWED_SUFFIXES = (".py", ".mjs", ".md", ".cmd", ".json", ".txt", ".toml")

# Generated Atlas views are project-owned text, explicitly enumerated rather
# than admitting arbitrary HTML/SVG or game assets into the product.
ATLAS_VIEWS = frozenset((
    "srcsdk/knowledge/progress_template.html",
    "srcsdk/progress/index.html", "srcsdk/progress/progress.svg",
    "srcsdk/progress/badges/vehicle_geometry_contexts.svg",
    "srcsdk/progress/badges/native_edit_contexts.svg",
    "srcsdk/progress/badges/declared_runtime_journeys.svg",
    "srcsdk/progress/badges/registered_codec_writers.svg",
    "srcsdk/progress/badges/runtime_certified_contexts.svg",
))

#: Where the digest of the packaged sources is recorded, inside the zip.
STAMP = "SRCExplorer/BUILD.json"


def package_root():
    """`Software/`, which holds `srcsdk/` and `SRCExplorer.cmd`."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(here, os.pardir, os.pardir))


def dist_dir():
    return os.path.join(package_root(), "srcsdk", "dist")


def package_name(version=None):
    return "SRCExplorer-%s.zip" % (version or version_mod.EXPLORER_VERSION)


def package_path(version=None):
    return os.path.join(dist_dir(), package_name(version))


#: The three packages that ship as importable source. One tuple, read by the
#: zip below, by the frozen build (`srcexplorer.packaging.build`) and by the
#: release's `sdk` component (`tools.rcbuild`), so a package that stops
#: shipping stops shipping in all three at once.
SOURCE_PACKAGES = ("srcsdk", "semantics", "retail")

#: The frozen product's directory name and its executable (register RC-P4).
#: Written here rather than in the freezer because `tools.rcbuild` has to name
#: the same directory to gather it, and a name spelled in two modules is the
#: defect `components()`'s own comment records about the add-on's archive.
#: The executable is named after the product so a person reading a task list
#: sees the product, not a build label.
FROZEN_DIR = "SRCExplorer"
FROZEN_EXE = "%s.exe" % version_mod.EXPLORER_NAME


def frozen_dist_dir():
    """`Software/srcexplorer/dist` — where a freeze lands by default.

    Gitignored (`/srcexplorer/dist/`, anchored so `srcsdk/dist` stays tracked
    as it is — register RC-P2's lesson), because a frozen build is an output
    and a hundred megabytes of it in the history is not a source tree.
    """
    return os.path.join(package_root(), "srcexplorer", "dist")


def frozen_path(out=None):
    """The frozen product directory: `<out or the default>/SRCExplorer`."""
    return os.path.join(out or frozen_dist_dir(), FROZEN_DIR)


def sdk_sources(prefix="SRCExplorer/", zips=True):
    """The importable source that ships, as `(name, absolute path)`, sorted.

    `zips` carries the one narrow exception the archive has always had (the
    add-on's installable zip under `srcsdk/dist/`); the frozen build asks for
    it `False`, because in a release the add-on is a component of its own and
    two copies of one artifact in one bundle is two things to keep equal.
    """
    root = package_root()
    out = []
    pkg = os.path.join(root, SOURCE_PACKAGES[0])
    for dirpath, dirnames, filenames in os.walk(pkg):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIRS)
        for name in sorted(filenames):
            ext = os.path.splitext(name)[1].lower()
            if ext not in ALLOWED_SUFFIXES and os.path.relpath(
                    os.path.join(dirpath, name), root).replace(os.sep, "/") not in ATLAS_VIEWS:
                # **One exception, and it is narrow.** The Blender add-on's
                # installable zip ships, because the README tells a tester to
                # install it and a README naming a file the archive does not
                # hold is the frontend-lags-backend defect in a text file.
                # The Explorer's own archive is excluded by name, or building
                # it would package its predecessor.
                if not (zips and ext == ".zip"
                        and os.path.basename(dirpath) == "dist"
                        and not name.startswith("SRCExplorer-")):
                    continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            out.append((prefix + rel, full))
    # **`semantics/` ships too, and it was missing.** The Objects tab is
    # built from `semantics.explorer`, which lives beside `srcsdk` rather than
    # inside it — deliberately, because the SDK may not depend on the
    # knowledge graph. `explorer_gui` guards the import and degrades to the
    # structural view when it is absent, which is right for a checkout with no
    # graph built and **wrong for a release**: measured in a clean room on
    # 2026-08-27, the packaged Explorer opened a car with no Objects tab at
    # all, and the guard made that look like a decision rather than an
    # omission. `Objects` is one of the fifteen panes the Modding workspace
    # shows, so an alpha tester lost it and had no way to know it existed.
    # **`retail/` ships too, and it was the Modding pane's whole absence.**
    # `retail.handling_domain` is the pane's one provider, and this tuple had
    # one entry, so RC1 through RC13 all built an Explorer with no editable
    # domain in it. The reason recorded for that on 2026-08-28 named two
    # obstacles and neither was there: `retail/` is a sibling of `srcsdk/`
    # **inside** this very root, and the data it needs is 216 KiB of this
    # project's own measurements, now in `retail/data/`. The values it shows
    # come from the user's own game, proven cell for cell — 4,928 of 4,928
    # across four builds. The sqlite symbol maps beside it never posed a
    # question: `ALLOWED_SUFFIXES` has always excluded them.
    for extra in SOURCE_PACKAGES[1:]:
        base = os.path.join(root, extra)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames
                                 if d not in EXCLUDE_DIRS)
            for name in sorted(filenames):
                if os.path.splitext(name)[1].lower() not in ALLOWED_SUFFIXES:
                    continue
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                out.append((prefix + rel, full))
    return sorted(out)


def sources():
    """Every file the legacy SDK source zip ships, as `(archive name, path)`.

    `sdk_sources` plus the add-on's installable zip. The checkout's Qt
    launcher is excluded because its application and environment do not ship
    in this archive. **The frozen product does not use this** --
    it takes `sdk_sources()` and nothing else -- and the zip this feeds is no
    longer a release component (register RC-P4, brief §108: one product). It
    is kept because `is_stale`, `source_hash` and `archive_digest` are how
    this module answers *has the SDK moved*, and three tests read it.
    """
    root = package_root()
    out = list(sdk_sources())

    # **The add-on ships beside the Explorer.** `tools.blenderpackage` writes
    # it to `Software/dist/`, outside the package walk above, and the README
    # tells a tester where to find it — a README naming a file the archive
    # does not hold is the frontend-lags-backend defect in a text file.
    try:
        from ..tools import blenderpackage
        addon = blenderpackage.package_path()
        if os.path.isfile(addon):
            out.append(("SRCExplorer/dist/" + os.path.basename(addon), addon))
    except Exception:                                       # noqa: BLE001
        pass
    return sorted(out)


def source_hash():
    """A digest of exactly what would be packaged, names included."""
    digest = hashlib.sha256()
    for arcname, path in sources():
        digest.update(arcname.encode("utf-8"))
        with open(path, "rb") as fh:
            digest.update(fh.read())
    return digest.hexdigest()


def sdk_source_hash():
    """The same digest over the source a frozen build carries."""
    digest = hashlib.sha256()
    for arcname, path in sdk_sources(prefix="", zips=False):
        digest.update(arcname.encode("utf-8"))
        with open(path, "rb") as fh:
            digest.update(fh.read())
    return digest.hexdigest()


def frozen_sdk_state(product):
    """What the SDK inside a frozen product is, against the checkout.

    Returns `(digest, missing, extra)`. `digest` is `sdk_source_hash`'s shape
    taken over the *copy*, so `digest != sdk_source_hash()` means the freeze
    is stale; `missing` names files the checkout ships and the copy lacks;
    `extra` names files the copy holds and the checkout does not — which is
    how a `.pyc` written by a launch is seen, since bytecode beside shipped
    source is a file no manifest names.

    An empty `missing` and `extra` with an equal digest is the one state a
    release may be assembled from: *"an RC assembled from a stale component
    is an RC of code nobody has"* applies to a frozen app exactly as it did
    to the zip.
    """
    wanted = sdk_sources(prefix="", zips=False)
    digest = hashlib.sha256()
    missing = []
    names = set()
    for arcname, _path in wanted:
        names.add(arcname)
        copy = os.path.join(product, arcname.replace("/", os.sep))
        if not os.path.isfile(copy):
            missing.append(arcname)
            continue
        digest.update(arcname.encode("utf-8"))
        with open(copy, "rb") as fh:
            digest.update(fh.read())
    extra = []
    for package in SOURCE_PACKAGES:
        base = os.path.join(product, package)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(dirnames)
            for name in sorted(filenames):
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, product).replace(os.sep, "/")
                if rel not in names:
                    extra.append(rel)
    return digest.hexdigest(), sorted(missing), sorted(extra)


def readme_text(members=None):
    ident = version_mod.identity()
    if members is None:
        members = {name for name, _path in sources()}
    addon_present = "SRCExplorer/dist/BABA.zip" in members
    blender_text = ("  Optional. Install dist/BABA.zip as the Blender add-on.\n\n"
                    if addon_present else
                    "  The Blender add-on is not included in this source archive.\n\n")
    return (
        "SRCSDK source archive\n"
        "=====================\n\n"
        "WHAT THIS IS\n"
        "  Importable SDK source, retail tools, and semantic helpers for\n"
        "  Criterion engine assets. This archive does not contain the\n"
        "  Qt Explorer application or its Python environment.\n\n"
        "USING THE SDK\n"
        "  Extract the archive and run Python from this directory so\n"
        "  srcsdk, retail, and semantics are importable. See srcsdk/README.md.\n"
        "  Use the frozen Explorer release for the desktop application.\n\n"
        "REQUIREMENT\n"
        "  Python 3.9 or newer is required for the SDK. Optional .mjs\n"
        "  utilities require Node.js; track acceptance requires\n"
        "  node:zlib.crc32. Built and tested against Python %s.\n\n"
        "BLENDER\n"
        "%s"
        "VERSIONS\n%s\n"
        % (ident["python"], blender_text,
           "\n".join("  %-22s %s" % (k, v) for k, v in version_mod.lines())))

def build(path=None, force=False):
    """Write the archive. Returns its path. Deterministic."""
    path = path or package_path()
    if not force and not is_stale(path):
        return path
    outdir = os.path.dirname(path)
    if outdir and not os.path.isdir(outdir):
        os.makedirs(outdir)
    rows = sources()
    names = [name for name, _full in rows]
    if len(set(names)) != len(names):
        raise ValueError("Duplicate source archive member")
    digest = hashlib.sha256()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for arcname, full in rows:
            info = zipfile.ZipInfo(arcname, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with open(full, "rb") as fh:
                data = fh.read()
            digest.update(arcname.encode("utf-8"))
            digest.update(data)
            zf.writestr(info, data)
        stamp = ("{\n \"product\": \"%s\",\n \"version\": \"%s\",\n"
                 " \"sdk_version\": \"%s\",\n \"source_sha256\": \"%s\"\n}\n"
                 % (version_mod.EXPLORER_NAME, version_mod.EXPLORER_VERSION,
                    version_mod.sdk_version(), digest.hexdigest()))
        for arcname, text in (("SRCExplorer/README.txt", readme_text(set(names))),
                              (STAMP, stamp)):
            info = zipfile.ZipInfo(arcname, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, text.encode("utf-8"))
    with open(path, "wb") as fh:
        fh.write(buf.getvalue())
    return path


def packaged_hash(path=None):
    """The source digest recorded inside the last archive, or `""`."""
    path = path or package_path()
    if not os.path.isfile(path):
        return ""
    try:
        with zipfile.ZipFile(path) as zf:
            import json
            return json.loads(zf.read(STAMP).decode("utf-8"))["source_sha256"]
    except Exception:                                       # noqa: BLE001
        return ""


def is_stale(path=None):
    """Whether the archive no longer matches the source. A measurement."""
    return packaged_hash(path) != source_hash()


def archive_digest(path=None):
    """The artifact's own SHA-256 — what a release fence pins."""
    path = path or package_path()
    if not os.path.isfile(path):
        return ""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--check" in argv:
        stale = is_stale()
        print("%s: %s" % (package_name(),
                          "STALE" if stale else "up to date"))
        return 1 if stale else 0
    path = build(force="--force" in argv)
    size = os.path.getsize(path)
    print("%s\n  %d file(s), %.1f KB\n  sha256 %s"
          % (path, len(sources()) + 2, size / 1024.0, archive_digest(path)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
