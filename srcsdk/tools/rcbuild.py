r"""
srcsdk.tools.rcbuild — assemble a release candidate: every shipped component,
pinned.

    python -m srcsdk.tools.rcbuild --name RC0 --internal
    python -m srcsdk.tools.rcbuild --name RC1
    python -m srcsdk.tools.rcbuild --check DIR

**What this closes.** `tools.explorerpackage` makes an Explorer zip and
`tools.blenderpackage` makes an add-on zip, and neither one is a *release*: a
tester handed the Explorer alone has no patcher, no add-on, no schema, no
documentation and no way to tell which of the three they are running against.
`tools.releasefence` records what those artifacts hash to but does not gather
them. This gathers them, writes a manifest naming each by digest, and produces
one directory a person can copy to another machine.

The distinction the brief draws, and it is the whole point
----------------------------------------------------------
An RC is **not evidence that anything in it is certified**. It is the artifact
certification is *about*. `--internal` stamps that into the manifest, the
README and the directory name, because an unstamped rehearsal bundle is
indistinguishable from a release the moment it leaves this directory:

    SRC RC0 — INTERNAL ONLY
    NOT FOR EXTERNAL TESTING

Determinism
-----------
Every component is copied byte for byte from an artifact some other module
built, and the manifest records that artifact's digest **and** the digest of
the copy. If the two ever differ, the copy is what shipped and the record is
what lied, so both are written. The RC's own digest is a hash over the sorted
`(relative path, sha256)` pairs, so it is a function of content and never of
the clock.

What is deliberately not here
-----------------------------
No game data. No retail image, no extracted asset, no fixture. The check that
enforces it is `_refuse_game_data`, and it looks at content as well as suffix
because a `.json` full of an ISO's sector map is game data with a permitted
extension.

No builder. Nothing in a bundle may name the account or the machine that
assembled it. `_refuse_personal_data` asks `publication/publicaudit.py`, which
opens the compressed members, bundles and archives a byte scan cannot read, and
`--audit DIR` asks the same question of a bundle that already exists.

No path a tester cannot click. A document that says *"pick
`blender/BurnoutAsset.zip`"* when the bundle holds `blender/BABA.zip` sends a
reader to a file that is not there, and until 2026-09-11 nothing in this module
could say so: a document was copied, hashed and never read.
`_refuse_dangling_file_reference` reads the copies under `docs/` and `schemas/`
— what ships, not what the checkout happens to hold — and refuses the release
naming the document, the line and the token. `--audit DIR` runs the same check
over a bundle that already exists.

Stdlib-only.
"""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import struct
import zipfile
import sys

from ..core import version as version_mod
from . import blenderpackage, explorerpackage, releasefence


#: Suffixes an RC may contain **in a component nobody enumerates**. Anything
#: else is refused rather than quietly copied — see `_refuse_game_data`.
#:
#: **It is not widened for the frozen Explorer** (register RC-P4). That
#: component holds 76 `.dll`, 28 `.pyd`, Tcl's `.msg` and `.enc`, and 629
#: files with no extension at all (measured on Explorer Next's PoC4), and
#: adding those suffixes here would open the one gate that keeps an `.iso` out
#: of a release for every component at once. An enumerated component is
#: exempt from THIS tuple and from nothing else: `_refuse_game_data` still
#: refuses a game-data suffix and still parses a `.json`, and every one of its
#: files is named with its digest in the manifest, which is the stronger
#: statement — a suffix list says what a file may be called, an enumeration
#: says which files exist.
ALLOWED = (".py", ".mjs", ".md", ".json", ".cmd", ".txt", ".toml", ".zip", ".exe",
           ".html", ".css", ".svg", ".bat", ".ps1", ".pdb")

#: Extensions that are game data by definition. Present so the refusal names
#: the thing it found instead of saying "unexpected file".
GAME_DATA = (".iso", ".bin", ".bgv", ".bgd", ".pss", ".psw", ".txd", ".hwd",
             ".lwd", ".rcx", ".xbe", ".elf", ".m2v", ".vlist", ".bpatch")


class RCRefused(ValueError):
    """A release candidate this tool will not assemble, carrying the reason."""


def _root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", "..", ".."))


#: How `MANIFEST.json` names a source that has no path relative to the tree.
OUTSIDE_THE_TREE = "(outside the tree)/"


def _source_spelling(path, root):
    """Where a shipped thing came from, as `MANIFEST.json` records it.

    Relative to the tree, in `/` spelling. A source on another Windows drive
    than the tree has no relative spelling (`os.path.relpath` raises
    `ValueError`: "path is on mount 'C:', start on mount 'E:'"), which stopped
    `build()` for a frozen product outside the checkout's drive. Its absolute
    path would ship the builder's folder in the manifest, so such a source is
    named by its last component under `OUTSIDE_THE_TREE` instead.
    """
    try:
        return os.path.relpath(path, root).replace(os.sep, "/")
    except ValueError:
        return OUTSIDE_THE_TREE + os.path.basename(os.path.normpath(path))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _refuse_game_data(path, rel, enumerated=False):
    """Refuse a file that is game data, by suffix or by content.

    **A permitted extension is not a permitted file.** The suffix list keeps
    an `.iso` out; it does nothing about a `.json` holding a disc's sector
    map, and that is the one a careless glob actually catches. So a `.json`
    is parsed and refused if it carries a key this project uses for extracted
    disc content.

    `enumerated` says this file belongs to a component whose every member is
    named with its digest in the manifest (register RC-P4). It relaxes the
    `ALLOWED` clause **and nothing else**: the game-data suffixes are still
    refused and the `.json` is still read, because those are the two checks
    that are about what the file *is*, and an enumeration says only which
    files exist.
    """
    suffix = os.path.splitext(rel)[1].lower()
    if suffix in GAME_DATA:
        raise RCRefused(
            "%s is %s, which is game data. A release candidate carries the "
            "tools, never the game." % (rel, suffix))
    if suffix not in ALLOWED and not enumerated:
        raise RCRefused(
            "%s has suffix %r and a release candidate may hold %s. Add the "
            "suffix here deliberately or leave the file out."
            % (rel, suffix, ", ".join(ALLOWED)))
    if suffix == ".json" and os.path.getsize(path) < (4 << 20):
        try:
            with io.open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
        except Exception:                                   # noqa: BLE001
            return
        if isinstance(doc, dict) and ("sectors" in doc or "lba" in doc):
            raise RCRefused(
                "%s names disc sectors, so it is extracted game data with a "
                "permitted extension" % rel)


#: Where the frozen Explorer lands inside an RC. **The path the Lane A
#: harnesses already know**: `cleanroomsmoke.py:30` and `rc_smoke.py:65` put
#: `<RC>/explorer/SRCExplorer` on `sys.path` and import `srcsdk` from it, and
#: 238 Lane A checks depend on that directory existing with the SDK inside it.
#: The frozen executable moves into the same directory rather than beside it,
#: so the release changes shape without changing the one path two harnesses
#: and every previous release agree on.
EXPLORER_DEST = os.path.join("explorer", explorerpackage.FROZEN_DIR)

#: The license texts and build provenance that are not under `srcexplorer/packaging/licenses`,
#: because their owner is the thing they license: the icon family carries its
#: own (the ISC terms require the file to travel with the drawings), so the
#: release reads it where the product reads it rather than keeping a copy.
LICENSE_EXTRAS = (
    # Qt Multimedia build provenance is owned with the third-party tools.
    ("Software/tools/qt-ffmpeg/QT-FFMPEG-BUILD.json", "QT-FFMPEG-BUILD.json"),
    ("Software/srcexplorer/theme/icons/LICENSE-lucide.txt",
     "LICENSE-lucide.txt"),
    # Microsoft's license for the WebView2 loader, kept beside the DLL.
    ("Software/srcexplorer/view3d/pane/WebView2Loader.LICENSE.txt",
     "WEBVIEW2-LOADER-LICENSE.txt"),
    # FFmpeg's own COPYING.LGPLv2.1, kept beside the executable it licenses.
    ("Software/tools/ffmpeg/" + "LICENSE", "LGPL-2.1.txt"),
)

#: The release's FFmpeg (`srcsdk.core.ffmpeg`), from `Software/tools/ffmpeg`.
#: It lands where the frozen Explorer looks for it, `tools/ffmpeg/` beside
#: the executable and the SDK. The files are named, not walked, so a source
#: tarball or build log left in that folder never ships.
FFMPEG_SOURCE = ("Software", "tools", "ffmpeg")
FFMPEG_DEST = os.path.join(EXPLORER_DEST, "tools", "ffmpeg")
FFMPEG_EXE = "ffmpeg.exe"
FFMPEG_PARTS = (FFMPEG_EXE, "LICENSE", "FFMPEG-LICENSE.txt", "README.md",
                "build.sh", "ffmpeg-buildconf.txt", "ffmpeg-L.txt")


#: One row per shipped component. A row is a dict because a component is no
#: longer always one file: the frozen Explorer is a directory of about 1,900,
#: and a 1,900-file component cannot be pinned by one hash.
#:
#: `parts` names the top-level entries a directory component claims. The two
#: components that share `<RC>/explorer/SRCExplorer` are disjoint by
#: construction because of it, and `build` refuses a freeze holding a
#: top-level entry no component claims — a new directory appearing inside the
#: product is then a refusal instead of an unnamed passenger.
def components(root=None, frozen=None):
    root = root or _root()
    frozen = frozen or explorerpackage.frozen_path()

    def at(*parts):
        return os.path.join(root, *parts)

    return (
        # **The product, frozen** (register RC-P4, brief §36 and §108). The
        # source zip that used to be here is gone: it needed the user's own
        # Python with tkinter, and there is one product now. The Tk Explorer
        # is still in the SDK source below — `tools/explorer_gui.py` and the
        # panels beside it are modules, and two of them are still imported for
        # tables the Qt shell reads — but nothing in a release starts it, and
        # the README says so.
        {"component": "explorer", "kind": "dir", "source": frozen,
         "dest": EXPLORER_DEST,
         "parts": ("_internal", explorerpackage.FROZEN_EXE),
         "enumerated": True,
         "entry": "%s/%s" % (EXPLORER_DEST.replace(os.sep, "/"),
                             explorerpackage.FROZEN_EXE),
         "purpose": "the Explorer, frozen: it needs no Python installed"},
        # **The SDK, still source** (register RC-P4). Lane A's in-process
        # sections and `cleanroomsmoke` import `srcsdk` out of this directory,
        # and dropping it would retire the only certification lane that runs
        # against a package. It is not a second copy of anything: the frozen
        # executable imports these same files from beside itself.
        {"component": "sdk", "kind": "dir", "source": frozen,
         "dest": EXPLORER_DEST,
         "parts": explorerpackage.SOURCE_PACKAGES,
         "enumerated": False,
         "purpose": "the SDK the Explorer runs on, as readable source"},
        # **Derived, not spelled.** The archive was `BurnoutAsset.zip`
        # and is `BABA.zip` since the add-on became BA²; a name written
        # here as well as in `blenderpackage` is two owners of one fact,
        # and this one refused the whole build the moment they diverged.
        {"component": "addon", "kind": "file",
         "source": at("Software", "dist", blenderpackage.PACKAGE),
         "dest": os.path.join("blender", blenderpackage.PACKAGE),
         "purpose": "the Blender add-on, installable through Preferences > "
                    "Add-ons"},
        {"component": "patcher", "kind": "file",
         "source": at("Software", "bpatcher", "dist", "BPatcher.exe"),
         "dest": os.path.join("patcher", "BPatcher.exe"),
         "purpose": "the released patcher that writes a disc"},
        # **The example the tutorials route to (defect S-15).** No RC ever
        # carried it, so *"Create a project from this example..."* was a dead
        # button in every release: `tutorialfixture.shipped_path` climbed for
        # a directory that the package did not contain.
        #
        # It ships as a ZIP rather than as a directory of loose files because
        # `ALLOWED` deliberately admits no `.blend`, and widening it would let
        # every binary in through the one gate that keeps game data out of a
        # release. One file, one already-permitted extension, and
        # `_refuse_game_data` keeps its meaning.
        {"component": "example", "kind": "file",
         "source": at("Software", "srcsdk", "dist", EXAMPLE_ZIP),
         "dest": os.path.join("examples", EXAMPLE_ZIP),
         "purpose": "the reference vehicle, opened by Create a project from "
                    "this example"},
        # **The obligation the frozen build creates** (register RC-P10). The
        # source zip redistributed nothing third-party and needed no license
        # folder; a frozen build carries Qt, PySide6, CPython and Tcl/Tk, and
        # the LGPL's notice and the PSF's and Tcl/Tk's copyright conditions
        # are conditions on *this* directory. The texts are copied verbatim
        # from where they were published and nothing here rewrites one.
        # **The decoder every compressed sound needs** (WMA, ATRAC3, XMA,
        # AC-3; `srcsdk.core.ffmpeg`). A minimal LGPL build of unmodified
        # FFmpeg source; `_refuse_unshippable_ffmpeg` holds it to
        # `ffmpeg.bundle_problems` before anything is copied. Enumerated
        # because FFmpeg's license file has no suffix.
        {"component": "ffmpeg", "kind": "dir", "source": at(*FFMPEG_SOURCE),
         "dest": FFMPEG_DEST, "parts": FFMPEG_PARTS, "enumerated": True,
         "purpose": "FFmpeg (LGPL v2.1+), run by the SDK to decode WMA, "
                    "ATRAC3, XMA and AC-3 sound"},
        {"component": "licenses", "kind": "dir",
         "source": at("Software", "srcexplorer", "packaging", "licenses"),
         "dest": "LICENSES", "parts": None, "enumerated": False,
         "extras": tuple((at(*rel.split("/")), dst)
                         for rel, dst in LICENSE_EXTRAS),
         "purpose": "the license texts this bundle is obliged to carry"},
    )


def component_files(row, root=None):
    """Every file a component ships, as `(absolute source, relative dest)`.

    One shape for four kinds of component, so `build`, the manifest and
    `--check` all read the same list rather than each walking in its own way.
    """
    root = root or _root()
    out = []
    if row["kind"] == "file":
        if os.path.isfile(row["source"]):
            out.append((row["source"], row["dest"].replace(os.sep, "/")))
        return out
    base = row["source"]
    parts = row.get("parts")
    names = sorted(parts) if parts else sorted(
        os.listdir(base) if os.path.isdir(base) else ())
    for name in names:
        path = os.path.join(base, name)
        if os.path.isfile(path):
            out.append((path, "%s/%s" % (row["dest"].replace(os.sep, "/"),
                                         name)))
            continue
        for walk_base, dirs, files in os.walk(path):
            dirs[:] = sorted(dirs)
            for fname in sorted(files):
                full = os.path.join(walk_base, fname)
                rel = os.path.relpath(full, base).replace(os.sep, "/")
                out.append((full, "%s/%s" % (row["dest"].replace(os.sep, "/"),
                                             rel)))
    for src, dst in row.get("extras", ()):
        if os.path.isfile(src):
            out.append((src, "%s/%s" % (row["dest"].replace(os.sep, "/"),
                                        dst)))
    return sorted(out, key=lambda r: r[1])


#: The reference vehicle, packed. Built by `pack_example` below.
EXAMPLE_ZIP = "SRCReferenceVehicle.zip"

#: Where the unpacked fixture lives in a checkout.
EXAMPLE_SOURCE = os.path.join("Public", "reference")

#: Never packed into the example: `out/` is the shipped copy's own build
#: history and would be read as the user's, and the rest is litter. The same
#: list `tools.tutorialfixture` skips when copying.
EXAMPLE_SKIP_DIRS = ("out", "__pycache__", ".git")
EXAMPLE_SKIP_SUFFIXES = (".blend1", ".blend2", ".pyc")


def pack_example(root=None, out=None):
    """Zip `Public/reference/` so an RC can carry it. Returns the path.

    Deterministic: entries sorted, and every member stamped with one fixed
    date, so two builds of one tree produce byte-identical bytes and an RC
    digest means what it says.
    """
    root = root or _root()
    src = os.path.join(root, EXAMPLE_SOURCE)
    out = out or os.path.join(root, "Software", "srcsdk", "dist",
                              EXAMPLE_ZIP)
    if not os.path.isdir(src):
        raise RCRefused(
            "%s does not exist, so there is no example to ship and the "
            "Tutorials tab's own button would be dead" % EXAMPLE_SOURCE)
    members = []
    for base, dirs, names in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in EXAMPLE_SKIP_DIRS)
        for name in sorted(names):
            if name.endswith(EXAMPLE_SKIP_SUFFIXES):
                continue
            path = os.path.join(base, name)
            members.append((path, os.path.relpath(path, src)))
    if not members:
        raise RCRefused("%s holds no files" % EXAMPLE_SOURCE)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, rel in sorted(members, key=lambda r: r[1].replace(os.sep,
                                                                    "/")):
            info = zipfile.ZipInfo(rel.replace(os.sep, "/"),
                                   date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with io.open(path, "rb") as fh:
                zf.writestr(info, fh.read())
    return out


#: Documentation an outside tester needs and can act on. Every entry is copied
#: verbatim; none is generated here, because a document written by the packager
#: is a document nobody maintains.
#: Shipped documents that are ENGINEERING RECORDS rather than instructions:
#: the limitations register behind the tester's page and the diagnostic-code
#: matrix. Both are copied into a release so a bug report can cite them, and
#: both are dense with the surfaces of the build each row was measured on --
#: the register names Tk controls in eleven rows (measured 2026-09-12 by
#: `tools.docgate` over the shipped set). A control-name gate over them
#: would fail on history, and rewriting a register's rows to the current
#: shell would be forging the measurement. So they ship under their
#: destination names with `kind: engineering-record` in the manifest, and
#: the gates that walk shipped prose (`docgate --shipped`, Lane A's DOCUMENTS
#: section) skip them BY NAME and print that they did. Adding a name here is
#: a decision that a tester may read stale control names in that file.
ENGINEERING_RECORDS = ("docs/KNOWN_LIMITATIONS_ENGINEERING.md",
                       "docs/DIAGNOSTIC_CODES.md")


def document_kind(rel):
    """What a shipped document is to a reader, from its destination name."""
    rel = rel.replace("\\", "/")
    if rel in ENGINEERING_RECORDS:
        return "engineering-record"
    if rel.startswith("docs/tutorials/"):
        return "walkthrough"
    if rel.startswith("schemas/"):
        return "schema"
    return "guide"


def documents(root=None):
    root = root or _root()
    rows = [
        # **The six an alpha tester actually needs, first.** The Explorer's
        # Help menu opens these by filename out of `docs/`, so a rename here
        # is a rename there — `tools.explorer_gui._HELP_DOCS` is the other
        # half and a test would rather have caught this than a tester.
        (os.path.join("Public", "alpha", "README.md"),
         os.path.join("docs", "README.md")),
        (os.path.join("Public", "alpha", "GETTING_STARTED.md"),
         os.path.join("docs", "GETTING_STARTED.md")),
        (os.path.join("Public", "alpha", "FIRST_VEHICLE_EDIT.md"),
         os.path.join("docs", "FIRST_VEHICLE_EDIT.md")),
        (os.path.join("Public", "alpha", "CREATE_A_VEHICLE.md"),
         os.path.join("docs", "CREATE_A_VEHICLE.md")),
        (os.path.join("Public", "alpha", "KNOWN_LIMITATIONS.md"),
         os.path.join("docs", "KNOWN_LIMITATIONS.md")),
        (os.path.join("Public", "alpha", "REPORT_A_BUG.md"),
         os.path.join("docs", "REPORT_A_BUG.md")),
        # **What THIS candidate changed and what it did not.** A hotfix that
        # repairs twelve reports and touches nothing else is only usable as a
        # hotfix if the tester can tell which of their findings still stand,
        # and that sentence has to travel inside the bundle rather than in
        # the message that linked it.
        (os.path.join("Public", "alpha", "RC13_HOTFIX_CHECKLIST.md"),
         os.path.join("docs", "WHAT_CHANGED_IN_THIS_RC.md")),
        (os.path.join("Public", "modelling", "B3_VEHICLE_MODELLER_ATLAS.md"),
         os.path.join("docs", "B3_VEHICLE_MODELLER_ATLAS.md")),
        (os.path.join("Public", "modelling", "b3-vehicle-atlas.html"),
         os.path.join("docs", "b3-vehicle-atlas.html")),
        (os.path.join("Software", "bpatcher", "README.md"),
         os.path.join("docs", "PATCHER_README.md")),
        (os.path.join("Software", "bpatcher", "FORMAT.md"),
         os.path.join("docs", "BPATCH_FORMAT.md")),
        (os.path.join("Software", "bpatcher", "CHANGELOG.md"),
         os.path.join("docs", "PATCHER_CHANGELOG.md")),
        # **The surface audit the 2026-09-11 removal asked for.**
        # `SRC_ALPHA_SURFACE_MATRIX.md` shipped under this name until then:
        # the 2026-08-28 hand-written matrix of the retired Tk Explorer,
        # whose inventory tool needs tkinter, so a tester read a support
        # statement about a program they do not have. It went out by
        # decision *"until a surface audit of the Qt Explorer exists"*, and
        # it stays in `Reversing/Documentation` as a historical record.
        #
        # This is that audit, and it is the one document here that is
        # generated rather than written: `tools.supportedsurface` renders it
        # from four owners -- `PUBLIC_TASKS.md`'s tiers, the Qt shell's own
        # control table, `publicparity.measure()` and `core.version` -- so
        # the failure that retired the old one ("v3 frozen, 1.2.0" beside a
        # 1.5.0 patcher changelog in the same bundle) is not expressible.
        # The rule this file opens with still holds: the packager writes
        # nothing, and `supportedsurface --check` is what keeps the copy in
        # `Public/alpha` current before it is sealed.
        # **The capability contract's own page** (RC21 Candidate 2):
        # generated by `tools.capabilitypages` from `core.productcap`, the
        # record the Explorer's buttons read, and checked before sealing.
        (os.path.join("Public", "alpha", "CAPABILITY_MATRIX.md"),
         os.path.join("docs", "CAPABILITY_MATRIX.md")),
        (os.path.join("Public", "alpha", "SUPPORTED_SURFACE.md"),
         os.path.join("docs", "SUPPORTED_SURFACE.md")),
        (os.path.join("Reversing", "Documentation",
                      "B2_TRACK_REPLACEMENT_RC_SCOPE.md"),
         os.path.join("docs", "B2_TRACK_REPLACEMENT_RC_SCOPE.md")),
        (os.path.join("Reversing", "Documentation",
                      "B2_FRESH_TRACK_ENVIRONMENT.md"),
         os.path.join("docs", "B2_FRESH_TRACK_ENVIRONMENT.md")),
        # **Renamed on the way in.** `docs/KNOWN_LIMITATIONS.md` is now the
        # tester's page; this is the engineering register behind it, and two
        # files landing on one name silently shipped whichever was copied
        # last.
        (os.path.join("Reversing", "Documentation",
                      "SRC_KNOWN_LIMITATIONS.md"),
         os.path.join("docs", "KNOWN_LIMITATIONS_ENGINEERING.md")),
        (os.path.join("Reversing", "Documentation",
                      "SRC_FAILURE_MATRIX_2026-08-26.md"),
         os.path.join("docs", "DIAGNOSTIC_CODES.md")),
    ]
    # **The ten walkthroughs, derived from the index rather than listed
    # here.** `tutorialtable.TUTORIALS` is what the Tutorials tab offers and
    # what `_help_path` opens; a second list in the packager is how a release
    # comes to carry nine of ten, which is the Help menu's own historic
    # defect — six live entries in the checkout and six disabled ones in the
    # release — moved to a tab that does not exist yet in that build.
    #
    # **The table, not the panel** (RC-P1). This asked `tutorialpanel`, which
    # imports `tkinter` at module level, so packaging a release needed a
    # working Tcl/Tk — and the `except` below meant a build server without one
    # shipped a release carrying **no tutorials at all** and said nothing.
    try:
        from . import tutorialtable
        names = tutorialtable.filenames()
    except Exception:                                         # noqa: BLE001
        names = ()
    for name in names:
        rows.append((os.path.join("Public", "alpha", "tutorials", name),
                     os.path.join("docs", "tutorials", name)))
    return [(os.path.join(root, src), dst) for src, dst in rows]


#: The schema/contract files a mod package is written against. Shipped so a
#: user can validate a package without this checkout.
def schemas(root=None):
    root = root or _root()
    out = []
    for label, rel in (
            ("bpatch3", os.path.join("Software", "srcsdk", "tools",
                                     "bpatch3schema.py")),):
        path = os.path.join(root, rel)
        if os.path.isfile(path):
            out.append((path, os.path.join("schemas",
                                           os.path.basename(rel))))
    return out


#: What the RC's launcher starts, relative to the bundle root. Derived from
#: the two names their owners already hold, never spelled twice.
LAUNCHER_ENTRY = "%s\\%s" % (EXPLORER_DEST.replace("/", "\\"),
                             explorerpackage.FROZEN_EXE)

#: The RC's top-level launcher. It **starts the frozen Explorer** and does
#: nothing else — no interpreter search, no dialog about a missing Python,
#: because a frozen product carries its own (register RC-P4, brief §36).
#:
#: The first version restated the package's launcher and was wrong in both of
#: the ways a restatement goes wrong: it ran `python SRCExplorer.py`, which
#: was not the entry point, and it named a directory that did not exist. Both
#: lessons survive the change of product: the entry is composed from the two
#: constants that own it, and the exit code is carried out by hand.
LAUNCHER = """@echo off
rem SRC %(name)s -- launcher.
rem
rem This starts the frozen Explorer in %(entry)s. It needs nothing installed:
rem no Python, no Qt, no runtime. Python %(pymin)s or newer is needed only to
rem import the SDK source beside it from your own scripts.
setlocal
set "HERE=%%~dp0"
"%%HERE%%%(entry)s" %%*
rem **`endlocal` discards the exit code unless it is carried out by hand.**
rem Measured 2026-08-28: with a plain `endlocal` this wrapper returned 0 while
rem the launcher it called returned 7. An RC whose Explorer could not start
rem would report success to everything that asked -- including the clean room,
rem the one instrument meant to catch exactly that.
set "RC=%%ERRORLEVEL%%"
endlocal & exit /b %%RC%%
"""

#: The minimum interpreter — **for the SDK source component**, which is the
#: only thing in a release that needs one now. Stated in one place so the
#: launcher, the README and the manifest cannot disagree about it.
PYTHON_MIN = "3.9"


def readme_text(name, internal, rows, digest):
    banner = ""
    if internal:
        banner = (
            "    ############################################################\n"
            "    #                                                          #\n"
            "    #   SRC %-6s — INTERNAL ONLY                            #\n"
            "    #   NOT FOR EXTERNAL TESTING                               #\n"
            "    #                                                          #\n"
            "    ############################################################\n"
            "\n"
            "This bundle exists to expose packaging and distribution defects\n"
            "while the source is still being changed. It is NOT evidence that\n"
            "anything inside it is certified, and the custom-vehicle path in\n"
            "particular is not. Do not hand it to anybody outside the project.\n"
            "\n" % name)
    lines = [
        "SRC %s\n" % name,
        "=" * (4 + len(name)),
        "",
        banner,
        # **Versions belong where somebody looks first.** They were only
        # under `Identity` at the foot of this file, so a tester could not
        # tell at a glance whether a bundle carried a new add-on or only a
        # new Explorer -- which is the question a second download is meant
        # to answer.
        "Versions in this bundle",
        "-----------------------",
        "",

        (chr(10)).join("    %-10s  %s"
                        % (r["component"], r.get("version") or "--")
                        for r in rows),
        "",
        "A component whose number is unchanged from your last bundle has",
        "not changed. The digests under Identity below are the exact check.",
        "",
        "What is in here",
        "---------------",
        "",
    ]
    for row in rows:
        lines.append("    %-10s  %-34s  %s"
                     % (row["component"], os.path.basename(row["path"]),
                        row["purpose"]))
    lines += [
        "",
        "Running it",
        "----------",
        "",
        "    SRCExplorer.cmd            starts the Explorer",
        "",
        "Requirements: none. The Explorer under %s is frozen"
        % EXPLORER_DEST.replace(os.sep, "/"),
        "and carries its own interpreter and its own Qt, so nothing has to be",
        "installed and nothing on your machine is changed. Blender is needed",
        "only for the modelling steps, and the add-on under blender/ installs",
        "through Blender's own Preferences > Add-ons > Install.",
        "",
        "The patcher under patcher/ is a self-contained Windows executable and",
        "needs nothing installed either.",
        "",
        "The SDK, as source",
        "------------------",
        "",
        "%s/ holds srcsdk, semantics and retail as readable"
        % EXPLORER_DEST.replace(os.sep, "/"),
        "Python. It is the same source the Explorer beside it runs on -- one",
        "copy, not two -- and it is there so you can read what the program",
        "does and drive it from your own scripts. That is the only thing in",
        "this bundle that wants an interpreter, and it wants Python %s or"
        % PYTHON_MIN,
        "newer with no third-party packages at all.",
        "",
        "The older Explorer, the one written with Tk, is NOT in this bundle.",
        "Its modules are still in the SDK source above, because two of them",
        "hold tables the new window reads, but nothing here starts it and",
        "there is one product.",
        "",
        "Where your settings go",
        "----------------------",
        "",
        "Outside this folder, so that checking the bundle's digest never",
        "reports your own use of it as tampering: settings under",
        "%%APPDATA%%\\SRCExplorer, caches and bytecode under",
        "%%LOCALAPPDATA%%\\SRC Explorer. Set SRC_EXPLORER_STATE to a folder to",
        "put the second somewhere else.",
        "",
        "What is NOT in here",
        "-------------------",
        "",
        "No game data of any kind: no disc image, no extracted asset, no",
        "texture, no vehicle. You supply your own retail image. Every operation",
        "in the Explorer reads from an image you already own.",
        "",
        "Licenses",
        "--------",
        "",
        "Every third-party component in this bundle is listed, with its",
        "version, its license, where its source is published, and the file",
        "here that holds its license text, in %s."
        % NOTICES_DEST.replace("/", "\\"),
        "",
        "The Explorer's window is drawn with the Qt toolkit through the",
        "PySide6 bindings, used under the GNU Lesser General Public License,",
        "version 3. The full text is LICENSES\\LGPL-3.0.txt, and it",
        "incorporates the GNU General Public License version 3, also there.",
        "",
        "Qt is dynamically linked and is NOT statically bound into anything:",
        "every Qt6*.dll, pyside6.abi3.dll and shiboken6.abi3.dll in",
        "%s\\_internal\\ is an ordinary, replaceable file,"
        % EXPLORER_DEST.replace("/", "\\"),
        "so you may rebuild or replace the Qt libraries and run this program",
        "against your build. `rcbuild --check` lists them by name. The",
        "corresponding Qt and PySide6 sources are published by The Qt Company",
        "at https://download.qt.io/official_releases/QtForPython/ and",
        "https://code.qt.io/cgit/qt/qt5.git/ ; on request the distributor of",
        "this bundle will supply the exact source used, for a charge no more",
        "than the cost of performing the distribution.",
        "",
        "The interpreter inside the frozen Explorer is CPython, redistributed",
        "under the PSF License Agreement (LICENSES\\PYTHON-PSF-LICENSE.txt);",
        "the library it lives in is the `runtime` row of MANIFEST.json and its",
        "exact version is on the About page. Tcl/Tk is redistributed under",
        "its own BSD-style terms",
        "(LICENSES\\TCL-TK-LICENSE.txt). The icons are Lucide, under the ISC",
        "license and MIT for the drawings derived from Feather",
        "(LICENSES\\LICENSE-lucide.txt).",
        "",
        "WMA, ATRAC3, XMA and AC-3 sound is decoded by FFmpeg, run as a",
        "separate program from %s\\%s and never linked into SRC."
        % (FFMPEG_DEST.replace("/", "\\"), FFMPEG_EXE),
        "It is a minimal build of unmodified FFmpeg source under the GNU",
        "Lesser General Public License, version 2.1 or later",
        "(LICENSES\\LGPL-2.1.txt). The README.md beside it names the FFmpeg",
        "release, the SHA-256 of its source and the exact configure line, and",
        "build.sh beside it is the build. That source is published at",
        "https://ffmpeg.org/releases/ ; on request the distributor of this",
        "bundle will supply it, for a charge no more than the cost of",
        "performing the distribution. You may replace ffmpeg.exe with your own",
        "build, or point the SRC_FFMPEG environment variable at one.",
        "",
        "SRC Explorer, the SDK, and BPatcher are free software under the GNU",
        "General Public License, version 3 or (at your option) any later",
        "version (LICENSES\\GPL-3.0.txt). They use the Qt libraries through",
        "dynamic linking, as the LGPL permits.",
        "",
        "Identity",
        "--------",
        "",
        "    RC digest        %s" % digest,
    ]
    for row in rows:
        lines.append("    %-16s %s  %s"
                     % (row["component"], row["sha256"][:16],
                        row.get("version") or ""))
    lines += [
        "",
        "Report a problem with the RC digest above. Two testers quoting two",
        "different digests are running two different products.",
        "",
    ]
    return "\n".join(lines) + "\n"


#: Directory names that are development material and may never ship. One
#: owner: `explorerpackage.EXCLUDE_DIRS` is the tuple the SDK's own walk uses,
#: so a directory added there is refused here without anybody remembering to.
#: Brief §75: no test fixture, no research directory, no developer asset.
def _refuse_development_material(rows):
    """Refuse a shipped path that names a development directory or bytecode.

    The frozen component is exempt from `ALLOWED` by enumeration, so this is
    the check that keeps the exemption from becoming a hole: an enumeration
    says which files exist and says nothing about whether they should.
    """
    bad = []
    for _src, rel in rows:
        parts = rel.split("/")
        for part in parts[:-1]:
            if part in explorerpackage.EXCLUDE_DIRS:
                bad.append("%s (a %s/ directory)" % (rel, part))
                break
        else:
            if parts[-1].endswith((".pyc", ".pyo")):
                bad.append("%s (bytecode)" % rel)
    if bad:
        raise RCRefused(
            "a release may not carry development material (brief §75): %s"
            % "; ".join(sorted(bad)[:12]))


def _refuse_unshippable_ffmpeg(exe):
    """Refuse a release whose FFmpeg is absent, not LGPL, or incomplete.

    The license is read off the executable (`-buildconf` and `-L`, through
    `srcsdk.core.ffmpeg.bundle_problems`), never assumed from where the file
    came from: a GPL build dropped into `tools/ffmpeg` would otherwise ship
    under a README that calls it LGPL.
    """
    if not os.path.isfile(exe):
        raise RCRefused(
            "Software/tools/ffmpeg holds no %s, so every WMA, ATRAC3, XMA and "
            "AC-3 sound in this release would be listed and silent. Build it: "
            "python tools/ffmpeg/acquire.py --build --msys2 DIR" % FFMPEG_EXE)
    from ..core import ffmpeg as ffmpeg_mod
    problems = ffmpeg_mod.bundle_problems(exe)
    if problems:
        raise RCRefused("Software/tools/ffmpeg/%s may not ship: %s"
                        % (FFMPEG_EXE, "; ".join(problems)))


#: **The third-party notices** (`THIRD_PARTY_NOTICES.md`, which the project's
#: register of release artifacts names and no release carried until
#: 2026-10-24). One row per third-party component the release carries: key,
#: version, license, source, and the file in the release holding its license
#: text. It lives with the other license texts, so it ships as
#: `LICENSES/THIRD_PARTY_NOTICES.md`; `_refuse_unnoticed_third_party` holds a
#: release to it.
NOTICES = "THIRD_PARTY_NOTICES.md"
NOTICES_DEST = "LICENSES/" + NOTICES

#: CPython 3.14.6's own binaries (its `DLLs` folder, listed 2026-10-24 on the
#: interpreter that freezes the Explorer), each with the components it is. A
#: library CPython's Windows build carries is its own component; a module that
#: has a library built into it names both. Of that folder's 31 files,
#: `python.cat` is a signature catalogue, not a binary, and one is left out
#: on purpose: the time-zone module's extension, because the SDK may
#: not import that module at all (`test_pythonfloor.TOO_NEW`), so a freeze
#: that collects it has brought in something new, and the unnamed-binary
#: refusal is what should say so.
CPYTHON_BINARIES = {
    "_asyncio.pyd": ("cpython",), "_bz2.pyd": ("cpython", "bzip2"),
    "_ctypes.pyd": ("cpython",), "_decimal.pyd": ("cpython", "mpdecimal"),
    "_elementtree.pyd": ("cpython",), "_hashlib.pyd": ("cpython",),
    "_lzma.pyd": ("cpython", "xz"), "_multiprocessing.pyd": ("cpython",),
    "_overlapped.pyd": ("cpython",), "_queue.pyd": ("cpython",),
    "_remote_debugging.pyd": ("cpython",), "_socket.pyd": ("cpython",),
    "_sqlite3.pyd": ("cpython",), "_ssl.pyd": ("cpython",),
    "_tkinter.pyd": ("cpython",), "_uuid.pyd": ("cpython",),
    "_wmi.pyd": ("cpython",),
    "_zstd.pyd": ("cpython", "zstd"), "pyexpat.pyd": ("cpython", "expat"),
    "select.pyd": ("cpython",), "unicodedata.pyd": ("cpython",),
    "winsound.pyd": ("cpython",),
    "libcrypto-3.dll": ("openssl",), "libssl-3.dll": ("openssl",),
    "libffi-8.dll": ("libffi",), "sqlite3.dll": ("sqlite",),
    "tcl86t.dll": ("tcl-tk",), "tk86t.dll": ("tcl-tk",),
    "zlib1.dll": ("zlib",),
}

#: What a binary is, for the purpose of "it must be named": a file of one of
#: these kinds that no rule claims is refused, so a library a new freeze
#: collects cannot ride into a release unnamed.
BINARY_SUFFIXES = (".dll", ".pyd", ".exe", ".so")


def third_party_of(rel):
    """The notice keys a shipped file belongs to, as a set (empty: ours).

    Read off the release path alone, so it answers for a planned release
    before a byte is copied, and for a synthetic one in a test.
    """
    low = rel.replace("\\", "/").lower()
    parts = low.split("/")
    base, dirs = parts[-1], parts[:-1]
    keys = set(CPYTHON_BINARIES.get(base, ()))
    explorer = EXPLORER_DEST.replace(os.sep, "/").lower()
    if low == "%s/%s" % (explorer, explorerpackage.FROZEN_EXE.lower()):
        keys.add("pyinstaller")
    if re.fullmatch(r"python3\d*\.dll", base) or base == "base_library.zip":
        keys.add("cpython")
    if base.endswith(".dll") and base.startswith(
            ("vcruntime140", "msvcp140", "concrt140")):
        keys.add("msvc-runtime")
    if any(d in ("_tcl_data", "_tk_data", "tcl8") for d in dirs):
        keys.add("tcl-tk")
    if (base.startswith("qt6") and base.endswith(".dll")) \
            or (base.startswith("qt") and base.endswith(".qm")) \
            or ("pyside6" in dirs and "plugins" in dirs):
        keys.add("qt")
    if base.startswith("pyside6") and base.endswith(".dll") \
            or ("pyside6" in dirs and base.endswith(".pyd")) \
            or any(d.startswith(("pyside6-", "pyside6_"))
                   and d.endswith(".dist-info") for d in dirs):
        keys.add("pyside6")
    if base.startswith("shiboken6") or "shiboken6" in dirs \
            or any(d.startswith("shiboken6-") and d.endswith(".dist-info")
                   for d in dirs):
        keys.add("shiboken6")
    if "/srcexplorer/theme/icons/" in low and base.endswith(".svg"):
        keys.add("lucide")
    # Qt Multimedia carries a separate FFmpeg shared-library build.
    # Never assign the SDK executable's version to these libraries.
    if "pyside6" in dirs and base in {
            "avcodec-61.dll", "avformat-61.dll", "avutil-59.dll",
            "swresample-5.dll", "swscale-8.dll"}:
        keys.add("qt-ffmpeg")
    # Qt supplies it, and none of it is Qt's.
    if "pyside6" in dirs and base == "opengl32sw.dll":
        keys.add("mesa")
    if low.endswith("tools/ffmpeg/" + FFMPEG_EXE.lower()):
        keys.add("ffmpeg")
    if low == "patcher/bpatcher.exe":
        keys.add("dotnet-runtime")
    if base == "webview2loader.dll":
        keys.add("webview2-loader")
    return keys


def notice_rows(text):
    """`{key: {"version", "texts"}}` from the notices' component table.

    A row is a table line whose first cell is a backticked key; its license
    texts are the backticked paths in the sixth cell. Returns `(rows,
    problems)`, because a key written twice is a notice nobody can read.
    """
    rows, problems = {}, []
    for line in text.splitlines():
        if not line.startswith("| `"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 7:
            problems.append("a notices row has %d cells, not 7: %s"
                            % (len(cells), line[:60]))
            continue
        key = cells[0].strip("`")
        if key in rows:
            problems.append("the notices list %s twice" % key)
        rows[key] = {"version": cells[2],
                     "texts": [t for t in re.findall(r"`([^`]+)`", cells[5])
                               if "/" in t]}
    return rows, problems


#: The notices' section that names every third-party binary this release
#: carries changed (2026-12-04): the PSF license asks a derivative work to
#: carry "a brief summary of the changes", and the LGPL, through the GPL's
#: section 5a, a modified work "prominent notices stating that you modified
#: it, and giving a relevant date". Its backticked file names are relative to
#: the Explorer's folder in the release.
MODIFIED_HEADING = "## Modified binaries"
#: The resource type of a side-by-side manifest, and the id
#: `srcexplorer.packaging.build.park_isolation_manifests` moves a DLL's
#: manifest to (from 2, which Windows will not load from a path of 251
#: characters or more). Read here so that the notices are held to the bytes
#: the release carries, not to a list somebody kept.
RT_MANIFEST = 24
PARKED_MANIFEST_ID = 17


def modified_binaries(text):
    """Release paths the notices' *Modified binaries* section names."""
    out, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.strip() == MODIFIED_HEADING
            continue
        if inside:
            out.extend("%s/%s" % (EXPLORER_DEST.replace(os.sep, "/"), name)
                       for name in re.findall(r"`([^`\s]+)`", line)
                       if "/" in name
                       and name.lower().endswith(BINARY_SUFFIXES))
    return out


def manifest_ids(path):
    """The ids of the RT_MANIFEST resources in the PE image at `path`.

    Empty for a PE image with no manifest; None for a file that is not a PE
    image or cannot be read, which says nothing either way.
    """
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        if data[:2] != b"MZ":
            return None
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe:pe + 4] != b"PE\0\0":
            return None
        sections, opt_size = struct.unpack_from("<H12xH", data, pe + 6)
        opt = pe + 24
        magic = struct.unpack_from("<H", data, opt)[0]
        dirs = opt + (96 if magic == 0x10B else 112)
        count = struct.unpack_from("<I", data, dirs - 4)[0]
        if count < 3:
            return []
        rva = struct.unpack_from("<I", data, dirs + 16)[0]
        base = None
        for i in range(sections):
            row = opt + opt_size + 40 * i
            vsize, vaddr, rsize, raw = struct.unpack_from("<IIII", data,
                                                          row + 8)
            if rva and vaddr <= rva < vaddr + max(vsize, rsize):
                base = raw + rva - vaddr
        if base is None:
            return []

        def entries(at):
            named, ids = struct.unpack_from("<HH", data, at + 12)
            for k in range(named + ids):
                name, off = struct.unpack_from("<II", data, at + 16 + 8 * k)
                yield name, off

        for name, off in entries(base):
            if name == RT_MANIFEST and off & 0x80000000:
                return [n for n, _o in entries(base + (off & 0x7FFFFFFF))
                        if not n & 0x80000000]
        return []
    except (OSError, struct.error):
        return None


def modified_binary_problems(planned, text, sources):
    """Why the *Modified binaries* section and the release disagree.

    A binary that carries a parked manifest is a changed third-party file and
    must be named; a named file the release carries must be one. A named file
    the release does not carry is no claim about it (a freeze may not collect
    every module).
    """
    named = {p.lower() for p in modified_binaries(text)}
    problems = []
    for rel in planned:
        src = sources.get(rel)
        if not (src and rel.lower().endswith(BINARY_SUFFIXES)
                and rel.split("/")[0] == "explorer"):
            continue
        ids = manifest_ids(src)
        parked = ids is not None and PARKED_MANIFEST_ID in ids
        if parked and rel.lower() not in named:
            problems.append("%s is a changed third-party binary (its manifest "
                            "id is %d) and %s does not name it under %r"
                            % (rel, PARKED_MANIFEST_ID, NOTICES,
                               MODIFIED_HEADING[3:]))
        elif rel.lower() in named and ids is not None and not parked:
            problems.append("%s names %s as changed, and the copy this release "
                            "carries is not" % (NOTICES, rel))
    return problems


#: Where a release states a component's version itself, and how to read it:
#: `(key, file test, how)`. `how` is a regular expression over the file's
#: bytes, or None to read the version out of the shipped path.
_STATED_VERSIONS = (
    ("dotnet-runtime", lambda low: low == "patcher/bpatcher.exe",
     rb"runtimepack\.Microsoft\.NETCore\.App\.Runtime\.[A-Za-z0-9-]+/"
     rb"(\d+(?:\.\d+)+)"),
    ("ffmpeg", lambda low: low.endswith("tools/ffmpeg/ffmpeg.exe"),
     rb"(\d+\.\d+(?:\.\d+)?)-srcsdk-lgpl"),
)


def stated_versions(planned, sources=None):
    """`{key: version}` the release states about itself, from what ships.

    The Qt for Python distributions name their version in their
    `.dist-info` folder; the interpreter names its minor version in its DLL;
    the patcher names the .NET runtime pack it embeds, and FFmpeg its
    release. A component that states nothing is not checked.
    """
    out = {}
    for rel in planned:
        low = rel.replace("\\", "/").lower()
        for d in low.split("/")[:-1]:
            m = re.fullmatch(r"(pyside6|shiboken6)-(\d+(?:\.\d+)+)\.dist-info", d)
            if m:
                out[m.group(1)] = m.group(2)
        m = re.fullmatch(r"python3(\d+)\.dll", low.split("/")[-1])
        if m:
            out["cpython"] = "3.%s" % m.group(1)
        for key, test, how in _STATED_VERSIONS:
            src = (sources or {}).get(rel)
            if test(low) and src and os.path.isfile(src):
                with open(src, "rb") as fh:
                    found = re.search(how, fh.read())
                if found:
                    out[key] = found.group(1).decode("ascii")
    return out


def third_party_problems(planned, text, sources=None):
    """Why this release may not ship under these notices, as a list.

    `planned` is every release path the build will write; `text` the
    notices; `sources` maps a release path to the file it is copied from,
    for the versions a release states about itself. Empty means it may.
    """
    planned = [p.replace("\\", "/") for p in planned]
    shipped = set(planned)
    rows, problems = notice_rows(text)
    if NOTICES_DEST not in shipped:
        problems.append("%s is not in this release" % NOTICES_DEST)
    found = {}
    for rel in planned:
        keys = third_party_of(rel)
        for key in keys:
            found.setdefault(key, []).append(rel)
        if not keys and rel.lower().endswith(BINARY_SUFFIXES) \
                and rel.split("/")[0] in ("explorer", "patcher"):
            problems.append(
                "%s is a binary no notice rule claims: name its component "
                "in rcbuild.third_party_of and give it a row in %s"
                % (rel, NOTICES))
    for key in sorted(found):
        if key not in rows:
            problems.append("this release carries %s (%s) and %s has no row "
                            "for it" % (key, ", ".join(sorted(found[key])[:3]),
                                        NOTICES))
    for key in sorted(rows):
        for path in rows[key]["texts"]:
            if path not in shipped:
                problems.append("the %s row names its license text %s, which "
                                "this release does not carry" % (key, path))
    for key, version in sorted(stated_versions(planned, sources).items()):
        row = rows.get(key)
        if row and key in found and row["version"] != version \
                and not row["version"].startswith(version + "."):
            problems.append("this release carries %s %s and %s says %s"
                            % (key, version, NOTICES, row["version"]))
    if sources:
        problems.extend(modified_binary_problems(planned, text, sources))
    return problems


def _refuse_unnoticed_third_party(rowdefs, root=None):
    """Refuse a release whose third-party set and its notices disagree."""
    planned, sources = [], {}
    notices = None
    for row in rowdefs:
        for src, rel in component_files(row, root):
            planned.append(rel)
            sources[rel] = src
            if rel == NOTICES_DEST:
                notices = src
    text = ""
    if notices:
        with io.open(notices, encoding="utf-8") as fh:
            text = fh.read()
    problems = third_party_problems(planned, text, sources)
    if problems:
        raise RCRefused("the third-party notices do not describe this "
                        "release: %s" % "; ".join(problems[:12]))


def _refuse_a_stale_freeze(product):
    """Refuse an RC whose frozen Explorer is absent, empty or behind the tree.

    The Explorer used to be rebuilt here when `explorerpackage.is_stale()`
    said so. A freeze cannot be: it needs PySide6 and PyInstaller, and the
    interpreter that assembles a release has neither (measured, lane 10A-1).
    So this refuses and names the command, which is the same rule the module
    already applied to a missing component — the alternative is a release of
    whatever the last freeze happened to be.
    """
    build_command = ("python -m srcexplorer.packaging.build --out "
                     "Software/srcexplorer/dist")
    if not os.path.isdir(product):
        raise RCRefused(
            "there is no frozen Explorer at %s, and an RC without the product "
            "is not a release. Build it: %s" % (product, build_command))
    exe = os.path.join(product, explorerpackage.FROZEN_EXE)
    if not os.path.isfile(exe):
        raise RCRefused(
            "%s holds no %s, so this bundle would have no entry point. "
            "Assembling one nobody can start is worse than refusing."
            % (product, explorerpackage.FROZEN_EXE))
    got, missing, extra = explorerpackage.frozen_sdk_state(product)
    if missing or extra or got != explorerpackage.sdk_source_hash():
        detail = []
        if missing:
            detail.append("%d file(s) the checkout ships are not in it (%s)"
                          % (len(missing), ", ".join(missing[:4])))
        if extra:
            detail.append("%d file(s) in it are not the checkout's (%s)"
                          % (len(extra), ", ".join(extra[:4])))
        if not detail:
            detail.append("its SDK source digest is %s and the checkout's is "
                          "%s" % (got[:16],
                                  explorerpackage.sdk_source_hash()[:16]))
        raise RCRefused(
            "the frozen Explorer is not this tree: %s. An RC assembled from a "
            "stale component is an RC of code nobody has. Rebuild it: %s"
            % ("; ".join(detail), build_command))


#: What a release may not say about the machine or the person that built it
#: (2026-09-11). RC17 named its builder's account in fifteen shipped files, and
#: most of those names sat where a byte scan cannot read: a compressed .NET
#: bundle entry, a PYZ module, a zip member, the 109,750th character of a
#: one-line JSON document. `publication/publicaudit.py` opens every one of those
#: for the public repository's gate, so this asks it instead of keeping a second
#: scanner.
#:
#: **Identity, not every path.** Qt's own DLLs carry a home-directory path from
#: Qt's build machine, and the standard library's `urllib.request` holds a
#: `password = '...'` example; neither says anything about who built this. So a
#: bundle is refused for the builder's account or machine name, the checkout's
#: private identifiers, a session link, a default Windows machine name, a
#: credential, or a container that could not be opened.
PERSONAL_RULES = ("pii.local-pattern", "pii.session-id", "pii.hostname",
                  "container.unscanned")
#: The one credential heuristic that fires on third-party code in RC17.
NOT_A_CREDENTIAL = ("secret.assignment",)


def _publicaudit(root):
    path = os.path.join(root, "Software", "publication", "publicaudit.py")
    if not os.path.isfile(path):
        raise RCRefused(
            "%s is not in this checkout, so nothing can say whether this "
            "bundle names the machine that built it" % path)
    import importlib.util                                     # noqa: PLC0415
    spec = importlib.util.spec_from_file_location("_rcbuild_publicaudit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def builder_identifiers(root=None):
    """The identifiers a release may not carry, as publicaudit patterns: the
    account and machine running this, and the private
    `publication/private-patterns.local.json` when the checkout holds one."""
    import getpass                                            # noqa: PLC0415
    root = root or _root()
    out, seen = [], set()

    def add(item):
        key = str(item.get("pattern", "")).lower()
        if len(key) >= 3 and key not in seen:
            seen.add(key)
            out.append(item)

    add({"pattern": getpass.getuser(), "why": "the building account"})
    add({"pattern": os.environ.get("COMPUTERNAME", ""),
         "why": "the building machine"})
    local = os.path.join(root, "Software", "publication",
                         "private-patterns.local.json")
    if os.path.isfile(local):
        with io.open(local, encoding="utf-8") as fh:
            for item in json.load(fh).get("identifiers", ()):
                add(item)
    return out


def own_address():
    """The project's public repository address: the one string naming the
    publishing account that a release may carry (decision of
    2026-11-13). The release is published from it, so it tells a reader
    nothing the download did not; the account anywhere else is refused."""
    from ..knowledge import buildsubmission                  # noqa: PLC0415
    return buildsubmission.REPOSITORY_URL


def personal_data(path, root=None, adjudications=None):
    """What an assembled bundle says about who built it, as masked findings.

    `own_address()` is blanked, at equal length, in every text the audit
    reads (members of opened containers included) before it is searched, so
    only that exact address passes."""
    root = root or _root()
    audit = _publicaudit(root)
    address = own_address()
    scan_text = audit.scan_text

    def scan_text_without_own_address(report, rel, text, *args, **kwargs):
        return scan_text(report, rel,
                         text.replace(address, "#" * len(address)),
                         *args, **kwargs)

    audit.scan_text = scan_text_without_own_address
    manifest = audit.Manifest(
        {"include": [{"path": "*"}], "max_file_bytes": 1 << 62},
        {"identifiers": builder_identifiers(root)})
    report = audit.Report(manifest)
    from .rcauditmarkers import adjudicate
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            with open(full, "rb") as fh:
                data = fh.read(audit.MAX_SCAN)
            rel = os.path.relpath(full, path).replace(os.sep, "/")
            first = len(report.findings)
            audit.scan_file(report, rel, data, os.path.getsize(full))
            retained, accepted = adjudicate(rel, data, report.findings[first:])
            report.findings[first:] = retained
            if adjudications is not None:
                adjudications.extend(accepted)
    return [f for f in report.findings
            if f["rule"] in PERSONAL_RULES
            or (f["rule"].startswith("secret.")
                and f["rule"] not in NOT_A_CREDENTIAL)]


def _refuse_personal_data(out, root=None, adjudications=None):
    found = personal_data(out, root, adjudications)
    if found:
        raise RCRefused(
            "this bundle names the machine or the person that built it, or "
            "holds a container nothing could open, in %d place(s). A release "
            "carries the tools and never its builder: %s" % (
                len(found), "; ".join(
                    "%s%s [%s] %s" % (f["path"],
                                      ":%d" % f["line"] if f["line"] else "",
                                      f["rule"], f["detail"])
                    for f in found[:12])))


#: Programs a shipped document may name that the release does not and must
#: not carry: host tools the tester installs themselves. This tuple is the
#: only place a token is excused by name, so it is where this gate would rot
#: into a rubber stamp, and every entry states why it is not ours. **Nothing
#: with a directory in it may ever be added here** — a token that claims a
#: location inside the bundle is exactly what the gate exists to catch, and
#: `test_rcpackage` fails if one appears.
HOST_TOOLS = (
    # Blender. The add-on is ours; the application is installed from
    # blender.org, and `docs/KNOWN_LIMITATIONS.md` names the executable when
    # it tells a tester which build they need (7 occurrences, 2026-09-11).
    "blender.exe",
    # CPython on the tester's PATH. The frozen Explorer carries its own
    # interpreter, so this is never a file in the bundle
    # (`docs/GETTING_STARTED.md`, 1 occurrence).
    "python.exe",
    # CPython's windowless launcher, named in the engineering register where
    # a console window that should not be there is the symptom
    # (3 occurrences).
    "pyw.exe",
)

#: Top-level directories of a bundle. A token under one of these claims to be
#: a path *inside the release*, so for those the suffix set widens to the two
#: artifact kinds a document might tell a tester to open from the bundle.
BUNDLE_DIRS = ("blender", "patcher", "dist", "examples")

#: How a document names a file. Two alternatives, and the split is the whole
#: design.
#:
#: The second is the general one: any path-like token ending in `.zip`,
#: `.exe` or `.cmd` — the three suffixes a release's own artifacts carry.
#:
#: The first widens that to `.bpatch` and `.iso` **only under a bundle
#: directory**, because those two suffixes are overwhelmingly the *tester's*
#: files: measured over the shipped set on 2026-09-11 there are 15 `.iso` and
#: 11 `.bpatch` tokens and every one of them is a file the user makes or
#: supplies (`game.iso`, `mycar.bpatch`, `YOUR_GAME.iso`). A gate that fired
#: on those would be turned off within a week. `examples/mycar.bpatch` is a
#: different sentence: it claims the release ships one.
#:
#: Not widened to `.py` or `.md` for the same reason in the other direction:
#: `docs/KNOWN_LIMITATIONS_ENGINEERING.md` and `docs/DIAGNOSTIC_CODES.md` are
#: engineering registers dense with `Software/...` source paths, and none of
#: those is a claim about the bundle.
_FILE_REFERENCE = re.compile(
    r"(?<![A-Za-z0-9_./\\-])"
    r"(?:(?:%s)/[A-Za-z0-9_./-]*\.(?:zip|exe|cmd|bpatch|iso)"
    r"|[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.(?:zip|exe|cmd))"
    % "|".join(BUNDLE_DIRS), re.IGNORECASE)

#: Below this many shipped documents the instrument is not looking at a
#: release, and an empty finding list from it would read as "nothing wrong".
#: A release ships 25 (24 documents plus the schema, measured 2026-09-11).
DOCUMENT_FLOOR = 10

#: ...and below this many path-like tokens across all of them, the reader or
#: the pattern is broken rather than the prose being clean. Measured over the
#: shipped set on 2026-09-11: 49 occurrences, 8 distinct.
REFERENCE_FLOOR = 4


def bundle_file_rows(out):
    """The shipped files of an assembled bundle, read off the disk.

    `build()` passes its own `files` list, which is a measurement of what it
    just copied. `--audit DIR` has no such list and the `MANIFEST.json` in
    the directory is a *claim*, so this walks instead: a bundle whose
    manifest forgot a file would otherwise excuse the document that names it.

    A row is a document when it lands under `docs/` or `schemas/`, which is
    where every `documents()` and `schemas()` destination goes — asserted by
    `test_rcpackage`, because this classification is the one thing the audit
    path assumes and the build path measures.
    """
    rows = []
    for dirpath, dirnames, filenames in os.walk(out):
        dirnames.sort()
        for name in sorted(filenames):
            rel = os.path.relpath(os.path.join(dirpath, name),
                                  out).replace(os.sep, "/")
            rows.append({
                "path": rel,
                "component": ("documents"
                              if rel.startswith(("docs/", "schemas/"))
                              else "")})
    return rows


def _resolves(token, shipped, basenames):
    """Whether a token a document wrote names something the bundle holds.

    **A token with a directory in it is a claim about a location** and has to
    be right: `dist/BPatcher.exe` is refused even though `BPatcher.exe`
    ships, because the bundle puts it in `patcher/` and a tester following
    the path finds nothing. A bare name is a claim about a *program*, so it
    resolves against any shipped basename — `BPatcher.exe` appears 24 times
    as a bare name and ships once, at `patcher/BPatcher.exe`, and a gate that
    demanded the full path there would be rewriting English, not checking it.
    """
    norm = token.replace("\\", "/").lower()
    while norm.startswith("./"):
        norm = norm[2:]
    if "/" in norm:
        return norm in shipped
    return norm in basenames or any(norm == t.lower() for t in HOST_TOOLS)


def dangling_file_references(out, files=None):
    """Every place a shipped document names a file this bundle does not hold.

    Returns findings as `{"path", "line", "token"}`, ordered by path and then
    by line. **It refuses rather than returning `[]` when it cannot see its
    subject**: too few documents, a document named and absent, or not one
    path-like token in any of them. An instrument that reads nothing and
    reports nothing is indistinguishable from a clean release, and that is
    the shape this gate exists to end.

    Fenced code blocks are **not** skipped, and that is a decision. Measured
    over the shipped set on 2026-09-11: of 49 tokens, 11 sit inside a
    ``` fence and all 11 resolve, while all 5 dangling references sit in
    prose — so a fence exemption would buy nothing today and would hand
    anybody a place to park a stale path where the gate cannot look. The
    references a tester actually clicks are written as inline code spans
    anyway, which is the same typography.
    """
    rows = list(files) if files is not None else bundle_file_rows(out)
    shipped, basenames = set(), set()
    for row in rows:
        rel = str(row["path"]).replace(os.sep, "/")
        shipped.add(rel.lower())
        basenames.add(rel.rsplit("/", 1)[-1].lower())
    docs = sorted(str(row["path"]).replace(os.sep, "/") for row in rows
                  if row.get("component") == "documents")
    if len(docs) < DOCUMENT_FLOOR:
        raise RCRefused(
            "only %d shipped document(s) could be read out of %s, and a "
            "release carries %d or more. This check cannot report what it "
            "cannot open, so it refuses instead of reporting nothing."
            % (len(docs), out, DOCUMENT_FLOOR))
    findings, seen = [], 0
    for rel in docs:
        full = os.path.join(out, rel.replace("/", os.sep))
        if not os.path.isfile(full):
            raise RCRefused(
                "%s is listed as a shipped document and is not in %s, so the "
                "file-reference check would skip it silently" % (rel, out))
        with io.open(full, encoding="utf-8", errors="replace") as fh:
            for number, line in enumerate(fh, 1):
                for match in _FILE_REFERENCE.finditer(line):
                    token = match.group(0)
                    seen += 1
                    if not _resolves(token, shipped, basenames):
                        findings.append({"path": rel, "line": number,
                                         "token": token})
    if seen < REFERENCE_FLOOR:
        raise RCRefused(
            "the file-reference check read %d document(s) in %s and found %d "
            "path-like token(s), below the floor of %d. The prose is not that "
            "clean; the reader or the pattern is broken."
            % (len(docs), out, seen, REFERENCE_FLOOR))
    return findings


def _refuse_dangling_file_reference(out, files):
    """Refuse a release whose own documentation sends a tester to a file that
    is not in it.

    The failure this is written against shipped: RC17's `GETTING_STARTED.md`
    told a tester the add-on lives at `dist/BurnoutAsset.zip` and three
    tutorials said `blender/BurnoutAsset.zip`, while the bundle carries
    `blender/BABA.zip`. Every one of those documents was copied and hashed by
    this module, which is how a release can be byte-for-byte pinned and still
    be wrong about itself.
    """
    found = dangling_file_references(out, files)
    if found:
        raise RCRefused(
            "%d place(s) in this bundle's own documentation name a file it "
            "does not contain, and a path a tester cannot open is worse than "
            "no instruction: %s. Fix the document, or ship the file — do not "
            "add the token to HOST_TOOLS, which is for programs the user "
            "installs." % (
                len(found), "; ".join(
                    "%s:%d names %s" % (f["path"], f["line"], f["token"])
                    for f in found[:12])))


def build(name="RC0", internal=True, out=None, root=None, refresh=True,
          frozen=None):
    """Assemble the RC into `out` and return its manifest.

    `refresh` rebuilds the add-on zip and the example first when they are
    stale, because an RC assembled from a stale component is an RC of code
    nobody has. The frozen Explorer is **refused** rather than rebuilt: see
    :func:`_refuse_a_stale_freeze`.
    """
    root = root or _root()
    # Refuse documentation drift before refreshing or assembling artifacts.
    from . import progress
    try:
        progress.require_fresh()
    except ValueError as exc:
        raise RCRefused(str(exc)) from exc
    out = out or os.path.join(root, "Public", "releases",
                              "SRC-%s%s" % (name,
                                            "-INTERNAL" if internal else ""))
    if refresh:
        if blenderpackage.is_stale():
            blenderpackage.build(force=True)
        # Always repacked: it is small, deterministic, and a stale example is
        # an example of a project the tutorials no longer describe.
        pack_example(root)

    product = frozen or explorerpackage.frozen_path()
    rowdefs = components(root, product)
    for r in rowdefs:
        if r["component"] == "ffmpeg":
            _refuse_unshippable_ffmpeg(os.path.join(r["source"], FFMPEG_EXE))
    from_freeze = [r for r in rowdefs if r["source"] == product]
    if from_freeze:
        _refuse_a_stale_freeze(product)
        claimed = set()
        for r in from_freeze:
            claimed.update(r["parts"] or ())
        present = set(os.listdir(product))
        unclaimed = sorted(present - claimed)
        if unclaimed:
            raise RCRefused(
                "the frozen Explorer holds %s, which no component of this "
                "release claims. A file in a package that no component names "
                "is a passenger the manifest cannot pin."
                % ", ".join(unclaimed))
    # Account for active local artwork without granting redistribution rights.
    from .loadingartwork import inspect as inspect_loading_artwork
    try:
        runtime_artwork = inspect_loading_artwork(product, internal=internal)
    except ValueError as exc:
        raise RCRefused(str(exc)) from exc
    # Before a byte is copied: every third-party file the release would carry
    # has a row in the notices that ship with it, and every license text a
    # row names is in the release.
    _refuse_unnoticed_third_party(rowdefs, root)

    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)

    rows = []
    files = []
    missing = []
    for row in rowdefs:
        shipped = component_files(row, root)
        if not shipped:
            missing.append("%s (%s)" % (row["component"], row["source"]))
            continue
        _refuse_development_material(shipped)
        digest = hashlib.sha256()
        total = 0
        for src, rel in shipped:
            dst = os.path.join(out, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            _refuse_game_data(src, rel, row.get("enumerated", False))
            shutil.copy2(src, dst)
            one = _sha256(dst)
            size = os.path.getsize(dst)
            total += size
            digest.update(("%s %s\n" % (rel, one)).encode("utf-8"))
            files.append({"path": rel, "sha256": one, "bytes": size,
                          "component": row["component"]})
        entry = {
            "component": row["component"],
            "path": (shipped[0][1] if row["kind"] == "file"
                     else row["dest"].replace(os.sep, "/") + "/"),
            "purpose": row["purpose"],
            # For a one-file component this is the file's own digest, exactly
            # as it always was; for a directory it is the digest of its
            # enumerated `(path, sha256)` rows, because a 1,151-file component
            # cannot be pinned by one file hash.
            "sha256": (files[-1]["sha256"] if row["kind"] == "file"
                       else digest.hexdigest()),
            "source": _source_spelling(row["source"], root),
            "bytes": total,
            "files": len(shipped),
            "enumerated": bool(row.get("enumerated", False)),
            # The top-level entries this component claims. Two components
            # share `explorer/SRCExplorer/`, so a path prefix does not say
            # which one owns a file; these do, and `--check` reports an EXTRA
            # against the component whose subtree it appeared in.
            "parts": sorted(row.get("parts") or ()),
        }
        if row["kind"] == "file":
            entry["source_sha256"] = _sha256(shipped[0][0])
        if row.get("entry"):
            entry["entry"] = row["entry"]
        rows.append(entry)
    if missing:
        raise RCRefused(
            "these components do not exist and an RC without them is not the "
            "product: %s" % "; ".join(missing))

    docs = []
    for src, rel in documents(root) + schemas(root):
        if not os.path.isfile(src):
            docs.append({"path": rel.replace(os.sep, "/"),
                         "state": "MISSING",
                         "source": _source_spelling(src, root)})
            continue
        dst = os.path.join(out, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        _refuse_game_data(src, rel)
        shutil.copy2(src, dst)
        one = _sha256(dst)
        docs.append({"path": rel.replace(os.sep, "/"), "state": "SHIPPED",
                     "kind": document_kind(rel.replace(os.sep, "/")),
                     "sha256": one,
                     "bytes": os.path.getsize(dst)})
        files.append({"path": rel.replace(os.sep, "/"), "sha256": one,
                      "bytes": os.path.getsize(dst), "component": "documents"})

    # -- the launcher -------------------------------------------------------
    # **It starts the frozen executable now** (register RC-P4). It used to
    # `call` the launcher inside the unpacked source zip, which chose an
    # interpreter and put up a dialog when there was none; there is no
    # interpreter to choose any more. What does not change is the exit code:
    # `endlocal` discards it, and a wrapper that returned 0 for a dead
    # Explorer would report success to the clean room, the one instrument
    # meant to catch exactly that (`test_explorer_startup`).
    entry = os.path.join(out, EXPLORER_DEST, explorerpackage.FROZEN_EXE)
    if not os.path.isfile(entry):
        raise RCRefused(
            "%s/%s is not in this bundle, so it has no entry point. "
            "Assembling one nobody can start is worse than refusing."
            % (EXPLORER_DEST.replace(os.sep, "/"), explorerpackage.FROZEN_EXE))
    launcher = os.path.join(out, "SRCExplorer.cmd")
    with io.open(launcher, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write(LAUNCHER % {"name": name, "pymin": PYTHON_MIN,
                             "entry": LAUNCHER_ENTRY})
    files.append({"path": "SRCExplorer.cmd", "sha256": _sha256(launcher),
                  "bytes": os.path.getsize(launcher),
                  "component": "launcher"})

    versions = {
        "explorer": version_mod.EXPLORER_VERSION,
        "sdk": version_mod.sdk_version(),
        "addon": version_mod.addon_version(),
    }
    for row in rows:
        row["version"] = versions.get(row["component"], "")
    try:
        row = [r for r in rows if r["component"] == "patcher"][0]
        # `releasefence._exe_version` returns a **mapping** — the banner and
        # the exit code — because a fence records how the reading was taken.
        # A manifest field called `version` is a version, so the banner is
        # what goes in it; rendering the mapping put `{'version': ..., 'exit':
        # 0}` in the README a tester reads.
        got = releasefence._exe_version(
            os.path.join(out, "patcher", "BPatcher.exe"))
        if isinstance(got, dict):
            row["version"] = str(got.get("version") or "").strip()
            row["version_probe"] = got
        else:
            row["version"] = str(got or "")
    except Exception:                                       # noqa: BLE001
        pass

    # The last two gates, and both read the bundle rather than the checkout.
    # By here `files` holds every shipped relative path — components, the
    # documents, the launcher — and nothing has been written to
    # MANIFEST.json, so a refusal leaves no half-described release behind.
    _refuse_dangling_file_reference(out, files)
    privacy_adjudications = []
    _refuse_personal_data(out, root, privacy_adjudications)
    digest = rc_digest(out)
    manifest = {
        "name": name,
        "internal": bool(internal),
        "banner": ("SRC %s — INTERNAL ONLY / NOT FOR EXTERNAL TESTING" % name)
                  if internal else "SRC %s" % name,
        "rc_digest": digest,
        "source_tree": _source_tree(),
        "release_digest": releasefence.release_digest(
            releasefence.snapshot(with_inputs=False, root=root)),
        "python_min": PYTHON_MIN,
        "components": rows,
        "documents": docs,
        # **The allowlist** (register RC-P3). Every shipped file, named with
        # its digest, so `--check` can report a file that is *present and
        # unnamed* — the condition a skip-list can never report and the one a
        # planted `.pyc` produces.
        "files": sorted(files, key=lambda r: r["path"]),
        "file_count": len(files),
        "bytes": sum(r["bytes"] for r in files),
        # The frozen runtime, read out of the freeze rather than remembered.
        # The README points a reader here for the exact number instead of
        # restating it in prose (`test_pythonfloor` reads that prose, and a
        # second version string in it would be a second floor).
        "runtime": _frozen_runtime(out),
        # The LGPL relinking condition, as a measurement: the libraries this
        # bundle actually carries that a person may replace (RC-P10).
        "relinkable": [],
        "privacy_adjudications": privacy_adjudications,
        "runtime_artwork": runtime_artwork,
        "certified": False,
        "certified_note":
            "An RC is the subject of certification, never evidence of it. "
            "What this bundle is certified to do is stated in the "
            "certificates by name, not by the existence of this file.",
    }
    manifest["relinkable"] = relinkable(manifest)
    with io.open(os.path.join(out, "MANIFEST.json"), "w",
                 encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1, sort_keys=True)
        fh.write("\n")
    with io.open(os.path.join(out, "README.txt"), "w",
                 encoding="utf-8", newline="\r\n") as fh:
        fh.write(readme_text(name, internal, rows, digest))
    # The digest is computed before the manifest and README exist, so that it
    # is a function of the product and not of its own description. Recompute
    # for the record and store both, rather than pretending they are one.
    manifest["bundle_digest"] = rc_digest(out)
    with io.open(os.path.join(out, "MANIFEST.json"), "w",
                 encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1, sort_keys=True)
        fh.write("\n")
    manifest["path"] = out
    return manifest


def _frozen_runtime(out):
    """What interpreter the frozen Explorer carries, read off the bundle.

    The shared library's own file name and digest, and nothing inferred: the
    exact patch level is `platform.python_version()` inside the running
    product, which is where the About page reads it, and a number copied here
    from the machine that packaged the bundle would be a second answer to a
    question the product can answer for itself. (That is not hypothetical:
    `explorerpackage.readme_text` states *"Built and tested against Python
    %s"* from whichever interpreter ran the packager, and the test that reads
    that line checks the phrase and not the number.)
    """
    base = os.path.join(out, EXPLORER_DEST, "_internal")
    if not os.path.isdir(base):
        return {}
    # **The one with the version in its name**, not the first one
    # alphabetically: a frozen build carries `python3.dll` beside
    # `python314.dll`, the stable-ABI forwarder beside the interpreter,
    # and `python3.dll` sorts first. Measured on the first bundle of this
    # tree: the row read `python3.dll`, 73,952 B, which is the forwarder.
    best = ""
    for name in sorted(os.listdir(base)):
        low = name.lower()
        if not (low.startswith("python") and low.endswith(".dll")):
            continue
        digits = sum(1 for ch in low[:-4] if ch.isdigit())
        if digits and digits > sum(1 for ch in best[:-4].lower()
                                   if ch.isdigit()):
            best = name
    if not best:
        return {}
    path = os.path.join(base, best)
    return {"library": best, "sha256": _sha256(path),
            "bytes": os.path.getsize(path),
            "note": "the exact version is on the About page, read "
                    "from the running interpreter"}


def _source_tree():
    """The `srcsdk` digest `suiterun.py` stamps every test record with."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, os.path.abspath(os.path.join(here, "..", "..")))
        import suiterun
        return suiterun.tree_digest()
    except Exception:                                       # noqa: BLE001
        return ""


#: The two files the digest cannot cover, because it is computed before they
#: exist and they describe it. Named here so `--check` and the digest agree
#: about them and neither reports the other as an addition.
DIGEST_SKIP = ("MANIFEST.json", "README.txt")


def present_files(path, skip=DIGEST_SKIP):
    """Every file in the bundle, `/`-separated, sorted. **Nothing skipped.**

    Register **RC-P3**. This used to skip `__pycache__` by name, and
    CERTIFICATION_NEXT §1.7 calls that *"a hole by construction"*: the golden
    path once wrote 328 `.pyc` into a release while the gate said INTACT, and
    ARTIFACT_RETENTION §15b records 91.75 MiB of them across 14 of 35
    packages — release bytes that were never released. A skip-list can only
    ever be as good as the list; an allowlist reports whatever is there.
    """
    out = []
    for base, dirs, files in os.walk(path):
        dirs[:] = sorted(dirs)
        for name in sorted(files):
            rel = os.path.relpath(os.path.join(base, name), path)
            rel = rel.replace(os.sep, "/")
            if rel in skip:
                continue
            out.append(rel)
    return sorted(out)


def rc_digest(path, skip=DIGEST_SKIP):
    """A hash of the bundle's content: sorted `(relpath, sha256)` pairs."""
    rows = ["%s %s" % (rel, _sha256(os.path.join(path,
                                                 rel.replace("/", os.sep))))
            for rel in present_files(path, skip)]
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()[:16]


def manifest_digest(manifest):
    """The same digest, computed from the manifest's own allowlist.

    A bundle is INTACT when this equals `rc_digest` of the directory: the
    manifest says which files exist and what each hashes to, and the walk says
    what is there. Two answers over one rule, so a difference has a name.
    """
    rows = ["%s %s" % (row["path"], row["sha256"])
            for row in sorted(manifest.get("files", ()),
                              key=lambda r: r["path"])]
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()[:16]


def differences(path, manifest):
    """Every way the bundle disagrees with its manifest, as `(state, path)`.

    `EXTRA` is the one the old digest could not say: a file present and
    unnamed — a planted `.pyc`, a stray log, a `state/` directory the product
    wrote into itself.
    """
    named = {row["path"]: row for row in manifest.get("files", ())}
    here = set(present_files(path))
    out = []
    for rel in sorted(set(named) | here):
        if rel not in here:
            out.append(("MISSING", rel))
        elif rel not in named:
            out.append(("EXTRA", rel))
        elif _sha256(os.path.join(path, rel.replace("/", os.sep))) \
                != named[rel]["sha256"]:
            out.append(("CHANGED", rel))
    return out


def relinkable(manifest):
    """The shared libraries a person may replace — the LGPL condition.

    Register **RC-P10**. The LGPL's relinking right is only real if the Qt
    libraries are ordinary files a person can swap, so the integrity output
    names them: not a count typed here (there are six Qt libraries and two
    binding libraries in this build, not the four an early note said), but
    whatever the manifest actually holds.
    """
    out = []
    for row in manifest.get("files", ()):
        name = row["path"].rsplit("/", 1)[-1].lower()
        if name.endswith(".dll") and name.startswith(RELINKABLE_PREFIXES):
            out.append(row["path"])
    return sorted(out)


#: The shared libraries the relinking right is about, by file-name prefix.
RELINKABLE_PREFIXES = ("qt6", "pyside6", "shiboken6")


def _owner_of(rel, manifest):
    """Which component's subtree an unnamed file appeared in.

    **By the longest claimed subtree, not by the component's own path.**
    `explorer` and `sdk` share `explorer/SRCExplorer/`, so a prefix match on
    that path answers whichever row comes first — which is how a `.pyc`
    planted beside the shipped SDK source was reported against the frozen
    executable. The `parts` a component claims are what separate them.
    """
    best = ("", "")
    for row in manifest.get("components", ()):
        base = row["path"].rstrip("/")
        if not base:
            continue
        prefixes = ["%s/%s/" % (base, p) for p in row.get("parts") or ()]
        if not row.get("parts"):
            prefixes = [base + "/"]
        for prefix in prefixes:
            if rel.startswith(prefix) and len(prefix) > len(best[0]):
                best = (prefix, row["component"])
    return best[1]


def check(path):
    """Re-derive the bundle's digest and compare it against its manifest.

    Returns `(manifest, measured digest, component rows, differences)`.
    """
    with io.open(os.path.join(path, "MANIFEST.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)
    got = rc_digest(path)
    diffs = differences(path, manifest)
    hurt = {}
    named = {row["path"]: row for row in manifest.get("files", ())}
    for state, rel in diffs:
        owner = named.get(rel, {}).get("component", "") or _owner_of(rel, manifest)
        hurt.setdefault(owner or "(unowned)", []).append((state, rel))
    rows = []
    for row in manifest["components"]:
        rows.append((row["component"],
                     "ALTERED" if hurt.get(row["component"]) else "OK"))
    for owner in sorted(hurt):
        if owner not in {r[0] for r in rows}:
            rows.append((owner, "ALTERED"))
    return manifest, got, rows, diffs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--name", default="RC0")
    ap.add_argument("--internal", action="store_true",
                    help="stamp INTERNAL ONLY / NOT FOR EXTERNAL TESTING")
    ap.add_argument("--out")
    ap.add_argument("--check", help="verify an assembled RC and exit")
    ap.add_argument("--audit",
                    help="report what an assembled RC says about the machine "
                         "that built it and which files its own documents "
                         "name and it does not ship, and exit")
    ap.add_argument("--frozen",
                    help="the frozen Explorer to gather (default: Software/srcexplorer/dist/SRCExplorer)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.audit:
        adjudications = []
        found = personal_data(args.audit, adjudications=adjudications)
        for accepted in adjudications:
            print("  ADJUDICATED %s %s %d marker-only findings" %
                  (accepted["path"], accepted["sha256"], accepted["count"]))
        for f in found[:200]:
            print("  %-22s %s%s  %s" % (f["rule"], f["path"],
                                        ":%d" % f["line"] if f["line"] else "",
                                        f["detail"]))
        if len(found) > 200:
            print("  ... and %d more" % (len(found) - 200))
        # The same question `build()` asks, of a bundle somebody already
        # assembled — including one this version of the tool would now
        # refuse to assemble. A floor that cannot be met is an error, not a
        # clean bill: it exits 2 and says which floor.
        try:
            dangling = dangling_file_references(args.audit)
        except RCRefused as exc:
            sys.stderr.write("REFUSED: %s\n" % exc)
            return 2
        for f in dangling[:200]:
            print("  %-22s %s:%d  names %s"
                  % ("doc.dangling-file", f["path"], f["line"], f["token"]))
        if len(dangling) > 200:
            print("  ... and %d more" % (len(dangling) - 200))
        state = []
        if found:
            state.append("NAMES ITS BUILDER: %d finding(s)" % len(found))
        if dangling:
            state.append("NAMES %d FILE(S) IT DOES NOT SHIP" % len(dangling))
        print("RC %s" % ("CLEAN" if not state else " AND ".join(state)))
        return 1 if state else 0

    if args.check:
        manifest, got, rows, diffs = check(args.check)
        print("RC        %s" % manifest["name"])
        print("recorded  %s" % manifest["rc_digest"])
        print("measured  %s" % got)
        print("manifest  %s over %d named file(s)"
              % (manifest_digest(manifest), len(manifest.get("files", ()))))
        for label, state in rows:
            print("  %-10s %s" % (label, state))
        # **Every difference, by name and by kind** (register RC-P3). `EXTRA`
        # is the one the old skip-list could not produce: a file that is in
        # the bundle and in no row of the manifest.
        for state, rel in diffs[:200]:
            print("  %-8s %s" % (state, rel))
        if len(diffs) > 200:
            print("  ... and %d more" % (len(diffs) - 200))
        # **The LGPL relinking condition, stated as files** (RC-P10): these
        # are the shared libraries a person may replace with their own build.
        libs = relinkable(manifest)
        print("replaceable (LGPL relinking) %d file(s)" % len(libs))
        for rel in libs:
            print("  REPLACEABLE %s" % rel)
        ok = (got == manifest["rc_digest"] and not diffs
              and all(s == "OK" for _l, s in rows))
        print("RC %s" % ("INTACT" if ok else "ALTERED"))
        return 0 if ok else 1

    try:
        manifest = build(args.name, args.internal, args.out,
                         frozen=args.frozen or None)
    except RCRefused as exc:
        sys.stderr.write("REFUSED: %s\n" % exc)
        return 2
    if args.json:
        json.dump(manifest, sys.stdout, indent=1, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    print(manifest["banner"])
    print("  at        %s" % manifest["path"])
    print("  digest    %s" % manifest["rc_digest"])
    print("  tree      %s" % manifest["source_tree"])
    for row in manifest["components"]:
        print("  %-10s %-16s %-10s %s"
              % (row["component"], row["sha256"][:16], row["version"] or "",
                 row["path"]))
    missing = [d for d in manifest["documents"] if d["state"] == "MISSING"]
    for doc in missing:
        print("  DOC MISSING  %s" % doc["path"])
    return 0

#: The same three refusals, for a release assembled by another tool
#: (`srcexplorer/packaging/release.py`, the explore edition).
refuse_game_data = _refuse_game_data
refuse_development_material = _refuse_development_material
refuse_unshippable_ffmpeg = _refuse_unshippable_ffmpeg


if __name__ == "__main__":
    sys.exit(main())
