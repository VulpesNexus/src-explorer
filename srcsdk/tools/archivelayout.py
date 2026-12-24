"""
srcsdk.tools.archivelayout — the archive reflects the series, not the downloads.

    python -m srcsdk.tools.archivelayout            # plan
    python -m srcsdk.tools.archivelayout --apply    # normalise

**An archive organized by how files arrived is an archive nobody can navigate.**
The library still carried acquisition folders — `burnout-dominator-ulas-42095`,
`Burnout 2 Point of Impact (KR)`, `ULET00100-GS` — with scans inside them,
separated from the disc they document, and archive.org delivery artifacts
alongside.

Target, per platform and title:

    _<platform>/<Title>/
        <canonical build name>/
            <the image and its sidecars>
            Scans/       <scan files>
            Screenshots/ <captures, which are not scans>
        Manuals/    <pdf>
        Metadata/   <ini, notes>

**A build is one folder.** The image, the scans of the box it came in and any
extracted asset tree are the same artifact described three ways, and an
archive that files them under `Images/` and `Scans/` separates them by kind
rather than by subject — so the disc and its own disc scan end up two
directories apart. Grouping by build keeps every fact about one disc in one
place, and makes "which of these do I have scans for?" answerable by looking.

Nothing is renamed by guesswork: a scan is attached to a build by matching the
region and platform words in its own filename against the builds actually held.

`Manuals/` and `Metadata/` stay at title level, because a manual scanned from
one printing usually documents the title rather than a single pressing, and
declining is better than filing it under a disc it may not belong to.

What it will not touch
----------------------
Anything it cannot attribute. A file whose build cannot be determined stays
where it is and is reported, because a misfiled scan is worse than an unsorted
one — it becomes evidence for the wrong disc.

Deletion is limited to **delivery artifacts**: `_meta.xml`, `_meta.sqlite`,
`_files.xml`, `_archive.torrent`, `__ia_thumb.jpg`. Compressed archives are
*reported, never removed* — a `.7z` beside an extracted ISO is probably
redundant and "probably" is not a reason to delete a gigabyte.
"""
import argparse
import collections
import io
import json
import os
import shutil

from ..core import corpus

SCANS = "Scans"
SCREENSHOTS = "Screenshots"
MANUALS = "Manuals"
METADATA = "Metadata"

#: The folder a build's own files live in, relative to its title folder. It is
#: the canonical name and nothing else — there is no grouping level above it.
#: `Images` was that level until 2026-07-31; anything still spelling it is
#: reading a layout the archive no longer has.
def build_dir(title_dir, canonical):
    """Absolute path of one build's folder inside its title folder."""
    return os.path.join(title_dir, canonical)

#: Index files that name a data file in their own directory. Moving one
#: without the file it names breaks the pair, so they are only metadata when
#: nothing beside them answers to the name inside.
PAIRED_EXTS = {".cue": (".bin", ".img", ".iso"), ".dvd": (".iso", ".img")}


def _pairs_with_a_sibling(path, ext):
    """Is this index file's data file sitting beside it?

    Read from the file rather than assumed from the stem, because a `.cue`
    may name a differently-stemmed track -- and a cue that names a file which
    is NOT there is not a pair, so moving it breaks nothing.
    """
    wanted = PAIRED_EXTS.get(ext.lower())
    if not wanted:
        return False
    here = os.path.dirname(path)
    try:
        with io.open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read(8192)
    except OSError:
        return False
    for line in text.splitlines():
        line = line.strip()
        if not line.upper().startswith("FILE "):
            continue
        # `FILE "burnout.bin" BINARY`, or unquoted.
        name = line[5:].strip()
        if name.startswith('"') and '"' in name[1:]:
            name = name[1:name.index('"', 1) + 1].strip('"')
        else:
            name = name.split()[0] if name.split() else ""
        if name and os.path.exists(os.path.join(here, name)):
            return True
    # No FILE line names anything present: fall back to the stem, which is
    # what nearly every cue in the wild uses.
    stem = os.path.splitext(os.path.basename(path))[0]
    return any(os.path.exists(os.path.join(here, stem + w)) for w in wanted)


IMAGE_EXTS = (".iso", ".cso", ".gcm", ".wbfs", ".xiso", ".img", ".nkit.iso",
              ".nds", ".bin", ".rvz", ".ciso")
SCAN_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff")
MANUAL_EXTS = (".pdf",)
META_EXTS = (".ini", ".txt", ".nfo", ".json", ".dat", ".cue", ".dvd")

#: Delivery artifacts. Their only purpose was to carry a download.
JUNK_NAMES = ("__ia_thumb.jpg", "desktop.ini", "thumbs.db", ".ds_store")
JUNK_SUFFIXES = ("_meta.sqlite", "_meta.xml", "_files.xml", "_reviews.xml",
                 "_thumb.jpg", "_archive.torrent", ".torrent")

#: Reported, never deleted.
ARCHIVE_EXTS = (".7z", ".zip", ".rar", ".gz", ".bz2")

#: Region words a scan filename may carry → the region a build declares.
SCAN_REGIONS = (("kor", "Korea"), ("korea", "Korea"), ("asia", "Asia"),
                ("twn", "Asia"), ("jpn", "NTSC-J"), ("japan", "NTSC-J"),
                ("usa", "NTSC-U"), ("us ", "NTSC-U"), ("ntsc", "NTSC-U"),
                ("eur", "PAL"), ("pal", "PAL"), ("uk", "PAL"))

#: Platform words a scan filename may carry.
SCAN_PLATFORMS = (("xbox 360", "Xbox 360"), ("x360", "Xbox 360"),
                  ("xbox", "Xbox"), ("ps2", "PS2"), ("psp", "PSP"),
                  ("gamecube", "GameCube"), ("gc", "GameCube"),
                  ("ds", "DS"))

#: Retained rather than derived, and retained rather than deleted. `_PS1` is
#: not in `accession.PLATFORM_DIR`, so `_title_dirs()` never descends into a
#: PlayStation directory and this suffix is **unreachable by construction**;
#: measured 2026-08-21 over the whole archive, it matches **0 folders** against
#: 52 `(PS2)`, 18 `(Xbox)`, 15 `(Xbox 360)`, 14 `(PSP)`, 5 `(GameCube)` and 2
#: `(DS)`. It stays because the archive is a hand-kept library rather than
#: this project's corpus, and a suffix that costs nothing is cheaper than
#: discovering later that somebody filed a disc under it. **Deleting it would
#: be a silent narrowing of what this tool recognizes**; naming it here with
#: its measurement is not.
EXTRA_SUFFIXES = ("(PS1)",)

#: The platform token a canonical name ends with. A first-level folder that
#: ends in one of these **is** a build folder and its contents are already
#: where they belong. Reading `lineage.disc_ledger()` alone is not enough:
#: the ledger holds only builds whose image was accessioned, so every
#: prototype folder looked like an acquisition folder to be taken apart.
#:
#: **Derived from `core.corpus.PLATFORMS`, which owns the vocabulary.** This
#: was a hand copy for as long as it existed and it had already drifted — it
#: carried a seventh entry the archive does not have. The archive's folders
#: follow the corpus's own naming convention, which is why a suffix test works
#: on them at all, so one vocabulary is correct and two is the defect
#: `sdkaudit` exists to report. A platform added to `PLATFORMS` now reaches
#: this tool by existing.
PLATFORM_SUFFIXES = tuple(
    ["(%s)" % label for label in
     sorted(set(corpus.PLATFORMS.values()), key=str.lower)] +
    list(EXTRA_SUFFIXES))

#: Title-level folders that are not builds and are not normalized.
NON_BUILD_DIRS = (SCANS, SCREENSHOTS, MANUALS, METADATA)

#: Title-level folders holding material that documents the title rather than
#: any one pressing — press kits, catalogs. Left exactly as found.
#:
#: **`DLC` belongs here for the same reason `Manuals` does.** Downloadable
#: content normally files under the build it patches — a PSP level pack names
#: `ULES00703` in its own `PARAM.SFO`, an Xbox 360 title update names the media
#: id of one pressing — and then it lives in that build's `DLC/`. But a title
#: update whose media id matches **no pressing held** has no build to sit in,
#: and filing it under a guess would make it evidence for the wrong disc. That
#: is the case `DLC (unattributed)` exists for, and it is the same judgment the
#: rest of this module already makes: declining is better than misattributing.
#: `Trailer` joined on 2026-09-04, by decision, for
#: `Trailer (Burnout Exclusive DVD)` -- a promotional disc that is
#: title-level media and not a build. The folder was renamed to the
#: `Press Kit (...)` shape the archive already uses, because these
#: are PREFIXES: a folder called `Burnout Exclusive DVD Trailer`
#: would not match however the vocabulary grew.
NON_BUILD_PREFIXES = ("Press Kit", "DLC", "Trailer")


def is_build_dir(name, held=()):
    """Is this first-level folder one build's folder?"""
    return name in held or name.endswith(PLATFORM_SUFFIXES)


Move = collections.namedtuple("Move", "src dest why")
Plan = collections.namedtuple("Plan", "moves deletes keeps unattributed")


def _jeux():
    from . import accession
    return accession.JEUX


def _title_dirs(jeux=None):
    """`[(platform dir, title dir path)]` for every Burnout title folder."""
    from . import accession
    jeux = jeux or _jeux()
    if not jeux:
        return []  # no archive configured: nothing to lay out, and nowhere to write
    out = []
    for sub in accession.PLATFORM_DIR.values():
        base = os.path.join(jeux, sub)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            path = os.path.join(base, name)
            if os.path.isdir(path) and "burnout" in name.lower():
                out.append((sub, path))
    return out


def _builds_here(title_dir):
    """Canonical names of builds whose image lives under this title folder."""
    from ..knowledge import lineage
    out = []
    for name, rec in lineage.disc_ledger().items():
        p = rec.get("path") or ""
        if p and os.path.normcase(os.path.dirname(p)).startswith(
                os.path.normcase(title_dir)):
            out.append((name, rec))
    return out


def _attribute(filename, builds):
    """The canonical build a scan belongs to, or "" if it cannot be told.

    Matches on the **region and platform words in the scan's own filename**
    against the builds actually present. A scan naming neither, or naming a
    region two builds share, is left unattributed rather than guessed.
    """
    low = filename.lower()
    region = next((r for w, r in SCAN_REGIONS if w in low), "")
    platform = next((p for w, p in SCAN_PLATFORMS if w in low), "")
    if not region:
        return ""
    hits = []
    for name, _rec in builds:
        if "(%s)" % region not in name:
            continue
        if platform and "(%s)" % platform not in name:
            continue
        hits.append(name)
    return hits[0] if len(hits) == 1 else ""


def plan(jeux=None):
    """A `Plan`: what would move, what would go, what stays put."""
    moves, deletes, keeps, unattributed = [], [], [], []
    for _sub, title_dir in _title_dirs(jeux):
        builds = _builds_here(title_dir)
        held = set(name for name, _rec in builds)
        for dirpath, _dirs, files in os.walk(title_dir):
            rel = os.path.relpath(dirpath, title_dir)
            top = rel.split(os.sep)[0] if rel != "." else ""
            # A build's own folder, and the title-level folders, are the
            # target shape: whatever is inside them is already where it goes.
            if (top in NON_BUILD_DIRS or is_build_dir(top, held)
                    or top.startswith(NON_BUILD_PREFIXES)):
                continue
            for f in sorted(files):
                src = os.path.join(dirpath, f)
                low = f.lower()
                ext = os.path.splitext(low)[1]
                stem = os.path.splitext(f)[0]
                if low in JUNK_NAMES or low.endswith(JUNK_SUFFIXES):
                    deletes.append((src, "delivery artifact"))
                elif ext in ARCHIVE_EXTS:
                    keeps.append((src, "compressed archive — reported, never "
                                       "deleted automatically"))
                elif low.endswith(IMAGE_EXTS):
                    # An image already carries its canonical name; that name
                    # *is* the folder. An image that does not has not been
                    # identified yet, and identifying it is `discimport`'s job.
                    if stem in held or " (" in stem:
                        moves.append(Move(src,
                                          os.path.join(build_dir(title_dir,
                                                                 stem), f),
                                          "disc image"))
                    else:
                        unattributed.append(
                            (src, "not canonically named; identify it first"))
                elif ext in MANUAL_EXTS:
                    moves.append(Move(src,
                                      os.path.join(title_dir, MANUALS, f),
                                      "manual"))
                elif ext in SCAN_EXTS:
                    who = _attribute(f, builds)
                    if who:
                        moves.append(Move(
                            src,
                            os.path.join(build_dir(title_dir, who), SCANS, f),
                            "scan of %s" % who))
                    else:
                        unattributed.append(
                            (src, "no single build matches this filename"))
                elif ext in META_EXTS and _pairs_with_a_sibling(src, ext):
                    # **A `.cue` is not metadata, it is half of a disc image.**
                    # It names its data file by a BARE filename resolved in
                    # its OWN directory, so moving it to `Metadata/` and
                    # leaving the `.bin` behind produces a cue that cannot
                    # find its track. This ran once, on 2026-09-03, and
                    # separated `burnout.cue` from the 57 MiB `burnout.bin`
                    # beside it in `Press Kit (Burnout ArtInfo)`.
                    keeps.append((src, "half of a disc image pair; its data "
                                       "file is beside it"))
                elif ext in META_EXTS:
                    moves.append(Move(src,
                                      os.path.join(title_dir, METADATA, f),
                                      "metadata"))
                else:
                    keeps.append((src, "unrecognized; left in place"))
    return Plan(moves, deletes, keeps, unattributed)


def apply(p=None, jeux=None):
    """Execute a plan. Returns a log."""
    p = plan(jeux) if p is None else p
    log = {"moved": [], "deleted": [], "failed": [], "pruned": []}
    for m in p.moves:
        d = os.path.dirname(m.dest)
        try:
            if not os.path.isdir(d):
                os.makedirs(d)
            if os.path.exists(m.dest):
                log["failed"].append((m.src, "destination exists"))
                continue
            shutil.move(m.src, m.dest)
            log["moved"].append((m.src, m.dest))
        except OSError as exc:
            log["failed"].append((m.src, str(exc)))
    for src, _why in p.deletes:
        try:
            os.remove(src)
            log["deleted"].append(src)
        except OSError as exc:
            log["failed"].append((src, str(exc)))
    # Remove folders emptied by the move; never one that still holds anything.
    for _sub, title_dir in _title_dirs(jeux):
        for _ in range(4):
            for dirpath, _dirs, _files in os.walk(title_dir, topdown=False):
                if dirpath == title_dir:
                    continue
                if os.path.basename(dirpath) in (SCANS, SCREENSHOTS, MANUALS,
                                                 METADATA):
                    continue
                try:
                    if not os.listdir(dirpath):
                        os.rmdir(dirpath)
                        log["pruned"].append(dirpath)
                except OSError:
                    pass
    return log


def format_plan(p=None):
    p = plan() if p is None else p
    lines = ["ARCHIVE LAYOUT", "=" * 84]
    lines.append("%d move(s), %d delete(s), %d kept, %d unattributed"
                 % (len(p.moves), len(p.deletes), len(p.keeps),
                    len(p.unattributed)))
    by = collections.Counter(m.why.split(" of ")[0] for m in p.moves)
    lines.append("moves: " + ", ".join("%d %s" % (n, k)
                                       for k, n in by.most_common()))
    if p.deletes:
        lines.append("")
        lines.append("DELETE — delivery artifacts only")
        for src, _why in p.deletes[:8]:
            lines.append("  %s" % os.path.basename(src))
        if len(p.deletes) > 8:
            lines.append("  ... %d more" % (len(p.deletes) - 8))
    if p.unattributed:
        lines.append("")
        lines.append("LEFT IN PLACE — cannot be attributed to one build")
        for src, why in p.unattributed:
            lines.append("  %-52s %s" % (os.path.basename(src)[:52], why))
    if p.keeps:
        lines.append("")
        lines.append("KEPT — reported, not touched")
        for src, why in p.keeps:
            lines.append("  %-52s %s" % (os.path.basename(src)[:52], why))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--full", action="store_true", help="list every move")
    ap.add_argument("--json", help="write the plan or log as JSON")
    a = ap.parse_args(argv)
    p = plan()
    print(format_plan(p))
    if a.full:
        print("")
        for m in p.moves:
            jeux = _jeux()
            print("  %-58s -> %s"
                  % (os.path.relpath(m.src, jeux)[:58],
                     os.path.relpath(m.dest, jeux)))
    if not a.apply:
        print("\nPlan only. Re-run with --apply.")
        return 0
    log = apply(p)
    print("\nmoved %d, deleted %d, pruned %d empty folder(s), %d failure(s)"
          % (len(log["moved"]), len(log["deleted"]), len(log["pruned"]),
             len(log["failed"])))
    for src, why in log["failed"][:10]:
        print("  FAILED %s: %s" % (os.path.basename(src), why))
    if a.json:
        with io.open(a.json, "w", encoding="utf-8") as fh:
            json.dump(log, fh, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
