"""
srcsdk.core.crossbuild — questions that span builds: find a file, diff two builds.

**This is the code the project has written five times and kept nowhere.** The
meta audit counted at least five throwaway implementations of "compare two
builds' asset trees" — one per sprint that needed it — each walking the corpus
again, each deciding again what "the same file" means, each thrown away. It is
the single most repeated action in the project's history and it had no home.
It has one now.

It also answers the other standing project-level gap. The corpus is 16,000+
files across 57 builds and there has never been a way to ask *"which builds
contain FE.BGD, and are they the same file?"* without writing a script.

Two questions, one index
------------------------
    search(pattern)       -> where does a file like this exist, in which builds
    compare(a, b)         -> what differs between two builds' asset trees

Both are served by one pass over `validate.survey.iter_corpus`, which is the
project's single corpus walk. This module deliberately does **not** add a
fourteenth `os.walk`.

What "the same file" means here, and why
----------------------------------------
Files are matched **by basename, case-folded**, not by relative path. Layout is
not stable across builds and never was: the same track appears at
`Assets/TRACK1.BGD` in one build and `BURNOUT2/TRACKS/TRACK1.BGD` in another,
the container directory only appears from 2002-08-06 onward, and platform dumps
disagree entirely. Matching on path would report every file as added and every
file as removed, which is the answer that looks like a diff and contains no
information.

Basename alone is not enough either, and the corpus says so loudly: Burnout 2
stores each track twice, once under `TRACKS/FORWARD` and once under
`TRACKS/REVERSE`, with **identical filenames**. Matching on basename made 212
of ~650 files ambiguous in the first run of this module — a third of the
tree — which is not a defect in the corpus, it is two real files with one
name.

So the index is keyed on the plain filename, and disambiguation happens **in
the comparison, using both builds at once**. A name that occurs once on each
side pairs immediately, whatever its path. A name that occurs more than once is
deepened — `forward/aptl.p2w`, `reverse/aptl.p2w` — one directory at a time,
**on both sides together**, until each side is unique and the two sides agree
on the same set of tails.

Deepening each build independently is wrong, and measurably so: the first
version of this did that, and `B2ILINK.IRX` — which occurs once in the
prototype and twice in retail — came out keyed `b2ilink.irx` on one side and
`irx/b2ilink.irx` on the other. It was reported as *both* removed and added:
two phantom findings from one unchanged file. Identity is a question about a
pair of builds, so it is answered with both of them in hand.

Where that still does not resolve — the same name twice in one directory, or
two builds that genuinely do not agree on tails — the files stay in
`Diff.ambiguous` rather than being paired on a guess. That list is a
measurement of how well the assumption holds and is part of the output for that
reason.

Cheap first, expensive only when it decides something
-----------------------------------------------------
Two files of different sizes are different; no hash is needed and none is
taken. Only same-size pairs are hashed, and only for the pairs a caller asked
about. A full 57-build corpus scan never hashes anything unless a comparison
demands it.

Stdlib-only.
"""
import collections
import fnmatch
import hashlib
import os

#: One corpus file, as both verbs report it.
Hit = collections.namedtuple("Hit", "path build name ext size")

#: One basename present in both builds, with the verdict about its content.
#: `same` is True, False, or None when it was not determined (sizes differed,
#: so no hash was needed, or the file could not be read).
Pair = collections.namedtuple("Pair", "name a b size_a size_b same")

_HASH_CHUNK = 1 << 20


def _key(name):
    """The identity two builds are matched on: the filename, case-folded."""
    return os.path.basename(name).lower()


def _tail(path, depth):
    """The last `depth` path components, case-folded and `/`-joined."""
    parts = path.replace("\\", "/").split("/")
    return "/".join(parts[-depth:]).lower()


#: How far up the tree disambiguation may reach. Four covers
#: `TRACKS/FORWARD/APTL/APTL.P2W`; beyond that two files are not "the same
#: asset in two places" in any useful sense and belong in `ambiguous`.
MAX_DEPTH = 4


def _pair_up(ha, hb):
    """`([(a, b)], [unmatched_a], [unmatched_b], resolved)` for one filename.

    The joint disambiguation. Both sides are deepened together, so the two
    builds can never end up keyed at different depths — the defect that
    reported one unchanged `.IRX` as simultaneously added and removed.
    """
    if len(ha) <= 1 and len(hb) <= 1:
        if ha and hb:
            return [(ha[0], hb[0])], [], [], True
        return [], list(ha), list(hb), True
    for depth in range(2, MAX_DEPTH + 1):
        ka = collections.OrderedDict()
        kb = collections.OrderedDict()
        for h in ha:
            ka.setdefault(_tail(h.path, depth), []).append(h)
        for h in hb:
            kb.setdefault(_tail(h.path, depth), []).append(h)
        if not (all(len(v) == 1 for v in ka.values())
                and all(len(v) == 1 for v in kb.values())):
            continue
        pairs, only_a, only_b = [], [], []
        for tail, group in ka.items():
            if tail in kb:
                pairs.append((group[0], kb[tail][0]))
            else:
                only_a.append(group[0])
        for tail, group in kb.items():
            if tail not in ka:
                only_b.append(group[0])
        return pairs, only_a, only_b, True
    return [], [], [], False


def index(roots=None, exts=None):
    """`{build: {filename: [Hit]}}` — one pass over the corpus, nothing hashed.

    Keyed on the plain filename. A list per key rather than a single Hit,
    because a build genuinely may hold one name several times, and collapsing
    that would be a lie the caller could not detect. Deciding *which* copy
    corresponds to which is `compare`'s job, because it is a question about two
    builds and cannot be answered while looking at one.
    """
    from ..validate import survey
    want = None if exts is None else set(e.lower() for e in exts)
    out = collections.OrderedDict()
    for path, build, ext, size in survey.iter_corpus(roots):
        if want is not None and ext not in want:
            continue
        name = os.path.basename(path)
        out.setdefault(build, {}).setdefault(_key(name), []).append(
            Hit(path, build, name, ext, size))
    return out


def builds(idx=None):
    """`[(build, file count)]`, most files first."""
    idx = index() if idx is None else idx
    rows = [(b, sum(len(v) for v in files.values()))
            for b, files in idx.items()]
    rows.sort(key=lambda r: (-r[1], r[0]))
    return rows


# ---------------------------------------------------------------- search ----
def search(pattern, idx=None, exts=None, builds_=None, limit=0):
    """`[Hit]` for every corpus file whose name matches `pattern`.

    A pattern containing `*` or `?` is a glob against the whole filename;
    anything else is a case-insensitive substring. That is the behavior a
    person expects from a search box without being told, and it means
    `.bgd`, `FE`, `*.RW?` and `TRACK*` all do the obvious thing.
    """
    idx = index(exts=exts) if idx is None else idx
    pat = (pattern or "").strip().lower()
    if not pat:
        return []
    glob = any(c in pat for c in "*?[")
    keep = None if builds_ is None else set(builds_)
    out = []
    for build, files in idx.items():
        if keep is not None and build not in keep:
            continue
        for hits in files.values():
            for h in hits:
                # Matched against the **filename**, never the index key: a key
                # may carry disambiguating directories, and a user typing
                # `APTL.*` must not miss a file because the corpus happened to
                # store two of them.
                name = h.name.lower()
                if (fnmatch.fnmatch(name, pat) if glob else pat in name):
                    out.append(h)
    out.sort(key=lambda h: (h.name.lower(), h.build))
    return out[:limit] if limit else out


def where(name, idx=None):
    """Every build holding a file with this exact name, and whether it differs.

    The question a researcher actually asks — *"is TRACK1.BGD the same in the
    prototype as in retail?"* — answered in one call. Sizes come from the
    index; identical sizes are hashed, because that is the only case where the
    hash decides anything.
    """
    idx = index() if idx is None else idx
    key = _key(name)
    hits = []
    for _build, files in idx.items():
        hits.extend(files.get(key, ()))
    hits.sort(key=lambda h: h.build)
    groups = collections.OrderedDict()
    for h in hits:
        digest = None
        if sum(1 for x in hits if x.size == h.size) > 1:
            digest = sha256(h.path)
        groups.setdefault(digest or "size:%d" % h.size, []).append(h)
    return hits, groups


def _distinguishing_tail(hit, hits):
    """The shallowest path component that tells `hit` apart from the others.

    Purely for reporting: it turns "two distinct contents" into "the FORWARD
    one and the REVERSE one", which is the difference between a user believing
    their file changed and knowing that it did not.
    """
    others = [h for h in hits if h.path != hit.path]
    if not others:
        return ""
    mine = hit.path.replace("\\", "/").lower().split("/")
    for depth in range(2, MAX_DEPTH + 1):
        tail = "/".join(mine[-depth:-1])
        if not tail:
            continue
        if all("/".join(h.path.replace("\\", "/").lower().split("/")[-depth:-1])
               != tail for h in others):
            return tail
        # A tail shared only with copies of the *same* content still
        # distinguishes this group from the others.
        sharing = [h for h in others
                   if "/".join(h.path.replace("\\", "/").lower()
                               .split("/")[-depth:-1]) == tail]
        if sharing and all(os.path.basename(h.path).lower()
                           == os.path.basename(hit.path).lower()
                           for h in sharing):
            if len(sharing) < len(others):
                return tail
    return ""


def sha256(path, _cache={}):
    """Content digest, memoised per process. Returns "" if unreadable."""
    key = os.path.normcase(path)
    if key in _cache:
        return _cache[key]
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(_HASH_CHUNK), b""):
                h.update(chunk)
    except OSError:
        _cache[key] = ""
        return ""
    _cache[key] = h.hexdigest()
    return _cache[key]


# --------------------------------------------------------------- compare ----
class Diff(object):
    """What differs between two builds' asset trees.

    Deliberately four buckets and an honesty column:

        only_a / only_b   present in one build
        changed           same name, different bytes
        identical         same name, same bytes
        ambiguous         a name that occurs more than once in a build, so the
                          pairing is not well defined and was not guessed
    """

    __slots__ = ("a", "b", "only_a", "only_b", "changed", "identical",
                 "ambiguous", "hashed")

    def __init__(self, a, b):
        self.a = a
        self.b = b
        self.only_a = []        # [Hit]
        self.only_b = []        # [Hit]
        self.changed = []       # [Pair]
        self.identical = []     # [Pair]
        self.ambiguous = []     # [(key, n_a, n_b)]
        self.hashed = 0         # how many files were actually read

    @property
    def shared(self):
        return len(self.changed) + len(self.identical)

    def summary(self):
        parts = ["%d only in %s" % (len(self.only_a), self.a),
                 "%d only in %s" % (len(self.only_b), self.b),
                 "%d changed" % len(self.changed),
                 "%d identical" % len(self.identical)]
        if self.ambiguous:
            parts.append("%d ambiguous" % len(self.ambiguous))
        return ", ".join(parts)

    def __repr__(self):
        return "Diff(%s -> %s: %s)" % (self.a, self.b, self.summary())


def compare(a, b, idx=None, exts=None, hash_limit=0):
    """Diff two builds by filename, hashing only same-size pairs.

    `hash_limit` caps the bytes of any single file that will be read; a file
    larger than it is reported with `same=None` rather than pretending. Zero
    means no cap.
    """
    idx = index(exts=exts) if idx is None else idx
    fa = idx.get(a, {})
    fb = idx.get(b, {})
    d = Diff(a, b)
    for key in sorted(set(fa) | set(fb)):
        ha, hb = fa.get(key, []), fb.get(key, [])
        pairs, only_a, only_b, resolved = _pair_up(ha, hb)
        if not resolved:
            d.ambiguous.append((key, len(ha), len(hb)))
            continue
        d.only_a.extend(only_a)
        d.only_b.extend(only_b)
        for x, y in pairs:
            _classify(d, x, y, hash_limit)
    return d


def _classify(d, x, y, hash_limit):
    """Decide whether one paired file changed, reading bytes only if needed."""
    if x.size != y.size:
        # Different sizes settle it. Reading the bytes could not change the
        # answer, and on a 40 GB corpus that read is the whole runtime.
        d.changed.append(Pair(x.name, x.path, y.path, x.size, y.size, False))
        return
    if hash_limit and x.size > hash_limit:
        d.changed.append(Pair(x.name, x.path, y.path, x.size, y.size, None))
        return
    da, db = sha256(x.path), sha256(y.path)
    d.hashed += 2
    same = bool(da) and da == db
    pair = Pair(x.name, x.path, y.path, x.size, y.size,
                same if da and db else None)
    (d.identical if same else d.changed).append(pair)


def format_diff(d, limit=25):
    """A plain-text report, so the CLI and the GUI never disagree about one."""
    lines = ["%s" % d.a, "  vs  %s" % d.b, "-" * 70, d.summary(), ""]
    if d.changed:
        lines.append("CHANGED")
        for p in sorted(d.changed, key=lambda p: p.name)[:limit]:
            delta = p.size_b - p.size_a
            lines.append("  %-28s %9d -> %-9d %s"
                         % (p.name[:28], p.size_a, p.size_b,
                            ("%+d bytes" % delta) if delta else
                            ("same size, different bytes" if p.same is False
                             else "not compared")))
        if len(d.changed) > limit:
            lines.append("  ... %d more" % (len(d.changed) - limit))
        lines.append("")
    for label, rows in (("ONLY IN " + d.a, d.only_a),
                        ("ONLY IN " + d.b, d.only_b)):
        if not rows:
            continue
        lines.append(label)
        for h in sorted(rows, key=lambda h: h.name)[:limit]:
            lines.append("  %-28s %9d" % (h.name[:28], h.size))
        if len(rows) > limit:
            lines.append("  ... %d more" % (len(rows) - limit))
        lines.append("")
    if d.ambiguous:
        lines.append("AMBIGUOUS  (a filename occurring more than once in a "
                     "build; not paired, not guessed)")
        for key, na, nb in d.ambiguous[:limit]:
            lines.append("  %-28s %d in %s, %d in %s" % (key[:28], na, d.a,
                                                         nb, d.b))
        lines.append("")
    lines.append("%d files read to decide %d same-size pairs"
                 % (d.hashed, d.hashed // 2))
    return "\n".join(lines)


def main(argv=None):
    """`python -m srcsdk.core.crossbuild` — the verb, from a terminal."""
    import argparse
    ap = argparse.ArgumentParser(
        description="Search the corpus, or diff two builds.")
    ap.add_argument("--search", metavar="PATTERN",
                    help="find files by name across every build")
    ap.add_argument("--where", metavar="FILENAME",
                    help="which builds hold this file, and is it the same file")
    ap.add_argument("--compare", nargs=2, metavar=("A", "B"),
                    help="diff two builds by filename")
    ap.add_argument("--builds", action="store_true",
                    help="list the builds the corpus contains")
    ap.add_argument("--ext", action="append", help="restrict to an extension")
    a = ap.parse_args(argv)

    if a.builds:
        for name, n in builds():
            print("%6d  %s" % (n, name))
        return 0
    if a.search:
        hits = search(a.search, exts=a.ext)
        for h in hits:
            print("%-30s %9d  %s" % (h.name[:30], h.size, h.build))
        print("\n%d file%s in %d build%s"
              % (len(hits), "" if len(hits) == 1 else "s",
                 len(set(h.build for h in hits)),
                 "" if len(set(h.build for h in hits)) == 1 else "s"))
        return 0
    if a.where:
        hits, groups = where(a.where)
        if not hits:
            print("no corpus file is named %r" % a.where)
            return 1
        nbuilds = len(set(h.build for h in hits))
        print("%s -- %d cop%s in %d build%s, %d distinct content%s"
              % (a.where, len(hits), "y" if len(hits) == 1 else "ies",
                 nbuilds, "" if nbuilds == 1 else "s",
                 len(groups), "" if len(groups) == 1 else "s"))
        # **Not "versions".** Two distinct contents of `APTL1.BGD` are the
        # FORWARD and REVERSE variants of one track, each byte-identical in
        # every build — calling those "version 1" and "version 2" tells a user
        # their file changed between builds when nothing changed at all. So
        # each group is labeled by what actually distinguishes it: the part of
        # the path that differs, and whether it is stable across builds.
        for i, (_digest, rows) in enumerate(groups.items(), 1):
            where_ = _distinguishing_tail(rows[0], hits)
            stable = len(set(h.build for h in rows)) == nbuilds
            print("\n  content %d  (%d bytes%s)%s"
                  % (i, rows[0].size,
                     ", identical in all %d builds" % nbuilds if stable
                     else "", "  [%s]" % where_ if where_ else ""))
            for h in rows:
                print("    %s" % h.build)
        if len(groups) > 1 and all(
                len(set(h.build for h in rows)) == nbuilds
                for rows in groups.values()):
            print("\n%d distinct files share this name in every build -- they "
                  "are different assets, not revisions of one." % len(groups))
        return 0
    if a.compare:
        print(format_diff(compare(a.compare[0], a.compare[1], exts=a.ext)))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
