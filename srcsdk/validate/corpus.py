"""
srcsdk.validate.corpus — run a codec against the project's real asset dumps.

This is the mechanism behind the SDK's definition of "done". A codec does not
get `round_trip_proven = True` because someone read the parser and believed it;
it gets it because this module took every matching file out of
`Reversing/Source Files` — 3968 PS2, 1334 Xbox and 1278 GameCube files
across nine in-scope build trees — parsed it, rebuilt it, and compared bytes.

Synthetic fixtures cannot do that job. A hand-built sample only ever exercises
the shape its author already had in mind, which is precisely the shape that is
not going to be wrong. The retail corpus contains whatever Criterion actually
shipped, including the cases nobody would think to write down.

The runner is codec-agnostic: it uses the registry to identify files, so every
future format inherits this harness for free. Absent corpus → skipped, not
failed, so the SDK still tests cleanly on a machine without the game data.

Scope, deliberately: this reads Burnout 2 assets and nothing else. Builds of
other games are the *compatibility corpus*
(Reversing/Documentation/COMPATIBILITY_CORPUS.md) — they are run through codecs
to learn things, and what is learned is written down there. Foreign data can
never grant `round_trip_proven` and can never fail a run, and no codec in this
package may branch on which game its bytes came from.

How the trees are located, and why it is not a path
---------------------------------------------------
**This harness was silently dead.** It resolved a single hardcoded directory,
`Reversing/Source Files/Assets`, holding `PS2 Retail` / `Xbox Retail` /
`GC Retail`. The 2026-07-25 reorganization gave every build its own canonical
directory with its own `Assets/` inside it, and that path stopped existing. The
module did exactly what it was written to do — *absent corpus means skipped,
not failed* — so nothing went red. **Every corpus-gated test in the suite had
been skipping, across 17 test files, and the suite stayed green the whole
time.**

That is the failure mode `ASSUMPTION_REGISTER.md` and the corpus-path memory
both warn about, realized at the worst possible place: the one component whose
entire job is to be the evidence behind `round_trip_proven`. A skip is not a
pass, and a harness that cannot find its inputs must say so in a way somebody
sees.

So the trees are now resolved from the **build registry** (`core.registry`),
joined on `title` and `build_type`, and a directory name is never spelled here.
A rename that the registry follows costs this module nothing; a rename it does
not follow shows up as a build that vanished from the registry, which is a
finding rather than a silence.

And it went dark a third time, for a different reason
-----------------------------------------------------
*2026-08-20.* The registry join above was never wrong. What was wrong is that
this module then joined `"Assets"` onto every directory the registry named,
and the **2026-08-19 shape normalization retired that level**: a build root now
holds exactly what its source medium held, at the depth it held it, with
`.srcsdk/` and `.DLC/` beside it. Measured: **0 of 106 build directories have
an `Assets/`**, so `asset_roots()` returned `[]`, `available()` returned False,
and the whole harness was silent again — while `CORPUS_SHAPE_NORMALISATION`
recorded the retirement and this module never learned it.

`core.corpus.content_root` is the owner now, exactly as `core.corpus.meta_path`
became the owner of where a project file lives, and for the same reason. The
walk goes through `core.corpus.walk_content` so this project's own containers
can never be certified as something Criterion shipped.

**Repairing it re-broke the region order, three functions away.** `_region_rank`
read `basename(dirname(directory))`, which was the build directory only while
an asset root was `<build>/Assets`; with the asset root *being* the build
directory it returned `Source Files`, every rank tied, and the tie-break put
**Korea** first — the stale-*subject* failure `REGION_PRIORITY` below is
written about, reintroduced by the repair. See `_region_rank`.

And a fourth time, in the report rather than in the walk
--------------------------------------------------------
*2026-09-03.* The three failures above are about not reaching the corpus. This
one is about what the harness said afterwards. `CorpusReport.ok` was
`all(r.ok for r in self.results)` and `all([])` is `True`, so a run that opened
**no file at all** reported `ok`, `all_byte_exact`, and a summary line reading
*"byte-exact round-trip: 0/0"*. That is the same colour a 1,659-file `bgd` run
prints, from the class whose output authorizes `round_trip_proven` — which is
what unlocks `build()` on a format.

Measured 2026-09-03 — one walk of the nine resolved Burnout 2 retail trees,
6,580 files, bucketed by extension against all 28 registered codecs:
**18 of the 28 have a population of 0** here, and **5 of those 18 declare
`round_trip_proven = True`** (`txd`, `rwaudiobank`, `sgd`, `gen2props`,
`gen2enviro`). Under the old `ok`, `corpus.run(c).ok` was `True` for every one
of the 18. Those five flags do not rest on this module — `sgd` (1,909/1,909
across Generation 0), `txd` (140/140) and `rwaudiobank` (134/134) each state
their corpus and denominator in their own source — but this module was handing
out a pass for them regardless, which is a false witness whether or not anyone
was calling it.

`CorpusReport` now returns a **verdict** — `PASS` / `FAIL` / `NOT MEASURED` /
`INFRASTRUCTURE FAILURE` — and `ok` is `verdict == PASS`, so it cannot be true
over nothing. See the class docstring for the mapping and for why an
*observed-and-empty* population is `NOT MEASURED` here while `core.measurement`
calls the same state a success.

Four failures, one shape: three times a *location* spelled here instead of
asked for, and once an *absence* rendered in the vocabulary of a result.
"""
import collections
import os

from . import roundtrip
from ..core import corpus as corpus_mod
from ..core import db, identity, measurement, registry
from ..core import title as _title
from ..codecs import base as codec_base

# Path (relative to repo root) of the pre-2026-07-25 asset dump. Retained only
# so a checkout still holding the old layout keeps working; nothing writes it.
CORPUS_REL = ("Reversing", "Source Files", "Assets")

#: Legacy per-platform subdirectory names, same purpose as `CORPUS_REL`.
#:
#: **The key order is load-bearing and is the project's platform priority**
#: (PS2 first, then Xbox, then GameCube). Callers that take the
#: *first* matching file — the Explorer's test fixtures do — get a PS2 asset,
#: and a PS2 asset is the one with reconstructed triangles. Sorting these
#: alphabetically instead put Xbox first, and two viewport tests began
#: comparing a scene against a car whose surfaces the SDK cannot rebuild.
PLATFORM_DIRS = collections.OrderedDict([
    ("ps2", "PS2 Retail"),
    ("xbox", "Xbox Retail"),
    ("gc", "GC Retail"),
])

#: Platform sort key, so every resolution order in this module is that priority.
_PLATFORM_ORDER = {p: i for i, p in enumerate(PLATFORM_DIRS)}

#: Region preference **within** a platform, and it is load-bearing.
#:
#: Callers that take the *first* root get "the" retail build, and until
#: 2026-08-01 that was decided by `sorted()` on the directory name. When the
#: Korean, NTSC-J and PAL discs were registered alongside NTSC-U, `Korea` sorted
#: first and **every corpus test silently switched to a build it was not written
#: against** — the Korean `GLOBAL.DIC` holds 120 textures where NTSC-U holds
#: 119, so six tests began failing on a number that was correct for a disc
#: nobody had asked for. That is not a stale denominator; it is a stale
#: *subject*, and it is the more dangerous of the two because the count looks
#: like the only thing that changed.
#:
#: NTSC-U leads because it is the project's stated target: `SLUS_204.97` is the
#: executable every patch is written against . The rest
#: follow so the order is total and reproducible rather than filesystem-dependent.
REGION_PRIORITY = ("NTSC-U", "PAL", "NTSC-J", "Korea", "Asia", "RF")

_REGION_ORDER = {r: i for i, r in enumerate(REGION_PRIORITY)}


def _region_rank(directory):
    """Where this build's region sits in `REGION_PRIORITY`.

    Read from the canonical **build directory** name, which is where the
    region already lives — `identity` does not expose one for a bare path,
    and inventing a second source for it is how two orderings drift apart.

    **Ask which directory is the build; never derive it from the shape.**
    This read `basename(dirname(directory))`, which was the build directory
    for exactly as long as an asset root was `<build>/Assets`. The 2026-08-19
    normalization made the asset root *be* the build directory, so the same
    expression started returning `Source Files`, no region ever matched, every
    rank tied at `len(_REGION_ORDER)`, and the tie-break fell through to
    `sorted()` on the path — which puts **Korea** first. That is precisely the
    stale-*subject* failure this module's own `REGION_PRIORITY` comment was
    written about, reintroduced by a repair three functions away: the Korean
    `GLOBAL.DIC` holds 120 textures where NTSC-U holds 119, and nothing about
    the number says the disc changed. `core.title.build_root_of` answers for
    any path under the corpus root and cannot be wrong about the depth.
    """
    name = os.path.basename(_title.build_root_of(directory) or directory)
    for region, rank in _REGION_ORDER.items():
        if "(%s)" % region in name:
            return rank
    return len(_REGION_ORDER)


def _by_priority(row):
    d, plat = row
    return (_PLATFORM_ORDER.get(plat, len(_PLATFORM_ORDER)), _region_rank(d), d)

#: The scope rule, as data: only these rows may grant `round_trip_proven`.
CORPUS_TITLE = "Burnout 2"
CORPUS_BUILD_TYPE = "Retail"

#: Subdirectory a build's extracted assets used to live in.
#:
#: **Kept as an alias, not as a rule.** This module joined it onto every build
#: directory, and the 2026-08-19 shape normalization retired that level — the
#: build root *is* what the medium held. Measured 2026-08-20: **0 of 106 build
#: directories have an `Assets/`**, so `asset_roots()` returned `[]`,
#: `available()` returned False, and every corpus-gated test in the suite went
#: dark for the third time. `core.corpus.content_root` is the owner; this name
#: survives only because two modules import it.
ASSETS_DIR = corpus_mod.LEGACY_CONTENT_DIR

FileResult = collections.namedtuple(
    "FileResult", "path asset codec ok byte_exact semantic detail report")


def images_root(t=None):
    """Where build directories live, from the title profile."""
    try:
        prof = t if t is not None else _title.default()
        root = getattr(prof, "corpus_images", "") or ""
        if not root:
            root = os.path.join(db.repo_root(), "Reversing", "Source Files")
    except (RuntimeError, KeyError):
        return None
    return root if os.path.isdir(root) else None


def asset_roots(platforms=None, t=None, build_type=CORPUS_BUILD_TYPE):
    """`[(directory, platform)]` — every in-scope extracted asset tree.

    Registry first. The fallback scan exists for a fresh checkout where
    `corpus_registry.json` has not been generated yet, and applies the same two
    filters using the canonical naming format, which is project vocabulary
    rather than a remembered path.

    **`build_type` defaults to `Retail` and the round-trip gate never passes
    anything else** — the scope rule at the top of this module is unchanged,
    and only a shipped build may grant `round_trip_proven`.

    It is a parameter because *reading* a prototype is a different question from
    *certifying* one, and the two had been conflated by having no way to ask.
    Every corpus-gated test in the suite iterated retail only, so a convention
    that changed between the prototypes and release could not be seen: `.rcx`
    revisions 0x0009 and 0x000A measure `mBBox` over a different set of objects
    than 0x000B does, and the whole test suite agreed the codec was correct
    because it never opened a file that said otherwise.
    """
    base = images_root(t)
    if base is None:
        return []
    want = None if platforms is None else set(platforms)
    out = []
    seen = set()
    for row in registry.rows():
        if (row.get("title") != CORPUS_TITLE
                or row.get("build_type") != build_type):
            continue
        plat = row.get("platform") or ""
        if want is not None and plat not in want:
            continue
        # The registry a release or a clone reads (`registry.SHIPPED`) has no
        # `dir`; without the second name every build was the corpus folder.
        folder = row.get("dir") or row.get("canonical")
        if not folder:
            continue
        d = corpus_mod.content_root(os.path.join(base, folder))
        if os.path.isdir(d) and d not in seen:
            seen.add(d)
            out.append((d, plat))
    if out:
        return sorted(out, key=_by_priority)

    # -- no registry: derive the same two filters from the canonical name.
    for name in sorted(os.listdir(base)):
        if not (name.startswith(CORPUS_TITLE + " (")
                and "(%s)" % build_type in name):
            continue
        d = corpus_mod.content_root(os.path.join(base, name))
        if not os.path.isdir(d):
            continue
        plat = _platform_from_name(name)
        if want is not None and plat not in want:
            continue
        out.append((d, plat))
    if out:
        return sorted(out, key=_by_priority)

    # -- pre-2026-07-25 layout, kept working rather than kept alive. It only
    # ever held retail dumps, so a request for any other build type must come
    # back empty rather than silently answering with retail files.
    if build_type != CORPUS_BUILD_TYPE:
        return []
    try:
        legacy = os.path.join(db.repo_root(), *CORPUS_REL)
    except RuntimeError:
        return []
    for plat, sub in PLATFORM_DIRS.items():
        if want is not None and plat not in want:
            continue
        d = os.path.join(legacy, sub)
        if os.path.isdir(d):
            out.append((d, plat))
    return sorted(out, key=_by_priority)


def primary_root(platform, t=None, build_type=CORPUS_BUILD_TYPE):
    """The one build a cross-platform comparison should use, or None.

    The highest-priority root for `platform` — NTSC-U where it exists, per
    `REGION_PRIORITY`.

    **A cross-platform measurement must compare one build against one build.**
    Summing every registered PS2 region and setting the total beside a single
    GameCube build does not measure a platform difference; it measures how many
    discs happen to be cataloged. That is how a pipeline-selection check came
    to report *"PS2 563, GameCube 313 -- the platforms disagree"* when the
    platforms agreed and the corpus had simply gained three more PS2 regions.
    """
    roots = asset_roots((platform,), t=t, build_type=build_type)
    return roots[0][0] if roots else None


def iter_primary(exts=None, platform=None, t=None,
                 build_type=CORPUS_BUILD_TYPE):
    """`iter_files` restricted to `primary_root(platform)`."""
    root = primary_root(platform, t=t, build_type=build_type)
    if root is None:
        return
    for path, plat in iter_files(exts, platforms=(platform,), root=root):
        yield path, (plat or platform)


def _platform_from_name(name):
    """One line, because the rule lives in `core.identity` and nowhere else."""
    return identity.platform_from_name(name)


def corpus_root(t=None):
    """The directory every corpus path is under, or None when there are none.

    Now the *images* root rather than one platform dump, because the assets are
    no longer in one place. Callers use it to shorten a path for display, and a
    path relative to it reads `Burnout 2 (Retail) ... (PS2)/Assets/FE.BGD`,
    which names the build — strictly more informative than what it replaced.
    """
    return images_root(t) if asset_roots(t=t) else None


def available():
    """True when at least one in-scope asset tree exists.

    Deliberately not "the root directory exists": that was the check that let
    the entire harness go dark. A root with no readable build inside it is
    indistinguishable, to every caller, from no root at all.
    """
    return bool(asset_roots())


def iter_files(exts=None, platforms=None, root=None,
               build_type=CORPUS_BUILD_TYPE):
    """Yield (path, platform) for corpus files, deterministically ordered."""
    exts = None if exts is None else set(e.lower() for e in exts)
    if root is not None:
        roots = [(root, (list(platforms) or [""])[0] if platforms else "")]
    else:
        roots = asset_roots(platforms, build_type=build_type)
    for base, plat in roots:
        # **`RESERVED_DIRS` are pruned, and the build root is why it matters
        # now.** Under the old layout this walked `<build>/Assets/`, which held
        # nothing of ours; it walks the build root itself now, and
        # `.srcsdk/superseded-copies/` holds by construction a second copy of a
        # file already at its disc path. Left in, a round-trip gate would count
        # this project's bookkeeping as something Criterion shipped — the
        # defect `core.corpus.scan` and `tools.videodump` have each already had
        # to be repaired for. `.DLC` goes with them here: this harness
        # certifies what a *medium* carried, and downloadable content was not
        # on it.
        for dirpath, dirnames, filenames in corpus_mod.walk_content(base):
            for fn in filenames:
                if exts is not None and os.path.splitext(fn)[1].lower() not in exts:
                    continue
                yield os.path.join(dirpath, fn), plat


def all_title_roots(build_types=("Retail", "Prototype", "Demo")):
    """Held Burnout builds for observational sweeps, retail first.

    This does not change ``asset_roots`` or the Burnout 2 retail round-trip
    gate. Prototypes and demos supply a sample only when a codec has no retail
    file. The build registry owns title and build-type identity; a fresh corpus
    without it uses the canonical-name parser.
    """
    base = images_root()
    if base is None:
        return []
    kinds = set(build_types)
    out = []
    seen = set()
    rows = registry.rows()
    if not rows:
        rows = []
        for name in os.listdir(base):
            parsed = corpus_mod.parse_canonical(name)
            if parsed is not None:
                rows.append({"dir": name, "title": parsed.title,
                             "build_type": parsed.build_type,
                             "platform": parsed.platform})
    for row in rows:
        if (not (row.get("title") or "").startswith("Burnout ")
                or row.get("build_type") not in kinds):
            continue
        directory = row.get("dir") or row.get("canonical") or ""
        if not directory or directory in seen:
            continue
        root = corpus_mod.content_root(os.path.join(base, directory))
        if not os.path.isdir(root):
            continue
        seen.add(directory)
        out.append((root, row.get("platform") or "",
                    row["build_type"]))
    order = {"Retail": 0, "Prototype": 1, "Demo": 2}
    return sorted(out, key=lambda r: (order.get(r[2], 3),
                                      _PLATFORM_ORDER.get(r[1], 99),
                                      _region_rank(r[0]), r[0]))


def iter_all_title_files(exts=None, build_types=("Retail", "Prototype", "Demo")):
    """Yield (path, platform, build type) in one content walk per held build."""
    exts = None if exts is None else set(e.lower() for e in exts)
    for root, platform, kind in all_title_roots(build_types):
        for dirpath, _dirnames, filenames in corpus_mod.walk_content(root):
            for filename in filenames:
                if exts is not None and os.path.splitext(filename)[1].lower() not in exts:
                    continue
                yield os.path.join(dirpath, filename), platform, kind


#: The four verdicts a corpus run may reach. **Kept apart on purpose**, and the
#: reason this vocabulary is spelled out rather than reduced to a bool:
#: `PASS` is a claim about files this harness opened, and the other three are
#: three different reasons no such claim exists. Collapsing them is exactly
#: how a run over nothing came to authorize `round_trip_proven`.
PASS = "PASS"
FAIL = "FAIL"
NOT_MEASURED = "NOT MEASURED"
INFRASTRUCTURE_FAILURE = "INFRASTRUCTURE FAILURE"

#: Every verdict, so a caller can be checked against a closed set.
VERDICTS = (PASS, FAIL, NOT_MEASURED, INFRASTRUCTURE_FAILURE)


class CorpusReport(object):
    """Aggregate outcome of a corpus run.

    **An empty population is refused, and that is a 2026-09-03 correction.**

    Superseded wording, kept because somebody will look for it::

        @property
        def ok(self):
            return all(r.ok for r in self.results)

        @property
        def all_byte_exact(self):
            return all(r.byte_exact for r in self.results)

    `all([])` is `True`. A run that opened **no file at all** therefore reported
    `ok`, `all_byte_exact`, and a `summary()` reading *"byte-exact round-trip:
    0/0"* — and this is the one class in the SDK whose output authorizes
    `round_trip_proven`, i.e. whose output unlocks `build()` on a format. A
    proof over the empty set is not a weak proof; it is not a proof, and it had
    the same color as the strongest one in the package (`bgd`, 1,659 files).

    Measured 2026-09-03, one `iter_files()` walk of the nine resolved Burnout 2
    retail trees (6,580 files) bucketed by extension against all 28 registered
    codecs: **18 codecs have a population of 0** here — 5 of them declaring
    `round_trip_proven = True` (`txd`, `rwaudiobank`, `sgd`, `gen2props`,
    `gen2enviro`) — so this was not a hypothetical, and the false pass covered
    18 of 28 codecs rather than a corner.

    It is `available()`'s own mistake one level further in. That was *"is the
    root directory there"* until a root with no build inside it turned out to
    be indistinguishable, to every caller, from no root at all. Here a report
    with no file inside it was indistinguishable from a report whose files all
    passed.

    The repair is a **verdict**, not a stricter bool:

      ``PASS``                    files were opened and every one round-tripped
      ``FAIL``                    files were opened and at least one did not
      ``NOT MEASURED``            the corpus was walked and holds no file of
                                  this format. Nothing is wrong; nothing is
                                  proven either
      ``INFRASTRUCTURE FAILURE``  no in-scope asset tree resolved at all, so
                                  the harness never reached a corpus to walk

    `ok` and `all_byte_exact` stay booleans for their existing callers and are
    now `verdict == PASS`, so neither can be true over nothing. The two failing
    verdicts are told apart by `verdict`, `sentence()` and `summary()` — a
    caller that only reads `ok` gets a refusal rather than a false pass, which
    is the conservative direction.

    **`NOT MEASURED` and `INFRASTRUCTURE FAILURE` are not the same finding.**
    The first sends you to the corpus (this format is not on a Burnout 2 disc,
    or its extension is not what the codec declares); the second sends you to
    the resolver (`asset_roots()` came back empty — the dark-harness failure
    this module has now had three times, and the one `tests/test_corpus_harness`
    exists to catch). On a machine with no game data the second is the correct,
    expected answer, and callers guarding on `available()` never see it.
    """

    def __init__(self, codec_name, population=None):
        self.codec_name = codec_name
        self.results = []
        #: `core.measurement.Measurement` for the population this run covered,
        #: or None when the caller did not state one. **None is not "empty"** —
        #: see `measurement`, which supplies the conservative reading.
        self.population = population

    def add(self, r):
        self.results.append(r)
        return r

    def __len__(self):
        return len(self.results)

    # ---- was the population there at all? --------------------------------
    @property
    def measurement(self):
        """The population as a `core.measurement.Measurement`.

        `run()` states one. A report built by hand (fixtures, tests, a caller
        assembling `FileResult`s itself) states none, and then the results are
        the population: some means it was measured, none means it was not.
        A hand-built empty report is `NOT_MEASURED` rather than
        `CORPUS_TREES_ABSENT`, because nothing here observed the resolver.
        """
        if self.population is not None:
            return self.population
        if self.results:
            return measurement.measured(len(self.results), unit="file",
                                        subject=self.codec_name)
        return measurement.measured(0, unit="file", subject=self.codec_name)

    @property
    def verdict(self):
        """One of `VERDICTS`. The authoritative outcome of this run.

        **`measured-empty` maps to `NOT MEASURED` here, and the inversion is
        deliberate.** `core.measurement` calls an observed-and-empty population
        *a success*, and for the tool it was written for — "which files still
        need writing?" — it is: nothing outstanding means the build is
        complete. This module asks the opposite question. *"How many files
        proved the round trip?"* answered with *none* is the absence of the
        evidence, never the evidence of absence, so the same state carries the
        opposite verdict and the mapping is written here rather than assumed.
        """
        m = self.measurement
        if m.refused:
            return INFRASTRUCTURE_FAILURE
        if not self.results:
            return NOT_MEASURED
        if not all(r.ok for r in self.results):
            return FAIL
        return PASS

    @property
    def proven(self):
        """**May this run authorize `round_trip_proven`?**

        `PASS` and byte-exactness over a real population, and nothing else.
        The one question `validate.corpus` exists to answer, given a name so a
        caller does not have to reassemble it out of two booleans and get the
        empty case wrong a fourth time.
        """
        return self.verdict == PASS and all(r.byte_exact for r in self.results)

    def sentence(self):
        """The verdict and why, in one line a CLI can print.

        `detail` is appended for a *measured* population because
        `Measurement.sentence()` renders it only on a refusal — and it is the
        half a reader of `NOT MEASURED` needs: *nine trees were walked and this
        format's extensions matched nothing in them* is a finding about the
        corpus, where the bare *"no matching file"* is not.
        """
        m = self.measurement
        line = "%s: %s -- %s" % (self.codec_name, self.verdict, m.sentence())
        if m.measured and m.detail:
            line += " [%s]" % m.detail
        return line

    @property
    def ok(self):
        """True only for `PASS`. **Never true over an empty population.**"""
        return self.verdict == PASS

    @property
    def all_byte_exact(self):
        """True only when a real population round-tripped byte for byte."""
        return self.proven

    def failures(self):
        return [r for r in self.results if not r.ok]

    def inexact(self):
        return [r for r in self.results if r.ok and not r.byte_exact]

    def validation_errors(self):
        return [r for r in self.results
                if r.report is not None and not r.report.ok]

    def by_platform(self):
        c = collections.Counter(r.asset.platform or "?" for r in self.results)
        return collections.OrderedDict(sorted(c.items()))

    def total_bytes(self):
        return sum(r.asset.size for r in self.results)

    def summary(self):
        n = len(self.results)
        # **`0/0` is not printed as a ratio.** The old first two lines read
        # `codec: 0 files (-), 0.0 MB` / `byte-exact round-trip: 0/0` — which
        # a reader skims as a clean run. A run with no population says so in
        # the first two words and states which of the two empty verdicts it is.
        if not n:
            return "\n".join([self.sentence(),
                              "  nothing was round-tripped, so this run "
                              "cannot authorize round_trip_proven"])
        exact = sum(1 for r in self.results if r.byte_exact)
        plats = ", ".join("%s=%d" % kv for kv in self.by_platform().items())
        lines = ["%s: %s -- %d files (%s), %.1f MB"
                 % (self.codec_name, self.verdict, n, plats or "-",
                    self.total_bytes() / 1048576.0),
                 "  byte-exact round-trip: %d/%d" % (exact, n)]
        bad = self.failures()
        if bad:
            lines.append("  FAILURES: %d" % len(bad))
            for r in bad[:10]:
                lines.append("    %s: %s" % (os.path.basename(r.path),
                                             r.detail))
        ve = self.validation_errors()
        if ve:
            lines.append("  validation errors: %d" % len(ve))
            for r in ve[:10]:
                first = r.report.errors()[0]
                lines.append("    %s: %s %s" % (os.path.basename(r.path),
                                                first.code, first.message))
        return "\n".join(lines)

    def __repr__(self):
        # The verdict, never `ok`/`FAIL`: an empty run used to repr as `ok`.
        return "CorpusReport(%s, %d files, %s)" % (
            self.codec_name, len(self.results), self.verdict)


def run(codec, exts=None, platforms=None, limit=None, validate=True,
        max_bytes=None):
    """Parse/build/compare every matching corpus file with `codec`.

    `exts` defaults to the codec's own extensions. `max_bytes` skips very large
    files so a quick run stays quick (the .ivs audio corpus is 14 MB a file).

    **The population is stated, not inferred from the result list** (2026-09-03).
    `candidates` is what `iter_files` yielded and `len(rep)` is what was
    actually round-tripped; a run where `max_bytes` or `limit` removed every
    candidate is a different fact from a corpus that holds none of this format,
    and both are different from a resolver that returned no tree at all. The
    three come back as `CORPUS_TREES_ABSENT`, `measured-empty` with a
    denominator, and `measured-empty` with a zero denominator respectively —
    and `CorpusReport.verdict` refuses all three rather than reporting `ok`.
    """
    exts = codec.ext if exts is None else exts
    # Asked **before** the walk, so an empty result can be attributed. A walk
    # over no roots and a walk over nine roots that hold no `.iso` produce the
    # same empty loop, and that indistinguishability is the whole defect.
    roots = asset_roots(platforms)
    rep = CorpusReport(codec.name)
    candidates = 0
    truncated = False
    for path, plat in iter_files(exts, platforms):
        candidates += 1
        if max_bytes is not None and os.path.getsize(path) > max_bytes:
            continue
        with open(path, "rb") as fh:
            blob = fh.read()
        asset = identity.of_path(path, blob)
        ctx = codec_base.Context(platform=plat, source=path)
        report = None
        try:
            rt = roundtrip.round_trip(codec, blob, ctx)
        except Exception as e:                       # noqa: BLE001 - reported
            rep.add(FileResult(path, asset, codec.name, False, False, False,
                               "%s: %s" % (type(e).__name__, e), None))
        else:
            if validate:
                # `attempt` so a crashing validator reads as an SDK defect
                # rather than as this file failing its own invariants.
                parsed = codec_base.attempt(codec, "parse", blob, ctx)
                checked = (codec_base.attempt(codec, "validate", parsed.value,
                                              ctx)
                           if not parsed.failed else parsed)
                report = checked.value
                if checked.failed:
                    rep.add(FileResult(path, asset, codec.name, rt.ok,
                                       rt.byte_exact, rt.semantic,
                                       checked.sentence(), None))
                    if limit is not None and len(rep) >= limit:
                        truncated = True
                        break
                    continue
            rep.add(FileResult(path, asset, codec.name, rt.ok, rt.byte_exact,
                               rt.semantic, rt.detail, report))
        if limit is not None and len(rep) >= limit:
            truncated = True
            break
    if not roots:
        rep.population = measurement.unmeasured(
            measurement.CORPUS_TREES_ABSENT, subject=codec.name,
            detail="asset_roots(%r) resolved nothing under %s"
                   % (platforms, images_root() or "no images root"))
    else:
        # **`candidates` is what the loop reached, and a `limit` stops the
        # loop.** Left unsaid, the sentence reads *"25 files after scanning
        # 67"* on a corpus of 1,070 — a denominator that is an artifact of the
        # argument, not a measurement of the format. Said here so a truncated
        # run cannot be quoted as a coverage figure.
        note = "%d in-scope tree(s), extensions %s" % (
            len(roots), ",".join(sorted(exts)) or "none declared")
        if truncated:
            note += ("; TRUNCATED at limit=%d, so the denominator is where "
                     "the walk stopped and not the population" % limit)
        if max_bytes is not None:
            note += "; files over %d bytes skipped" % max_bytes
        rep.population = measurement.measured(
            len(rep), source_count=candidates, subject=codec.name,
            unit="round-tripped file", source_unit="candidate file",
            detail=note)
    return rep


def run_registry(platforms=None, limit_per_codec=None, max_bytes=None):
    """Every registered codec against its own corpus slice. The SDK's health
    check: one command answers 'does anything we claim to author still work?'

    **Every codec gets a row, including the ones with nothing to run**
    (2026-09-03). This dropped a codec whose report was empty — `if len(r)` —
    and also skipped every codec declaring no extension, so the health check
    answered for 16 of 28 registered codecs and said nothing about the other
    12. An absence in a health report reads as *no news*, which is the same
    substitution `CorpusReport.ok` was making one level down. The rows are
    there now and carry `NOT MEASURED` / `INFRASTRUCTURE FAILURE`, so a reader
    counting `PASS` gets a denominator instead of a filtered list.

    Superseded body, kept::

        for codec in codec_base.registry():
            if not codec.ext:
                continue
            r = run(...)
            if len(r):
                out[codec.name] = r
    """
    out = collections.OrderedDict()
    for codec in codec_base.registry():
        # `codec.ext` may be empty — `gen2props` and `gen2enviro` claim on
        # content, not on a name. `run` resolves that to a `NOT MEASURED` row
        # rather than to no row at all.
        out[codec.name] = run(codec, platforms=platforms,
                              limit=limit_per_codec, max_bytes=max_bytes)
    return out
