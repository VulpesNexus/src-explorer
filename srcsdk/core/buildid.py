"""
srcsdk.core.buildid — which build this is, assembled from every witness at once.

Not to be confused with `core.identity`, which is content identity for one asset
blob. This module is about *builds*: the thing a user recognizes as
"Burnout 2 (Retail) (PAL) (SLES-52968) (PS2)".

Why it exists
-------------
Identification used to be one function returning one answer, and which answer you
got depended on which route happened to succeed. Two defects were measured:

* **A stronger witness could be replaced by a weaker one.** With the corpus index
  stale, `SLES_529.68` — the PAL Platinum reissue — was displayed as
  *"Prototype August 31 2002 PAL"*, because the exact digest route dropped out and
  a shape fingerprint answered instead. That fingerprint is **measured
  non-unique**: 6 of the 9 shape-identifiable Burnout builds share a shape with
  another build, in two groups of three.
* **The strongest witness was gated behind the weakest parser.** A file's SHA-256
  identifies an Xbox `default.xbe` or a GameCube `main.dol` perfectly, and the
  corpus registry knows its canonical name, catalog number and region — but
  none of it was consulted, because identification ran *after* an ELF loader that
  declines those files. Eight declared builds displayed as `default.xbe`.

So identity is a **ledger**, not a verdict. Every witness adds a claim; a claim
becomes the answer only if it is *strictly stronger* than the one already holding
that field. A later pass can therefore enrich the record and can never degrade
it. Losing claims are kept and reported, because a disagreement between two
witnesses is a finding and hiding it is the one thing this must not do.

Witness strength
----------------
Ordered, strongest first. This is evidence about evidence, so each entry says what
it rests on:

===========  ==========================================================
`content`    the file's own SHA-256 matched a declared build or a
             registry row. Identifies *these bytes*; survives any
             rename, move or reorganization; works on every platform
             because it parses nothing.
`image`      the digest of the **loadable** image matched a declared
             build. As exact as `content` for what it covers, and it
             also survives changes outside the load windows — but it
             exists only for images the ELF loader reads.
`catalog`    a boot serial, disc id, UMD product id or XBE title id.
             Names a *title*, and often a region; four Burnout 2 builds
             share `SLUS-20497`, so it rarely names a build.
`name`       a directory or file name. A claim, not a fact — the
             witness the content-addressed corpus exists to stop
             trusting. Fills gaps only.
`shape`      entry point, loadable size and structural code end.
             **Measured non-unique**; may narrow candidates, may never
             name a build alone.
===========  ==========================================================

Stdlib-only. Nothing here raises at the caller.
"""
import collections
import os
import re
from .counts import counted

#: Witness names, strongest first. The index *is* the strength, so inserting a
#: witness in the middle is a deliberate act rather than an accident of ordering.
WITNESSES = ("content", "image", "catalog", "name", "shape")

#: What each witness is worth, and why. Shown to the user verbatim.
WITNESS_NOTE = {
    "content": "the file's own SHA-256 -- identifies these bytes on any platform",
    "image": "the loadable image digest -- exact, but only for images the ELF "
             "loader reads",
    "catalog": "a catalog identifier the platform states about itself -- names "
               "a title, rarely a build",
    "name": "a directory or file name -- a claim about the build, not evidence "
            "from it",
    "shape": "entry point, loadable size and code end -- measured non-unique, so "
             "it may narrow candidates but never name a build alone",
}

_SERIAL_FILE = re.compile(r"^(S[LC][A-Z]{2})_(\d{3})\.(\d{2})$", re.I)

#: `Title (Type) (Region) (Identifier) (Platform)` — at least two parenthesized
#: fields. Enough to tell a build directory from an intermediate one.
_CANONICAL_SHAPE = re.compile(r"^[^()]+\([^()]+\)\s*\([^()]+\)")


def strength(witness):
    """Lower is stronger. An unknown witness is weaker than every known one."""
    try:
        return WITNESSES.index(witness)
    except ValueError:
        return len(WITNESSES)


Claim = collections.namedtuple("Claim", "field value witness evidence")


def _same(a, b):
    """Do two claims state the same thing?

    Case and surrounding space never carry meaning here: a title profile spells a
    region `pal` and the corpus registry spells it `PAL`, and reporting that as a
    conflict between two content-strength witnesses is noise that buries the
    conflicts that matter.
    """
    return str(a).strip().lower() == str(b).strip().lower()


class BuildIdentity(object):
    """One build's identity: the answers, and every claim behind them.

    `add()` is the only mutator and it is monotonic. Read `answer()` for a value,
    `claim()` for the winning claim including its witness, `rejected()` for what
    lost, and `disagreements()` for where two witnesses differ.
    """

    #: Fields a caller may ask for, in the order a reader should meet them.
    #: Declared so a typo is a visible absence rather than a silent empty string.
    FIELDS = ("title", "title_id", "build", "build_label", "canonical",
              "build_type", "region", "platform", "identifier", "catalog",
              "serial", "component", "host", "directory", "sha256")

    #: Fields that are *lists* rather than answers: several values are all true at
    #: once. `build_candidate` is the case — three builds sharing one shape is not
    #: three witnesses disagreeing, it is one witness naming three builds — and
    #: reporting it as a disagreement made the honest answer look like a fault.
    MULTI = ("build_candidate",)

    def __init__(self):
        self._answers = {}          # field → Claim
        self._claims = []           # every claim, in arrival order
        self.notes = []             # limits and ambiguities, never merged away

    # -- assembly ----------------------------------------------------------
    def add(self, field, value, witness, evidence=""):
        """Record a claim. Returns True if it became the answer.

        A claim weaker than — or merely equal in strength to — the claim already
        holding the field is **kept and not adopted**. Equal strength does not
        overwrite either: two equally strong witnesses that disagree constitute a
        disagreement, and swapping the displayed answer for a coin flip is worse
        than keeping it stable and reporting both.
        """
        if not field or value in (None, ""):
            return False
        c = Claim(field, value, witness, evidence)
        self._claims.append(c)
        have = self._answers.get(field)
        if have is None or strength(witness) < strength(have.witness):
            self._answers[field] = c
            return True
        return False

    def note(self, text):
        if text and text not in self.notes:
            self.notes.append(text)
        return self

    # -- reading -----------------------------------------------------------
    def answer(self, field, default=""):
        c = self._answers.get(field)
        return c.value if c is not None else default

    def claim(self, field):
        return self._answers.get(field)

    def claims(self, field=None):
        if field is None:
            return tuple(self._claims)
        return tuple(c for c in self._claims if c.field == field)

    def rejected(self, field=None):
        """Claims that were recorded but are not the answer."""
        out = []
        for c in self._claims:
            have = self._answers.get(c.field)
            if have is not None and c is not have:
                if field is None or c.field == field:
                    out.append(c)
        return tuple(out)

    def disagreements(self):
        """[(field, winning claim, [claims stating something else])].

        Only genuine conflicts: a rejected claim stating the *same* value is
        corroboration, and corroboration is not a disagreement.
        """
        out = []
        for field in sorted(self._answers):
            if field in self.MULTI:
                continue
            have = self._answers[field]
            others = [c for c in self._claims
                      if c.field == field and not _same(c.value, have.value)]
            if others:
                out.append((field, have, others))
        return out

    def values(self, field):
        """Every distinct value claimed for a field, in arrival order.

        For `MULTI` fields this is the answer; for the rest it is the raw material
        `disagreements()` reasons over.
        """
        out = []
        for c in self._claims:
            if c.field == field and c.value not in out:
                out.append(c.value)
        return tuple(out)

    def corroborated(self, field):
        """Witnesses that independently stated the answer for `field`."""
        have = self._answers.get(field)
        if have is None:
            return ()
        return tuple(sorted(set(c.witness for c in self._claims
                                if c.field == field
                                and _same(c.value, have.value))))

    @property
    def route(self):
        """The witness that named the build, or `unresolved`."""
        for f in ("build", "canonical", "title"):
            c = self._answers.get(f)
            if c is not None:
                return c.witness
        return "unresolved"

    @property
    def named(self):
        """True when some witness named the title or the build."""
        return bool(self.answer("title") or self.answer("canonical"))

    def label(self):
        """One line naming the build as well as the evidence allows.

        A canonical name outranks a bare title, because *"Burnout Legends (Retail)
        (NTSC-U) (ABOE) (DS)"* answers more of the user's question than
        *"Burnout Legends"* does.
        """
        title, build = self.answer("title"), self.answer("build_label")
        if title and build:
            return "%s - %s" % (title, build)
        canon = self.claim("canonical")
        if canon is not None and canon.witness != "name":
            return canon.value
        if title:
            return title
        if canon is not None:
            return canon.value
        return self.answer("directory")

    def rows(self):
        """[(field, value, witness, evidence)], `FIELDS` order then the rest."""
        out = []
        for f in self.FIELDS:
            c = self._answers.get(f)
            if c is not None:
                out.append((f, c.value, c.witness, c.evidence))
        for f in sorted(self._answers):
            if f not in self.FIELDS:
                c = self._answers[f]
                out.append((f, c.value, c.witness, c.evidence))
        return out

    def merge(self, other):
        """Fold another ledger in. Strength decides, exactly as `add` does."""
        if other is None:
            return self
        for c in other.claims():
            self.add(c.field, c.value, c.witness, c.evidence)
        for n in other.notes:
            self.note(n)
        return self

    def __repr__(self):
        return "<BuildIdentity %s via %s, %d claims>" % (
            self.answer("canonical") or self.answer("title") or "unnamed",
            self.route, len(self._claims))


# ---------------------------------------------------------------------------
# building an identity, before anything is parsed
# ---------------------------------------------------------------------------
def of_path(path, sha256=None, program=True):
    """Everything sayable about `path` without opening it as a program.

    Deliberately parser-free. Hashing a file is the strongest witness available
    and needs no format knowledge, so it happens first and it happens for **every**
    platform — which is what makes an Xbox `default.xbe` and a Nintendo DS
    `rom.nds` nameable at all.

    ``program=False`` leaves the program digest out, for a caller that only
    wants the build's name: a retail Xbox 360 executable has to be decrypted
    for it, which takes ten seconds in Python.
    """
    ident = BuildIdentity()
    if not path:
        return ident
    base = os.path.basename(path)
    ident.add("component", base, "name", "the file the user opened")
    folder = os.path.basename(os.path.dirname(path))
    if folder:
        ident.add("directory", folder, "name", "the directory the file sits in")
        # **Only a folder that is shaped like a canonical build name competes for
        # `canonical`.** A build's executable may sit any number of levels down --
        # `BURNOUT2/BURNOUT2.ELF`, `PSP_GAME/SYSDIR/EBOOT.BIN`, `root/ftc/rom.nds`
        # -- and claiming `BURNOUT2` as a canonical name produced a reported
        # "disagreement" between the real name and an intermediate directory.
        if _CANONICAL_SHAPE.match(folder):
            ident.add("canonical", folder, "name",
                      "the directory name, which is a claim and not evidence "
                      "from the build")

    from . import corpus
    m = _SERIAL_FILE.match(base)
    if m:
        serial = "%s-%s%s" % (m.group(1).upper(), m.group(2), m.group(3))
        ident.add("serial", base, "catalog",
                  "the boot executable is named for its catalog serial")
        ident.add("catalog", serial, "catalog",
                  "the boot executable is named for its catalog serial (%s)"
                  % base)
        region, terr = corpus.region_of_serial(base)
        if region:
            # One formatter, shared with `tools.corpusreg`, `tools.reconcile`
            # and `core.discfs`. This said "SCEK (Korea)" for ANY territory,
            # and `corpus.SERIAL_TERRITORY` also holds five Asian prefixes.
            ident.add("region", canonical_region(terr or region),
                      "catalog", corpus.serial_region_evidence(base))

    if sha256 is None:
        try:
            sha256 = corpus.sha256_of(path)
        except OSError:
            sha256 = ""
    if sha256:
        ident.add("sha256", sha256, "content", "measured from the file")
        _from_profiles(ident, sha256)
        _from_registry(ident, sha256)
        profile_build_type(ident, sha256)
    if program:
        _add_program(ident, path)
    return ident



def of_recorded_carrier(root):
    """Identify a recorded DS boot carrier from its current full bytes.

    Extracted DS trees have no standalone boot executable. The accession's
    single boot component locates a possible ROM; its names/identity fields
    never supply identity. Require a contained regular file, exact recorded
    size/hash, and a content-strength registry identity. No recursive search,
    whole-tree integrity assertion, caller-supplied digest, or persistent cache.
    """
    import hashlib
    import json
    import stat
    from . import corpus, decodecontrol
    empty=BuildIdentity()
    try:
        root=os.path.realpath(os.fspath(root))
        record=corpus.meta_path(root,'ACCESSION.json')
        with open(record,'rb') as fh:
            raw=fh.read(1024*1024+1)
        if len(raw)>1024*1024:
            return empty
        doc=json.loads(raw)
        components=doc.get('components',[])
        if not isinstance(components,list) or len(components)>128:
            return empty
        boots=[c for c in components if isinstance(c,dict) and c.get('role')=='boot']
        if len(boots)!=1:
            return empty
        component=boots[0];relative=component.get('path','')
        expected=component.get('sha256','');size=component.get('size')
        if (not isinstance(relative,str) or not relative.lower().endswith('.nds')
                or not isinstance(expected,str) or not re.fullmatch('[0-9a-fA-F]{64}',expected)
                or type(size) is not int or not 512<=size<=512*1024*1024):
            return empty
        relative=relative.replace('\\','/')
        if os.path.isabs(relative) or any(p in ('','..') for p in relative.split('/')):
            return empty
        path=os.path.realpath(os.path.join(root,*relative.split('/')))
        if os.path.normcase(os.path.commonpath((root,path)))!=os.path.normcase(root):
            return empty
        digest=hashlib.sha256()
        with open(path,'rb') as fh:
            before=os.fstat(fh.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size!=size:
                return empty
            remaining=size
            while remaining:
                decodecontrol.poll()
                block=fh.read(min(1024*1024,remaining))
                if not block:
                    return empty
                digest.update(block);remaining-=len(block)
            if fh.read(1) or os.fstat(fh.fileno()).st_mtime_ns!=before.st_mtime_ns:
                return empty
        measured=digest.hexdigest()
        if measured!=expected.lower():
            return empty
        ident=of_path(path,sha256=measured)
        canonical=ident.claim('canonical')
        if ident.answer('platform').lower()!='ds' or canonical is None or canonical.witness!='content':
            return empty
        ident.note('Extracted-folder identity from the current recorded DS carrier hash; extracted asset integrity is checked separately.')
        return ident
    except (OSError,ValueError,TypeError,AttributeError):
        return empty

def _add_program(ident, path):
    """The program digest, when a container reader can produce one.

    **Deliberately after the hash and deliberately silent on failure.** This is
    the one claim here that needs a parser, so it may never gate anything above
    it — an encrypted PSP `EBOOT.BIN` and a DS ROM simply do not answer, which
    is the honest result and not an error. It is filed under the `image`
    witness because that is what it is: the loadable image, digested.
    """
    from . import program as _program
    prog = _program.of_path(path)
    if not prog.measured:
        return
    ident.add("program", prog.digest, "image",
              "sha256 of %s, %d loadable bytes, with the "
              "container's signature, certificate and header stamps excluded"
              % (counted(prog.windows, "addressed window"), prog.loadable))
    if prog.configuration:
        ident.add("configuration", prog.configuration, "image",
                  "the build-system path the artifact states for itself: %s"
                  % prog.declared_path)


def _from_profiles(ident, sha256):
    """A declared build whose title profile states this SHA-256."""
    from . import title as _title
    for tid in _title.available():
        try:
            prof = _title.load(tid)
        except Exception:                                    # noqa: BLE001
            continue
        for b in prof.builds.values():
            if b.sha256 and b.sha256.lower() == sha256.lower():
                ev = ("the title profile declares this SHA-256 for build %s"
                      % b.id)
                ident.add("title", prof.name, "content", ev)
                ident.add("title_id", prof.id, "content", ev)
                ident.add("build", b.id, "content", ev)
                ident.add("build_label", b.label, "content", ev)
                if b.platform:
                    ident.add("platform", b.platform, "content", ev)
                if b.region:
                    ident.add("region", canonical_region(b.region), "content",
                              ev)
                return True
    return False


def declared_build_type(label):
    """`"Retail"`, `"Prototype"`, `"Demo"` or `""` from a profile build's label.

    Labels are prose ("Retail NTSC-U", "NTSC-U Retail (SLUS-20307)",
    "Prototype August 31 2002 NTSC-U", "Xbox Debug March 28 2003"), so only
    a label that names the class says it; a debug build or an unlabelled one
    answers `""` rather than a guess.
    """
    words = set((label or "").replace("(", " ").replace(")", " ").split())
    if "Prototype" in words:
        return "Prototype"
    if "Demo" in words:
        return "Demo"
    if "Retail" in words and not words & {"Debug", "Release-Debug"}:
        return "Retail"
    return ""


def profile_build_type(ident, sha256):
    """The build type the title profile's label gives this content, **when no
    other witness stated one**.

    The corpus registry is where build types live, and it is absent outside
    a checkout: a packaged Explorer identified the retail NTSC-U Burnout 2
    disc as build SLUS-20497 of no type, so the contract scoped its cars as
    "another retail build or the August 31 2002 prototype", experimental,
    although that route is the one the journeys closed (RC22 Candidate 2,
    V-PRODUCT-JOURNEY-C2). The prototype boots an executable of the same
    name and serial, so the serial cannot decide; the executable's digest
    and the profile's label do.
    """
    if not sha256 or ident.answer("build_type"):
        return False
    from . import title as _title
    for tid in _title.available():
        try:
            prof = _title.load(tid)
        except Exception:                                    # noqa: BLE001
            continue
        for b in prof.builds.values():
            if b.sha256 and b.sha256.lower() == sha256.lower():
                kind = declared_build_type(b.label)
                if not kind:
                    return False
                ident.add("build_type", kind, "content",
                          "the title profile labels build %s %r"
                          % (b.id, b.label))
                return True
    return False


def _from_registry(ident, sha256):
    """The corpus registry's row for this content, if the registry is built.

    The registry is where canonical names, catalog numbers, build types and
    region *evidence* live. Joining on the hash rather than on the directory is
    the point: the row survives a rename, and it lets a build no title profile
    declares still be named.
    """
    from . import registry as _reg
    row = _reg.by_sha256(sha256)
    if row is None:
        return False
    base = "the corpus registry's row for this content, joined on SHA-256"
    for field, key in (("canonical", "canonical"),
                       ("build_type", "build_type"), ("region", "region"),
                       ("platform", "platform"), ("identifier", "identifier"),
                       ("catalog", "catalog"), ("host", "host"),
                       ("component", "component")):
        v = row.get(key)
        if not v:
            continue
        if field == "region":
            v = canonical_region(v)
        detail = (row.get("evidence") or {}).get(key)
        ident.add(field, v, "content",
                  "%s -- %s" % (base, detail) if detail else base)
    # The registry's `title` is the corpus's short name — `Burnout 2` — while a
    # title profile carries the product name, `Burnout 2: Point of Impact`. Both
    # are right, so the shorter one is recorded under its own field and only fills
    # `title` when no profile has. Adding it as a rival `title` claim made every
    # declared build report a disagreement with itself.
    short = row.get("title")
    if short:
        ident.add("corpus_title", short, "content", base)
        if not ident.answer("title"):
            ident.add("title", short, "content", base)
    return True


def canonical_region(text):
    """A region as the convention spells it, whatever case it arrived in.

    Title profiles say `pal`, the registry says `PAL`, an XBE certificate says
    `region-free`. One vocabulary reaches the user.
    """
    from . import corpus
    t = str(text or "").strip()
    if not t:
        return ""
    if t.lower() in ("region-free", "regionfree", "rf"):
        return corpus.REGION_FREE
    for label in corpus.REGIONS:
        if t.lower() == label.lower():
            return label
    return t


def of_image(ident, exe):
    """Enrich `ident` from a loaded executable. Never weakens it.

    Two witnesses live here, and the second is the one that used to do damage:

    * the **loadable image digest**, which is exact;
    * the **shape fingerprint**, which is not. It is admitted only where it
      singles out exactly one declared build. Where it matches several, the
      candidates are recorded and *no build is named* — previously the first of
      three equally shaped builds was silently adopted as the answer.
    """
    if ident is None:
        ident = BuildIdentity()
    if exe is None:
        return ident
    from . import title as _title

    digest = getattr(exe, "image_sha1", "")
    exact = False
    if digest:
        for tid, bid in _title.digest_index().get(digest, ()):
            try:
                prof = _title.load(tid)
            except Exception:                                # noqa: BLE001
                continue
            b = prof.build(bid)
            ev = ("the loadable image digest matches the declared build "
                  "(sha1 %s)" % digest[:12])
            ident.add("title", prof.name, "image", ev)
            ident.add("title_id", prof.id, "image", ev)
            ident.add("build", bid, "image", ev)
            if b is not None:
                ident.add("build_label", b.label, "image", ev)
                if b.platform:
                    ident.add("platform", b.platform, "image", ev)
                if b.region:
                    ident.add("region", canonical_region(b.region), "image", ev)
            exact = True

    fp = _title.fingerprint(exe)
    if fp is None:
        return ident
    shaped = tuple(_title.shape_index().get(fp, ()))
    if not shaped:
        return ident
    if exact or ident.answer("build"):
        # Something stronger already answered. A shape that agrees adds nothing;
        # a shape that points elsewhere is a fact about the corpus worth keeping.
        for tid, bid in shaped:
            if bid != ident.answer("build"):
                ident.add("build_candidate", "%s/%s" % (tid, bid), "shape",
                          "shares this image's entry, loadable size and code "
                          "end")
        return ident
    if len(shaped) > 1:
        ident.note(
            "This image's shape -- entry 0x%08X, %s loadable bytes, code end "
            "0x%08X -- is shared by %d declared builds (%s), so the shape "
            "cannot name one. Nothing was guessed: the build is reported as "
            "unidentified rather than as the first candidate."
            % (fp[0], "{:,}".format(fp[1]), fp[2], len(shaped),
               ", ".join("%s/%s" % p for p in shaped)))
        for tid, bid in shaped:
            ident.add("build_candidate", "%s/%s" % (tid, bid), "shape",
                      "one of %d declared builds with this shape" % len(shaped))
        return ident
    tid, bid = shaped[0]
    try:
        prof = _title.load(tid)
    except Exception:                                        # noqa: BLE001
        return ident
    b = prof.build(bid)
    ev = ("entry 0x%08X, %s loadable bytes and code end 0x%08X match this "
          "declared build and no other"
          % (fp[0], "{:,}".format(fp[1]), fp[2]))
    ident.add("title", prof.name, "shape", ev)
    ident.add("title_id", prof.id, "shape", ev)
    ident.add("build", bid, "shape", ev)
    if b is not None:
        ident.add("build_label", b.label, "shape", ev)
    return ident


# ---------------------------------------------------------------------------
# a resolved identity as a portable value
# ---------------------------------------------------------------------------
#: The distinguishing key, and it is **measured rather than chosen**. Over the
#: 106 builds the corpus registry holds:
#:
#:     title                                    6 keys, 106 builds collide
#:     title + platform                        15 keys, 106 collide
#:     title + platform + region               62 keys,  62 collide
#:     title + platform + region + identifier 106 keys,   0 collide
#:
#: So this is the *minimum* tuple that separates every held build, and adding
#: `build_type` to it changes nothing (still 106). Two shorter tuples that look
#: sufficient are not: **9 identifiers name more than one build** — `EA-091` is
#: three Burnout 3 Xbox builds and `AC-025` is two Burnout 2 Xbox builds — so
#: an identifier is not a build, which is the same finding `WITNESS_NOTE`
#: already records for `catalog`.
#:
#: **0 collisions over 106 is a statement about the corpus, not a guarantee.**
#: `sha256` is the only field that is exact by construction, which is why
#: `BuildRef.compare` lets it overrule the key in both directions.
KEY_FIELDS = ("title", "platform", "region", "identifier")

#: Carried because a reader needs them, never consulted to tell builds apart.
#: `build` and `title_id` exist only where a **title profile** declares the
#: build — Burnout 2 has one and Burnout 3 does not — so requiring them would
#: make identity unavailable for exactly the cross-title case it exists for.
DESCRIPTIVE_FIELDS = ("build_type", "build", "title_id", "canonical",
                      "build_label")

#: Every field a `BuildRef` serializes. `program` was added 2026-08-19 and is
#: **derived from the bytes, never declared**: `core.program.digest`, the
#: loadable content at its virtual addresses with the container's signature,
#: certificate and header stamps excluded. A ref that does not carry one
#: compares exactly as it did before the field existed.
REF_FIELDS = KEY_FIELDS + DESCRIPTIVE_FIELDS + ("sha256", "release", "program")

# -- what a comparison of two identities can conclude -----------------------
SAME_BUILD = "SAME_BUILD"
#: Same build, and the two are known to carry **different resource sets**.
#: `core.release` measures this and it is real: Burnout Revenge build
#: `d9b097196acd` is on eleven carriers whose `TRACKS/TLIST.BIN` — the track
#: list — differs. One executable, two releases. An asset authored against one
#: may name a track the other does not have, so this is *not* `SAME_BUILD`.
SAME_BUILD_DIFFERENT_RELEASE = "SAME_BUILD_DIFFERENT_RELEASE"
#: The two artifacts are **different files carrying the same program** — every
#: loadable byte at every virtual address is identical and the difference is
#: entirely container-identity material: a digital signature, a certificate, a
#: header timestamp, an obfuscated entry key.
#:
#: Measured over this corpus on 2026-08-19, four pairs of *registered corpus
#: builds* are in exactly this relation, each pair sharing its XBE header link
#: timestamp to the second:
#:
#:     Burnout 1 (Prototype) (NTSC-U) (2002-03-21)  Burnout 1 (Retail) (NTSC-U) (AC-006)
#:     Burnout 3 (Demo) (NTSC-U) (2004-11-03)       Burnout 3 (Demo) (NTSC-U) (2004-11-16)
#:     Burnout 3 (Retail) (Asia) (EA-091)           Burnout 3 (Retail) (NTSC-U) (EA-091)
#:     Burnout Revenge (Retail) (Asia) (EA-118)     Burnout Revenge (Retail) (NTSC-U) (EA-118)
#:
#: Before this verdict existed `compare()` answered `DIFFERENT_BUILD` for all
#: four, which is exactly true of the artifacts and exactly wrong about the
#: software. **It is not `SAME_BUILD`** either: the artifacts differ, they are
#: separate accessions of separate discs, and one of each pair will not boot on
#: the other's console because the certificate carries the region. A caller
#: asking about *compatibility* treats it as `SAME_BUILD` — the addresses are
#: identical — and a caller asking about *identity* must not.
SAME_BUILD_DIFFERENT_ARTIFACT = "SAME_BUILD_DIFFERENT_ARTIFACT"
DIFFERENT_BUILD = "DIFFERENT_BUILD"
#: One side could not say enough to be compared. **Never collapse this into
#: `DIFFERENT_BUILD`**: *"these are not the same"* and *"I cannot tell"* send a
#: caller to two different places, and the second is the one a default would
#: silently paper over.
INDETERMINATE = "INDETERMINATE"

COMPARISONS = (SAME_BUILD, SAME_BUILD_DIFFERENT_RELEASE,
               SAME_BUILD_DIFFERENT_ARTIFACT, DIFFERENT_BUILD,
               INDETERMINATE)

#: Verdicts that mean *the same compiled program*. A caller deciding whether an
#: asset authored against one build runs against another asks for membership of
#: this set, never for equality with `SAME_BUILD`, because the artifact axis and
#: the release axis are independent and both can be non-trivial at once.
SAME_PROGRAM_VERDICTS = (SAME_BUILD, SAME_BUILD_DIFFERENT_ARTIFACT)


class BuildRef(object):
    """A resolved build identity, as a value that travels.

    **This is not a second identity mechanism and must not become one.**
    `BuildIdentity` is the *ledger*: mutable, claim-based, built by inspecting
    an artifact, and it holds the witnesses and the disagreements. A ledger
    cannot be written into a manifest and cannot be compared for equality --
    two ledgers assembled from different evidence about one build are different
    objects, and `add()` is monotonic precisely so a later pass can enrich one.
    `BuildRef` is what a resolved ledger *reduces to*: immutable, serializable,
    comparable. `from_identity` is the only bridge, so the ledger stays the
    authority on what the answer is and this stays the authority on how the
    answer is carried.

    A ref may be **partial**. That is deliberate and it is not a defect: the
    corpus holds builds no title profile declares, and refusing to represent
    them would make identity unavailable for exactly the cross-title work it
    exists to serve. `complete` says whether the key is whole; the
    compatibility gate is what turns an incomplete ref into a refusal, rather
    than this class turning it into a guess.
    """

    __slots__ = REF_FIELDS

    def __init__(self, title="", platform="", region="", identifier="",
                 build_type="", build="", title_id="", canonical="",
                 build_label="", sha256="", release="", program=""):
        self.title = (title or "").strip()
        self.platform = (platform or "").strip()
        self.region = canonical_region(region or "")
        self.identifier = (identifier or "").strip()
        self.build_type = (build_type or "").strip()
        self.build = (build or "").strip()
        self.title_id = (title_id or "").strip()
        self.canonical = (canonical or "").strip()
        self.build_label = (build_label or "").strip()
        self.sha256 = (sha256 or "").strip().lower()
        #: An optional resource-set discriminator for the one-build-two-releases
        #: case. Free-form because `core.release` names releases by carrier and
        #: this module must not restate that vocabulary.
        self.release = (release or "").strip()
        #: The program digest, when the container could be read. Derived, and
        #: **`""` means unmeasured** — `compare()` reaches the artifact verdict
        #: only when *both* sides carry one, so a ref without it behaves exactly
        #: as it did before the field existed.
        self.program = (program or "").strip().lower()

    # -- construction ------------------------------------------------------
    @classmethod
    def from_identity(cls, ident, release=""):
        """The only bridge from the evidence ledger. Never guesses a field."""
        if ident is None:
            return cls()
        get = ident.answer
        return cls(title=get("title") or get("corpus_title"),
                   platform=get("platform"), region=get("region"),
                   identifier=get("identifier") or get("catalog"),
                   build_type=get("build_type"), build=get("build"),
                   title_id=get("title_id"), canonical=get("canonical"),
                   build_label=get("build_label"), sha256=get("sha256"),
                   release=release, program=get("program"))

    @classmethod
    def from_dict(cls, doc):
        """Read a ref back out of a manifest. `None` for a missing block.

        A non-dict is `None` rather than an exception: an unreadable identity
        must reach the gate as *absent* so it is refused there with a sentence,
        not raise out of the middle of opening somebody's bundle.
        """
        if not isinstance(doc, dict):
            return None
        return cls(**dict((f, doc.get(f, "")) for f in REF_FIELDS))

    def to_dict(self):
        """Only the fields that were answered — an empty string is not a fact."""
        return dict((f, getattr(self, f)) for f in REF_FIELDS
                    if getattr(self, f))

    # -- reading -----------------------------------------------------------
    @property
    def key(self):
        return tuple(getattr(self, f).lower() for f in KEY_FIELDS)

    @property
    def complete(self):
        """Every key field answered. Descriptive fields are not required."""
        return all(getattr(self, f) for f in KEY_FIELDS)

    @property
    def missing(self):
        return tuple(f for f in KEY_FIELDS if not getattr(self, f))

    @property
    def empty(self):
        return not any(getattr(self, f) for f in REF_FIELDS)

    def describe(self):
        """One line for a human. Says what is *known*, never fills a gap."""
        if self.empty:
            return "unidentified build"
        parts = [p for p in (self.title, self.platform.upper(), self.region,
                             self.identifier, self.build_type) if p]
        line = " - ".join(parts) if parts else (self.canonical or "unnamed")
        if self.release:
            line += " [release %s]" % self.release
        if not self.complete:
            line += "  (incomplete: no %s)" % ", ".join(self.missing)
        return line

    def compare(self, other):
        """`(verdict, why)` against another ref. One of `COMPARISONS`.

        **The digest overrules the key in both directions**, because it is the
        only field exact by construction. Two refs whose keys agree and whose
        digests differ are different builds — that is the shape of the
        *"prototype and retail share a serial"* case, and trusting the key
        there is how a wrong build gets called native.
        """
        if other is None:
            return INDETERMINATE, "there is no identity to compare against"
        if self.empty or other.empty:
            return INDETERMINATE, "one side carries no build identity at all"
        if self.sha256 and other.sha256:
            if self.sha256 != other.sha256:
                # **A file difference is not automatically a software
                # difference.** Where both sides state a program digest, that
                # is the stronger measurement of the two — it is the same
                # bytes at the same addresses with the container's identity
                # material excluded — so it decides, in both directions.
                if self.program and other.program:
                    if self.program == other.program:
                        return self._release_verdict(
                            other,
                            "the files differ (%s vs %s) and every loadable "
                            "byte at every virtual address is identical (%s): "
                            "the difference is container-identity material "
                            "only" % (self.sha256[:12], other.sha256[:12],
                                      self.program[:12]),
                            artifact_differs=True)
                    return DIFFERENT_BUILD, (
                        "the loadable content differs (%s vs %s), measured "
                        "with the signature and certificate excluded"
                        % (self.program[:12], other.program[:12]))
                return DIFFERENT_BUILD, (
                    "the boot executables differ (%s vs %s), which is exact "
                    "regardless of what the descriptive fields say"
                    % (self.sha256[:12], other.sha256[:12]))
            return self._release_verdict(
                other, "the boot executable digests are identical (%s)"
                       % self.sha256[:12])
        if not (self.complete and other.complete):
            side = self if not self.complete else other
            return INDETERMINATE, (
                "no digest on both sides and the key is incomplete -- %s has "
                "no %s, so these cannot be told apart"
                % (side.describe(), ", ".join(side.missing)))
        if self.key != other.key:
            differ = [f for f in KEY_FIELDS
                      if getattr(self, f).lower() != getattr(other, f).lower()]
            return DIFFERENT_BUILD, ("%s differ: %s vs %s"
                                     % (", ".join(differ), self.describe(),
                                        other.describe()))
        return self._release_verdict(
            other, "title, platform, region and identifier all agree, which "
                   "is measured unique over the 106 builds held")

    def _release_verdict(self, other, why, artifact_differs=False):
        """The release axis, then the artifact axis. **Release wins.**

        Both are refinements of *same build*, and they are independent: two
        artifacts of one program can also ship different resource sets. The
        release difference is reported because it is the one that can make an
        asset name a track the other side does not have — a stricter statement
        than *the files differ* — and the artifact difference is then carried
        in the sentence rather than lost.
        """
        if self.release and other.release and self.release != other.release:
            return SAME_BUILD_DIFFERENT_RELEASE, (
                "%s, but the resource sets differ (%s vs %s) -- one build can "
                "ship two releases and an asset may name what the other does "
                "not have" % (why, self.release, other.release))
        if artifact_differs:
            return SAME_BUILD_DIFFERENT_ARTIFACT, why
        return SAME_BUILD, why

    # -- value semantics ---------------------------------------------------
    def __eq__(self, other):
        """Same **program**, not same file.

        `SAME_BUILD_DIFFERENT_ARTIFACT` is admitted because every consumer of
        `==` here is asking a compatibility question — may an asset authored
        against one be used with the other — and two artifacts of one program
        have identical code and data at identical addresses. A consumer asking
        an *identity* question calls `compare()` and reads the verdict, which
        is why the two are kept distinguishable.
        """
        if not isinstance(other, BuildRef):
            return NotImplemented
        return self.compare(other)[0] in SAME_PROGRAM_VERDICTS

    def __ne__(self, other):
        r = self.__eq__(other)
        return r if r is NotImplemented else not r

    def __hash__(self):
        return hash((self.key, self.sha256, self.release))

    def __repr__(self):
        return "<BuildRef %s>" % self.describe()


def ref_of_path(path, sha256=None, release=""):
    """Resolve a path straight to a `BuildRef`. Convenience, not a second route."""
    return BuildRef.from_identity(of_path(path, sha256=sha256),
                                  release=release)


def ref_of_folder(root):
    """The `BuildRef` of an extracted game folder, or None without a boot file.

    `title.boot_file` answers with a GameCube disc's header, which every
    pressing shares; the registry anchors those builds on the program beside
    it, as `discfs.BOOT_FILES` does for an image. An Xbox 360 executable is
    named without its program digest (see `of_path`).

    A demo disc declares its menu, not the game, so a boot file that names no
    title gives way to a program the registry knows, beside it or one folder
    down (`discfs._boot_digest` asks an image the same).
    """
    from . import corpus, registry, title
    boot = title.boot_file(root)
    if not boot:
        return None
    if os.path.basename(boot).lower() == "boot.bin":
        dol = os.path.join(os.path.dirname(boot), "main.dol")
        boot = dol if os.path.isfile(dol) else boot
    ref = BuildRef.from_identity(
        of_path(boot, program=not boot.lower().endswith(".xex")))
    if ref.title:
        return ref
    try:
        folders = [root] + [e.path for e in os.scandir(root) if e.is_dir()]
        for path in (e.path for folder in folders for e in os.scandir(folder)
                     if e.name.lower().endswith(title.BOOT_SUFFIXES)):
            digest = corpus.sha256_of(path)
            if registry.by_sha256(digest):
                return BuildRef.from_identity(
                    of_path(path, sha256=digest, program=False))
    except OSError:
        pass
    return ref


def ref_for_canonical(canonical, **declared):
    """The `BuildRef` for a corpus-canonical build name.

    **The registry owns the digest and this does not copy it.** A caller that
    needs to name a specific build — a migration declaring its two ends, a
    test, a document — states the *key* it knows (`title`, `platform`,
    `region`, `identifier`), which is public and stable, and this fills in
    everything the corpus can add on top: the SHA-256 anchor, the build type,
    the title-profile build id.

    **A missing registry degrades the ref, it does not fail.** The SDK runs
    against no corpus at all, and a migration that could not name its own ends
    without one would make identity a corpus feature rather than a model one.
    What is lost is the digest, so the comparison falls back to the four-field
    key — which is measured unique over the 106 builds held, and is the
    weaker of the two answers rather than a guessed one.

    Anything passed in `declared` is **authoritative over the registry**: the
    caller stating a fact is closer to the claim than a lookup by name is, and
    it is what lets a ref be built for a build the corpus does not hold.
    """
    ident = BuildIdentity()
    row = None
    if canonical:
        try:
            from . import registry as _reg
            row = _reg.by_canonical(canonical)
        except Exception:                                    # noqa: BLE001
            row = None
    if row:
        ev = "the corpus registry's row for %s" % canonical
        for field in ("title", "platform", "region", "identifier", "catalog",
                      "build_type", "canonical", "sha256"):
            v = row.get(field)
            if v:
                ident.add(field, v, "content", ev)
    ref = BuildRef.from_identity(ident)
    if canonical and not ref.canonical:
        ref.canonical = canonical
    for field, value in declared.items():
        if field in REF_FIELDS and value:
            setattr(ref, field, value if field != "region"
                    else canonical_region(value))
    return ref


def ref_for_asset(path):
    """The `BuildRef` for the build an **asset file** belongs to, or an empty ref.

    An exporter holds the path of the file it is projecting — `.../Burnout 2
    (Retail) (NTSC-U) (SLUS-20497) (PS2)/Assets/TRACKS/FORWARD/APTS/APTS.PSW`
    -- and that is enough, because `core.title.build_root_of` already answers
    *"which build directory does this sit in?"*. This is the join between an
    asset and its build identity, and it is the only one: an exporter must
    never assemble a ref field by field, or the rule about what identifies a
    build would have as many copies as there are exporters.

    **Returns an empty ref rather than raising or guessing.** A file outside
    the corpus has no build identity that anything here can honestly state,
    and an empty ref is what the compatibility gate turns into an explicit
    refusal. Fabricating a plausible identity for an unknown file is the exact
    failure this layer removes.
    """
    if not path:
        return BuildRef()
    try:
        from . import title as _title
        root = _title.build_root_of(path)
    except Exception:                                        # noqa: BLE001
        root = ""
    if not root:
        return BuildRef()
    return ref_for_canonical(os.path.basename(os.path.normpath(root)))
