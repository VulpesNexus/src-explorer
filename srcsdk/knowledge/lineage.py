"""
srcsdk.knowledge.lineage — builds as families, not as a flat list.

The corpus registry answers *"what is this build?"* one row at a time. It
cannot answer the questions a researcher actually asks:

    What is the nearest ancestor of this build?
    Which retail release descended from this prototype?
    Which of these releases are merely alternate pressings?
    Which discs are genuinely unique?

Those are questions about **relationships**, and a flat list has none. This
module derives them.

Three relationships, three different kinds of evidence
-----------------------------------------------------
**IDENTICAL** — two entries whose *content* is the same. Decided by a hash and
nothing else: same disc digest, or same boot-executable digest. Two catalog
numbers over one disc image is the normal case for a reissue, and reporting
those as two builds inflates every count in the project.

**PRESSING** — same title, platform, region and serial; different disc bytes.
A genuine alternate pressing (Platinum, EA Classics, a bundle) or a different
dump of the same disc. The distinction between those two matters and cannot be
made from hashes alone, so it is *stated as unresolved* rather than guessed.

**DESCENDS_FROM** — a build's nearest ancestor in its own development line.
Ordered by date, restricted to one title, and **graded**: sharing a serial with
an earlier prototype is far stronger evidence of direct descent than merely
being the next dated build in the same title.

Why the grading matters more here than anywhere else
----------------------------------------------------
A lineage graph is exactly the kind of artifact that looks authoritative and is
mostly inference. `Burnout 3 (Prototype) (NTSC-U) (2004-07-20)` boots
`SLUS_210.50` and so does `Burnout 3 (Retail) (NTSC-U) (SLUS-21050)` — that is
a **serial-anchored** descent and is worth stating. Ordering the six Revenge
demos by date and calling each the parent of the next is **not**, and is marked
`[INF]` so nobody builds on it.

Reads the corpus registry and, when present, the disc-image ledger written by
`tools.discimport`. Computes nothing it cannot cite.

Stdlib-only.
"""
import collections
import datetime
import io
import json
import os

from ..core import provenance
from ..core import title as title_mod

#: Relationship kinds.
IDENTICAL = "identical"
PRESSING = "pressing"
DESCENDS_FROM = "descends-from"

#: Where `tools.discimport` records what it identified.
DISC_LEDGER = "disc_images.json"

#: Build types in development order. Anything unknown sorts last.
TYPE_ORDER = {"Prototype": 0, "Demo": 1, "Retail": 2}

Relation = collections.namedtuple("Relation", "kind a b grade why")


def _iso(text):
    """A sortable date from an identifier, or None.

    Identifiers are either an ISO date (`2004-07-20`) or a catalog serial
    (`SLES-52585`). Only the first is a date, and a serial that happens to
    parse must not become one.
    """
    if not text or len(text) < 10:
        return None
    try:
        return datetime.date(*(int(p) for p in text[:10].split("-")))
    except (ValueError, TypeError):
        return None


def disc_ledger(path=None):
    """`{canonical name: record}` for imported disc images, or {}."""
    from ..core import db
    if path is None:
        try:
            path = os.path.join(db.repo_root(), "Reversing", "Documentation",
                                DISC_LEDGER)
        except RuntimeError:
            return {}
    if not os.path.isfile(path):
        return {}
    with io.open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("images", doc) if isinstance(doc, dict) else doc
    out = {}
    for r in rows:
        key = r.get("canonical") or r.get("path")
        if not key:
            continue
        held = out.get(key)
        if held is None:
            out[key] = r
            continue
        # **Two images, one canonical name.** A build can legitimately be held
        # twice — a verified dump and a corrupt one — and both are the same
        # *build*, so both produce the same canonical name. Keying on it
        # silently dropped whichever arrived second, and which one survived was
        # decided by insertion order rather than by evidence.
        #
        # The good copy wins, the other is kept as an alternate, and nothing is
        # lost without being recorded.
        best, other = _prefer(held, r)
        best = dict(best)
        best.setdefault("alternates", []).append(
            {"path": other.get("path"), "sha1": other.get("sha1"),
             "size": other.get("size"),
             "why": "same canonical name; %s" % _why_worse(other)})
        out[key] = best
    return out


#: A marker this project puts in a filename when an image is known to be a bad
#: dump. Content decides which image is authoritative; this only decides which
#: record represents the build when two images describe the same one.
BAD_MARKER = "[bad dump]"


def marked_bad(rec):
    """Whether this image's own filename marks it as a bad dump.

    Folded: the marker is typed into a filename by a person, and
    `... [BAD DUMP].bin` is the same statement as `... [bad dump].bin`.
    Matched verbatim, the capitals read as *not marked* and the bad dump could
    be chosen as the record that represents its build.
    """
    return BAD_MARKER in (rec.get("path") or "").lower()


def _prefer(a, b):
    """(better, worse) of two records for one build."""
    a_bad = marked_bad(a)
    b_bad = marked_bad(b)
    if a_bad != b_bad:
        return (b, a) if a_bad else (a, b)
    # Neither is marked: prefer the one that has a hash at all, then the first.
    if bool(a.get("sha1")) != bool(b.get("sha1")):
        return (a, b) if a.get("sha1") else (b, a)
    return a, b


def _why_worse(rec):
    if marked_bad(rec):
        return "marked as a bad dump"
    if not rec.get("sha1"):
        return "unhashed"
    return "duplicate record"


class Build(object):
    """One build, with the fields lineage reasons over."""

    __slots__ = ("canonical", "title", "title_key", "build_type", "region",
                 "platform", "identifier", "serial", "exe_sha256",
                 "disc_sha1", "date", "row")

    def __init__(self, row, disc=None):
        self.row = row
        self.canonical = row.get("canonical") or row.get("dir") or ""
        self.title = row.get("title") or ""
        self.title_key = title_mod.title_key(self.title)
        self.build_type = row.get("build_type") or ""
        self.region = row.get("region") or ""
        self.platform = row.get("platform") or ""
        self.identifier = row.get("identifier") or ""
        self.serial = (row.get("serial") or row.get("catalog") or "").upper()
        self.exe_sha256 = row.get("sha256") or ""
        self.disc_sha1 = (disc or {}).get("sha1", "")
        self.date = _iso(self.identifier)

    @property
    def serial_key(self):
        """`SLUS_210.50` and `SLUS-21050` are the same serial."""
        return self.serial.replace("_", "").replace(".", "").replace("-", "")

    def sort_key(self):
        return (self.date or datetime.date(9999, 1, 1),
                TYPE_ORDER.get(self.build_type, 9), self.canonical)

    def __repr__(self):
        return "<Build %s>" % self.canonical


def builds(rows=None, discs=None):
    """`[Build]` over everything the collection holds.

    **Two sources, because a build can be held two ways.** The corpus registry
    catalogs *extracted* build directories; the disc ledger catalogs
    *images*. A disc that has been acquired, identified and stored but not
    extracted is still a build the collection has, and leaving it out means the
    lineage cannot answer "which retail release descended from this prototype?"
    for the fourteen discs accessioned on 2026-07-30 — including the Burnout 3
    retail disc that shares a serial with a prototype already held.

    Registry rows win where both know a build: an extracted tree carries more
    than an image does.
    """
    from ..core import registry
    rows = registry.rows() if rows is None else rows
    discs = disc_ledger() if discs is None else discs
    out, seen = [], set()
    for r in rows:
        name = r.get("canonical") or r.get("dir")
        seen.add(name)
        out.append(Build(r, discs.get(name)))
    for name, rec in sorted(discs.items()):
        if name in seen or not rec.get("title"):
            continue
        seen.add(name)
        out.append(Build({
            "canonical": name, "title": rec.get("title"),
            "build_type": rec.get("build_type") or "Retail",
            "region": rec.get("region"), "platform": rec.get("platform"),
            "identifier": rec.get("identifier"),
            "serial": rec.get("identifier"), "sha256": "",
            "image_only": True, "image_path": rec.get("path"),
        }, rec))
    return out


# --------------------------------------------------------------- content ----
def identical_groups(bs=None):
    """`[[Build]]` — entries proven to hold the same content.

    Grouped on a **hash**, never on a name. Two catalog numbers over one
    image is what a reissue looks like, and the project's own count of "how
    many builds do we have" is wrong by exactly the size of these groups.
    """
    bs = builds() if bs is None else bs
    out = []
    for field in ("disc_sha1", "exe_sha256"):
        seen = collections.OrderedDict()
        for b in bs:
            key = getattr(b, field)
            if key:
                seen.setdefault(key, []).append(b)
        for key, group in seen.items():
            if len(group) > 1 and group not in out:
                out.append(group)
    # A group found by disc hash subsumes the same set found by exe hash.
    unique, keys = [], set()
    for group in out:
        key = frozenset(b.canonical for b in group)
        if key not in keys:
            keys.add(key)
            unique.append(group)
    return unique


def pressings(bs=None):
    """`[[Build]]` — same release, different bytes.

    Same title, platform, region and serial; different disc digest. Either a
    genuine alternate pressing or a second dump of one disc, and **this cannot
    tell which** — the difference lives in the disc's layout and padding, not
    in anything the registry records. Reported as a question.
    """
    bs = builds() if bs is None else bs
    seen = collections.OrderedDict()
    for b in bs:
        if not b.serial_key or b.build_type != "Retail":
            continue
        seen.setdefault((b.title_key, b.platform, b.region, b.serial_key),
                        []).append(b)
    out = []
    for _key, group in seen.items():
        digests = {b.disc_sha1 for b in group if b.disc_sha1}
        if len(group) > 1 and len(digests) > 1:
            out.append(group)
    return out


# -------------------------------------------------------------- ancestry ----
def ancestor(build, bs=None):
    """`Relation` naming this build's nearest ancestor, or None.

    Search order, strongest evidence first:

    1. **same serial**, earlier date — the same disc identity being iterated,
       which is as close to direct descent as a disc corpus can witness;
    2. **same platform and region**, earlier date;
    3. **same title**, earlier date — ordering, not descent, and graded `INF`.
    """
    bs = builds() if bs is None else bs
    if build.date is None:
        # A retail disc identified by serial has no date, so its ancestor is
        # the latest dated build sharing its serial.
        same = [b for b in bs if b is not build and b.date
                and b.serial_key and b.serial_key == build.serial_key]
        if same:
            best = max(same, key=lambda b: b.date)
            return Relation(DESCENDS_FROM, build.canonical, best.canonical,
                            provenance.SUP,
                            "boots the same serial %s and is dated %s"
                            % (build.serial, best.identifier))
        # No dated build shares the serial. The retail PAL Burnout 3 boots
        # SLES_525.85 while its PAL prototype boots SLES_525.84 — one digit
        # apart and *not* the same disc identity, so this falls back to
        # platform and region and says plainly that it is ordering.
        near = [b for b in bs if b is not build and b.date
                and b.title_key == build.title_key
                and b.platform == build.platform
                and (b.region == build.region or not build.region)]
        if near:
            best = max(near, key=lambda b: b.date)
            return Relation(DESCENDS_FROM, build.canonical, best.canonical,
                            provenance.INF,
                            "the latest dated %s build of this title on this "
                            "platform; its serial differs, so descent is "
                            "inferred from order alone" % (build.region or "?"))
        return None

    earlier = [b for b in bs if b is not build and b.date
               and b.date < build.date and b.title_key == build.title_key]
    if not earlier:
        return None
    for pick, grade, why in (
            (lambda b: b.serial_key and b.serial_key == build.serial_key,
             provenance.SUP, "same serial %s" % build.serial),
            (lambda b: b.platform == build.platform
             and b.region == build.region,
             provenance.INF, "same platform and region"),
            (lambda b: True, provenance.INF,
             "the previous dated build of this title; ordering, not "
             "demonstrated descent")):
        pool = [b for b in earlier if pick(b)]
        if pool:
            best = max(pool, key=lambda b: b.date)
            return Relation(DESCENDS_FROM, build.canonical, best.canonical,
                            grade, why)
    return None


def descendants(build, bs=None):
    """Builds whose nearest ancestor is this one."""
    bs = builds() if bs is None else bs
    out = []
    for b in bs:
        rel = ancestor(b, bs)
        if rel and rel.b == build.canonical:
            out.append((b, rel))
    return out


def family(title_key, bs=None):
    """Every build of one title, in development order, with its relations."""
    bs = builds() if bs is None else bs
    members = sorted((b for b in bs if b.title_key == title_key),
                     key=lambda b: b.sort_key())
    return members


def unique_discs(bs=None):
    """Builds that no other entry duplicates — the genuinely distinct discs."""
    bs = builds() if bs is None else bs
    duplicated = set()
    for group in identical_groups(bs):
        for b in group[1:]:
            duplicated.add(b.canonical)
    return [b for b in bs if b.canonical not in duplicated]


# ---------------------------------------------------------------- report ----
def format_family(title_key, bs=None):
    bs = builds() if bs is None else bs
    members = family(title_key, bs)
    if not members:
        return ""
    name = title_mod.CANONICAL_TITLE_NAMES.get(title_key, title_key)
    lines = ["%s -- %d build(s)" % (name, len(members)), "-" * 72]
    by_kind = collections.OrderedDict()
    for b in members:
        by_kind.setdefault(b.build_type or "(unclassified)", []).append(b)
    by_name = {b.canonical: b for b in bs}
    for kind in sorted(by_kind, key=lambda k: TYPE_ORDER.get(k, 9)):
        lines.append("  %s" % kind)
        for b in by_kind[kind]:
            rel = ancestor(b, bs)
            tail = ""
            if rel:
                # Name the ancestor by what identifies it — its date or
                # serial — not by the last bracket in its name, which is the
                # platform and told the reader nothing.
                parent = by_name.get(rel.b)
                who = parent.identifier if parent else rel.b
                if parent and parent.platform != b.platform:
                    who += " " + parent.platform
                tail = "   <- %s [%s]" % (who, rel.grade)
            lines.append("    %-50s %-6s%s"
                         % (b.canonical[:50], b.platform, tail))
    return "\n".join(lines)


def format_report(bs=None):
    bs = builds() if bs is None else bs
    lines = ["BUILD LINEAGE", "=" * 72]
    keys = []
    for b in bs:
        if b.title_key not in keys:
            keys.append(b.title_key)
    lines.append("%d build(s) across %d title(s)" % (len(bs), len(keys)))

    same = identical_groups(bs)
    if same:
        lines.append("")
        lines.append("IDENTICAL CONTENT  (one disc, several catalogue entries)")
        for group in same:
            lines.append("  %s" % group[0].canonical)
            for b in group[1:]:
                lines.append("    == %s" % b.canonical)
    press = pressings(bs)
    if press:
        lines.append("")
        lines.append("ALTERNATE PRESSINGS  (same release, different bytes -- "
                     "pressing or re-dump is UNRESOLVED)")
        for group in press:
            for b in group:
                lines.append("  %-52s %s" % (b.canonical[:52],
                                             (b.disc_sha1 or "")[:12]))
    lines.append("")
    for key in sorted(keys):
        text = format_family(key, bs)
        if text:
            lines.append(text)
            lines.append("")
    return "\n".join(lines)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--title", help="one title key, e.g. burnout3")
    ap.add_argument("--unique", action="store_true",
                    help="list only genuinely distinct discs")
    a = ap.parse_args(argv)
    bs = builds()
    if a.unique:
        for b in sorted(unique_discs(bs), key=lambda b: b.canonical):
            print(b.canonical)
        return 0
    if a.title:
        print(format_family(a.title, bs))
        return 0
    print(format_report(bs))
    return 0



# Typed RC20 evidence graph. Legacy chronology heuristics above are never
# imported as accepted graph edges or used as portability permissions.
from .lineagegraph import (LineageGraph, GraphError, DOMAINS, NODE_TYPES,
                           RELATIONS, STATUSES, VERDICTS, ANCESTRY,
                           DEFAULT_GRAPH, review_delta)


if __name__ == "__main__":
    raise SystemExit(main())
