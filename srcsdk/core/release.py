"""
srcsdk.core.release — a release is not its executable, and a duplicate
executable is not a duplicate release.

The previous sprint established that a **build** is the SHA-256 of an
executable and a **carrier** is how it reached a person (`core.carrier`). That
model answers *"is this executable already known?"* and it cannot answer
*"what does this release contribute?"*, because it has no way to say that two
discs carrying one executable ship different files.

They do. Measured 2026-08-06 across 62 acquisition images:

* **Burnout 3, executable `d9d40f680900…`** is on JamPack Demo Disc Volume 11
  (Mature and Teen) and on Official U.S. PlayStation Magazine Demo Disc 84.
  Same 145 files, same paths — and `IOP/GTFSCDVD.IRX`, Criterion's CD/DVD
  filesystem driver, **differs**. Two releases, one build.
* **Burnout Revenge, executable `d9b097196acd…`** is on eleven carriers, and
  `TRACKS/TLIST.BIN` — the **track list** — has two variants across them.
  That is a content difference, not packaging.

So a `Release` is the whole component: every file, every path, every digest.

The four verdicts
-----------------
`compare()` returns exactly one, and the vocabulary is closed because "mostly
the same" is not a finding anybody can act on:

============================================  ==========================
`IDENTICAL RELEASE`                           same executable, same file
                                              set, same digests
`EXECUTABLE IDENTICAL / RELEASE DIFFERENT`    same executable; some file
                                              added, removed or changed
`EXECUTABLE DIFFERENT`                        the boot executables differ
`INSUFFICIENT EVIDENCE`                       one side was not fully read
============================================  ==========================

**`INSUFFICIENT EVIDENCE` is not a polite `IDENTICAL`.** A release whose files
were never hashed compares equal to everything by accident, and a matrix that
cannot distinguish *"we checked and they match"* from *"we did not check"* will
report a corpus as more understood than it is. `Release.complete` is False the
moment any entry has no digest.

Stdlib-only.
"""
import collections
import os

__all__ = ["Release", "Entry", "compare", "VERDICTS", "IDENTICAL",
           "EXE_SAME_RELEASE_DIFFERENT", "EXE_DIFFERENT", "INSUFFICIENT",
           "Difference"]

IDENTICAL = "IDENTICAL RELEASE"
EXE_SAME_RELEASE_DIFFERENT = "EXECUTABLE IDENTICAL / RELEASE DIFFERENT"
EXE_DIFFERENT = "EXECUTABLE DIFFERENT"
INSUFFICIENT = "INSUFFICIENT EVIDENCE"

VERDICTS = (IDENTICAL, EXE_SAME_RELEASE_DIFFERENT, EXE_DIFFERENT,
            INSUFFICIENT)

#: Which part of a release a path belongs to. The order is the order a person
#: cares about differences in: a changed track list matters more than a changed
#: icon, and a report that lists them alphabetically buries the finding.
#:
#: Measured from the corpus, not imagined — every prefix and extension below
#: appears in a Burnout component on an acquisition image.
ASPECTS = (
    ("executable", (".elf", ".xbe", ".dol", ".xex", ".self")),
    ("driver", (".irx", ".iop", ".esm")),
    ("gameplay", (".bgd", ".bcd", ".tra", ".bin")),
    ("world", (".psw", ".pss", ".p2w", ".sgd", ".sid")),
    ("vehicle", (".rcx", ".rcf", ".pc1", ".pc2", ".pcf")),
    ("texture", (".dic", ".txd", ".tpk", ".pvr")),
    ("audio", (".rws", ".ivs", ".awd", ".bsm", ".vag")),
    ("video", (".m2v", ".pss", ".xmv", ".ipu", ".sfd")),
    ("frontend", (".txt", ".cfg", ".cnf", ".ico", ".jpg", ".png", ".kfs",
                  ".sys")),
    ("parameters", (".xml", ".csv", ".ddb")),
)

#: Report order, most consequential first. A changed **track list** is the
#: finding; a changed icon is packaging, and burying the first under the second
#: is how a real content difference reads as noise. The named aspects come
#: first because they are the most specific thing we can say about a path.
REPORT_ORDER = ("track list", "language table", "launcher", "executable",
                "gameplay", "world", "vehicle", "parameters", "driver",
                "texture", "audio", "video", "frontend", "other")

#: A path whose *name* says which aspect it is, regardless of extension.
NAMED_ASPECTS = (
    ("track list", ("tlist.bin",)),
    ("language table", ("global", "globale", "globalus", "headus")),
    ("launcher", ("default.xbe", "system.cnf", "boot.bin")),
)


def aspect_of(path):
    """Which part of a release this file is. Never raises; defaults to `other`."""
    base = path.rsplit("/", 1)[-1].lower()
    for name, needles in NAMED_ASPECTS:
        for n in needles:
            if base.startswith(n) or base == n:
                return name
    ext = os.path.splitext(base)[1].lower()
    for name, exts in ASPECTS:
        if ext in exts:
            return name
    return "other"


Entry = collections.namedtuple("Entry", "path size sha256")

Difference = collections.namedtuple("Difference", "kind path aspect detail")


class Release(object):
    """One component as it shipped on one carrier.

    Identity is the *whole* file set. `boot` is recorded separately because the
    executable is the axis the previous model used and every comparison still
    reports it first — but it is one field among many, not the identity.
    """

    def __init__(self, carrier, family, component, entries=(), serial="",
                 platform="", volume="", mastering_date="", notes=None):
        self.carrier = carrier
        self.family = family
        self.component = component
        self.serial = serial
        self.platform = platform
        self.volume = volume
        self.mastering_date = mastering_date
        self.notes = list(notes or ())
        self.entries = {}
        for e in entries:
            self.add(e)

    def add(self, entry):
        self.entries[entry.path] = entry
        return self

    # -- reading -----------------------------------------------------------
    @property
    def complete(self):
        """True only when every entry carries a digest.

        The load-bearing property: an incomplete release may never compare
        `IDENTICAL`, because equality over unmeasured files is an accident.
        """
        return bool(self.entries) and all(e.sha256 for e in
                                          self.entries.values())

    @property
    def boot(self):
        """The largest executable in the component, or None."""
        exes = [e for e in self.entries.values()
                if aspect_of(e.path) in ("executable", "launcher")
                and os.path.splitext(e.path)[1].lower() in
                (".elf", ".xbe", ".dol", ".xex", ".bin")]
        if not exes:
            return None
        return max(exes, key=lambda e: e.size)

    @property
    def fingerprint(self):
        """Order-independent identity of the whole file set."""
        return tuple(sorted((p, e.sha256) for p, e in self.entries.items()))

    @property
    def bytes(self):
        return sum(e.size for e in self.entries.values())

    def aspects(self):
        """{aspect: (files, bytes)} — what this release is made of."""
        out = collections.defaultdict(lambda: [0, 0])
        for e in self.entries.values():
            a = out[aspect_of(e.path)]
            a[0] += 1
            a[1] += e.size
        return {k: tuple(v) for k, v in out.items()}

    def label(self):
        return "%s on %s" % (self.family, self.carrier)

    def __len__(self):
        return len(self.entries)

    def __repr__(self):
        return "<Release %s %d files%s>" % (
            self.label(), len(self.entries),
            "" if self.complete else " INCOMPLETE")


def compare(a, b):
    """`(verdict, [Difference])` for two releases of the same family.

    Differences are ordered by `ASPECTS`, so a changed track list is reported
    before a changed icon.
    """
    if a is None or b is None:
        return INSUFFICIENT, [Difference("missing", "", "",
                                         "one side was not read")]
    if not a.complete or not b.complete:
        which = a.carrier if not a.complete else b.carrier
        return INSUFFICIENT, [Difference(
            "incomplete", "", "",
            "%s has entries with no digest, so equality would be an accident"
            % which)]

    diffs = []
    pa, pb = set(a.entries), set(b.entries)
    for p in sorted(pa - pb):
        diffs.append(Difference("only_a", p, aspect_of(p),
                                "on %s and not on %s" % (a.carrier, b.carrier)))
    for p in sorted(pb - pa):
        diffs.append(Difference("only_b", p, aspect_of(p),
                                "on %s and not on %s" % (b.carrier, a.carrier)))
    for p in sorted(pa & pb):
        if a.entries[p].sha256 != b.entries[p].sha256:
            diffs.append(Difference(
                "changed", p, aspect_of(p),
                "%s bytes vs %s bytes"
                % ("{:,}".format(a.entries[p].size),
                   "{:,}".format(b.entries[p].size))
                if a.entries[p].size != b.entries[p].size
                else "same size, different bytes"))

    order = {name: i for i, name in enumerate(REPORT_ORDER)}
    diffs.sort(key=lambda d: (order.get(d.aspect, len(REPORT_ORDER)), d.path))

    ba, bb = a.boot, b.boot
    if ba is None or bb is None:
        # A component with no executable — a video-only appearance, say --
        # is comparable as a release and has no build to agree or disagree on.
        return (IDENTICAL if not diffs else EXE_SAME_RELEASE_DIFFERENT), diffs
    if ba.sha256 != bb.sha256:
        return EXE_DIFFERENT, diffs
    return (IDENTICAL if not diffs else EXE_SAME_RELEASE_DIFFERENT), diffs


def group(releases):
    """{fingerprint: [Release]} — distinct releases and who carries each."""
    out = collections.defaultdict(list)
    for r in releases:
        out[r.fingerprint].append(r)
    return dict(out)


def by_build(releases):
    """{boot sha256: [Release]} — every release sharing one executable."""
    out = collections.defaultdict(list)
    for r in releases:
        b = r.boot
        out[b.sha256 if b else ""].append(r)
    return dict(out)
