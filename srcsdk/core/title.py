"""
srcsdk.core.title — per-title metadata, so the SDK itself stays title-free.

A `TitleProfile` holds **only what cannot be derived from an executable**: the
names of things, where the files live, and which builds constitute a title.
Everything a probe can establish — toolchain, debug info, `$gp`, the code
region, whether a parameter system exists — is measured at run time and must
never appear here. A profile that asserts a measurable fact is a profile that
can silently go stale; see `EXPLORER_ARCHITECTURE.md` section 3.

Profiles are JSON under `srcsdk/titles/`. JSON rather than TOML because it
parses identically on every Python the project supports and the file is machine
managed, not hand-tuned.

    from srcsdk.core import title
    t = title.load("burnout2")
    t.database("types")                       # -> .../b2_dwarf.sqlite
    t.database("crossbuild-map", "ps2-retail-ntscu")
    t.build("ps2-aug5-2002").image            # -> absolute path

Stdlib-only.
"""
import collections
import json
import os

from . import library
from .counts import counted

_HERE = os.path.dirname(os.path.abspath(__file__))
TITLES_DIR = os.path.join(os.path.dirname(_HERE), "titles")

#: Set by `db.repo_root()`; kept here so profiles can hold repo-relative paths.
_root_cache = []


#: What a release root looks like from inside it. Two files, both
#: written by `tools.rcbuild` and by nothing else.
RELEASE_MARKERS = ("MANIFEST.json", "SRCExplorer.cmd")


def is_release_root(node):
    """Is this directory an unpacked SRC release?"""
    return all(os.path.isfile(os.path.join(node, m))
               for m in RELEASE_MARKERS)


def repo_root():
    """The checkout this `srcsdk` belongs to. Raises in a release.

    **The climb STOPS at a release root, and that is the whole fix.**
    A release unpacked inside this repository — which is exactly where
    `Public/releases/` puts one — climbed past its own root, found
    `Software/dwarf1` and `Reversing/` in the developer's checkout, and
    became a materially different product. Measured on the shipped
    `SRC-RC12-CANDIDATE-2-INTERNAL`: `repo_root()` answered
    `C:/Users/<user>/Desktop/Burnout 2 Modding` and `corpus_root()`
    answered that checkout's `Reversing/Source Files`, so the Dashboard
    drew 20 live corpus tiles where the same release unpacked outside
    the tree draws 1. Both copies of `title.py` and `dashboardpanel.py`
    are byte-identical; the unpack location was the only variable.

    `tabregistry._probe_corpus` states the assumption this broke in as
    many words: *"`core.title.corpus_root()` answers empty in a
    release, **by construction**"*. It did not. `tools.tutorialfixture`
    was given the same guard on 2026-08-31 for the same reason — *a
    climb that leaves the release is measuring the wrong install* --
    and it was applied to that one climber and not to the one 246
    `Reversing/` references sit on. Wave 3, package-only perspective.
    """
    if _root_cache:
        return _root_cache[0]
    d = _HERE
    for _ in range(8):
        if os.path.isdir(os.path.join(d, "Software", "dwarf1")) and \
           os.path.isdir(os.path.join(d, "Reversing")):
            _root_cache.append(d)
            return d
        if is_release_root(d):
            break
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    raise RuntimeError("srcsdk: could not locate repo root from %s"
                       % __file__)


def corpus_root():
    """`Reversing/Source Files`, or `""` when there is no repository.

    This literal was spelled once, inside `Build.image`, and every other caller
    that needed it composed its own. It is a fact with an owner now, which is
    what `sdkaudit`'s corpus-path rule asks for.

    **It returns `""` rather than raising, and that is the released
    Explorer's whole existence.** `repo_root` raises when there is no
    checkout, correctly — a caller that genuinely needs the repository should
    be told it is not there. But *"there is no corpus"* is the **ordinary
    state** of a packaged product, and every caller of this function is
    enrichment: which build is this file from, what does the corpus say about
    this format, is there a research note. Measured in a clean room on
    2026-08-27, the RC raised `RuntimeError: could not locate repo root` when
    a user opened an executable, out of `_build_root` → `corpus_root` →
    `repo_root`, and `_build_root`'s next line already reads
    `if not corpus: return None`. The caller was written for this answer; the
    owner was not giving it.

    `SRCSDK_CORPUS_ROOT` names the corpus for a development clone that does
    not hold one, so its tests can run instead of skipping. Unset in a release.
    """
    named = os.environ.get("SRCSDK_CORPUS_ROOT")
    if named and os.path.isdir(named):
        return named
    try:
        return os.path.join(repo_root(), "Reversing", "Source Files")
    except RuntimeError:
        return ""


def build_root_of(path):
    """The corpus build directory `path` sits in, or `""` if it is outside.

    **A build is the unit an asset's neighbors live in, and no smaller one
    is right.** A Generation 0 car names three textures: one is in its own
    `BUS.DIC`, and `glass` and `undersde` are in `Assets/MISC/TEXTURE.DIC` --
    a *sibling subtree*, not an ancestor, so neither "same folder" nor a walk
    upward finds them. What the engine does is load a handful of shared
    dictionaries at boot and per-object ones on top, so the set of files that
    can answer "where is this texture?" is exactly the build.

    Returns a directory, never a `Build` — resolving which build this *is*
    costs a hash and this answer does not need one.
    """
    if not path:
        return ""
    corpus = corpus_root()
    # **`os.path.abspath("")` is the working directory**, and `corpus_root`
    # answers `""` outside a checkout — so without this the walk below would
    # compare every ancestor against wherever the Explorer happens to have
    # been started, and could return a "build root" that is a folder somebody
    # unzipped the release into. No corpus means no build root, which is what
    # every caller here already handles.
    if not corpus:
        return ""
    root = os.path.normcase(os.path.abspath(corpus))
    here = os.path.abspath(path)
    while True:
        parent = os.path.dirname(here)
        if parent == here:
            return ""
        if os.path.normcase(parent) == root:
            return here
        here = parent


def build_root_by_layout(path, marker="PVEH"):
    """The build directory `path` sits in, found from the **layout**, or `""`.

    **The corpus is not the only place a game lives, and outside a checkout it
    is not a place at all.** `build_root_of` answers by asking whether a path
    is a child of `Reversing/Source Files`, which is a fact about *this
    repository*. In a released Explorer `corpus_root()` is `""` by design, so
    that function returns `""` for every path on the machine — including a
    perfectly well-formed game folder the user extracted themselves. Any
    capability gated on it is therefore a capability that exists only in a
    checkout, which is the defect P-5 was, one surface over.

    This asks the other question: walking up from the file, is there a
    directory named `marker`? A Burnout 3 vehicle lives at
    `<build>/PVEH/<CLASS>/<file>`, so finding `PVEH` on the way up names the
    build with no repository, no index and no hash — and it names it for a
    folder on somebody's desktop exactly as well as for one in the corpus.

    Deliberately **not** a heuristic about what a build looks like. It answers
    for the one layout the caller names and returns `""` otherwise, so a
    caller that wants a different resource's root passes its own marker rather
    than inheriting a guess made here.
    """
    if not path:
        return ""
    here = os.path.dirname(os.path.abspath(path))
    want = marker.upper()
    while True:
        parent = os.path.dirname(here)
        if parent == here:
            return ""
        if os.path.basename(here).upper() == want:
            return parent
        here = parent


def companion_search_root(path):
    """Positive boundary for distant track companions; unknown files stay local.

    Xbox's explicit tracks0 layout works without a boot artifact. This is a
    search boundary, not a verified build identity.
    """
    source = os.path.realpath(os.path.abspath(path))
    candidates = (build_root_of(source), build_root_near(source),
                  build_root_by_layout(source, marker="tracks0"))
    valid = [os.path.realpath(p) for p in candidates
             if p and _inside_companion_root(source, p)]
    return max(valid, key=len) if valid else ""


def _inside_companion_root(path, boundary):
    if not boundary:
        return False
    path = os.path.normcase(os.path.realpath(path))
    boundary = os.path.normcase(os.path.realpath(boundary))
    try:
        return os.path.commonpath([path, boundary]) == boundary
    except ValueError:
        return False


def companion_search_folders(path, boundary, depth=4):
    """Nearest ancestors first, never above a resolved positive boundary."""
    folder = os.path.dirname(os.path.realpath(os.path.abspath(path)))
    if not _inside_companion_root(folder, boundary):
        return
    for _ in range(depth):
        if os.path.normcase(folder) == os.path.normcase(os.path.realpath(boundary)):
            break
        parent = os.path.dirname(folder)
        if parent == folder or not _inside_companion_root(parent, boundary):
            break
        folder = parent
        yield folder


def walk_companion_tree(folder, boundary):
    """Prune resolved symlink/junction escapes before descent or file use."""
    if not _inside_companion_root(folder, boundary):
        return
    visited = set()
    for root, dirs, files in os.walk(folder, followlinks=False):
        resolved = os.path.normcase(os.path.realpath(root))
        if resolved in visited or not _inside_companion_root(root, boundary):
            dirs[:] = []
            continue
        visited.add(resolved)
        dirs[:] = sorted(d for d in dirs
                         if _inside_companion_root(os.path.join(root, d), boundary)
                         and os.path.normcase(os.path.realpath(os.path.join(root, d))) not in visited)
        yield root, dirs, sorted(f for f in files
                                if _inside_companion_root(os.path.join(root, f), boundary))


#: The corpus index, built at most once per process. Scanning hashes 75 files and
#: costs about a second, so it is done lazily and only when a declared path has
#: actually gone missing — a healthy corpus never pays for it.
_CORPUS_INDEX = {}

#: Roots already rescanned once because the cache turned out to be stale. A build
#: that is genuinely absent from this machine would otherwise trigger a fresh
#: 1-second walk *per build*, which is a cure worse than the disease.
_RESCANNED = set()


def _rescan(root):
    """Rebuild the index for `root`, at most once per process. Returns it.

    An empty `root` is a release with no corpus. There is nothing to rescan
    and no directory to start from, so this answers `None` rather than
    walking whatever the working directory happens to be.
    """
    from . import corpus
    if not root:
        return None
    if root in _RESCANNED:
        return _CORPUS_INDEX.get(root)
    _RESCANNED.add(root)
    fresh = corpus.scan(root)
    _CORPUS_INDEX[root] = fresh
    return fresh


def _corpus_index(root):
    """The corpus index for `root`, or `None` when there is no repository.

    **`repo_root()` RAISES and a released Explorer has no repo root**, and
    this is the SECOND caller of it on `Build.image`'s path. The first,
    `_abs`, was guarded on 2026-09-01 as RC12's F-11 — and the exception
    kept firing, from here, two statements later: `Build.image` calls `_abs`
    (now safe) and then `_corpus_index(root)` (still raising), so
    `Build.exists` raised, `catalog.overview()` died on `present += 1 if
    b.exists else 0`, and the user got a `RuntimeError` traceback in the
    Developer Log every time they opened an asset. A tester's bundle from
    RC13 — the hotfix release — carries six of them from one 50-minute
    session.

    A repair applied to one of two callers is half a repair. `corpus_root()`
    two functions up already answers `""` rather than raising, for exactly
    this reason, and the argument travels: **there being no corpus is the
    ordinary state of a packaged product**, and every caller of this is
    enrichment.
    """
    if root not in _CORPUS_INDEX:
        from . import corpus
        try:
            cached = os.path.join(repo_root(), "Reversing", "Documentation",
                                  "corpus_index.json")
        except RuntimeError:
            cached = ""
        idx = corpus.load(cached) if cached else None
        # A cache that no longer describes the tree is worse than none: verify one
        # entry before trusting it.
        if idx is not None and idx.entries and not os.path.isfile(
                idx.entries[0].path):
            idx = None
        # **`corpus.scan("")` is not a search of the whole disk.** With no
        # repository there is no corpus to scan and no root to scan it from,
        # so the answer is an empty index rather than a walk.
        _CORPUS_INDEX[root] = idx or (corpus.scan(root) if root else None)
    return _CORPUS_INDEX[root]


#: Where a profile's paths into the corpus begin.
CORPUS_FOLDER = "Reversing/Source Files/"


def _abs(rel):
    """The declared path, or `""` when there is no repository to hold it.

    **`repo_root()` RAISES, and a released Explorer has no repo root.** That
    is by design and stated two functions up — `corpus_root()` answers `""`
    in a release — but this composed the same path by raising instead, so
    `Build.image` raised, `Build.exists` raised, and `catalog.overview()`
    died on `present += 1 if b.exists else 0` while drawing the workbench's
    landing page. The user got *"Open a game executable or asset to begin"*
    and a see-the-log note, on the first screen of the product. RC12 F-10.

    A build declared relative to a repository that is not here is not
    present. That is an answer; it is not an error.
    """
    named = os.environ.get("SRCSDK_CORPUS_ROOT")
    if named and (rel.replace("\\", "/") + "/").startswith(CORPUS_FOLDER):
        # A development clone holds no corpus; see `corpus_root`.
        return os.path.normpath(os.path.join(named, rel[len(CORPUS_FOLDER):]))
    try:
        root = repo_root()
    except RuntimeError:
        return ""
    return os.path.join(root, *rel.split("/"))


class Build(object):
    """One executable belonging to a title."""

    __slots__ = ("id", "title_id", "image_rel", "platform", "region", "role",
                 "label", "sha256", "_resolved", "_route")

    def __init__(self, title_id, d):
        self.title_id = title_id
        self.id = d["id"]
        self.image_rel = d.get("image", "")
        self.platform = d.get("platform", "")
        self.region = d.get("region", "")
        self.role = d.get("role", "")
        self.label = d.get("label", self.id)
        #: The executable's SHA-256, when the profile declares one. **This, not
        #: the path, is the build's identity.**
        self.sha256 = d.get("sha256", "")
        self._resolved = None
        self._route = ""

    @property
    def image(self):
        """The executable, wherever it currently is.

        **Self-healing.** The declared path is tried first because it is free.
        When it is gone — a user renamed a folder, moved their collection, or
        reorganized it entirely — the SHA-256 finds the same build somewhere
        else, and the profile does not have to be edited for the SDK to keep
        working. That is the whole point of `core.corpus`: the 2026-07-29
        reorganization renamed 42 directories twice in one day, and the second
        time cost nothing.
        """
        if self._resolved is not None:
            return self._resolved
        declared = _abs(self.image_rel) if self.image_rel else ""
        if declared and os.path.isfile(declared):
            self._resolved, self._route = declared, "declared"
            return declared
        if not self.sha256:
            self._resolved, self._route = declared, "declared"
            return declared
        from . import corpus
        root = corpus_root()
        r = corpus.resolve(declared, sha256=self.sha256,
                           index=_corpus_index(root))
        # **Verify the answer before returning it.** The index may be a cache, and
        # a cache that predates a rename resolves to a path that is no longer
        # there — which is how the first test of this returned the *old*
        # directory and reported `exists=False`. Rescanning once on a miss is the
        # difference between self-healing and merely appearing to.
        #
        # **A stale *miss* needs the rescan just as much as a stale hit**, and for
        # a while only the hit got it. A cache that does not know a hash at all
        # returns `route="unresolved"` with `path=None`, `r.path` is falsey, the
        # rescan never fired, and the build was recorded as absent — which
        # dropped it from `digest_index()` and left `SLES_529.68` to be named by
        # the shape fallback as *"Prototype August 31 2002 PAL"*. Memoised twice
        # over, so it stayed wrong for the whole process.
        if r.route == "unresolved" or (r.path and not os.path.isfile(r.path)):
            fresh = _rescan(root)
            if fresh is not None:
                r = corpus.resolve(declared, sha256=self.sha256, index=fresh)
        self._resolved = r.path or declared
        self._route = r.route
        return self._resolved

    @property
    def route(self):
        """How `image` was found: `declared`, `sha256`, `name`, `unresolved`.

        Surfaced rather than hidden, because "found by hash after a move" is a
        different amount of confidence from "found where we expected", and the
        Explorer shows provenance for everything else it displays.
        """
        _ = self.image
        return self._route

    @property
    def exists(self):
        return bool(self.image) and os.path.exists(self.image)

    def __repr__(self):
        return "<Build %s/%s %s%s>" % (self.title_id, self.id, self.platform,
                                       " " + self.region if self.region else "")


class Subsystem(object):
    """A declared resolver: root symbol → member → object → protocol.

    The *names* are title data. The resolution mechanism — symbol lookup, member
    offset, pointer read, vptr, class — is engine code and lives in `intel`.
    """

    __slots__ = ("id", "roots", "field", "protocol", "meaning")

    def __init__(self, d):
        self.id = d["id"]
        r = d.get("root", d.get("roots", []))
        self.roots = tuple([r] if isinstance(r, str) else r)
        self.field = d.get("field", "")
        self.protocol = d.get("protocol", "")
        self.meaning = d.get("meaning", "")

    def __repr__(self):
        return "<Subsystem %s %s.%s>" % (self.id, "|".join(self.roots), self.field)


class TitleProfile(object):
    def __init__(self, doc, source=""):
        self.source = source
        t = doc.get("title", {})
        self.id = t["id"]
        self.name = t.get("name", self.id)
        self.engine = t.get("engine", "")
        self.namespace = t.get("namespace", self.id)

        c = doc.get("corpus", {})
        self.corpus_assets_rel = c.get("assets", "")
        self.corpus_images_rel = c.get("images", "")
        #: Roots outside the repository, declared by the profile. Evidence
        #: reached through a shortcut or a mounted volume is still evidence;
        #: a survey that only walks the tree cannot see it. A root inside the
        #: user's library is declared from `{archive}` (`core.library`), so
        #: the profile names the folder without naming anybody's drive, and
        #: it is left out when no archive is configured.
        self.extra_roots = tuple(
            p for p in (library.expand(r) for r in c.get("extra_roots", ()))
            if p)

        self.builds = collections.OrderedDict()
        for b in doc.get("builds", []):
            self.builds[b["id"]] = Build(self.id, b)

        #: role → str (title-wide) or {build id: str} (per build)
        self.databases = doc.get("databases", {})
        self.subsystems = tuple(Subsystem(s) for s in doc.get("subsystems", []))
        #: ext → {label, subsystem, codec, note}; Criterion containers only.
        self.formats = doc.get("formats", {})
        self.boot = doc.get("boot", "")

    # -- corpus ------------------------------------------------------------
    @property
    def corpus_assets(self):
        return _abs(self.corpus_assets_rel) if self.corpus_assets_rel else ""

    @property
    def corpus_images(self):
        return _abs(self.corpus_images_rel) if self.corpus_images_rel else ""

    # -- builds ------------------------------------------------------------
    def build(self, build_id):
        return self.builds.get(build_id)

    def reference_build(self):
        """The build others are correlated against, if the title names one."""
        for b in self.builds.values():
            if b.role == "reference":
                return b
        return next(iter(self.builds.values()), None)

    def builds_present(self):
        return [b for b in self.builds.values() if b.exists]

    # -- databases ---------------------------------------------------------
    def database_rel(self, role, build_id=None):
        spec = self.databases.get(role)
        if spec is None:
            return None
        if isinstance(spec, str):
            return spec
        if build_id is None:
            return None
        return spec.get(build_id)

    def database(self, role, build_id=None):
        """Absolute path for a database role, or None when the title has none."""
        rel = self.database_rel(role, build_id)
        return _abs(rel) if rel else None

    def database_roles(self):
        return tuple(sorted(self.databases))

    def has_database(self, role, build_id=None):
        p = self.database(role, build_id)
        return bool(p) and os.path.exists(p)

    def __repr__(self):
        return "<TitleProfile %s %d builds>" % (self.id, len(self.builds))


# ---------------------------------------------------------------------------
_cache = {}


def available():
    """Title ids with a profile on disk."""
    if not os.path.isdir(TITLES_DIR):
        return ()
    return tuple(sorted(f[:-5] for f in os.listdir(TITLES_DIR)
                        if f.endswith(".json")))


def load(title_id):
    if title_id in _cache:
        return _cache[title_id]
    path = os.path.join(TITLES_DIR, title_id + ".json")
    if not os.path.exists(path):
        raise KeyError("no profile for title %r (have: %s)"
                       % (title_id, ", ".join(available()) or "none"))
    with open(path, "r", encoding="utf8") as fh:
        prof = TitleProfile(json.load(fh), path)
    _cache[title_id] = prof
    return prof


#: The title the SDK assumes when a caller does not say. Burnout 2 is the
#: reference implementation, so the legacy API keeps working untouched.
DEFAULT_TITLE = "burnout2"


def default():
    return load(DEFAULT_TITLE)


def reference_image(title_id=DEFAULT_TITLE):
    """The executable the SDK reasons over when a caller does not name one.

    **One place asks this question.** Six tools used to answer it themselves,
    each with the literal string `[PS2] Prototype August 5 2002` — a directory
    that stopped existing at the 2026-07-29 reorganization. `core.corpus` was
    written *for* that reorganization and its own docstring records that "the
    SDK broke anyway, because 80 files named the old directories literally";
    the six that still did were `askws`, `evidencews`, `exportdb`, `health`,
    `inheritws` and `protocolws`, and on 2026-08-03 five of them were dead and
    the sixth told the user "the Aug 5 prototype is not present" while it sat
    on disk.

    Returns "" when the reference build genuinely cannot be found, so a caller
    can say *that* rather than printing a path nobody will recognize.
    """
    build = load(title_id).reference_build()
    if build is None:
        return ""
    return build.image if build.exists else ""


def all_titles():
    return [load(t) for t in available()]


#: Display names that predate the canonical convention, mapped to the title id.
#:
#: The project settled on `Burnout 1 / Burnout 2 / Burnout 3 / Burnout Revenge
#: / Burnout Legends / Burnout Dominator`, and the corpus registry uses those.
#: The two title profiles still carry their original marketing names — the
#: first game shipped as plain *Burnout*, and the second as *Burnout 2: Point
#: of Impact*. Both are historically correct and neither joins to the registry,
#: so the Workbench reported that Burnout 1 and Burnout 2 had "no title profile
#: yet" while sitting on both profiles.
_LEGACY_TITLE_NAMES = {
    "burnout": "burnout1",
    "burnout2pointofimpact": "burnout2",
    "burnoutpointofimpact": "burnout2",
    # Release titles — what the box says. The Explorer displays these, so a
    # heading reading "Burnout 3: Takedown" must key to the same id as the
    # registry's "Burnout 3". Leaving them out meant the two halves of the
    # application disagreed about whether a title was present at all.
    "burnout3takedown": "burnout3",
    "burnouttakedown": "burnout3",
    "burnoutrevengetakedown": "burnoutrevenge",
}


#: The project's canonical display name per title key. This is the vocabulary
#: the corpus registry, the build directories and every document use, so it is
#: what the UI must use too — a Workbench listing both "Burnout" and
#: "Burnout 1" makes one game look like two.
#:
#: The marketing names are **kept, not deleted**: they are historically correct
#: and `release_name()` returns them. One is what the user is shown; the other
#: is what the box said.
CANONICAL_TITLE_NAMES = {
    "burnout1": "Burnout 1",
    "burnout2": "Burnout 2",
    "burnout3": "Burnout 3",
    "burnoutrevenge": "Burnout Revenge",
    "burnoutlegends": "Burnout Legends",
    "burnoutdominator": "Burnout Dominator",
}


def canonical_title_name(name):
    """The project's name for a title, from any name it is known by."""
    return CANONICAL_TITLE_NAMES.get(title_key(name), name or "")


#: What the box says, per title key: the name a patch states for the game it
#: applies to. The comment above `CANONICAL_TITLE_NAMES` promised a
#: `release_name()` that did not exist, and `tools.bpatchbuild` spelled
#: "Burnout 3: Takedown" into every format-2 patch it wrote, whatever the
#: build (RC21 Candidate 2).
RELEASE_TITLE_NAMES = {
    "burnout1": "Burnout",
    "burnout2": "Burnout 2: Point of Impact",
    "burnout3": "Burnout 3: Takedown",
    "burnoutrevenge": "Burnout Revenge",
    "burnoutlegends": "Burnout Legends",
    "burnoutdominator": "Burnout Dominator",
}


def release_name(name):
    """The box title for a title known by `name`, or `name` itself."""
    return RELEASE_TITLE_NAMES.get(title_key(name), name or "")


def title_key(name):
    """A stable id for a title, from any of the names the project uses.

    `"Burnout"`, `"Burnout 1"` and `"burnout1"` all key to `burnout1`;
    `"Burnout 2: Point of Impact"` and `"Burnout 2"` both key to `burnout2`.
    Returns a normalized key for anything else rather than failing — an
    unrecognised title is a real state (the collection has builds the SDK has
    no profile for) and must not raise.
    """
    if not name:
        return ""
    flat = "".join(ch for ch in str(name).lower() if ch.isalnum())
    return _LEGACY_TITLE_NAMES.get(flat, flat)


# ---------------------------------------------------------------------------
# identification — which title and build is this image?
# ---------------------------------------------------------------------------
Match = collections.namedtuple("Match", "title build confidence evidence")

#: image digest → [(title id, build id)], built once from the declared builds.
_index = None


def _digest_index():
    global _index
    if _index is not None:
        return _index
    from . import executable as _exe
    idx = collections.defaultdict(list)
    for tid in available():
        try:
            prof = load(tid)
        except Exception:                                # noqa: BLE001
            continue
        for b in prof.builds.values():
            if not b.exists:
                continue
            d = _exe.image_digest(b.image)
            if d:
                idx[d].append((tid, b.id))
    _index = dict(idx)
    return _index


def _fingerprint(exe):
    """Shape of the loaded image: survives the file being moved or renamed.

    **It does not survive being unique.** Measured over the declared builds:
    `(0x00100008, 2462464, 0x00356C84)` is shared by the August 31 2002 PAL
    prototype, PAL retail and the PAL Platinum reissue, and
    `(0x00100008, 2462592, 0x00356D04)` by the August 31 2002 NTSC-U prototype,
    NTSC-U retail and Korean retail — 6 of the 9 shape-identifiable builds. Use
    `shape_index()` and check how many candidates come back before naming
    anything.
    """
    from . import mips
    try:
        a, n, _o = exe.text_window
        return (exe.entry, n, mips.code_limit(exe.words(a, a + n), a))
    except Exception:                                    # noqa: BLE001
        return None


#: fingerprint → [(title id, build id)]. Built once, and unlike the digest index
#: it is *expected* to hold lists longer than one, which is why the reader must
#: look at the length rather than take element zero.
_shapes = None


def shape_index():
    global _shapes
    if _shapes is not None:
        return _shapes
    from . import executable as _exe
    idx = collections.defaultdict(list)
    for tid in available():
        try:
            prof = load(tid)
        except Exception:                                # noqa: BLE001
            continue
        for b in prof.builds.values():
            if not b.exists:
                continue
            try:
                other = _exe.Executable.load(b.image)
            except Exception:                            # noqa: BLE001
                continue
            fp = _fingerprint(other)
            if fp is not None:
                idx[fp].append((tid, b.id))
    _shapes = dict(idx)
    return _shapes


#: Public names for what `core.buildid` needs. The leading underscores predate the
#: identity ledger and there is no reason a peer module should reach past them.
def digest_index():
    return _digest_index()


def fingerprint(exe):
    return _fingerprint(exe)


def forget_indexes():
    """Drop the identification caches. For tests and for a corpus that moved."""
    global _index, _shapes
    _index = None
    _shapes = None
    _CORPUS_INDEX.clear()
    _RESCANNED.clear()


def identify(exe):
    """Which title and build this executable is, decided from its content.

    Two strategies, strongest first:

      1. the digest of the loadable image matches a declared build exactly;
      2. the image's shape — entry, loadable size, structural code end --
         matches, which still holds if the file was copied or renamed.

    Returns every match, best first, and **never resolves ambiguity silently**:
    two candidates come back as two candidates. An empty list means the corpus
    does not contain this image, which is a normal answer, not an error.

    **A shape shared by more than one build names none of them.** The shape route
    used to return its candidates in profile order and the caller took the first,
    which is how the PAL Platinum reissue came to be displayed as *"Prototype
    August 31 2002 PAL"* — three PAL builds share that shape exactly. Where the
    shape is ambiguous the matches now come back with `confidence="ambiguous"` and
    an evidence sentence saying so, so a caller that takes element zero shows a
    hedge rather than a wrong name.

    Nothing about the *executable* is configured; the profile only says which
    files belong to a title, which is a fact about the corpus.
    """
    out = []
    digest = getattr(exe, "image_sha1", None)
    if digest:
        for tid, bid in _digest_index().get(digest, ()):
            out.append(Match(load(tid), bid, "exact",
                             "loadable image digest matches the declared "
                             "build (sha1 %s)" % digest[:12]))
    if out:
        return out
    fp = _fingerprint(exe)
    if fp is None:
        return out
    shaped = tuple(shape_index().get(fp, ()))
    shared = len(shaped) > 1
    for tid, bid in shaped:
        try:
            prof = load(tid)
        except Exception:                                # noqa: BLE001
            continue
        if shared:
            ev = ("entry 0x%08X, %s loadable bytes and code end 0x%08X match "
                  "this build -- and %s (%s). The shape "
                  "cannot tell them apart, so this is a candidate and not an "
                  "identification."
                  % (fp[0], "{:,}".format(fp[1]), fp[2],
                     counted(len(shaped) - 1, "other declared build"),
                     ", ".join("%s/%s" % p for p in shaped if p != (tid, bid))))
        else:
            ev = ("entry 0x%08X, %s loadable bytes and code end 0x%08X match "
                  "this declared build and no other"
                  % (fp[0], "{:,}".format(fp[1]), fp[2]))
        out.append(Match(prof, bid, "ambiguous" if shared else "shape", ev))
    return out


def identify_path(path):
    """`identify()` for a file that may not even be an executable."""
    from . import executable as _exe
    try:
        return identify(_exe.Executable.load(path))
    except Exception:                                    # noqa: BLE001
        return []


#: Files that mark a directory as a game build root, by platform. Measured
#: over the 30 builds the corpus holds: every one of them carries at least one.
#: PS2 discs state `SYSTEM.CNF` and a boot executable; Xbox discs `default.xbe`;
#: GameCube `BOOT.BIN` beside `APPLOADER.IMG`; Xbox 360 discs `default.xex`.
#:
#: SUPERSEDED 2026-10-24, kept: `("system.cnf", "default.xbe", "boot.bin")`.
#: Measured that day over the 107 build folders the corpus holds: 16 were
#: refused by the Explorer as *"not a game SRC can read"* -- every PSP UMD
#: and both DS cartridges -- and the seven Xbox 360 folders opened only
#: because each carries a `pveh` directory, the Burnout 3 authoring marker,
#: which is no evidence of a build. The "30 builds" above is the count this
#: table was first measured on, and is history.
BOOT_MARKERS = ("system.cnf", "default.xbe", "boot.bin", "default.xex")

#: Boot executables named by pattern rather than exactly.
BOOT_SUFFIXES = (".elf", ".xbe", ".dol")

#: Boot executables **below** the root, by platform, as path components. A
#: PSP UMD boots `PSP_GAME/SYSDIR/EBOOT.BIN`; the `UMD_DATA.BIN` beside
#: `PSP_GAME` names the disc and is not a program, so it is not a marker.
#: Measured 2026-10-24: every one of the 16 PSP UMD roots the corpus holds
#: carries it (12 build folders, and the four version folders inside the two
#: multi-build ones, whose outer folders hold no UMD and carry no marker).
NESTED_BOOT = (("PSP_GAME", "SYSDIR", "EBOOT.BIN"),)

#: A Nintendo DS cartridge extracted to a tree has **no boot file**: its ARM9
#: and ARM7 are byte ranges of the ROM, not files (`bin.nds.regions`). Two
#: things mark such a tree as a build root, and neither is a name guessed at:
#:
#: * the cartridge record this project writes beside every DS build it holds,
#:   `.srcsdk/NDS_HEADER.json` (`bin.nds.header_record`, through
#:   `core.corpus.meta_path`); and
#: * the layout `ndstool -x` writes, judged by content: a `header.bin` whose
#:   bytes are a DS header with a correct CRC (`bin.nds.parse`). That layout
#:   does carry the ARM9 as a file, `arm9.bin`, so `boot_file` answers it.
NDS_HEADER_RECORD = "NDS_HEADER.json"
NDSTOOL_HEADER = "header.bin"
NDSTOOL_ARM9 = "arm9.bin"

#: What a build root holds, per platform, in the words a person looks for.
#: **The sentence that refuses a folder is composed from this**
#: (`model.gamesource.describe`), so it names every platform the markers above
#: recognize and cannot drift from them; `tests/test_gamerecognition` checks
#: that every marker is named here. It named three executables until
#: 2026-10-24 -- SLUS_210.50, SLUS_204.97 and default.xbe -- while the corpus
#: held six platforms.
PLATFORM_ROOTS = (
    ("PlayStation 2", "SYSTEM.CNF and the executable it names (SLUS_204.97 "
                      "for Burnout 2, SLUS_210.50 for Burnout 3)"),
    ("Xbox", "default.xbe"),
    ("Xbox 360", "default.xex"),
    ("GameCube", "boot.bin beside main.dol"),
    ("PSP", "PSP_GAME/SYSDIR/EBOOT.BIN beside UMD_DATA.BIN"),
    # The project's own folders have `NDS_HEADER_RECORD` instead, which
    # nobody else can have, so the sentence leaves it out.
    ("Nintendo DS", "the header.bin and arm9.bin that ndstool extracts; the "
                    "cartridge image (.nds) opens as it is"),
)


def _nested(folder, parts):
    """`folder/parts...` in the spelling the listing uses, or `""`."""
    here = folder
    for part in parts:
        try:
            names = os.listdir(here)
        except OSError:
            return ""
        real = next((n for n in names if n.lower() == part.lower()), None)
        if real is None:
            return ""
        here = os.path.join(here, real)
    return here if os.path.isfile(here) else ""


def _ndstool_header(folder, names):
    """`header.bin` in this folder when its bytes are a DS header."""
    real = next((n for n in names if n.lower() == NDSTOOL_HEADER), None)
    if real is None:
        return ""
    path = os.path.join(folder, real)
    try:
        with open(path, "rb") as fh:
            blob = fh.read(0x200)
        from ..bin import nds
        head = nds.parse(blob)
    except Exception:                                        # noqa: BLE001
        return ""
    return path if head is not None and head.crc_ok else ""


def is_cartridge_tree(folder):
    """Whether `folder` is a Nintendo DS cartridge extracted to a tree.

    See `NDS_HEADER_RECORD`. A record that is a directory, or a header that is
    not a DS header, answers False.
    """
    if not folder or not os.path.isdir(folder):
        return False
    from . import corpus
    if os.path.isfile(corpus.meta_path(folder, NDS_HEADER_RECORD)):
        return True
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    return bool(_ndstool_header(folder, names))


def _boots(folder):
    """How a folder shows that it is a game: 2 for a boot file by its own
    name, 1 for a program under a name of its own, 0 for neither."""
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    lowered = [n.lower() for n in names]
    # A PSP disc has a `BOOT.BIN` too, beside the `EBOOT.BIN` it starts: that
    # folder is `PSP_GAME/SYSDIR`, and the game is two above it.
    if any(m in lowered for m in BOOT_MARKERS
           if m != "boot.bin" or "eboot.bin" not in lowered):
        return 2
    if any(_nested(folder, parts) for parts in NESTED_BOOT):
        return 2
    if is_cartridge_tree(folder):
        return 2
    return 1 if any(n.endswith(BOOT_SUFFIXES) for n in lowered) else 0


def _is_build_root(folder):
    return _boots(folder) > 0


def boot_file(root):
    """The file this build root boots, as a path, or `""`.

    **The public door for the markers, so a caller never restates them**
    (RC-C2). Explorer Next's `adapter/compose.boot_file_of` searched for
    `default.xbe`, `boot.bin`, a private `_PS2_BOOT` regex it admitted was a
    copy of `core.buildid`'s, and finally `BOOT_SUFFIXES` — four rules the SDK
    already owned, in a module that elsewhere calls
    `titleprobe.declared_boot` for the first of them.

    In order, and each step is a different kind of evidence:

    1. **The disc's own statement.** `titleprobe.declared_boot` reads
       `BOOT2 = cdrom0:\\SLUS_210.50;1` out of `SYSTEM.CNF`. A PlayStation 2
       build names its boot executable outright, so nothing here has to
       recognize a serial's shape.
    2. **The platform's convention.** `BOOT_MARKERS` minus the declaring file:
       `default.xbe` on Xbox, `boot.bin` on GameCube. These files *are* the
       boot artifact rather than naming one.
    3. **The suffix**, `BOOT_SUFFIXES`, for a build that carries a single
       `.elf`, `.xbe` or `.dol` under a name nothing has met. Last, because a
       name is the weakest of the three and a directory holding two of them
       has not answered.

    Between 2 and 3 (2026-10-24): a boot artifact below the root,
    `NESTED_BOOT` (a PSP UMD's `PSP_GAME/SYSDIR/EBOOT.BIN`), and an
    `ndstool` tree's `arm9.bin` beside a `header.bin` that is a DS header. A
    DS cartridge tree this project extracted answers `""` although it is a
    build root: its ARM9 is a byte range of the ROM, not a file
    (`NDS_HEADER_RECORD`), and naming some other file would be an invention.

    Returns the path rather than the name: every caller joins it onto `root`
    immediately, and two of them (`sourcehealth._boot_of`,
    `bpatchbuild.serial_in`) want to open it.
    """
    if not root or not os.path.isdir(root):
        return ""
    from . import titleprobe
    try:
        declared = titleprobe.declared_boot(root)
    except Exception:                                        # noqa: BLE001
        declared = ""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return ""
    by_lower = {}
    for name in names:
        by_lower.setdefault(name.lower(), name)
    if declared and "/" in declared:
        nested = _nested(root,declared.split("/"))
        if nested:
            return nested
    if declared:
        real = by_lower.get(declared.lower())
        if real and os.path.isfile(os.path.join(root, real)):
            return os.path.join(root, real)
    declaring = titleprobe.DECLARING_FILE.lower()
    for marker in BOOT_MARKERS:
        if marker == declaring:
            continue
        real = by_lower.get(marker)
        if real and os.path.isfile(os.path.join(root, real)):
            return os.path.join(root, real)
    # 2b. **A boot artifact below the root** (`NESTED_BOOT`): the PSP's.
    for parts in NESTED_BOOT:
        nested = _nested(root, parts)
        if nested:
            return nested
    # 2c. **An `ndstool` tree's ARM9**, only beside a header that is one.
    arm9 = by_lower.get(NDSTOOL_ARM9)
    if arm9 and os.path.isfile(os.path.join(root, arm9)) and \
            _ndstool_header(root, names):
        return os.path.join(root, arm9)
    for lower, real in sorted(by_lower.items()):
        if lower.endswith(BOOT_SUFFIXES) and os.path.isfile(
                os.path.join(root, real)):
            return os.path.join(root, real)
    return ""


def build_root_near(path, depth=8):
    """The game build directory `path` sits in, found by walking up, or `""`.

    **The general form of `build_root_by_layout`.** That function answers for
    one named resource directory, which is right when the caller knows the
    layout — a vehicle is always under `PVEH`. A texture dictionary is not:
    it can be `DATA/GLOBAL.TXD` beside a car in `PVEH/MSCL`, or `MISC` beside
    a Generation 0 model, so the marker has to be the build itself.

    A build root is a directory holding a boot artifact. That is not a
    heuristic about what a build "looks like" — it is the one file every one
    of the corpus's 30 builds carries and no subdirectory of one does.

    This exists because `build_root_of` asks whether a path is inside
    `Reversing/Source Files`, so in a released Explorer it answers `""` for
    every path on the machine. Any capability gated on it is a capability that
    exists only in a checkout: P-5 was that defect on the Modding pane, P-8 on
    mod packaging, and the texture catalog was the third (S16).

    **A program under a name of its own is the weaker sign (2026-12-23).** A
    disc has more programs than the game: `NETGUI/NTGUI_UC.ELF`,
    `EACN/BIN/EA_DASH.ELF`, `NFSUNDER/NFSUNDER.ELF`. Every file beside one was
    called a file of a game SRC does not know. Such a folder is the answer
    only when no folder above it has a boot file.
    """
    if not path:
        return ""
    here = os.path.abspath(path)
    if not os.path.isdir(here):
        here = os.path.dirname(here)
    program = ""
    for _ in range(max(1, depth)):
        sign = _boots(here)
        if sign > 1:
            return here
        if sign and not program:
            program = here
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return program


def boot_locator(path):
    '''The game boot artifact owning a local asset or disc member, or empty.

    Uses the same build-root and boot-file policy as source identity. A disc
    member resolves its host image's unique declaration through discfs; other
    nested storage contexts have no asserted game owner. Reads no executable
    payload and never extracts or mutates source files.
    '''
    from . import locator,discfs
    loc=locator.parse(str(path))
    if loc.segments:
        if loc.segments[0].resolver!=locator.DISC:
            return ''
        entry=discfs.boot_entry(loc.host)
        return entry.locator if entry is not None else ''
    root=build_root_near(loc.host)
    return boot_file(root) if root else ''
