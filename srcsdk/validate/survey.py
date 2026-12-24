"""
srcsdk.validate.survey — what the SDK can and cannot open, measured over the
*whole* corpus rather than over the part it is confident about.

This is the instrument behind Explorer's self-audit. It exists because the
project kept answering "what do we support?" from memory, and memory answers
with the formats someone worked on recently. A survey answers with the corpus.

How it differs from `validate.corpus`, deliberately
---------------------------------------------------
`validate.corpus` is the **gate**: Burnout 2 assets only, and a codec earns
`round_trip_proven` there or not at all. That scope is policy
(`COMPATIBILITY_CORPUS.md`) and this module does not widen it.

This module is the **map**. It walks every build of every title on every
platform, plus the SDK sample assets and community test data, and asks each file
one question: *how far does the SDK get?* Nothing here can promote a codec,
nothing here can fail a build, and no result from a foreign title is evidence
about Burnout 2. What it produces is a picture of the blind spots — which is a
different and previously unmeasured thing.

The ladder
----------
Each file is walked up as far as it goes, and **stops with a reason**:

    seen -> claimed -> parsed -> validated -> rebuilt -> byte-exact

An honest survey has to distinguish *kinds* of not-supported, because "we have
no codec" and "we have a codec and the file is damaged" and "this is an MPEG
video that was never ours" are three different facts that a single
"unsupported" column would merge. `Outcome` is that distinction, and
`core.formats` supplies the reason for the catalogued-but-undecoded case.

Cost
----
The corpus is ~23 GB. A full pass reads all of it, so the default samples a
bounded number of files per (extension, build) bucket — enough to characterize
a format, cheap enough to run on every codec change. `--full` exists for the
occasions that deserve it. Sampling is deterministic (sorted, then strided) so
two runs of the same corpus produce the same sample and a diff means something.

Stdlib-only.
"""
import collections
import os
import re

from . import roundtrip
from ..codecs import base as codec_base
from ..core import corpus, db, formats, identity
from ..core import title as _title
from ..core.counts import counted

#: Corpus roots, relative to the repo root. The first is Burnout 2's own asset
#: dump; the second is every other build of every title, which the project
#: treats as a compatibility corpus rather than as a product.
SURVEY_ROOTS = (
    ("assets", ("Reversing", "Source Files", "Assets")),
    ("builds", ("Reversing", "Source Files")),
)

#: Extensions that belong to somebody else. Keeping them out of the "we cannot
#: open this" pile is not hiding them — they are counted and reported under
#: their own heading — it is refusing to imply that the SDK ought to decode an
#: MPEG stream or a Windows executable to be considered complete.
FOREIGN_EXTS = {
    # standard media, decodable by any player and not a Criterion format
    ".m2v", ".pss_video", ".mpg", ".mpeg", ".avi", ".wav", ".wma", ".at3",
    ".xmv", ".pmf", ".mp3", ".ogg", ".bik",
    # documents, images and text a dump happens to carry
    ".txt", ".png", ".bmp", ".jpg", ".jpeg", ".gif", ".pdf", ".html", ".htm",
    ".md", ".xml", ".csv", ".json", ".ini", ".cfg", ".log", ".ico",
    # host toolchain and build artifacts
    ".exe", ".dll", ".lib", ".obj", ".pdb", ".map", ".sig", ".a", ".o",
    ".zip", ".7z", ".rar", ".cab",
}

#: Where a file stopped, and why. Ordered weakest to strongest so a bucket's
#: outcome is `min()` of its files and a regression is a numeric decrease.
DEFECT = "defect"                # a codec claimed it and CRASHED — our bug
DECLINED = "declined"            # a codec claimed it and refused the contents
UNCLAIMED = "unclaimed"          # no codec claimed it
PARSED = "parsed"                # a model came back
VALIDATED = "validated"          # and it satisfied the codec's own invariants
REBUILT = "rebuilt"              # and build() reproduced an equal model
BYTE_EXACT = "byte-exact"        # and build() reproduced the same bytes
FOREIGN = "foreign"              # not a Criterion format; out of scope by design

#: **`DECLINED` ranks below `UNCLAIMED`, and the order is deliberate.**
#:
#: It reads backward — a codec that recognized a file got "further" than one
#: that ignored it. But this ladder feeds the regression detector, and the audit's
#: own reasoning is that `declined` is the only outcome representing a *defect*
#: rather than an absence. A file no codec claims is in a cleaner state than a
#: file a codec claims and cannot read.
#:
#: The original order had it the other way, and the diff duly reported removing
#: `.txd` from `rwstream` — which took the corpus-wide defect count from 26 to 1
#: -- as a **regression**. Withdrawing a false claim is not a regression.
#: **`DEFECT` ranks below `DECLINED` by the same reasoning, taken one step
#: further.** The note above calls `declined` "the only outcome representing a
#: defect rather than an absence" — and then spends that word on a codec
#: legitimately refusing bytes it does not read, which is a fact about the
#: file. A codec that raises `AttributeError` is a fact about *us*, and it was
#: invisible here: `png.spans()` named a class that does not exist and 35 files
#: reported a clean ladder position while the Explorer told users the format
#: was merely unmodelled. The two call for opposite work — one is a file to
#: investigate, the other is a bug to fix — so they are separate rungs.
LADDER = (DEFECT, DECLINED, UNCLAIMED, PARSED, VALIDATED, REBUILT, BYTE_EXACT)
LADDER_RANK = {name: i for i, name in enumerate(LADDER)}
LADDER_RANK[FOREIGN] = -1        # sorts before everything; never a regression


class FileOutcome(object):
    """One file's position on the ladder, with the reason it stopped there."""

    __slots__ = ("path", "ext", "build", "size", "magic", "codec", "stage",
                 "reason", "errors", "warnings")

    def __init__(self, path, ext, build, size, magic, codec=None,
                 stage=UNCLAIMED, reason="", errors=0, warnings=0):
        self.path = path
        self.ext = ext
        self.build = build
        self.size = size
        self.magic = magic
        self.codec = codec
        self.stage = stage
        self.reason = reason
        self.errors = errors
        self.warnings = warnings

    def as_dict(self):
        return collections.OrderedDict([
            ("path", self.path), ("ext", self.ext), ("build", self.build),
            ("size", self.size), ("magic", self.magic),
            ("codec", self.codec), ("stage", self.stage),
            ("reason", self.reason),
            ("errors", self.errors), ("warnings", self.warnings),
        ])

    def __repr__(self):
        return "<%s %s %s>" % (self.stage, self.ext, os.path.basename(self.path))


class FormatRow(object):
    """Everything the survey knows about one extension."""

    __slots__ = ("ext", "files", "bytes", "builds", "titles", "platforms",
                 "magics", "codec", "best", "worst", "stages", "sampled", "described_by_stem",
                 "catalog", "reason")

    def __init__(self, ext):
        self.ext = ext
        self.files = 0
        self.bytes = 0
        self.builds = set()
        self.titles = set()
        self.platforms = set()
        self.magics = collections.Counter()
        self.codec = None
        self.best = None
        self.worst = None
        self.stages = collections.Counter()
        self.sampled = 0
        self.catalog = None          # core.formats row, if the project has one
        #: (label, subsystem, note, "filename") where the *stem* names the role
        #: even though the extension is shared by several formats. `.dat` and
        #: `.bin` are the two that need this.
        self.described_by_stem = None
        self.reason = ""

    def note(self, outcome):
        self.sampled += 1
        self.stages[outcome.stage] += 1
        if outcome.codec:
            self.codec = outcome.codec
        r = LADDER_RANK.get(outcome.stage, 0)
        if self.best is None or r > LADDER_RANK.get(self.best, 0):
            self.best = outcome.stage
        if self.worst is None or r < LADDER_RANK.get(self.worst, 0):
            self.worst = outcome.stage

    def as_dict(self):
        return collections.OrderedDict([
            ("ext", self.ext), ("files", self.files), ("bytes", self.bytes),
            ("titles", sorted(self.titles)),
            ("platforms", sorted(self.platforms)),
            ("builds", len(self.builds)),
            ("magics", [m for m, _ in self.magics.most_common(4)]),
            ("codec", self.codec),
            ("sampled", self.sampled),
            ("best", self.best), ("worst", self.worst),
            ("stages", dict(self.stages)),
            ("catalogued", self.catalog is not None),
            ("reason", self.reason),
        ])


# ---------------------------------------------------------------- discovery --
#: A build directory's name encodes its platform and title in square brackets,
#: e.g. `[PS2] Burnout 3 (PAL Retail)`. Parsing the name rather than probing the
#: contents is deliberate: the survey must be able to attribute a file *before*
#: any codec has looked at it, and the directory name is the only thing
#: available at that point. `identify-the-running-build` applies to executables,
#: not to a dump's own folder name.
_TITLE_KEYS = (
    ("burnout dominator", "Dominator"), ("burnout revenge", "Revenge"),
    ("burnout legends", "Legends"), ("burnout 3", "Burnout 3"),
    ("burnout 1", "Burnout 1"), ("need for speed", "NFS Most Wanted"),
)


def build_of(rel, root_name=""):
    """The build directory a relative path belongs to.

    **Not simply the first path component.** `Reversing/Source Files` holds
    Burnout 2's own builds at the top level *and* a `Reference Only` folder
    containing 22 builds of five other titles. Taking the first component
    collapses all 6,194 of those into one "build" called `Reference Only`, which
    is how a survey ends up reporting 18 builds for a 40-build corpus.

    The rule is the corpus's own naming convention: a build directory's name
    begins with a bracketed platform, `[PS2] ...`. Where no component matches,
    the first one is used and the caller sees a name that is obviously not a
    build.
    """
    parts = [] if rel in (".", "") else rel.split(os.sep)
    for p in parts:
        if p.startswith("["):
            return p
    # An **external root** is itself one build: the tree reached through the
    # March 2003 shortcut has subdirectories called `Frontend`, `Racecars`,
    # `tracks` — asset categories, not builds — and attributing files to those
    # would invent nine builds out of one. `root_name` is the whole root's own
    # name and is the correct answer for every file beneath it.
    if root_name:
        return root_name
    return parts[0] if parts else "(root)"


def attribute(build_name):
    """(title, platform) for a build directory name, best effort.

    **Reads both naming conventions.** The old one led with a bracketed platform
    (`[PS2] Burnout 2 (August 5 2002 Prototype)`); the canonical one ends with a
    parenthesized platform word (`Burnout 2 (Prototype) (NTSC-U) (August 5, 2002)
    (PS2)`).

    Getting this wrong is quiet and expensive. After the 2026-07-29 rename it
    returned no platform at all, so three title-scoped assumptions and one
    refutation were **never offered a single file** — they reported UNTESTED with
    `silent=0`, which reads like "nothing to say" and actually meant "the corpus
    became invisible to me". A validation that stops running while still reporting
    a result is worse than one that fails.
    """
    low = build_name.lower()
    # The naming rule itself lives in `core.identity`, which is the only copy.
    # This module owned one of the three, and the divergence between them is
    # what this docstring is describing.
    platform = identity.platform_from_name(build_name)
    title = "Burnout 2"          # the default: this repo's own subject
    for key, name in _TITLE_KEYS:
        if key in low:
            title = name
            break
    return title, platform


def extra_roots():
    """Corpus roots a title profile declares **outside the repository**.

    Some evidence is not in the tree. The March 2003 Xbox debug build reaches a
    772-file, 6.5 GB asset dump — including a 3.25 GB raw disc image — through a
    Windows shortcut on another drive. A survey that only walks the repository
    cannot see it, and *"the SDK should actively seek out new evidence, not merely
    consume the evidence already indexed"* is the rule this exists to satisfy.

    Roots are declared in the title profile rather than discovered, because a
    scan that followed every shortcut on the machine would be a different and
    much worse program. What was discovered is the shortcut; what is declared is
    the destination.

    A declared root that is not currently mounted is silently skipped — external
    media comes and goes, and an audit that fails when a drive is unplugged is an
    audit nobody runs.
    """
    out = []
    try:
        from ..core import title as _t
        for prof in (_t.load(tid) for tid in _t.available()):
            for rel in (getattr(prof, "extra_roots", None)
                        or prof.__dict__.get("extra_roots") or ()):
                if os.path.isdir(rel):
                    out.append(os.path.normpath(rel))
    except Exception:                                    # noqa: BLE001
        pass
    return out


def survey_roots():
    """Absolute corpus roots that exist, deduplicated, outermost last."""
    seen, out = set(), []
    try:
        root = db.repo_root()
    except RuntimeError:
        root = None
    if root:
        for _name, rel in SURVEY_ROOTS:
            p = os.path.join(root, *rel)
            if os.path.isdir(p) and p not in seen:
                seen.add(p)
                out.append(p)
    for p in extra_roots():
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def iter_corpus(roots=None):
    """Yield (path, build, ext, size) for every corpus file, deterministically.

    A file reachable from two roots is yielded once. That matters more than it
    sounds: `Assets` sits *inside* `Source Files`, and counting the overlap twice
    is exactly the error `PROJECT_REVALIDATION.md` §5.1 cataloged.
    """
    roots = roots if roots is not None else survey_roots()
    if not roots:
        return
    seen = set()
    try:
        repo = db.repo_root()
    except RuntimeError:
        repo = None
    for root in sorted(roots, key=len):
        # A root inside the repository holds many builds; a declared external
        # root *is* one.
        external = not (repo and os.path.normcase(root).startswith(
            os.path.normcase(repo)))
        root_name = os.path.basename(root.rstrip(os.sep)) if external else ""
        # Metadata and archived duplicates are project records. Downloadable
        # content remains part of this all-content compatibility survey.
        for dirpath, dirnames, filenames in corpus.walk_content(
                root, reserved=(corpus.META_DIR,)):
            rel = os.path.relpath(dirpath, root)
            build = build_of(rel, root_name)
            for fn in sorted(filenames):
                p = os.path.join(dirpath, fn)
                key = os.path.normcase(p)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    size = os.path.getsize(p)
                except OSError:
                    continue
                yield p, build, os.path.splitext(fn)[1].lower(), size


def _magic(path, n=8):
    """First `n` bytes as hex, or "" if unreadable. Cheap: one seek, one read."""
    try:
        with open(path, "rb") as fh:
            return fh.read(n).hex()
    except OSError:
        return ""


# ------------------------------------------------------------------ probing --
def probe(path, blob=None, ctx=None):
    """Walk one file up the ladder. Never raises.

    The reason strings are written for a person reading a dashboard, not for a
    log grepper: "no codec claimed this" and "the codec claimed it and declined
    the contents" have to be distinguishable at a glance, because they point at
    completely different work.
    """
    ext = os.path.splitext(path)[1].lower()
    if blob is None:
        try:
            with open(path, "rb") as fh:
                blob = fh.read()
        except OSError as e:
            return DECLINED, None, "unreadable: %s" % e, 0, 0

    if ext in FOREIGN_EXTS:
        return FOREIGN, None, "not a Criterion format", 0, 0

    codec = codec_base.identify(path=path, blob=blob)
    if codec is None:
        cat = formats.by_ext(ext)
        if cat is not None:
            return (UNCLAIMED, None,
                    "catalogued as %r but no codec claims it yet: %s"
                    % (cat.label, cat.note), 0, 0)
        return UNCLAIMED, None, "no codec claimed this file", 0, 0

    parsed = codec_base.attempt(codec, "parse", blob, ctx)
    if parsed.failed:
        return (DEFECT if parsed.is_defect else DECLINED,
                codec.name, parsed.sentence(), 0, 0)
    obj = parsed.value

    stage, reason, errors, warnings = PARSED, "", 0, 0
    validated = codec_base.attempt(codec, "validate", obj, ctx)
    if validated.failed:
        return (DEFECT if validated.is_defect else PARSED,
                codec.name, validated.sentence(), 0, 0)
    report = validated.value
    if report is not None:
        counts = report.counts()
        errors, warnings = counts.get("ERROR", 0), counts.get("WARN", 0)
        no_validator = any(i.code == "NO_VALIDATOR" for i in report.issues)
        if no_validator:
            reason = "%s declares no invariants for this format" % codec.name
        elif report.ok:
            stage = VALIDATED
        else:
            reason = counted(errors, "validation error")

    if stage is not VALIDATED:
        return stage, codec.name, reason, errors, warnings

    try:
        rt = roundtrip.round_trip(codec, blob, ctx)
    except Exception as e:                              # noqa: BLE001
        return VALIDATED, codec.name, "build() raised %s" % type(e).__name__, \
            errors, warnings
    if rt.byte_exact:
        return BYTE_EXACT, codec.name, "", errors, warnings
    if rt.ok:
        return REBUILT, codec.name, rt.detail or "semantic only", errors, warnings
    return VALIDATED, codec.name, rt.detail or "build() unavailable", \
        errors, warnings


# ------------------------------------------------------------------ running --
class Survey(object):
    """The result: per-extension rows plus every sampled file's outcome."""

    def __init__(self):
        self.rows = collections.OrderedDict()
        self.outcomes = []
        self.files = 0
        self.bytes = 0
        self.builds = set()
        self.skipped_big = 0

    def row(self, ext):
        if ext not in self.rows:
            self.rows[ext] = FormatRow(ext)
        return self.rows[ext]

    # -- summary ---------------------------------------------------------
    def totals(self):
        c = collections.Counter()
        for o in self.outcomes:
            c[o.stage] += 1
        return c

    def coverage(self):
        """(claimed, sampled) counting only formats the SDK is meant to own."""
        ours = [o for o in self.outcomes if o.stage != FOREIGN]
        claimed = [o for o in ours if o.stage != UNCLAIMED]
        return len(claimed), len(ours)

    def unclaimed_extensions(self):
        """Extensions no codec claims, commonest first. The worklist."""
        return sorted(
            (r for r in self.rows.values()
             if r.sampled and r.best == UNCLAIMED),
            key=lambda r: -r.files)

    def as_dict(self):
        return collections.OrderedDict([
            ("files", self.files),
            ("bytes", self.bytes),
            ("builds", len(self.builds)),
            ("extensions", len(self.rows)),
            ("sampled", len(self.outcomes)),
            ("totals", dict(self.totals())),
            ("formats", [r.as_dict() for r in self.rows.values()]),
        ])


def run(roots=None, per_bucket=3, max_bytes=64 * 1024 * 1024, exts=None,
        full=False, progress=None):
    """Survey the corpus.

    `per_bucket` files are probed for each (extension, build) pair — enough to
    characterize a format without reading 23 GB. Everything is *counted*
    regardless; sampling limits only the expensive part.

    `max_bytes` skips probing files larger than the limit. They still count, and
    they are reported, because "we never tried" and "we tried and failed" must
    not look the same.
    """
    s = Survey()
    if full:
        per_bucket = None
        max_bytes = None
    exts = None if exts is None else {e.lower() for e in exts}
    buckets = collections.Counter()

    for path, build, ext, size in iter_corpus(roots):
        if exts is not None and ext not in exts:
            continue
        s.files += 1
        s.bytes += size
        s.builds.add(build)
        row = s.row(ext)
        row.files += 1
        row.bytes += size
        row.builds.add(build)
        title, platform = attribute(build)
        row.titles.add(title)
        if platform:
            row.platforms.add(platform)
        if row.catalog is None:
            row.catalog = formats.by_ext(ext)
        # An extension the catalog does not key can still be described **per
        # file**, by its stem: `.dat` is at least six formats and `stem_role`
        # resolves 795 of 807 of them. Recording the first such description turns
        # "nothing describes this extension" into "Track world, static (B3+)",
        # which is the difference between a blind spot and a known one.
        if row.catalog is None and row.described_by_stem is None:
            d = formats.describe(path)
            if d is not None and d[3] == "filename":
                row.described_by_stem = d

        key = (ext, build)
        buckets[key] += 1
        if per_bucket is not None and buckets[key] > per_bucket:
            continue
        magic = _magic(path)
        row.magics[magic] += 1
        if max_bytes is not None and size > max_bytes:
            s.skipped_big += 1
            continue

        stage, codec, reason, errs, warns = probe(path)
        o = FileOutcome(path, ext, build, size, magic,
                        codec, stage, reason, errs, warns)
        s.outcomes.append(o)
        row.note(o)
        if progress is not None:
            progress(o)

    # A row's headline reason is the commonest reason among its samples, which
    # is more useful than the first one alphabetically and far more useful than
    # none at all.
    for row in s.rows.values():
        reasons = collections.Counter(
            o.reason for o in s.outcomes
            if o.ext == row.ext and o.reason)
        if reasons:
            row.reason = reasons.most_common(1)[0][0]
        elif row.ext in FOREIGN_EXTS:
            row.reason = "not a Criterion format; out of scope by design"
    return s
