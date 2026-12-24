"""
srcsdk.validate.hunt — go looking for formats instead of waiting to trip over
them.

`validate.survey` answers *how far does the SDK get on the files it knows about?*
That is the right question and it has a blind spot built into its shape: a
format nobody entered is not a low score, it is an absent row. The 2026-08-01
sweep measured the cost — **113 extensions and 4,072 files, 19.4% of the
corpus, present on disc and absent from every catalog**, including 216 files
of Burnout 1 car geometry and the whole Burnout 1 Xbox track pipeline.

That was not a decoding failure. Nothing had failed, because nothing had been
attempted: the files were never in a list. So this module's job is narrow and
unglamorous — **walk the corpus and name everything that is not accounted
for** — and its output is a worklist, never a score.

The three questions
-------------------
1. **What is on disc that nothing knows about?** An extension covered by neither
   `core.formats`, `core.formats.stem_role` nor `core.formatregistry`. Each one
   is reported with the profile that makes entering it cheap: file count, size
   range, which builds carry it, and its most common leading bytes.

2. **What does the registry claim that the disc does not have?** A registry key
   with no matching file. That is not automatically an error — a build may be
   missing from this collection — but it must never pass silently, because the
   other explanation is that somebody renamed a format and the registry kept the
   old name.

3. **Which covered extensions are hiding more than one format?** `.dat` is six
   formats and `.bin` at least seven; the project knows that and only because
   somebody looked. An extension whose files disagree sharply about their own
   leading bytes is the signature of that situation, and it is measurable
   rather than anecdotal.

What it deliberately does not do
--------------------------------
**It does not decode anything.** A hunter that parsed files would be a second
survey with worse coverage. It reads at most the first 32 bytes of each file, so
a full pass over 21,013 files costs seek time and not 23 GB of reading.

**It does not judge.** `believed-irrelevant` is a blocker a human writes into the
registry with the count it was judged against. This module supplies the count
and refuses to have an opinion, which is the arrangement that stopped working
last time: a judgment made against 8,362 files was still in force at 21,013.

Stdlib-only.
"""
import collections
import os
import re
import struct

from ..core import formatregistry, formats

#: Where the builds live, relative to the repository root.
CORPUS = ("Reversing", "Source Files")

#: A PlayStation executable is named by its catalog serial, so its "extension"
#: is the last two digits of that serial — `SLUS_204.97`, `SLES_510.44`. There
#: are 40 of these in the corpus and they are one thing, not forty formats.
#: Recognizing them by rule is correct; entering them individually would be
#: forty rows of noise that hide the one real fact.
SERIAL = re.compile(r"^[A-Z]{4}_\d{3}\.\d{2}$", re.I)

#: Files this project produced. They are in the corpus tree because the SDK
#: writes them there, and reporting our own manifests as undiscovered Criterion
#: formats would be a self-inflicted wound.
OURS = frozenset((".json", ".lnk", ".c", ".h", ".txt", ".md", ".py"))

#: Host-side and universally-documented formats. Kept as a rule rather than as
#: registry rows for the same reason as `SERIAL`: entering `.ttf` teaches
#: nobody anything, but silently dropping it would mean the hunter's totals did
#: not add up, and a total that does not add up cannot be trusted.
UNIVERSAL = frozenset((
    ".iso", ".cue", ".dds", ".png", ".ttf", ".xml", ".csv", ".ini", ".obj",
    # `.tif` joined on 2026-08-27 and the omission was the rule failing to
    # apply itself: TIFF is exactly as universally documented as the four
    # image formats either side of it, and entering it in the registry would
    # have taught nobody anything. Eleven files on the Burnout Legends PSP
    # demo were reported as an undiscovered Criterion format because of it.
    ".tif", ".tiff",
    ".wav", ".bmp", ".pdb", ".pe", ".exe", ".dll", ".zip", ".psd"))

#: A filename whose "extension" is only digits is not naming a format.
#:
#: Generalized from `SERIAL` rather than written beside it, because it is the
#: same mistake in a different costume: a numbering convention read as a
#: format. Xbox 360 title updates are `TU_<title>_<hex>.<11 digits>`, so a
#: census keyed on `splitext` invented a format called `.0000000000087` from
#: exactly one file — and would invent a fresh one for every title update
#: ever accessioned, each with a population of one.
#:
#: Deliberately **digits only**. A real extension is alphabetic or mixed, and
#: several Criterion formats are numbered variants (`.pc1`, `.ac3`, `.si2`),
#: so a rule that admitted a digit anywhere would swallow three live codecs.
NUMBERED_SUFFIX = re.compile(r"^\.\d+$")

#: Directories that are inside a build root and are **not** the medium's
#: content. `core.corpus` owns the shape; this restates neither the names nor
#: the rule, it asks. `.DLC` is downloadable content and title updates — by
#: that module's own definition, *"artifacts that belong with this build and
#: were never on its medium"* — and `.srcsdk` is this project's own
#: bookkeeping. A test named `TestNothingOnDiscIsUnknown` that walks either is
#: not measuring what its name claims.
def _not_disc_dirs():
    from ..core import corpus as _corpus
    return set(_corpus.RESERVED_DIRS)


class Finding(object):
    """One extension the hunt has something to say about."""

    def __init__(self, ext, count, bytes_, builds, magics, sizes):
        self.ext = ext
        self.count = count
        self.bytes = bytes_
        self.builds = builds
        self.magics = magics          # [(hex, ascii, n)] most common first
        self.sizes = sizes            # (min, median, max)

    @property
    def constant_magic(self):
        """The leading 8 bytes if every file agrees, else None.

        A single magic over many files is the cheapest possible identification
        and the first thing a reader wants to know.
        """
        if len(self.magics) == 1 and self.count > 1:
            return self.magics[0]
        return None

    @property
    def magic_spread(self):
        """distinct **first words** / files. 1.0 means every file differs.

        Keyed on 4 bytes rather than 8, and the difference is not cosmetic.
        Several Burnout 1 formats put a magic in word 0 and a *per-track
        identifier* in word 1 — `.si2` is `AF B1 00 02` followed by a track id
        that legitimately takes 11 values across 25 files. Scored on 8 bytes it
        looked like eleven formats; scored on 4 it is correctly one.

        High spread on a large population still means one of two things — no
        header at all (`.raw`: 236 openings over 361 files) or several formats
        sharing an extension (`.dat`). This measure cannot separate those, and
        does not try. It says *look here*, which is the whole job.
        """
        if not self.count:
            return 0.0
        return float(self._distinct_words) / self.count

    def __repr__(self):
        return "<Finding %s n=%d>" % (self.ext, self.count)


def _ascii(b):
    return "".join(chr(c) if 32 <= c < 127 else "." for c in b)


def census(root, max_bytes=32):
    """{ext: Finding} over every file under `root`.

    Reads `max_bytes` from the head of each file and nothing else.
    """
    acc = collections.defaultdict(
        lambda: {"n": 0, "b": 0, "builds": set(), "magic": collections.Counter(),
                 "word": collections.Counter(), "sizes": []})
    skip = _not_disc_dirs()
    for dirpath, dirnames, filenames in os.walk(root):
        # **Pruned in place, so nothing below a reserved directory is walked.**
        # Before this the census reported an Xbox 360 title update and two PSP
        # DLC containers as undiscovered on-disc formats, and would have
        # reported this project's own `.srcsdk/` bookkeeping the same way the
        # moment anything unfamiliar was filed there.
        dirnames[:] = [d for d in dirnames if d not in skip]
        rel = os.path.relpath(dirpath, root)
        build = rel.split(os.sep)[0]
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if SERIAL.match(fn):
                ext = "<serial>"
            elif NUMBERED_SUFFIX.match(ext):
                ext = "<numbered>"
            p = os.path.join(dirpath, fn)
            try:
                size = os.path.getsize(p)
                with open(p, "rb") as fh:
                    head = fh.read(max_bytes)
            except OSError:
                continue
            a = acc[ext]
            a["n"] += 1
            a["b"] += size
            a["builds"].add(build)
            a["magic"][bytes(head[:8])] += 1
            a["word"][bytes(head[:4])] += 1
            a["sizes"].append(size)

    out = {}
    for ext, a in acc.items():
        sizes = sorted(a["sizes"])
        magics = [(m.hex(), _ascii(m), n) for m, n in a["magic"].most_common(6)]
        # `magics` is truncated for display; the spread needs the true count.
        finding = Finding(ext, a["n"], a["b"], sorted(a["builds"]), magics,
                          (sizes[0], sizes[len(sizes) // 2], sizes[-1]))
        finding._distinct_magics = len(a["magic"])
        finding._distinct_words = len(a["word"])
        out[ext] = finding
    return out


def _covered(ext):
    """(is_covered, by_what) for one extension.

    Coverage is deliberately generous: an extension the *catalog* names is
    covered even if no codec reads it, because the hunt's question is "does
    anything know this exists?", not "can we open it?". Conflating those is how
    the last blind spot formed.
    """
    if ext == "<serial>":
        return True, "rule:serial"
    if ext == "<numbered>":
        return True, "rule:numbered"
    if ext in OURS:
        return True, "rule:ours"
    if ext in UNIVERSAL:
        return True, "rule:universal"
    if formatregistry.get(ext) is not None:
        return True, "registry"
    if formats.by_ext(ext) is not None:
        return True, "catalogue"
    return False, ""


def undiscovered(cens):
    """[Finding] — on disc, and nothing in the SDK knows it exists.

    Ordered by file count: the biggest hole first. This is the list the sprint
    exists to keep empty, and the list a test asserts against.
    """
    out = [f for ext, f in cens.items() if not _covered(ext)[0]]
    out.sort(key=lambda f: (-f.count, f.ext))
    return out


def phantom(cens):
    """[key] — registry entries with no file on disc.

    Two very different causes and the hunt cannot tell them apart, so it
    reports rather than decides: either the build carrying that format is not
    in this collection, or somebody renamed the format and the registry is
    describing something that no longer exists under that name.
    """
    return sorted(k for k in formatregistry.keys() if k not in cens)


def compound(cens, min_files=20, min_spread=0.20):
    """[Finding] — covered extensions whose files disagree about their headers.

    `.dat` is six formats and `.bin` is at least seven. Both were found by a
    person deciding to look. This makes the same signal measurable: an extension
    with many files whose leading words rarely repeat is either headerless or
    several formats, and a reader is entitled to be told which extensions have
    that shape before spending a day assuming one layout.
    """
    out = []
    for ext, f in cens.items():
        if ext in ("<serial>", "<numbered>") or f.count < min_files:
            continue
        if not _covered(ext)[0]:
            continue          # already reported as undiscovered
        if f.magic_spread >= min_spread:
            out.append(f)
    out.sort(key=lambda f: (-f.magic_spread, -f.count))
    return out


def report(root):
    """Everything the hunt has to say, as plain data."""
    cens = census(root)
    und = undiscovered(cens)
    return {
        "files": sum(f.count for f in cens.values()),
        "extensions": len(cens),
        "covered": sum(1 for e in cens if _covered(e)[0]),
        "undiscovered": und,
        "undiscovered_files": sum(f.count for f in und),
        "phantom": phantom(cens),
        "compound": compound(cens),
        "census": cens,
    }
