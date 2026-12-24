"""
srcsdk.core.carrier — a build is not a disc, and a disc is not a build.

The corpus has always stored one directory per *acquisition*, which quietly
made the carrier the identity. That is wrong in both directions and the corpus
proves it in both directions:

* **One build, many carriers.** `Burnout Revenge (Demo) (PAL) (2005-07-02)
  (Xbox)` and `Burnout Revenge (Demo) (PAL) (EA-129) (Xbox)` hold the *same
  `default.xbe`, byte for byte*. So do `Burnout Revenge (Demo) (NTSC-U)
  (2005-06-09)` and `(RF) (2005-06-09)`. Two directories, two catalog
  numbers, one build.
* **One carrier, many builds.** `Burnout 2 (Prototype) (RF) (2003-03-28)
  (Xbox)` is a single disc holding **seven** distinct Xbox executables --
  `default.xbe`, `b2_dxbox.xbe`, `b2_rdxbox.xbe`, `b2_xbox.xbe` and three
  `b2_release_test*.xbe`. Naming that directory after one date names one of
  seven builds and hides six.

So this module holds two kinds of thing and the relation between them.

    Build     what a compiler and linker produced. Keyed by the SHA-256 of the
              executable, because that is the only key that survives a rename,
              a re-dump, a different disc and a different continent.
    Carrier   how a build reached a person. A magazine coverdisc, a kiosk
              disc, a press disc, a promotional disc, a standalone demo disc,
              or a retail game that embeds someone else's demo.
    Appearance
              "this build was distributed on that carrier", plus whether we
              hold it and how sure we are.

Rules this module enforces, each written after a measured failure
-----------------------------------------------------------------
* **Identity is the executable hash.** `Build.key` is `sha256`. Nothing here
  accepts a path as an identity, and `of_path()` hashes before it looks at
  anything else — the same discipline `core.buildid` applies, for the same
  reason.
* **A carrier name is never abbreviated.** `OPS2M Demo 26` is not a name, it
  is a note somebody left themselves; `Official PlayStation 2 Magazine Demo 26
  (Europe, Australia)` is a name. `Carrier` refuses a name shorter than
  `MIN_NAME` characters, and refuses the known abbreviations outright, because
  the corpus already contains a `DISC_MANIFEST.json` whose `also_carried_by`
  list is entirely abbreviations and cannot be searched against any external
  catalog.
* **A catalog number is metadata, never a name.** It lives in a field.
* **An acquisition status must be one of `ACQUISITION`.** "Probably have it"
  is not a status, and a free-text status cannot be counted.
* **Nothing is deduplicated silently.** Two carriers that look like one disc
  are two carriers until an equality is *stated*, with its evidence, in
  `Carrier.duplicate_of`.

Stdlib-only. The data lives in `Reversing/Documentation/demo_provenance.json`;
this module reads it and never writes it (`tools.provenance` writes).
"""
import collections
import io
import json
import os

__all__ = ["Build", "Carrier", "Appearance", "Provenance", "load",
           "CARRIER_KINDS", "ACQUISITION", "CONFIDENCE",
           "EXTERNAL_VERIFICATION", "IDENTICAL_BYTES_IS_NOT_ONE_RELEASE",
           "CONTENT_RELATION", "EQUIVALENT_RELATIONS"]

DATA = "demo_provenance.json"

#: How a build reached a person. Closed, because an open vocabulary is how
#: "magazine" and "coverdisc" end up as two kinds of the same thing.
CARRIER_KINDS = (
    "magazine",          # a disc attached to a periodical
    "standalone-demo",   # a demo disc distributed on its own
    "compilation",       # a publisher's multi-game demo compilation
    "kiosk",             # in-store demo unit media
    "press",             # review / preview media sent to press
    "promotional",       # giveaway, event, bundle, pre-order
    "retail-embedded",   # a full retail game that carries someone's demo
    "digital",           # downloaded: Xbox Live, PlayStation Store
    "developer",         # devkit / internal media, not distributed
    "unknown",
)

#: Acquisition planning states. The point of this axis is to answer
#: "which physical discs still matter?", so every state is actionable.
#:
#: **Widened 2026-08-06.** The first version had one state, `unknown`, doing
#: the work of three different situations, and the difference between them is
#: exactly what decides whether a disc is worth hunting: *we looked at the disc
#: and saw the component* is not *a book says it exists* is not *nobody has
#: finished searching*. `observed-unverified` in particular was being reported
#: as `needs-manual-verification`, which reads as a tooling problem when it is
#: a research one.
ACQUISITION = (
    "owned",                       # held in the corpus, verified from content
    "observed-unverified",         # the image is here and the component was
                                   # seen in it, but nothing was hashed out
    "known-missing",               # exists for certain — usually because the
                                   # component *was* hashed out of an image we
                                   # do not hold — and the corpus lacks it
    "reported-only",               # only a secondary source says so
    "likely-exists",               # strong indirect evidence, uncorroborated
    "search-incomplete",           # the search space is not exhausted
    "needs-manual-verification",   # a source is blocked (captcha/robots/402)
    "unavailable",                 # known to exist and not obtainable
    "not-applicable",              # e.g. a digital release with no disc
    "unknown",                     # nobody has looked
)

#: Whether an outside preservation project has confirmed a dump the corpus
#: holds. **This is not an acquisition state and must never be read as one.**
#:
#: Added 2026-08-19, because this project physically acquired and
#: dumped by hand the Japanese `EA:SY! 1980` reprints of Burnout Revenge
#: (`SLPM-55004`) and Burnout Dominator (`SLPM-55036`) while their Redump
#: submissions were still pending — and every document in this project was
#: describing them as *missing*, because the only vocabulary available conflated
#: *we do not have it* with *nobody else has confirmed it*. A Redump submission
#: is **external corroboration**, not the source of truth for whether a disc was
#: acquired and accurately dumped.
EXTERNAL_VERIFICATION = (
    "confirmed",        # an authoritative project lists this exact dump
    "pending",          # submitted, awaiting confirmation
    "not-submitted",    # held and never submitted
    "not-applicable",   # nothing to submit: a component, not a disc
    "unknown",          # nobody has looked
)

#: Byte identity between two images is **recorded, never merged on**, and this
#: constant exists so the rule has a name a report can cite.
#:
#: The `EA:SY! 1980` reprints dump byte-for-byte identical to the original
#: Japanese pressings — SHA-1 `95817fb3…` and `43175fa2…`, measured twice on
#: 2026-08-18 — which is a fact about EA reusing a master and says nothing
#: about the two SKUs being one release. Keep these apart at all times:
#:
#:     PHYSICAL RELEASE != DISC IMAGE IDENTITY != BUILD IDENTITY != BYTE IDENTITY
#:
#: A deduplication pass that collapses two records because their hashes match
#: destroys the first of those four and cannot restore it.
IDENTICAL_BYTES_IS_NOT_ONE_RELEASE = (
    "two independently acquired discs may legitimately resolve to identical "
    "bytes; record the identity and keep both acquisitions")

#: **How this carrier's copy relates to the build's reference copy** — the axis
#: that was missing when a digital edition arrived.
#:
#: Added 2026-08-19. `Appearance` could already say *"this build is on that
#: carrier"* and could not say *how equal* the two are, so a PlayStation Store
#: package and a pressed UMD carrying one program had to be recorded either as
#: one thing (losing the carrier) or as two builds (losing the identity). Both
#: are wrong and this project has already made the second mistake once, when
#: one Xbox image signed twice for two coverdiscs was accessioned as two builds.
#:
#: The ladder runs from *nothing differs* to *the content differs*, and the
#: middle rungs are where a digital edition normally lands: the game is the same
#: program and the wrapper around it is not.
#:
#: `unmeasured` is the default and is **not** a polite `byte-identical`. A
#: relation nobody has measured compares equal to everything by accident, which
#: is the same failure `core.release.Release.complete` exists to prevent.
CONTENT_RELATION = (
    "byte-identical",     # every content byte matches; only the carrier differs
    "container-only",     # the same content, a different container format
    "metadata-only",      # content identical; only carrier metadata differs
    "layout-only",        # the same files, a different filesystem layout/LBAs
    "version-differs",    # a different revision of the same release
    "region-differs",     # the same build, a different territory's packaging
    "content-differs",    # measured differences inside the content itself
    "unmeasured",         # nobody has compared them
)

#: Relations that mean *the same build reached a person two ways*. A report may
#: collapse these into one row **for display**; nothing may collapse the records.
EQUIVALENT_RELATIONS = ("byte-identical", "container-only", "metadata-only",
                        "layout-only")

#: Acquisition states that mean the corpus does *not* hold this appearance and
#: acquiring it would change something.
MISSING_STATES = ("observed-unverified", "known-missing", "reported-only",
                  "likely-exists", "search-incomplete",
                  "needs-manual-verification")

#: Rule 6's vocabulary: how thoroughly was this looked for? Kept separate from
#: `ACQUISITION` because *"we searched exhaustively and it does not exist"* and
#: *"we ran one query"* both produce "not held", and only the first is a
#: conclusion.
SEARCH = (
    "exhausted",            # the search space was actually covered
    "not-found",            # searched where it should be; it is not there
    "search-incomplete",    # more places remain to look
    "known-missing",        # confirmed to exist elsewhere
    "impossible-to-verify", # no reachable source could settle it
    "unknown",              # nobody has searched
)

#: How much a missing carrier is worth acquiring. Reasons live in the
#: appearance's `notes`, because a rank with no reason is a preference.
PRIORITY = ("HIGH", "MEDIUM", "LOW", "")

#: Confidence in the *appearance* claim — that this build is on that carrier.
#: Deliberately `core.provenance`'s grades rather than a second scale.
CONFIDENCE = ("OBS", "SUP", "INF", "SPEC", "UNK")

# ---------------------------------------------------------------------------
# Where a fact came from, and what a disagreement with it is worth
# ---------------------------------------------------------------------------
#: Three tiers, and the third one exists to stop the provenance model filling
#: up with conflicts that are not conflicts.
#:
#: `measured`       our own extraction, hashing and analysis. **Authoritative
#:                  for SDK behavior.** Nothing overrides it.
#: `authoritative`  a preservation project whose business is exactly this --
#:                  Redump for carrier identity and disc metadata, Hidden
#:                  Palace for prototype provenance. Supporting evidence; may
#:                  move confidence; a disagreement with one **is** informative
#:                  and is recorded.
#: `community`      a community-maintained catalog, forum post or collector
#:                  list — *demo pals*, and most of what a search turns up.
#:                  **A discovery aid.** It is excellent at pointing to a
#:                  carrier nobody here holds and it is not a competing
#:                  authority once the disc has been opened.
#:
#: The rule that follows: **a disagreement with a community source is not
#: recorded.** If *demo pals* omits a disc we hold, or says a disc carries no
#: Burnout when a complete component has been hashed out of it, that reflects
#: the incompleteness of a one-person catalog and not uncertainty about the
#: build. Record the measurement; move on. Storing it would bury the
#: disagreements that mean something — measurement against an authoritative
#: reference, or two independent measurements — under noise.
SOURCE_TIERS = ("measured", "authoritative", "community")

#: Tier by source id. A source not named here is `community` by default,
#: because assuming the weaker tier is the safe direction to be wrong in.
SOURCE_TIER = {
    "measured": "measured",
    "redump": "authoritative",
    "redump.info": "authoritative",
    "hiddenpalace": "authoritative",
    "demopals": "community",
    "crimson-ceremony": "community",
    "tcrf": "community",
    "mobygames": "community",
    "gamefaqs": "community",
    "wiki": "community",
    "forum": "community",
    "project": "measured",
}

#: Tiers whose disagreement with a measurement is worth keeping.
RECORDS_DISAGREEMENT = ("measured", "authoritative")


def _fold(text):
    """Case, spaces, dots and hyphens carry no meaning in a source name.

    `Hidden Palace`, `hiddenpalace` and `hidden-palace.org` are one source, and
    matching them literally put an authoritative reference in the community
    tier — which is the wrong direction to be wrong in for that particular
    source.
    """
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def tier_of(source):
    """Which tier a source belongs to. Unknown sources are `community`."""
    key = _fold(source)
    if not key:
        return "community"
    for known, tier in SOURCE_TIER.items():
        if _fold(known) == key:
            return tier
    for known, tier in SOURCE_TIER.items():
        if _fold(known) in key:
            return tier
    return "community"


def records_disagreement(source):
    """Should a conflict between this source and a measurement be stored?

    False for community sources. Their omissions are a property of the
    catalog, not evidence about the build, and a provenance model that stores
    them cannot be read for the disagreements that matter.
    """
    return tier_of(source) in RECORDS_DISAGREEMENT

#: How each acquisition state is announced to a person. The wording is the
#: point: "Observed but not verified" tells a user the disc is on their own
#: drive and nobody has opened it, which is an action they can take in a
#: minute; "missing" told them to go shopping.
_STATE_LABEL = {
    "observed-unverified": "Observed but unverified",
    "known-missing": "Missing",
    "reported-only": "Reported in literature only",
    "likely-exists": "Likely to exist",
    "search-incomplete": "Search incomplete",
    "needs-manual-verification": "Needs manual verification",
    "unavailable": "Unavailable",
    "not-applicable": "Not applicable",
    "unknown": "Unknown",
}

#: Abbreviations the project has used in its own notes. Refused as names.
_BANNED_NAMES = ("ops2m", "opsm", "oxm", "ops2", "opm", "jampack vol",
                 "b2 demo", "b3 demo")

MIN_NAME = 8


class ModelError(ValueError):
    """A record that cannot be stored without losing the thing it records."""


def _norm(text):
    return " ".join(str(text or "").split())


class Build(object):
    """One executable, identified by its own bytes.

    Everything else about a build — what game, which platform, when it was
    linked — is an attribute of these bytes, and every attribute names the
    witness that produced it so a later pass can tell a measurement from an
    assumption.
    """

    #: `program` and `configuration` were added 2026-08-19 and are **derived,
    #: never authoritative**. `sha256` remains the key and nothing here reads
    #: either field to decide identity: `program` is `core.program.digest` --
    #: the loadable content at its virtual addresses, with the container's
    #: signature, certificate and header stamps excluded — and it is `""`
    #: wherever no reader can produce one (an encrypted PSP `EBOOT.BIN`, a DS
    #: ROM). `""` means **unmeasured** and may never be compared for equality;
    #: ask `core.program.same_program`, which refuses to equate two blanks.
    __slots__ = ("sha256", "crc32", "md5", "size", "container", "exe_name",
                 "title", "generation", "platform", "region", "build_type",
                 "build_date", "build_precision", "build_evidence",
                 "sign_date", "source_roots", "toolchain", "debug",
                 "canonical", "held_as", "notes", "program", "configuration")

    def __init__(self, sha256, title="", platform="", **kw):
        if not sha256 or len(sha256) != 64:
            raise ModelError("a build is identified by a SHA-256 and %r is "
                             "not one" % (sha256,))
        self.sha256 = sha256.lower()
        self.title = _norm(title)
        self.platform = _norm(platform)
        for name in self.__slots__:
            if name in ("sha256", "title", "platform"):
                continue
            setattr(self, name, kw.get(name, "" if name not in
                                       ("size", "source_roots", "notes",
                                        "held_as")
                                       else (0 if name == "size" else [])))

    @property
    def key(self):
        return self.sha256

    @property
    def short(self):
        return self.sha256[:12]

    def label(self):
        """One line naming this build the way the naming policy names it."""
        bits = [self.title or "Unknown title"]
        if self.build_type:
            bits.append("(%s)" % self.build_type)
        if self.region:
            bits.append("(%s)" % self.region)
        bits.append("(%s)" % (self.build_date or self.short))
        if self.platform:
            bits.append("(%s)" % self.platform)
        return " ".join(bits)

    def to_json(self):
        return {n: getattr(self, n) for n in self.__slots__}

    @classmethod
    def from_json(cls, d):
        d = dict(d)
        return cls(d.pop("sha256"), d.pop("title", ""), d.pop("platform", ""),
                   **d)

    def __repr__(self):
        return "<Build %s %s>" % (self.short, self.label())


class Carrier(object):
    """One way a build reached a person.

    A carrier is *not* identified by its contents: two pressings of one
    magazine disc for two territories are two carriers even when their data is
    identical, because the acquisition question — which physical disc do I
    still need? — is asked of the pressing.
    """

    __slots__ = ("id", "kind", "name", "catalog", "region", "territory",
                 "languages", "mastering_date", "publisher", "medium",
                 "issue", "duplicate_of", "notes", "sources")

    def __init__(self, cid, kind, name, **kw):
        self.id = _norm(cid)
        if not self.id:
            raise ModelError("a carrier needs a stable id")
        self.kind = _norm(kind) or "unknown"
        if self.kind not in CARRIER_KINDS:
            raise ModelError("%r is not a carrier kind; one of %s"
                             % (kind, ", ".join(CARRIER_KINDS)))
        self.name = _norm(name)
        low = self.name.lower()
        if len(self.name) < MIN_NAME:
            raise ModelError("%r is too short to be a carrier name -- write "
                             "the publication out in full" % (name,))
        for bad in _BANNED_NAMES:
            if low.startswith(bad):
                raise ModelError(
                    "%r is an abbreviation, not a name. Carrier names are "
                    "written out in full so they can be searched against an "
                    "external catalogue: 'Official PlayStation 2 Magazine "
                    "Demo 26 (Europe, Australia)', not 'OPS2M Demo 26'."
                    % (name,))
        for n in self.__slots__:
            if n in ("id", "kind", "name"):
                continue
            setattr(self, n, kw.get(n, [] if n in ("languages", "notes",
                                                   "sources") else ""))

    def to_json(self):
        return {n: getattr(self, n) for n in self.__slots__}

    @classmethod
    def from_json(cls, d):
        d = dict(d)
        return cls(d.pop("id"), d.pop("kind", "unknown"), d.pop("name", ""),
                   **d)

    def __repr__(self):
        return "<Carrier %s %s>" % (self.id, self.name)


class Appearance(object):
    """`build` was distributed on `carrier`, and here is our standing on it."""

    __slots__ = ("build", "carrier", "acquisition", "confidence", "evidence",
                 "component_path", "verified_from", "notes", "search",
                 "priority", "release_verdict", "release_note",
                 "content_relation", "relation_evidence")

    def __init__(self, build, carrier, acquisition="unknown",
                 confidence="UNK", **kw):
        self.build = _norm(build)
        self.carrier = _norm(carrier)
        if acquisition not in ACQUISITION:
            raise ModelError("%r is not an acquisition state; one of %s"
                             % (acquisition, ", ".join(ACQUISITION)))
        if confidence not in CONFIDENCE:
            raise ModelError("%r is not a confidence grade; one of %s"
                             % (confidence, ", ".join(CONFIDENCE)))
        search = kw.get("search", "unknown")
        if search not in SEARCH:
            raise ModelError("%r is not a search state; one of %s"
                             % (search, ", ".join(SEARCH)))
        priority = kw.get("priority", "")
        if priority not in PRIORITY:
            raise ModelError("%r is not a priority; one of %s"
                             % (priority, ", ".join(x or "''"
                                                    for x in PRIORITY)))
        self.acquisition = acquisition
        self.confidence = confidence
        self.search = search
        self.priority = priority
        relation = kw.get("content_relation", "unmeasured")
        if relation not in CONTENT_RELATION:
            raise ModelError("%r is not a content relation; one of %s"
                             % (relation, ", ".join(CONTENT_RELATION)))
        # **A relation stronger than "unmeasured" is a measurement and must name
        # one.** Without this an equivalence can be asserted by typing a word,
        # which is exactly how `CONTENT_EQUIVALENT` in `core.publication` was
        # made to require evidence.
        self.relation_evidence = _norm(kw.get("relation_evidence", ""))
        if relation != "unmeasured" and not self.relation_evidence:
            raise ModelError("content_relation %r claims a measurement; state "
                             "what was compared in relation_evidence"
                             % (relation,))
        self.content_relation = relation
        for n in ("evidence", "component_path", "verified_from",
                  "release_verdict", "release_note"):
            setattr(self, n, _norm(kw.get(n, "")))
        self.notes = kw.get("notes", [])

    @property
    def equivalent(self):
        """Is this carrier's copy the same build a reader already has?"""
        return self.content_relation in EQUIVALENT_RELATIONS

    @property
    def owned(self):
        return self.acquisition == "owned"

    @property
    def missing(self):
        return self.acquisition in MISSING_STATES

    def to_json(self):
        return {n: getattr(self, n) for n in self.__slots__}

    @classmethod
    def from_json(cls, d):
        d = dict(d)
        return cls(d.pop("build"), d.pop("carrier"),
                   d.pop("acquisition", "unknown"),
                   d.pop("confidence", "UNK"), **d)

    def __repr__(self):
        return "<Appearance %s on %s [%s]>" % (self.build[:12], self.carrier,
                                               self.acquisition)


class Provenance(object):
    """The whole database, and the queries the Explorer asks of it."""

    def __init__(self, builds=(), carriers=(), appearances=(), meta=None):
        self.builds = {b.sha256: b for b in builds}
        self.carriers = {c.id: c for c in carriers}
        self.appearances = list(appearances)
        self.meta = dict(meta or {})
        # A build's appearances, and a carrier's builds. Built once; the file
        # is generated, so nothing changes underneath us inside one session.
        self._by_build = collections.defaultdict(list)
        self._by_carrier = collections.defaultdict(list)
        for a in self.appearances:
            self._by_build[a.build].append(a)
            self._by_carrier[a.carrier].append(a)

    # -- lookup ------------------------------------------------------------
    def build(self, sha256):
        return self.builds.get((sha256 or "").lower())

    def carrier(self, cid):
        return self.carriers.get(cid)

    def appearances_of(self, sha256):
        return tuple(self._by_build.get((sha256 or "").lower(), ()))

    def builds_on(self, cid):
        return tuple(self._by_carrier.get(cid, ()))

    def carriers_of(self, sha256):
        """[(Carrier, Appearance)] — every known distribution of this build."""
        out = []
        for a in self.appearances_of(sha256):
            c = self.carriers.get(a.carrier)
            if c is not None:
                out.append((c, a))
        out.sort(key=lambda t: (t[1].acquisition != "owned", t[0].name))
        return tuple(out)

    def missing(self, sha256):
        """The carriers of this build that the corpus does not hold."""
        return tuple((c, a) for c, a in self.carriers_of(sha256) if a.missing)

    def owned(self, sha256):
        return tuple((c, a) for c, a in self.carriers_of(sha256) if a.owned)

    # -- the sentence the Explorer prints ----------------------------------
    def acquisition_report(self, sha256):
        """The lines `Rule 11` asks for, or [] when the build is unknown here.

        Deliberately says *known* carriers rather than *all* carriers: the
        database is a record of research, and a build with one known carrier
        may simply be one nobody has researched.
        """
        b = self.build(sha256)
        if b is None:
            return []
        known = self.carriers_of(sha256)
        if not known:
            return ["No carrier is recorded for this executable. That is a "
                    "gap in the research, not evidence that it was never "
                    "distributed."]
        have = [c for c, a in known if a.owned]
        lines = ["This executable is known from %d carrier%s."
                 % (len(known), "" if len(known) == 1 else "s"),
                 "You currently own %d." % len(have)]
        # **One bucket per state, not one bucket called Missing.** "the image
        # is here and nobody hashed the component out of it" and "a book says
        # it exists" are both "missing" and only one of them is worth
        # spending money on. Rule 4 of the 2026-08-06 brief.
        buckets = collections.OrderedDict()
        for c, a in known:
            if a.owned:
                continue
            buckets.setdefault(a.acquisition, []).append((c, a))
        for state in ACQUISITION:
            rows = buckets.get(state)
            if not rows:
                continue
            lines.append("%s (%d):" % (_STATE_LABEL.get(state, state),
                                       len(rows)))
            for c, a in rows:
                bits = ["    " + c.name]
                if c.catalog:
                    bits.append("[%s]" % c.catalog)
                if a.priority:
                    bits.append("- %s priority" % a.priority)
                if a.release_verdict:
                    bits.append("- %s" % a.release_verdict)
                lines.append(" ".join(bits))
        if not buckets:
            lines.append("Every known carrier of this build is held.")
        return lines

    # -- corpus-wide questions ---------------------------------------------
    def wanted(self):
        """`[(Carrier, appearances, appearances_with_no_held_carrier)]`.

        Sorted so a carrier bringing a build **no held carrier supplies**
        outranks one bringing a build the corpus already has from another
        disc — which is the ordering that answers "which disc still matters?".

        The third element is deliberately *not* "builds the corpus does not
        hold". A build can be held while every recorded carrier of it is
        missing, which is exactly the Burnout 1 PS2 demo's situation: the
        executable is in the corpus, and not one of its seven known discs is.
        Those discs still matter — for the rest of their contents, for the
        provenance record and for a verified dump — and a flag that said
        "already held" would hide them.
        """
        rows = collections.defaultdict(list)
        for a in self.appearances:
            if a.owned or a.acquisition == "not-applicable":
                continue
            rows[a.carrier].append(a)
        out = []
        for cid, apps in rows.items():
            c = self.carriers.get(cid)
            if c is None:
                continue
            novel = [a for a in apps if not any(x.owned for x in
                                                self.appearances_of(a.build))]
            out.append((c, tuple(apps), tuple(novel)))
        out.sort(key=lambda t: (-len(t[2]), -len(t[1]), t[0].name))
        return tuple(out)

    def unresolved(self):
        """Appearances nobody could settle — the follow-up list."""
        return tuple(a for a in self.appearances
                     if a.acquisition in ("needs-manual-verification",
                                          "reported-unverified", "unknown")
                     or a.confidence in ("SPEC", "UNK"))

    def duplicate_candidates(self):
        """Builds sharing a SHA-256 across carriers, and carriers declared
        duplicates of one another. **Reported, never merged.**"""
        out = []
        for sha, apps in sorted(self._by_build.items()):
            if len(apps) > 1:
                out.append(("one build, %d carriers" % len(apps), sha,
                            tuple(a.carrier for a in apps)))
        for c in self.carriers.values():
            if c.duplicate_of:
                out.append(("carrier declared a duplicate", c.id,
                            (c.duplicate_of,)))
        return tuple(out)

    # -- the artifact/program axis -----------------------------------------
    def programs(self):
        """`{program digest: (sha256, ...)}` over every build that has one.

        **Only builds whose program could be digested appear.** A PSP retail
        `EBOOT.BIN` is encrypted and a DS cartridge has no container reader, so
        those builds are absent rather than grouped under `""` — seventeen of
        this corpus's 107 primaries, and putting them in one bucket would say
        they are all the same program, which is the opposite of what is known.
        """
        out = collections.defaultdict(list)
        for b in self.builds.values():
            if b.program:
                out[b.program].append(b.sha256)
        return dict((k, tuple(sorted(v))) for k, v in out.items())

    def shared_programs(self):
        """`[(program, (sha256, ...))]` — builds that are one program.

        Measured over this corpus on 2026-08-19: **four pairs**, every one of
        them a differently certificated Xbox pressing of one link. Reported,
        **never merged** — they are separate accessions of separate discs
        carrying different file sets, and `core.release` is what says how the
        rest of those discs differ.
        """
        return tuple(sorted((p, s) for p, s in self.programs().items()
                            if len(s) > 1))

    def to_json(self):
        return {"meta": self.meta,
                "builds": [b.to_json() for b in
                           sorted(self.builds.values(),
                                  key=lambda b: (b.title, b.platform,
                                                 b.build_date, b.sha256))],
                "carriers": [c.to_json() for c in
                             sorted(self.carriers.values(),
                                    key=lambda c: c.name)],
                "appearances": [a.to_json() for a in
                                sorted(self.appearances,
                                       key=lambda a: (a.carrier, a.build))]}


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------
_CACHE = {}


def path():
    """Where the database lives, or "" when there is no repository root."""
    from . import db
    try:
        return os.path.join(db.repo_root(), "Reversing", "Documentation", DATA)
    except RuntimeError:
        return ""


def load(data_path=None):
    """The database, or an empty one. Never raises: an absent file is normal."""
    p = data_path or path()
    if not p:
        return Provenance()
    if p in _CACHE:
        return _CACHE[p]
    prov = Provenance()
    try:
        with io.open(p, encoding="utf-8") as fh:
            doc = json.load(fh)
        builds, carriers, apps = [], [], []
        for d in doc.get("builds", ()):
            try:
                builds.append(Build.from_json(d))
            except ModelError:
                continue
        for d in doc.get("carriers", ()):
            try:
                carriers.append(Carrier.from_json(d))
            except ModelError:
                continue
        for d in doc.get("appearances", ()):
            try:
                apps.append(Appearance.from_json(d))
            except ModelError:
                continue
        prov = Provenance(builds, carriers, apps, doc.get("meta"))
    except (OSError, ValueError):
        prov = Provenance()
    _CACHE[p] = prov
    return prov


def forget():
    _CACHE.clear()


def of_path(exe_path):
    """`(Build, Provenance)` for an executable anywhere on disc, or (None, db).

    **Hash first.** This is what makes the Explorer's promise true: an
    executable dragged out of the corpus, renamed and dropped in a temp folder
    is still identified, because nothing here consults the path for anything
    but reading bytes.
    """
    from . import corpus
    prov = load()
    try:
        sha = corpus.sha256_of(exe_path)
    except OSError:
        return None, prov
    return prov.build(sha), prov
