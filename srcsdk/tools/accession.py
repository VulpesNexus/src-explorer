"""
srcsdk.tools.accession — the whole accession protocol, end to end.

    python -m srcsdk.tools.accession F:\\Downloads            # plan only
    python -m srcsdk.tools.accession F:\\Downloads --apply    # do it
    python -m srcsdk.tools.accession --report                 # residency table

**A build is not part of the corpus because its ISO was downloaded.** It joins
the corpus when it has been identified from its bytes, named canonically,
compared against everything already held, scored, given a research residency,
extracted according to that residency, stored permanently and written into
every registry. This module is that workflow, in one place, so that no stage
can be skipped by being forgotten.

Stage 8 was skipped by being forgotten
--------------------------------------
Fourteen discs were accessioned in a previous sprint: identified, named, moved
into permanent storage, hashed and registered. **Nothing was extracted.** The
recommended residency was recorded in a report and never acted on, so
`Reversing/Source Files` — the project's *active research corpus* — gained
nothing at all from 74 GB of acquisitions.

That is the failure this module exists to prevent: a plan is not an action, and
a recommendation living in a document is a recommendation nobody applies. Here
the residency decides what gets extracted **in the same run that decides it**.

Research residency
------------------
    NONE         the image is retained; nothing is extracted. Verified
                 duplicates and redundant pressings.
    EXECUTABLE   boot executable, boot configuration and metadata. **The
                 minimum for any unique build** — an executable is megabytes,
                 and every engine finding this project has made came from one.
    SELECTIVE    the executable plus assets that are *known to differ*, with
                 the difference cited per file.
    FULL         everything. Prototypes, debug and review builds.

`SELECTIVE` is decided from the file-hash ledger, not from a guess: a file is
extracted when it differs from every build already held, and the report says
which build it was compared against.

Nothing is written without `--apply`.
"""
import argparse
import collections
import io
import json
import os
import shutil
import sys

from ..bin import discimage
from ..core import atomicwrite, corpus as corpus_mod
from ..knowledge import lineage
from . import discaudit, discimport

NONE = "NONE"
EXECUTABLE = "EXECUTABLE"
SELECTIVE = "SELECTIVE"
FULL = "FULL"

RESIDENCY_FILE = "research_residency.json"

#: Boot configuration and metadata worth having beside every executable.
METADATA_FILES = ("SYSTEM.CNF", "PARAM.SFO", "UMD_DATA.BIN", "ICON.SYS")

#: Build types that always earn FULL residency: they are the evidence supply.
FULL_TYPES = ("Prototype", "Debug", "Review")

Plan = collections.namedtuple(
    "Plan", "canonical image residency reason extract dest_image source_dir")


def _repo():
    from ..core import db
    return db.repo_root()


def ledger_key(cand):
    """The file-ledger key for one candidate: canonical name, plus its disc
    version where the medium states one.

    **A canonical name is not always unique, and the ledger is keyed by it.**
    `ULES-00125` names two Burnout Legends UMDs and `ULUS-10025` two more; the
    v2.00 discs carry 40 files v1.01 does not. Keyed by canonical name alone,
    the second disc hashed silently overwrote the first's file table — and
    then `decide()` compared the survivor against a copy of *itself*, found
    nothing unique, and returned `NONE`: **a build on the wanted list read as
    "every file is byte-identical to a build already held".**

    That is the failure mode this module is written against, in a new place: a
    step that must happen, where forgetting it looks like success. A residency
    of `NONE` is indistinguishable from a correct refusal unless the key is
    right.

    Only PSP states a disc version today, so nothing else changes shape. Keys
    written before this existed do not carry the suffix and are simply absent,
    which makes `plan()` re-hash them — self-healing, not a migration.
    """
    version = getattr(cand.image, "disc_version", "")
    return "%s :: v%s" % (cand.canonical, version) if version else cand.canonical


def residency_path():
    return os.path.join(_repo(), "Reversing", "Documentation", RESIDENCY_FILE)


def load_residency():
    p = residency_path()
    if not os.path.isfile(p):
        return {}
    with io.open(p, encoding="utf-8") as fh:
        return json.load(fh).get("builds", {})


def save_residency(table):
    with io.open(residency_path(), "w", encoding="utf-8") as fh:
        json.dump({"builds": table}, fh, indent=1, sort_keys=True)


# ------------------------------------------------------------- decisions ----
def decide(cand, files_ledger, held_files):
    """`(residency, reason, [paths to extract])` for one identified image.

    `held_files` is `{ledger key: {path: [sha256, size]}}` for everything the
    corpus already has, so "does this file differ from anything held?" is a
    lookup rather than an investigation. The key is `ledger_key()`, not the
    canonical name — see there for why.
    """
    img = cand.image
    key = ledger_key(cand)
    mine = files_ledger.get(key) or {}

    if cand.build_type in FULL_TYPES:
        return FULL, ("%s builds are the project's evidence supply"
                      % cand.build_type), sorted(mine)

    # Which of my files does no other build already hold, byte for byte?
    seen = set()
    for name, table in held_files.items():
        if name == key:
            continue
        seen.update(v[0] for v in table.values())
    unique = sorted(p for p, v in mine.items() if v[0] not in seen)

    boot = _boot_files(img, mine)
    if not mine:
        return (EXECUTABLE,
                "no file ledger for this image yet; the executable is the "
                "minimum residency for any unique build", boot)

    # An image whose every file is already held byte-for-byte adds nothing.
    if not unique:
        return NONE, ("every file is byte-identical to a build already held; "
                      "the image is retained and nothing is extracted"), []

    # **`FULL` is a build *type*, not a file count.** The protocol reserves it
    # for prototypes, debug and review builds — the evidence supply. A retail
    # disc with many unique files is still a retail disc, and extracting its
    # unique files is exactly what `SELECTIVE` means. Sizing the label off the
    # proportion of unique files promoted six retail regional variants to
    # `FULL` and would have written several gigabytes under a heading that
    # says "historically significant".
    interesting = [p for p in unique if p not in boot]
    if interesting:
        return SELECTIVE, ("%d of %d file(s) differ from every build already "
                           "held" % (len(interesting), len(mine))), \
            sorted(set(boot) | set(unique))
    return EXECUTABLE, ("only the executable and boot configuration differ "
                        "from builds already held"), boot


#: Directories whose boot-shaped files belong to the **console**, not the game.
#:
#: A UMD carries `PSP_GAME/SYSDIR/UPDATE/`, Sony's firmware updater, and it holds
#: an `EBOOT.BIN` and a `PARAM.SFO` of its own. Matching boot files by basename
#: picked those up, and because `_extract` writes boot files to the build root
#: and keeps the first file it sees under each basename, **the updater displaced
#: the game**: `ULES-00750`'s residency held a 5,174,464-byte Sony updater where
#: the 5,152,768-byte game executable should have been. The build looked
#: correctly accessioned and its one reason for existing — a unique executable
#: -- was not in it.
#: `UMD_AUDIO/` and `UMD_VIDEO/` are the other two: a UMD may carry up to four
#: `PARAM.SFO` files and only `PSP_GAME/PARAM.SFO` describes the game. Because
#: `_extract` flattens boot files to the build root by basename, the last one
#: written wins — so on the Legends PAL demo a 244-byte UMD_VIDEO descriptor
#: overwrote the 472-byte game one.
NON_GAME_DIRS = ("/SYSDIR/UPDATE/", "/UPDATE/", "/$SYSTEMUPDATE/",
                 "/UMD_AUDIO/", "/UMD_VIDEO/")


def _boot_files(img, table):
    """Executable + boot configuration + metadata paths on this image."""
    out = []
    serial_key = (img.serial or "").replace("-", "").replace("_", "") \
                                   .replace(".", "")[:8].upper()
    for path in table:
        upper = path.upper()
        if any(d in upper for d in NON_GAME_DIRS):
            continue
        base = path.rsplit("/", 1)[-1]
        flat = base.replace("_", "").replace(".", "").upper()
        if base.upper() in METADATA_FILES:
            out.append(path)
        elif base.upper() in ("DEFAULT.XBE", "DEFAULT.XEX", "EBOOT.BIN",
                              "MAIN.DOL", "BOOT.BIN"):
            out.append(path)
        elif serial_key and flat.startswith(serial_key):
            out.append(path)
    return sorted(out)


# ------------------------------------------------------------------ plan ----
def plan(root, files_ledger=None, jeux=None, hash_new=True):
    """`[Plan]` for every Burnout image under `root`.

    **Hashes an image's files when the ledger has none.** The residency
    decision is *"which of this disc's files does no other build hold?"*, which
    cannot be answered without those digests — so a brand-new acquisition fell
    through to `EXECUTABLE` with **zero files extracted**, silently, because
    populating the ledger was a separate command nobody had run yet.

    That is the same shape as the omission this module was written to prevent:
    a step that must happen, in a place where forgetting it looks like success.
    """
    files_ledger = discaudit.load() if files_ledger is None else files_ledger
    cands = [c for c in discimport.survey(root, {}) if c.title]
    if hash_new:
        fresh, cut = {}, set()
        for c in cands:
            key = ledger_key(c)
            if key in files_ledger:
                continue
            img = discimage.identify(c.path)
            table = {}
            for rel, size, lba in discimage.walk(img):
                try:
                    table[rel] = [discimage.file_digest(img, lba, size), size]
                except OSError as exc:
                    cut.add(key)
                    print("  UNREAD %s%s: %s" % (c.canonical, rel, exc),
                          file=sys.stderr)
            if table:
                fresh[key] = table
        if fresh:
            files_ledger = dict(files_ledger)
            files_ledger.update(fresh)
            stored = discaudit.load()
            # An image that ends early is asked again next time: a table with
            # files missing, once stored, would stand for the disc.
            stored.update((k, t) for k, t in fresh.items() if k not in cut)
            discaudit.save(stored)
    held = dict(files_ledger)
    out = []
    for c in cands:
        residency, reason, extract = decide(c, files_ledger, held)
        out.append(Plan(c.canonical, c.image, residency, reason, extract,
                        _permanent_path(c, jeux), _source_dir(c)))
    return out


#: Where permanent images live is `core.library`'s answer, and the
#: per-platform folder each goes in is below. There is no fallback any more:
#: the one this module carried named a single collector's drive and folder in
#: every copy of the SDK that shipped (measured on RC17, 2026-09-11).


def archive_root():
    """Where this user keeps their images, or `""`. Never assumed to exist.

    A literal drive path used to be compiled in here — the SDK's single hard
    dependency on one developer's filesystem, and the reason it could not run
    anywhere else. It then survived as the last fallback, which put the same
    path in every shipped copy, and the settings route above it called a
    function `core.theme` no longer has, so only the environment and the
    fallback ever answered. `core.library.archive_root` resolves it now:

      1. ``SRC_ARCHIVE`` in the environment  -- scripting and CI
      2. ``archive`` in the Explorer's ``settings.json``  -- what a user sets
      3. ``""`` -- no archive, and the tools that move files find nothing

    **Knowledge is shipped; evidence is imported.** Everything the SDK *knows*
    -- builds, hashes, formats, capabilities — lives in the repository and
    needs no archive at all. This path only says where the bytes are kept, so a
    missing archive degrades the tools that move files and never the knowledge.
    """
    from ..core import library
    return library.archive_root()


def set_archive_root(path):
    """Persist the archive location in the Explorer's settings."""
    from ..core import settings
    settings.update({"archive": path})
    global JEUX
    JEUX = path
    return path


#: Resolved once at import. ~50 call sites spell `accession.JEUX`; turning it
#: into a function would be a fifty-file change for no gain, so the name stays
#: and only its *source* moved out of the code.
JEUX = archive_root()
PLATFORM_DIR = {"ps2": "_PS2", "xbox": "_Xbox", "x360": "_Xbox 360",
                "gc": "_GC", "psp": "_PSP", "ds": "_DS"}
TITLE_DIR = {"Burnout 1": "Burnout", "Burnout 2": "Burnout 2 Point of Impact",
             "Burnout 3": "Burnout 3 Takedown",
             "Burnout Revenge": "Burnout Revenge",
             "Burnout Dominator": "Burnout Dominator",
             "Burnout Legends": "Burnout Legends"}


def _permanent_path(cand, jeux=None):
    pdir = PLATFORM_DIR.get(cand.image.platform)
    tdir = TITLE_DIR.get(cand.title)
    if not pdir or not tdir:
        return ""
    base = jeux or JEUX
    if not base:
        return ""  # no archive: a relative path would land in the working directory
    ext = os.path.splitext(cand.path)[1].lower()
    # `tools.archivelayout` owns the archive's shape: a build is one folder,
    # named for the build, holding the image and everything that documents it.
    from . import archivelayout
    return os.path.join(archivelayout.build_dir(
        os.path.join(base, pdir, tdir), cand.canonical),
        cand.canonical + ext)


def _source_dir(cand):
    """Where this build's research residency lives in `Source Files`."""
    return os.path.join(_repo(), "Reversing", "Source Files", cand.canonical)


# --------------------------------------------------------------- execute ----
def apply(plans, log=None):
    """Extract, store and register. Returns a log dict."""
    log = log if log is not None else {"extracted": [], "moved": [],
                                       "failed": [], "residency": {}}
    residency = load_residency()
    for p in plans:
        residency[p.canonical] = {"residency": p.residency, "reason": p.reason,
                                  "files": len(p.extract),
                                  "image": p.dest_image or p.image.path}
        if p.residency != NONE and p.extract:
            try:
                n = _extract(p)
                log["extracted"].append({"canonical": p.canonical,
                                         "files": n, "dir": p.source_dir})
            except Exception as exc:                         # noqa: BLE001
                log["failed"].append({"canonical": p.canonical,
                                      "why": "extract: %s" % exc})
        if p.dest_image and os.path.abspath(p.image.path) != \
                os.path.abspath(p.dest_image):
            try:
                carried = _carry_sidecars(p.image.path, p.dest_image)
                _move(p.image.path, p.dest_image)
                log["moved"].append({"src": p.image.path,
                                     "dest": p.dest_image,
                                     "sidecars": carried})
            except Exception as exc:                         # noqa: BLE001
                log["failed"].append({"canonical": p.canonical,
                                      "why": "move: %s" % exc})
    log["residency"] = residency
    save_residency(residency)
    # **Re-point the disc ledger at where the images now are.** Moving an image
    # and leaving the ledger holding its acquisition path breaks the one
    # promise Stage 10 makes — that the project always knows where the
    # original lives. It broke silently: the residency table recorded the new
    # path and `disc_images.json` did not, so the two disagreed and only the
    # one nobody read was right.
    log["reledgered"] = relocate_ledger(
        {m["src"]: m["dest"] for m in log["moved"]})
    # **A newly accessioned image must join the disc ledger.** `relocate` only
    # re-points rows that already exist, so a brand-new acquisition was
    # extracted, stored and registered everywhere *except* the ledger that
    # `lineage`, `confidence` and `authenticity` all read — and therefore did
    # not exist as far as any of them was concerned.
    log["registered"] = register_images(plans)
    return log


def register_images(plans):
    """Add any image not yet in the disc ledger. Returns how many were added."""
    from ..bin import discimage as _di
    from ..knowledge import lineage as _ln
    path = os.path.join(_repo(), "Reversing", "Documentation", _ln.DISC_LEDGER)
    if not os.path.isfile(path):
        return 0
    with io.open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("images", doc) if isinstance(doc, dict) else doc
    known = {os.path.normcase(os.path.abspath(r.get("path") or ""))
             for r in rows}
    added = 0
    for p in plans:
        target = p.dest_image or p.image.path
        if not os.path.isfile(target):
            continue
        if os.path.normcase(os.path.abspath(target)) in known:
            continue
        img = _di.identify(target)
        digest = _di.digest(target, ("sha1", "md5"))
        rows.append({
            "canonical": p.canonical, "path": target,
            "title": "", "build_type": "", "region": "",
            "identifier": "", "platform": img.platform,
            "container": img.container, "generation": img.generation,
            "size": img.size, "sha1": digest["sha1"], "md5": digest["md5"],
            "policy": p.residency, "reason": p.reason, "held_by": [],
            "evidence": img.evidence})
        added += 1
    if added:
        with io.open(path, "w", encoding="utf-8") as fh:
            json.dump({"images": rows} if isinstance(doc, dict) else rows,
                      fh, indent=1)
    return added


def register_path(path, canonical, title, build_type, region, identifier,
                  policy="NONE", reason="", extra_evidence=()):
    """Add one already-identified image to the disc ledger, fully described.

    `register_images` exists for the accession pipeline and leaves the
    descriptive fields blank for a later pass to fill. An image identified
    outside that pipeline — a DS cartridge, a `.cso` — has all of those facts
    in hand at the moment it is identified, and writing them then is the
    difference between a ledger row and a placeholder.
    """
    from ..bin import discimage as _di
    from ..knowledge import lineage as _ln
    ledger = os.path.join(_repo(), "Reversing", "Documentation",
                          _ln.DISC_LEDGER)
    with io.open(ledger, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("images", doc) if isinstance(doc, dict) else doc
    here = os.path.normcase(os.path.abspath(path))
    if any(os.path.normcase(os.path.abspath(r.get("path") or "")) == here
           for r in rows):
        return False
    img = _di.identify(path)
    dg = _di.digest(path, ("sha1", "md5"))
    rows.append({
        "canonical": canonical, "path": path, "title": title,
        "build_type": build_type, "region": region, "identifier": identifier,
        "platform": img.platform, "container": img.container,
        "generation": img.generation, "size": img.size,
        "sha1": dg["sha1"], "md5": dg["md5"], "policy": policy,
        "reason": reason, "held_by": [canonical],
        "evidence": list(img.evidence) + list(extra_evidence)})
    with io.open(ledger, "w", encoding="utf-8") as fh:
        json.dump({"images": rows} if isinstance(doc, dict) else rows,
                  fh, indent=1)
    return True


#: Suffixes this sweep must not take, each with the measurement that excludes
#: it. **The exclusions are right and were re-checked 2026-09-03 rather than
#: churned**; what was wrong is that the list they produced was typed, so a
#: reader added to `bin.discimage.IMAGE_READERS` could never reach it.
#:
#: This sweep walks *permanent storage* and adopts what it finds, so a false
#: positive registers a non-image as a disc — a worse failure here than in a
#: file dialog, where the user corrects it in a second.
_NOT_A_STORED_IMAGE = {
    ".img": "the library holds 13 and every one is an `IOPRP` module archive "
            "sitting beside a PS2 build, not a disc",
    ".bin": "`bin.discimage`'s own census, 2026-09-03: **4,620 of 4,658** "
            "`.bin` files within reach identify as nothing. Adopting the "
            "extension would register thousands of asset containers, boot "
            "files and sound banks as disc images",
    ".mdf": "1 of 4 identified, and that one is a plain 2048-byte volume "
            "already held as an `.iso`; a mirror-disc sidecar is not a "
            "distinct accession",
}

#: Image containers the archive stores: every extension a reader in
#: `bin.discimage` accepts, minus `_NOT_A_STORED_IMAGE`. Derived, so a new
#: reader is offered here by existing, and narrowed only where a measurement
#: says the suffix does not name a stored disc.
IMAGE_EXTS = tuple(e for e in discimage.EXTENSIONS
                   if e not in _NOT_A_STORED_IMAGE)


def adopt(root=None, apply_=False):
    """Register images already in permanent storage that the ledger lacks.

    **An image can be stored, named, registered in the corpus registry and
    still be invisible to every tool that matters.** 22 of the archive's 82
    Burnout images were in exactly that state on 2026-08-05 — including *every
    prototype of every title*, which `ACCESSION_PROTOCOL.md` calls "the
    project's evidence supply". `knowledge.lineage`, `knowledge.confidence`,
    `tools.discaudit` and `tools.geomfill` all iterate the **disc ledger**, so
    a build missing from it has no files hashed, appears in no comparison, and
    reports as a build with nothing to compare rather than as a build nobody
    has looked at.

    This is the same drift `ARCHIVE_LAYOUT.md` §3 recorded from the other
    direction — there the ledger kept a path after the file moved; here the
    file arrived and the ledger never learned. `register_images` only sees
    images that come through a `plan()`, and these did not.

    The canonical name is taken from the **containing directory**, which the
    archive layout makes authoritative (`_<platform>/<Title>/<canonical>/`),
    and is then required to appear in the corpus registry — so this adopts
    builds the project has already identified and refuses to invent one. The
    platform, container and size still come from the bytes.

    Returns `[(path, canonical, registered, why)]`.
    """
    from ..core import corpus as _corpus
    root = root or archive_root()
    if not root:
        return []
    registry = _corpus_registry_names()
    # **Every row, not the deduplicated view.** `lineage.disc_ledger()` is keyed
    # by canonical name and *deliberately* keeps one record per build, folding
    # the rest into `alternates` — so a build legitimately held twice (the
    # Dominator UMD is on disc as both an `.iso` and the `.cso` of the same
    # dump) contributes only one path to that view. Building the "already
    # known" set from it left the second image permanently unregistered-looking:
    # `--adopt` offered it, registered it, and offered it again on the next run.
    known = {os.path.normcase(os.path.abspath(r.get("path") or ""))
             for r in _ledger_rows()}
    out = []
    for dirpath, _dirs, names in os.walk(root):
        for name in sorted(names):
            if os.path.splitext(name)[1].lower() not in IMAGE_EXTS:
                continue
            full = os.path.join(dirpath, name)
            if os.path.normcase(os.path.abspath(full)) in known:
                continue
            canonical = os.path.basename(dirpath)
            parsed = _corpus.parse_canonical(canonical)
            if parsed is None:
                out.append((full, canonical, False,
                            "the containing directory is not a canonical "
                            "build name"))
                continue
            if canonical not in registry:
                out.append((full, canonical, False,
                            "no corpus registry entry; identify it before "
                            "adopting it"))
                continue
            if not apply_:
                out.append((full, canonical, True, "would register"))
                continue
            ok = register_path(
                full, canonical, parsed.title, parsed.build_type,
                parsed.region, parsed.identifier, policy=NONE,
                reason="adopted from permanent storage; the corpus registry "
                       "already holds this build and the disc ledger did not",
                extra_evidence=("canonical name from the containing directory, "
                                "corroborated by the corpus registry",))
            out.append((full, canonical, ok,
                        "registered" if ok else "already present by path"))
    return out


def _ledger_rows():
    """Every disc-ledger row, including two rows sharing one canonical name.

    `lineage.disc_ledger()` answers *"which record represents this build?"* and
    folds duplicates into `alternates`. "Is this exact file already recorded?"
    is a different question and has to see every row.
    """
    from ..knowledge import lineage as _ln
    path = os.path.join(_repo(), "Reversing", "Documentation", _ln.DISC_LEDGER)
    if not os.path.isfile(path):
        return []
    with io.open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("images", doc) if isinstance(doc, dict) else doc
    return rows if isinstance(rows, list) else []


def _corpus_registry_names():
    """Canonical names the corpus registry holds."""
    path = os.path.join(_repo(), "Reversing", "Documentation",
                        "corpus_registry.json")
    if not os.path.isfile(path):
        return set()
    with io.open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("builds", doc) if isinstance(doc, dict) else doc
    if isinstance(rows, dict):
        return set(rows)
    return {r.get("canonical") for r in rows if r.get("canonical")}


def relocate_ledger(moves):
    """Update `disc_images.json` for images that have been moved.

    Also repairs any entry whose recorded path no longer exists but whose
    canonical name matches a file in permanent storage — so a ledger that has
    already gone stale can be fixed without re-hashing anything.
    """
    from ..knowledge import lineage
    path = os.path.join(_repo(), "Reversing", "Documentation",
                        lineage.DISC_LEDGER)
    if not os.path.isfile(path):
        return 0
    with io.open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("images", doc) if isinstance(doc, dict) else doc
    fixed = 0
    for row in rows:
        old = row.get("path") or ""
        new = moves.get(old)
        if not new and old and not os.path.isfile(old):
            new = _find_stored(row)
        if new and new != old:
            row["path"] = new
            fixed += 1
    if fixed:
        with io.open(path, "w", encoding="utf-8") as fh:
            json.dump({"images": rows} if isinstance(doc, dict) else rows,
                      fh, indent=1)
    return fixed


def _find_stored(row):
    """Where an image with this canonical name now lives, or ""."""
    pdir = PLATFORM_DIR.get(row.get("platform") or "")
    tdir = TITLE_DIR.get(row.get("title") or "")
    if not pdir or not tdir:
        return ""
    if not JEUX:
        return ""
    from . import archivelayout
    stem = row.get("canonical") or ""
    title = os.path.join(JEUX, pdir, tdir)
    # The build's own folder first, then the two shapes the archive had before
    # 2026-07-31, so a ledger written under either still resolves.
    for base in (archivelayout.build_dir(title, stem),
                 os.path.join(title, "Images"), title):
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if (os.path.isfile(os.path.join(base, name))
                    and os.path.splitext(name)[0] == stem):
                return os.path.join(base, name)
    return ""


def extract_files(image_path, source_dir, rel_paths, progress=None,
                  sibling_paths=None):
    """Write the named disc paths into `Source Files/<canonical>/`.

    **The one owner of "how a file gets out of an image and into a build
    tree".** `_extract` was the only caller while residency was the only reason
    to extract anything; `tools.geomfill` is the second, and a second copy of
    this loop would be a second answer to where a file lands, what counts as
    already held, and which files go to the build root instead of under the
    content root. (Before 2026-08-20 that read "instead of `Assets/`", and it
    was the destination rule itself that had gone stale — see below.)

    Returns `(written, skipped, missing)` — `missing` being paths the image
    does not contain, which is a stale caller rather than a failed copy and is
    counted separately for that reason. A copy that fails, as from an image
    that ends early, is counted there too, and named on the error stream.
    """
    img = discimage.identify(image_path)
    # **A path is found on its folded form and written under its own.** This
    # loop used `discimage.walk`'s upper-cased path for both until 2026-09-17,
    # so every file it placed landed in capitals its disc does not carry — the
    # second copy of the defect `tools.discextract` had, written independently,
    # and the origin of the **5,697** files the 2026-08-18 baseline *already*
    # records in capitals. Folding the key here, rather than trusting the
    # walker to, also repairs a live miss: `bin.nds` never folds, so a request
    # spelled in capitals found nothing on either DS cartridge and the whole
    # ROM read as `missing`.
    layout, spelling = {}, {}
    for path, size, lba in discimage.walk(img, fold=False):
        layout[path.upper()] = (size, lba)
        spelling[path.upper()] = path
    # **Never write a file the build already has.** A build may already carry
    # an extracted tree from an earlier import, and writing the boot files to
    # the build root then produced a second copy of `SYSTEM.CNF` beside the
    # `Assets/SYSTEM.CNF` already there — the layout of that day; the content
    # root has been the build root since 2026-08-19. That is not only waste:
    # `crossbuild`
    # pairs files across builds by name, and one build holding a name twice
    # while another holds it once cannot be paired — so the duplicate showed
    # up as a file simultaneously added and removed.
    #
    # **But a basename is not an identity, and this used to assume it was.**
    # `core.crossbuild` already documents that Burnout stores each track twice
    # -- under `FORWARD` and `REVERSE` — with identical filenames, and it is
    # not only the name that repeats: `/TRACKS/EU3/CHEV.DFF` and
    # `/TRACKS/REV/EU3/CHEV.DFF` are **7,272 bytes each with different
    # digests**. Name-plus-size called the second one held, so it was never
    # written, silently, and the build ended up with one of the two. Measured
    # over the geometry closure: **59 of 60 builds** contain at least one such
    # pair.
    #
    # So the destination path decides, and the basename is only consulted when
    # it is unambiguous *within this request* — which is what still lets an
    # older flat extraction count as held.
    # **Ambiguity is a property of the whole request, not of what is left of
    # it.** Computing it from `rel_paths` alone was still wrong in the case
    # that matters: once `TRACKS/FORWARD/APTL/APTL.PSS` has been extracted,
    # only the `REVERSE` copy remains outstanding, so `APTL.PSS` occurs *once*
    # in the list, reads as unambiguous, matches the forward copy by name and
    # size, and is skipped. Measured: **10 files across 2 builds** were skipped
    # exactly this way on the first closure run, and the extraction reported
    # `0 missing, 0 failed` while two tracks stayed unopenable.
    #
    # `sibling_paths` is the full set the request belongs to — the whole
    # closure, not the remainder — so a name that repeats anywhere in it can
    # never be resolved by name.
    ambiguous = set()
    seen_names = set()
    for rel in list(rel_paths) + list(sibling_paths or ()):
        base = rel.rsplit("/", 1)[-1].upper()
        if base in seen_names:
            ambiguous.add(base)
        seen_names.add(base)

    # **This project's own containers are not this build's content, and this
    # walk counted them until 2026-08-20.** `by_name` is the fallback that
    # decides "already held" for a file whose basename is unambiguous, and
    # `.srcsdk/superseded-copies/` holds, by construction, a second copy of a
    # file at its disc path — measured that day, **682 files across 40 of
    # 106 builds**, whose most repeated basenames are `ICON.SYS`, `BOOT.BIN`,
    # `EBOOT.BIN`, `PARAM.SFO` and `CAR<n>.BGV`. One of those matching on size
    # made this skip the real disc file, so the extraction that was supposed
    # to place it never ran and nothing said so. `.DLC/` is excluded for the
    # same reason and a different one: downloadable content is real, and it
    # was never on this build's medium, so it cannot answer for something
    # that was.
    #
    # `core.corpus.walk_content` is the owner of that pruning and records the
    # same defect found twice before — `corpus.scan` choosing a superseded
    # copy as **20 builds'** primary executable, and `videodump` counting
    # **27 files twice**. Both repairs were a line in one walk; both walks
    # were written somewhere new.
    by_name = {}
    for dp, _dd, fs in corpus_mod.walk_content(source_dir):
        for f in fs:
            by_name.setdefault(f.upper(), os.path.join(dp, f))

    written = skipped = missing = 0
    boot = set(_boot_files(img, layout))
    listings = {}
    for i, rel in enumerate(rel_paths, 1):
        key = rel.upper()
        if key not in layout:
            missing += 1
            continue
        size, lba = layout[key]
        base = key.rsplit("/", 1)[-1]
        parts = [x for x in spelling[key].strip("/").split("/") if x]
        # The executable and boot configuration sit at the build root, beside
        # where an extracted tree's executable has always lived, so existing
        # tooling finds them without learning a new layout.
        if key in boot:
            dest = os.path.join(source_dir, parts[-1])
        else:
            # **Where a build's content starts is `core.corpus`'s question,
            # and this answered it itself until 2026-08-20.** The 2026-08-19
            # shape normalization made the build root the content root; this
            # still wrote `<build>/Assets/<disc path>`, so every accession run
            # after that date would have built a shape no other build in the
            # corpus has — 106 of 106 are normalized — and none of them
            # would have looked wrong afterward, because `content_root`
            # returns the legacy level when it finds one. An obsolete layout
            # that reads as correct is why this had to be a delegation and
            # not a second hardcoded spelling.
            #
            # Delegating is also the whole of the migration compatibility
            # story: a build that still carries an `Assets/` level keeps
            # receiving files under it, and a build that does not gets the
            # normalized shape. Neither case needs `corpusnorm` to run after
            # an accession, which is fortunate — nothing calls it.
            # A directory that is already held keeps the spelling it has;
            # a new one takes the medium's. `corpus.settle` owns that rule.
            content = corpus_mod.content_root(source_dir)
            dest = os.path.join(content, *corpus_mod.settle(
                content, "/".join(parts), listings).split("/"))

        if os.path.isfile(dest) and os.path.getsize(dest) == size:
            skipped += 1
            continue
        if base not in ambiguous:
            held = by_name.get(base)
            if held is not None and os.path.getsize(held) == size:
                skipped += 1
                continue

        d = os.path.dirname(dest)
        if not os.path.isdir(d):
            os.makedirs(d)
        try:
            _copy_extent(img, lba, size, dest)
        except OSError as exc:
            missing += 1
            print("  NOT WRITTEN %s: %s" % (rel, exc), file=sys.stderr)
            continue
        by_name.setdefault(base, dest)
        written += 1
        if progress:
            progress(i, len(rel_paths), rel, size)
    return written, skipped, missing


def _extract(p):
    """Write this build's residency into `Source Files/<canonical>/`."""
    written, _skipped, _missing = extract_files(p.image.path, p.source_dir,
                                                p.extract)
    return written


def _copy_extent(img, lba, size, dest):
    """Write one file out of the image.

    **The offset arithmetic belongs to `discimage`, not here.** This function
    used to repeat it, and so did not learn that a GameCube FST stores a byte
    offset rather than an LBA: multiplying by the sector size seeks past the
    end of the disc, and every extracted GameCube file came out empty. It also
    opened the image with plain `open`, which reads a CISO as its own
    compressed bytes. `open_image` and `data_offset` handle both.

    `dest` appears only when the image held the whole file.
    """
    with discimage.open_image(img.path) as src, \
            atomicwrite.staged(dest) as out:
        src.seek(discimage.data_offset(img, lba))
        left = size
        while left > 0:
            block = src.read(min(1 << 22, left))
            if not block:
                raise OSError("%d of %d bytes are missing" % (left, size))
            out.write(block)
            left -= len(block)


def _carry_sidecars(image_path, dest_image):
    """Move an acquisition's scans and notes into the build folder with it.

    **The pipeline used to take the image and leave everything else behind.**
    An acquisition folder normally holds a cover scan, a dump log or a contents
    note beside the ISO, and those are exactly the preservation material the
    archive is organized around — but only the image was moved, so on
    2026-07-31 two cover scans were left in a folder that was then deleted, and
    survived only because the Recycle Bin still had them.

    Delivery artifacts are still dropped; everything else travels. Pictures go
    to `Scans/`, matching the shape `tools.archivelayout` defines.
    """
    from . import archivelayout, discimport
    src_dir = os.path.dirname(image_path)
    build_dir = os.path.dirname(dest_image)
    carried = []
    if not os.path.isdir(src_dir):
        return carried
    for name in sorted(os.listdir(src_dir)):
        src = os.path.join(src_dir, name)
        if not os.path.isfile(src) or os.path.abspath(src) == \
                os.path.abspath(image_path):
            continue
        low = name.lower()
        if low in discimport.JUNK_NAMES or low.endswith(discimport.JUNK_SUFFIXES):
            continue
        sub = (archivelayout.SCANS
               if low.endswith(archivelayout.SCAN_EXTS) else "")
        dest = os.path.join(build_dir, sub, name)
        d = os.path.dirname(dest)
        if not os.path.isdir(d):
            os.makedirs(d)
        if os.path.exists(dest):
            continue
        shutil.move(src, dest)
        carried.append(dest)
    return carried


def _move(src, dest):
    d = os.path.dirname(dest)
    if not os.path.isdir(d):
        os.makedirs(d)
    if os.path.exists(dest):
        raise IOError("destination exists: %s" % dest)
    size = os.path.getsize(src)
    shutil.move(src, dest)
    if os.path.getsize(dest) != size:
        raise IOError("size changed during move")


# ---------------------------------------------------------------- report ----
def format_plan(plans):
    lines = ["ACCESSION PLAN", "=" * 92]
    counts = collections.Counter(p.residency for p in plans)
    lines.append("%d image(s): %s"
                 % (len(plans),
                    ", ".join("%d %s" % (counts[k], k)
                              for k in (FULL, SELECTIVE, EXECUTABLE, NONE)
                              if counts[k])))
    lines.append("")
    lines.append("%-52s %-11s %6s  %s"
                 % ("canonical name", "residency", "files", "reason"))
    lines.append("-" * 92)
    for p in sorted(plans, key=lambda p: p.canonical):
        lines.append("%-52s %-11s %6d  %s"
                     % (p.canonical[:52], p.residency, len(p.extract),
                        p.reason[:38]))
    return "\n".join(lines)


def format_residency(table=None):
    table = load_residency() if table is None else table
    lines = ["RESEARCH RESIDENCY", "=" * 88]
    counts = collections.Counter(v["residency"] for v in table.values())
    lines.append("%d build(s): %s"
                 % (len(table),
                    ", ".join("%d %s" % (counts[k], k)
                              for k in (FULL, SELECTIVE, EXECUTABLE, NONE)
                              if counts[k])))
    lines.append("")
    for name in sorted(table):
        row = table[name]
        lines.append("%-52s %-11s %5s files"
                     % (name[:52], row["residency"], row.get("files", 0)))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("root", nargs="?", help="acquisition folder")
    ap.add_argument("--apply", action="store_true", help="execute the plan")
    ap.add_argument("--report", action="store_true",
                    help="show the stored residency table")
    ap.add_argument("--adopt", action="store_true",
                    help="register stored images the disc ledger is missing")
    a = ap.parse_args(argv)

    if a.adopt:
        rows = adopt(a.root, apply_=a.apply)
        done = [r for r in rows if r[2]]
        for path, canonical, ok, why in rows:
            print("  %-6s %-58s %s" % ("OK" if ok else "SKIP",
                                       canonical[:58], why))
        print("\n%d image(s) %s, %d refused"
              % (len(done), "registered" if a.apply else "would be registered",
                 len(rows) - len(done)))
        if not a.apply:
            print("Plan only. Re-run with --adopt --apply.")
        return 0

    if a.report or not a.root:
        print(format_residency())
        return 0

    plans = plan(a.root)
    print(format_plan(plans))
    if not a.apply:
        print("\nPlan only. Re-run with --apply to extract, store and register.")
        return 0
    log = apply(plans)
    print("\nextracted %d build(s), moved %d image(s), %d failure(s)"
          % (len(log["extracted"]), len(log["moved"]), len(log["failed"])))
    for f in log["failed"]:
        print("  FAILED %s: %s" % (f["canonical"], f["why"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
