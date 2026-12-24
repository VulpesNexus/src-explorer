"""
srcsdk.tools.discaudit — hash every file on every held disc, in place.

    python -m srcsdk.tools.discaudit                 # hash and write the ledger
    python -m srcsdk.tools.discaudit --compare       # what differs, per title
    python -m srcsdk.tools.discaudit --compare --title "Burnout 3"
    python -m srcsdk.tools.discaudit --variance --write   # the difference ledger

**The category-eliminating capability.** Questions like *"do the EA reissue's
assets differ from the original?"*, *"is the Korean release only a different
executable?"* and *"are these two pressings the same disc?"* were all
`UNRESOLVED` for the same reason: answering them appeared to require extracting
two asset trees, which is tens of gigabytes and a storage decision.

It does not. A disc filesystem already states where every file begins and how
long it is, so each file can be hashed **in place**, and two builds compared
file by file with nothing written but a digest. One pass over the images
resolves an entire class of question at once and keeps resolving it for every
build acquired afterward.

Writes `Reversing/Documentation/disc_files.json`, which
`knowledge.confidence` reads to grade a build's `assets` aspect: with it,
PROVEN; without it, LIKELY at best.

Comparison rules
----------------
Files are matched on their **path within the disc**, upper-cased. Unlike the
cross-build asset compare in `core.crossbuild`, a disc's own layout *is* stable
-- it is the same game on the same platform — so path matching is correct here
and basename matching would merge the two copies of a track that Burnout ships
under `FORWARD` and `REVERSE`.

A difference is reported as one of:

    added / removed     the file is on one disc only
    changed             same path, different digest
    resized             same path, different length (a changed file, cheaply)

The difference ledger
---------------------
`compare()` answers the question for **a pair**, and `--compare` printed every
build against `names[0]` and stored nothing — so any other pair meant another
run, and *"which builds hold this exact file?"* could not be asked at all.

`variance()` answers it for **a group**, in one pass, and `--variance --write`
persists it to `version_diff.json`. The shape is `path -> {digest: [builds]}`:
two builds differ at a path exactly when they sit under different digests, so
every pairwise diff is a lookup rather than a re-run, and the *number of
distinct versions of a file* — which no pairwise form can express — is the
length of that mapping. `differing_paths()` reduces it to the question an
extraction policy asks.

Only non-invariant paths are stored. A path every build agrees on is already
fully described by `disc_files.json`, and writing it twice would create a second
copy that can disagree with the first.
"""
import argparse
import collections
import io
import json
import os

from ..bin import discimage
from ..core import corpus
from ..knowledge import lineage

LEDGER = "disc_files.json"

#: The persisted difference ledger. `LEDGER` records what each disc holds;
#: this records **what differs between the discs of one game**, which is a
#: derived fact and therefore stored derived — see `variance()`.
VARIANCE = "version_diff.json"


def _ledger_path():
    from ..core import db
    return os.path.join(db.repo_root(), "Reversing", "Documentation", LEDGER)


def audit(images=None, progress=None, max_file=1 << 31, unread=None):
    """`{canonical: {path: [sha256, size]}}` for every image held.

    `unread`, a list, receives `(canonical, path, reason)` for each file its
    image does not hold whole; such a file has no digest, so no row.
    """
    images = lineage.disc_ledger() if images is None else images
    out = {}
    for i, (canonical, rec) in enumerate(sorted(images.items()), 1):
        path = rec.get("path")
        if not path or not os.path.isfile(path):
            continue
        img = discimage.identify(path)
        files = discimage.walk(img)
        if progress:
            progress(i, len(images), canonical, len(files))
        table = {}
        for rel, size, lba in files:
            if size > max_file:
                continue
            try:
                table[rel] = [discimage.file_digest(img, lba, size), size]
            except OSError as exc:
                if unread is not None:
                    unread.append((canonical, rel, str(exc)))
        out[canonical] = table
    return out


def load(path=None):
    p = path or _ledger_path()
    if not os.path.isfile(p):
        return {}
    with io.open(p, encoding="utf-8") as fh:
        return json.load(fh).get("builds", {})


def save(builds, path=None):
    p = path or _ledger_path()
    with io.open(p, "w", encoding="utf-8") as fh:
        json.dump({"builds": builds}, fh, indent=0, sort_keys=True)
    return p


Diff = collections.namedtuple("Diff", "a b added removed changed identical")


def compare(a_files, b_files):
    """File-level difference between two discs."""
    added = sorted(set(b_files) - set(a_files))
    removed = sorted(set(a_files) - set(b_files))
    changed, identical = [], []
    for path in sorted(set(a_files) & set(b_files)):
        if a_files[path][0] == b_files[path][0]:
            identical.append(path)
        else:
            changed.append(path)
    return added, removed, changed, identical


def group_key(canonical, rec=None):
    """`(title, platform)` for one build, or `None` if neither source knows.

    **The record first, the name second, and never `"?"`.** A disc-ledger row
    written by `accession.register_images` carries blank `title`/`platform` by
    design — that function's own docstring says it "leaves the descriptive
    fields blank for a later pass to fill" — and the later pass was never run
    for 11 of the 60 hashed builds. `groups()` read those as title `"?"` and
    platform `"?"`, then handed them to `compare()` as a single comparison
    group: **a PSP UMD, three Xbox demo discs and a GameCube disc, diffed
    against each other by path**. Every file came out `added` or `removed`,
    which is the answer that looks like a diff and contains no information.

    `core.corpus.parse_canonical` reads both fields straight out of the name
    those rows already carry, so a placeholder row groups correctly without a
    re-identification pass. A row that *does* state them still wins, because a
    probe that read the image outranks a string.

    Returns `None` rather than a placeholder: a build nobody can place must not
    be compared against another build nobody can place. They are not peers;
    they are two separate unknowns, and `"?"` asserted they were the same one.
    """
    rec = rec or {}
    title = rec.get("title") or ""
    platform = rec.get("platform") or ""
    if not (title and platform):
        parsed = corpus.parse_canonical(canonical)
        if parsed is not None:
            title = title or parsed.title
            platform = platform or parsed.platform
    if not (title and platform):
        return None
    return (title, platform)


def groups(builds):
    """`{(title, platform): [canonical]}` — what is worth comparing.

    Only groups with more than one build are returned: a build with no peer has
    nothing to differ from, which is not the same as having no differences.
    """
    out = collections.OrderedDict()
    ledger_ = lineage.disc_ledger()
    for canonical in sorted(builds):
        key = group_key(canonical, ledger_.get(canonical))
        if key is None:
            continue
        out.setdefault(key, []).append(canonical)
    return {k: v for k, v in out.items() if len(v) > 1}


def ungrouped(builds):
    """`[canonical]` that `groups()` could not place. Never silently empty.

    A build that cannot be placed is excluded from every comparison, so it is
    excluded from the difference ledger — which means it would silently look
    like a build with no differences. Reporting the list is what stops that.
    """
    ledger_ = lineage.disc_ledger()
    return sorted(c for c in builds
                  if group_key(c, ledger_.get(c)) is None)


# --------------------------------------------------------------- variance ----
#: Every build of the group holds this path, with one digest between them.
INVARIANT = "invariant"
#: Every build holds it and they do not agree on the bytes.
VARIANT = "variant"
#: Some builds of the group do not hold it at all. It may *also* vary among
#: those that do, which `digests` states — these are two facts and collapsing
#: them into one word loses the second.
PARTIAL = "partial"

STATES = (INVARIANT, VARIANT, PARTIAL)


def variance(builds, only_title=""):
    """`{(title, platform): {path: record}}` — what differs, per game.

    **The list of everything that differs between the versions of one game,
    stored rather than printed.** `compare()` answers it for a *pair*, and
    `format_compare` printed one build against `names[0]` and kept nothing --
    so a question about any other pair meant another full run, and a question
    about "which builds hold this exact file?" could not be asked at all.

    The representation is `path -> {digest: [builds]}`, which is the whole
    pairwise difference matrix in one pass over the files rather than one pass
    per pair: two builds differ at a path exactly when they appear under
    different digests, and that is a lookup. It also answers the question the
    pairwise form cannot — *how many distinct versions of this file exist,
    and which builds share each* — which is the one an extraction policy needs.

    **Only non-invariant paths are recorded.** A path every build agrees on is
    already fully described by `disc_files.json`; writing it here again would
    make this a second copy of the ledger that can disagree with the first.
    The invariant count is kept as a number, because a proportion needs its
    denominator.
    """
    out = collections.OrderedDict()
    for key, names in sorted(groups(builds).items()):
        if only_title and only_title.lower() not in key[0].lower():
            continue
        by_path = {}
        for name in names:
            for path, (digest, size) in builds[name].items():
                by_path.setdefault(path, {}).setdefault(digest, []).append(name)
        paths = collections.OrderedDict()
        invariant = 0
        for path in sorted(by_path):
            digests = by_path[path]
            holders = sum(len(v) for v in digests.values())
            if holders == len(names) and len(digests) == 1:
                invariant += 1
                continue
            state = VARIANT if holders == len(names) else PARTIAL
            paths[path] = {
                "state": state,
                "versions": len(digests),
                "digests": collections.OrderedDict(
                    (d, sorted(v)) for d, v in sorted(
                        digests.items(), key=lambda kv: (-len(kv[1]), kv[0]))),
                "absent_from": sorted(
                    set(names) - {b for v in digests.values() for b in v}),
                "sizes": sorted({builds[b][path][1]
                                 for v in digests.values() for b in v}),
            }
        out[key] = {
            "builds": list(names),
            "invariant": invariant,
            "variant": sum(1 for r in paths.values()
                           if r["state"] == VARIANT),
            "partial": sum(1 for r in paths.values()
                           if r["state"] == PARTIAL),
            "paths": paths,
        }
    return out


def _variance_path():
    from ..core import db
    return os.path.join(db.repo_root(), "Reversing", "Documentation", VARIANCE)


def save_variance(table, path=None, ungrouped_builds=()):
    """Persist the difference ledger. Group keys become `title|platform`."""
    p = path or _variance_path()
    doc = {
        "rule": "paths are matched within a (title, platform) group, "
                "upper-cased, exactly as core.crossbuild does NOT — a disc's "
                "own layout is stable, so path matching is correct here",
        "states": {INVARIANT: "every build agrees; counted, not listed",
                   VARIANT: "every build holds it, the bytes differ",
                   PARTIAL: "at least one build does not hold it"},
        "ungrouped": list(ungrouped_builds),
        "groups": collections.OrderedDict(
            ("%s|%s" % k, v) for k, v in table.items()),
    }
    with io.open(p, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=0, sort_keys=False)
    return p


def load_variance(path=None):
    p = path or _variance_path()
    if not os.path.isfile(p):
        return {}
    with io.open(p, encoding="utf-8") as fh:
        return json.load(fh)


def differing_paths(table):
    """`{canonical: {path}}` — every path this build differs from a peer at.

    The extraction question, asked of the difference ledger: a build's unique
    content is exactly the paths where it does not share a digest with every
    peer. `PARTIAL` counts for the builds that hold it; a build that lacks the
    file entirely has nothing to extract for it.
    """
    out = collections.defaultdict(set)
    for group in table.values():
        peers = len(group["builds"])
        for path, rec in group["paths"].items():
            for digest, holders in rec["digests"].items():
                if len(holders) == peers:
                    continue
                for b in holders:
                    out[b].add(path)
    return dict(out)


def format_variance(table, only_title="", ungrouped_builds=()):
    lines = ["VERSION DIFFERENCE LEDGER", "=" * 78, "",
             "%-34s %6s %9s %8s %8s" % ("title / platform", "discs",
                                        "invariant", "variant", "partial")]
    lines.append("-" * 78)
    ti = tv = tp = 0
    for (title, platform), g in table.items():
        if only_title and only_title.lower() not in title.lower():
            continue
        lines.append("%-34s %6d %9d %8d %8d"
                     % (("%s / %s" % (title, platform))[:34], len(g["builds"]),
                        g["invariant"], g["variant"], g["partial"]))
        ti += g["invariant"]
        tv += g["variant"]
        tp += g["partial"]
    lines.append("-" * 78)
    lines.append("%-34s %6s %9d %8d %8d" % ("TOTAL", "", ti, tv, tp))
    if ungrouped_builds:
        lines.append("")
        lines.append("NOT COMPARED — no title/platform could be established "
                     "for these %d build(s);" % len(ungrouped_builds))
        lines.append("they are excluded from every figure above rather than "
                     "compared against each other:")
        for b in ungrouped_builds:
            lines.append("    %s" % b)
    return "\n".join(lines)


def format_compare(builds, only_title=""):
    lines = ["DISC FILE COMPARISON", "=" * 78]
    for (title, platform), names in sorted(groups(builds).items()):
        if only_title and only_title.lower() not in title.lower():
            continue
        lines.append("")
        lines.append("%s — %s, %d discs" % (title, platform, len(names)))
        lines.append("-" * 78)
        base = names[0]
        for other in names[1:]:
            added, removed, changed, identical = compare(builds[base],
                                                         builds[other])
            lines.append("  %s" % other)
            lines.append("    vs %s" % base)
            lines.append("      %d identical, %d changed, %d only here, "
                         "%d only there"
                         % (len(identical), len(changed), len(added),
                            len(removed)))
            for path in changed[:8]:
                lines.append("        changed  %s" % path)
            if len(changed) > 8:
                lines.append("        ... %d more changed" % (len(changed) - 8))
            for path in added[:5]:
                lines.append("        only here  %s" % path)
            for path in removed[:5]:
                lines.append("        only there %s" % path)
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--compare", action="store_true",
                    help="report differences from the stored ledger")
    ap.add_argument("--variance", action="store_true",
                    help="compute the difference ledger and report it")
    ap.add_argument("--write", action="store_true",
                    help="with --variance, persist it to " + VARIANCE)
    ap.add_argument("--title", default="",
                    help="restrict --compare / --variance")
    a = ap.parse_args(argv)

    if a.compare or a.variance:
        builds = load()
        if not builds:
            print("No file ledger yet. Run without --compare first.")
            return 0
        if a.compare:
            print(format_compare(builds, a.title))
            return 0
        table = variance(builds, a.title)
        loose = ungrouped(builds)
        print(format_variance(table, a.title, loose))
        if a.write:
            path = save_variance(table, ungrouped_builds=loose)
            print("\n-> %s" % path)
        return 0

    def progress(i, n, name, files):
        print("  [%d/%d] %-52s %5d files" % (i, n, name[:52], files),
              flush=True)

    unread = []
    builds = audit(progress=progress, unread=unread)
    for name, rel, why in unread:
        print("  UNREAD %s%s: %s" % (name, rel, why))
    path = save(builds)
    total = sum(len(v) for v in builds.values())
    print("\n%d disc(s), %d file(s) hashed -> %s"
          % (len(builds), total, path))

    # **The difference ledger is derived, so it is rewritten here rather than
    # left for a command somebody has to remember.** A derived file that is
    # refreshed by a separate invocation is a derived file that goes stale, and
    # this project has the receipts: `disc_files.json` itself drifted out of
    # agreement with `disc_images.json` because the pass that would have
    # reconciled them was optional and never run. Regenerating costs one pass
    # over digests already in memory.
    table = variance(builds)
    loose = ungrouped(builds)
    vpath = save_variance(table, ungrouped_builds=loose)
    print(format_variance(table, "", loose))
    print("\n-> %s" % vpath)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
