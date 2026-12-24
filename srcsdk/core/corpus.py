"""
srcsdk.core.corpus — finding a build without knowing where the user put it.

A folder name is a claim. A hash is a fact.

The 2026-07-29 reorganization is the reason this module exists. Every build was
renamed and moved — `[PS2] Prototype August 5 2002` became
`[PS2] Burnout 2 (August 5 2002 Prototype)`, `Reference Only` was flattened, and
each build's assets moved *inside* its own directory. All of that is a better
layout than the one before it, and **the SDK broke anyway**, because 80 files
named the old directories literally and every title profile pinned an absolute
relative path.

That is the wrong dependency. A user is entitled to organize their collection
however they like, including in a writing system this project has never seen, and
nothing should silently stop working.

How a build is found, in order
------------------------------
1. **The declared path**, if it still exists. Cheapest, and right until someone
   moves something.
2. **The executable's SHA-256**, if the profile declares one. Survives any rename,
   any move, any reorganization, and identifies the build *itself* rather than a
   location. This is the anchor.
3. **The serial**, i.e. the executable's own filename (`SLUS_204.97`). PS2 images
   are named by their catalog serial, so this survives a move but **not** a
   rename of the file, and it cannot separate two builds that share a serial --
   which Burnout 2 has four of. Reported as a weaker route, never silently.

Every resolution records **which route answered**, because "found by hash" and
"found where we expected" are different amounts of confidence and a reader is
entitled to the difference.

What it deliberately does not do
--------------------------------
**It does not rename anything.** Migrating a user's folders is their decision, and
this module's job is to make the layout stop mattering. `canonical_name()` states
what the project would call a build; `aliases()` states every name it has ever
been called. Both resolve to the same build.

Stdlib-only. The index is cached as deterministic JSON.
"""
import collections
import hashlib
import io
import json
import os
import re
from .counts import counted

#: What an executable is called, per platform. Deliberately a filename test and
#: not a content test: the point is to find candidates cheaply, and the hash
#: confirms them.
#: **Any** `.xbe`, not only `default.xbe`. Development Xbox builds ship under
#: their own names — Burnout 2's March 2003 debug tree holds `b2_dxbox.xbe`,
#: `b2_rdxbox.xbe`, `b2_xbox.xbe` and three `b2_release_test*.xbe` — and matching
#: only the shipping name made three declared builds unresolvable while their
#: files sat in the directory being searched.
#: **Any** four-letter serial prefix, not only `SL`/`SC`. Burnout 3's June 8 2004
#: prototype boots `DNAT_200.45` — a Sony *test* serial — with its own
#: `DNAT_200.MAP` beside it, and because the pattern demanded `S[LC]` that
#: executable was never indexed. The build was therefore anchored on
#: `Assets/NETGUI/NTGUI_EU.ELF`, Sony's network GUI: a Burnout build whose content
#: identity was somebody else's middleware.
EXECUTABLE = re.compile(
    r"^([A-Z]{4}_\d{3}\.\d{2}|.*\.xbe|.*\.dol|EBOOT\.BIN|"
    r".*\.xex|.*\.pe|.*\.elf|.*\.self|rom\.nds|.*\.prx)$", re.I)

#: **`.prx` is a PSP executable, and a PSP disc is full of them.** A game
#: shipped inside a demo disc boots `<GAME>/<GAME>.PRX` rather than an
#: `EBOOT.BIN` of its own, so without `.prx` the Burnout Legends demo had no
#: executable at all and was anchored on the host disc's shell — somebody
#: else's code, the failure this pattern already carries two scars from.
#: Sony's system modules (`LIBSSL.PRX`, `PSPNET*.PRX`, …) match too; they are
#: kilobytes and live under `AMODULE/`, and `titleprobe` measures whose code an
#: anchor is, so they do not win. Nothing here decides identity on its own.

#: **`rom.nds` and not `*.nds`.** A Nintendo DS ROM *is* the executable, and
#: without it two builds had no content anchor at all. But this corpus also holds
#: 20 asset containers ending in `.nds` — the `0x87654321` family — so matching
#: the extension would index those as executables and give a build the wrong
#: identity. `rom.nds` is the conventional dump filename and it is what is
#: actually there; a header check confirms it in `tools.corpusreg`.

#: A PlayStation catalog serial → the region that issued it. The prefix is the
#: publishing authority, which is the only region evidence a serial carries.
SERIAL_REGION = {
    "SLUS": "NTSC-U", "SCUS": "NTSC-U",
    "SLES": "PAL", "SCES": "PAL", "SLED": "PAL", "SCED": "PAL",
    "SLPS": "NTSC-J", "SLPM": "NTSC-J", "SCPS": "NTSC-J", "SCAJ": "NTSC-J",
    # Korea is served by SCEK with its own prefixes. The *signal* region is
    # NTSC-J; "NTSC-K" is a preservation-community tag, not a platform region,
    # so the official term is used and Korea is carried as a disambiguator.
    "SLKA": "NTSC-J", "SCKA": "NTSC-J",
    # SCEI's Asia range, used for the Taiwan/Hong Kong/Singapore releases.
    # Same signal region as Japan, distinct territory — exactly the Korea
    # arrangement above, and the corpus already carries an `(Asia)` build
    # (`Burnout Legends (Retail) (Asia) (ULAS-42095) (PSP)`), so the label was
    # in use before the table knew the prefix.
    "SLAJ": "NTSC-J", "SCAS": "NTSC-J", "SLAS": "NTSC-J",
    # UMD (PSP). Same authorities, a different medium: `UL`/`UC` replace
    # `SL`/`SC`. Without these a PSP disc identified from its own PARAM.SFO
    # still came out region `UNK`.
    "ULUS": "NTSC-U", "UCUS": "NTSC-U",
    "ULES": "PAL", "UCES": "PAL", "ULED": "PAL",
    "ULJM": "NTSC-J", "ULJS": "NTSC-J", "UCJS": "NTSC-J", "NPJH": "NTSC-J",
    "ULKS": "NTSC-J", "UCKS": "NTSC-J",
    "ULAS": "NTSC-J", "UCAS": "NTSC-J",
}

#: Prefixes that mark a disc as a demo or sampler rather than a retail release.
#: `SLED`/`SCED` are SCEE's demo ranges.
DEMO_PREFIXES = ("SLED", "SCED")

#: Serial prefixes whose territory needs saying even though the region does not
#: distinguish it.
SERIAL_TERRITORY = {"SLKA": "Korea", "SCKA": "Korea",
                    "SLAJ": "Asia", "SCAS": "Asia", "SLAS": "Asia",
                    "ULKS": "Korea", "UCKS": "Korea",
                    "ULAS": "Asia", "UCAS": "Asia"}

PLATFORMS = {"ps2": "PS2", "xbox": "Xbox", "gc": "GameCube", "gcn": "GameCube",
             "psp": "PSP", "x360": "Xbox 360", "ds": "DS"}

#: How the project spells a build type.
BUILD_TYPES = ("Retail", "Prototype", "Demo", "Debug", "Reissue")

_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")


# ------------------------------------------------------------------ naming ----
#: How a region-free development build is spelled in a name. `region-free` is what
#: the XBE certificate *means*; `RF` is what fits in a directory name, and it is
#: what it was shortened to by hand within minutes of the first rename --
#: which is a legitimate preference and, more to the point, a rename the SDK
#: absorbed without a profile edit because builds resolve by hash.
REGION_FREE = "RF"

#: Every spelling of a region that has reached a stored record, mapped to the
#: one the convention lists. Normalizing **at the point of display** rather than
#: rewriting history: the registry may keep whatever a probe wrote, and every
#: user-facing surface still shows one vocabulary.
_REGION_CANON = {
    "region-free": REGION_FREE, "regionfree": REGION_FREE,
    "region free": REGION_FREE, "rf": REGION_FREE,
    "ntsc-k": "Korea", "ntsc_u": "NTSC-U", "ntsc_j": "NTSC-J",
}


def canonical_region(region):
    """The one spelling of a region the user is ever shown.

    `region-free` is what an XBE certificate *means*; `RF` is what the naming
    convention lists, and mixing the two put both on screen at once — the
    Workbench said `region-free` while the build's own name said `(RF)`.
    """
    if not region:
        return ""
    return _REGION_CANON.get(str(region).strip().lower(), region)


def name_region(row):
    """The label a build's NAME and ID use for its market.

    **`region` and `territory` are two different questions and only one of them
    belongs in a name.** `region` is what the content declares -- a PS2 serial
    prefix, an XBE certificate, a XEX game-region word -- and it is a
    measurement, so nothing may overwrite it with something the content does
    not say. `territory` is the market the disc was sold in, and it is the
    field that separates releases the signal cannot tell apart: a Korean and an
    Asian Xbox disc both declare `NTSC-J`, so a name built from the signal
    files three distinct builds under one label and two of them stop being
    addressable.

    The name therefore prefers the territory and the record keeps both. This
    used to be enforced by *overwriting* `region` with the territory in six
    registry rows, which made the name right by making the measurement wrong --
    and left `NTSC-J` recoverable only from an evidence string. One accessor,
    used by every name and id builder, gets the same agreement without
    destroying the field the disc actually stated.

    A missing field is a legitimate state. PSP and DS carry no NTSC/PAL signal
    at all, so `region` is a category error there and `territory` is the only
    meaningful answer; forcing a value into the empty one would invent a
    measurement.
    """
    if not isinstance(row, dict):
        return row or ""
    return (row.get("territory") or "").strip() or            (row.get("region") or "").strip()


def canonical_name(title, build_type, region, identifier, platform):
    """The project's canonical build name.

        Burnout 2 (Retail) (NTSC-U) (SLUS-20497) (PS2)
        Burnout 2 (Prototype) (NTSC-U) (2002-08-31) (PS2)

    The identifier slot takes **a catalog number where one identifies the build
    uniquely, and an ISO 8601 build date otherwise.** Both statements in the
    convention are then satisfied and the result cannot collide: Burnout 2 has
    *four* builds stamped `SLUS-20497`, so the serial names the title rather than
    the build and only a date separates them. `identifiers()` applies that rule
    over a whole corpus, because uniqueness is a property of the set.

    A field with no evidence is omitted rather than filled. `UNK` is used for a
    region because the convention lists it as a label; there is no such label for
    an identifier, and inventing one would be worse than a shorter name.
    """
    parts = [title]
    region = canonical_region(region)
    for f in (build_type, region, identifier):
        if f:
            parts.append("(%s)" % f)
    if platform:
        parts.append("(%s)" % PLATFORMS.get(platform.lower(), platform))
    return " ".join(parts)


#: The inverse of the platform table, so a name can be read back into the key
#: every ledger stores. Built from `PLATFORMS` rather than restated, because two
#: spellings of one mapping is the defect `sdkaudit` exists to catch.
_PLATFORM_BY_LABEL = {}
for _key, _label in PLATFORMS.items():
    _PLATFORM_BY_LABEL.setdefault(_label.lower(), _key)
del _key, _label


#: A canonical name is `Title (Type) (Region) (Identifier) (Platform)`, and the
#: title is whatever precedes the first parenthesized field.
_CANONICAL_RE = re.compile(r"^(?P<title>.+?)\s*((?:\([^()]*\)\s*)+)$")
_FIELD_RE = re.compile(r"\(([^()]*)\)")

Canonical = collections.namedtuple(
    "Canonical", "title build_type region identifier platform")


def parse_canonical(name):
    """`Canonical` read back out of a canonical build name, or `None`.

    **The inverse of `canonical_name`, and it lives beside it deliberately.**
    Every ledger in this project keys on the composed string, and two of them --
    `disc_images.json` and `disc_files.json` — disagree about whether the
    descriptive fields beside it are filled in. `accession.register_images`
    documents that it *"leaves the descriptive fields blank for a later pass to
    fill"*, and the later pass was never run for 11 builds, so
    `discaudit.groups()` read their title as `"?"` and put a PSP UMD, an Xbox
    demo disc and a GameCube disc into one comparison group.

    The name itself was never ambiguous. Deriving the fields from it turns a
    placeholder row into a usable one without a re-identification pass, and a
    row that *does* carry the fields still wins — see `discaudit.groups`, which
    prefers the record and falls back here.

    Returns `None` rather than guessing when the name is not in the convention's
    shape, because a caller that gets a half-parsed name cannot tell.

    A trailing ` :: <disc revision>` is stripped first: the file ledger appends
    it to separate two pressings that share a canonical name, and it is a
    qualifier on the build rather than part of its name.
    """
    if not name:
        return None
    name = str(name).split(" :: ", 1)[0].strip()
    m = _CANONICAL_RE.match(name)
    if not m:
        return None
    fields = _FIELD_RE.findall(m.group(2))
    if not fields:
        return None
    # The platform is the last field and the only one with a closed vocabulary,
    # so it is the one field that can be identified by value rather than by
    # position — which is what lets a name with a missing middle field still
    # resolve its platform.
    platform = _PLATFORM_BY_LABEL.get(fields[-1].strip().lower(), "")
    rest = fields[:-1] if platform else fields
    build_type = region = identifier = ""
    for f in rest:
        f = f.strip()
        if not build_type and f in BUILD_TYPES:
            build_type = f
        elif not region and canonical_region(f) in REGIONS:
            region = canonical_region(f)
        elif not identifier:
            identifier = f
    return Canonical(m.group("title").strip(), build_type, region, identifier,
                     platform)


#: Build types whose builds are dated rather than cataloged, when a catalog
#: number does not single them out. The convention names these explicitly.
DATED_TYPES = ("Prototype", "Alpha", "Beta", "Demo", "Preview", "Review",
               "Press", "Internal", "Debug")

#: Canonical region labels. `UNK` is a label, not an absence — it says the
#: question was asked. `RF` is a fact about a development build, not a gap.
REGIONS = ("NTSC-U", "NTSC-J", "PAL", "NTSC-C", "RF", "Korea", "Asia", "UNK")


def iso_date(text):
    """Any date spelling the corpus uses → `YYYY-MM-DD`, or "".

    The convention is explicit: *"Use ISO 8601 dates. Do not spell months."*
    """
    if not text:
        return ""
    t = re.sub(r"\s+", " ", text.strip().replace(",", " ")).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", t)
    if m:
        return t
    m = re.match(r"^([A-Za-z]+) (\d{1,2}) (\d{4})$", t)
    if not m:
        return ""
    name = m.group(1).lower()[:3]
    for i, full in enumerate(_MONTHS):
        if full.lower().startswith(name):
            return "%s-%02d-%02d" % (m.group(3), i + 1, int(m.group(2)))
    return ""


def identifiers(builds):
    """Choose each build's identifier so that no two collide.

    `builds` is a sequence of dicts carrying `catalog`, `date` and `build_type`.
    Returns {index: (identifier, why)}.

    **Two passes, because uniqueness is a property of the set.** Four Burnout 2
    prototypes and the NTSC-U retail disc are all stamped `SLUS-20497` — the
    serial names the *title*, not the build. So:

    1. every **prototype-like** build that knows its date takes the date, which is
       what the convention asks for and what separates builds a shared serial
       cannot;
    2. every remaining build takes its catalog number **if no other unassigned
       build shares it**. After pass 1 the retail disc is the only claimant of
       `SLUS-20497`, so it gets it — exactly the convention's own examples,
       derived rather than special-cased.

    A build with neither gets no identifier, and the name is shorter. Inventing a
    placeholder would be worse.

    **A third pass was added 2026-09-03: rule 4 of the ladder.** Between "take
    the shared date" and "take the shared catalogue number" sits the identifier
    the platform stamps on the *pressing* rather than on the title -- the Xbox
    360 media id. It had been written down in
    `CORPUS_IDENTITY_AND_NAMING_AUDIT_2026-08-19.md` section 9.3 and never
    implemented, because five x360 pressings were separated by region and the
    shared `EA-2012` was merely imprecise rather than ambiguous. A sixth
    pressing -- a second PAL disc -- ended that, and the ladder's own rule 4 is
    what resolves it.
    """
    out = {}
    remaining = []
    for i, b in enumerate(builds):
        date = iso_date(b.get("date") or "")
        if (b.get("build_type") or "") in DATED_TYPES and date:
            out[i] = (date, "build date; prototype-like builds are dated")
        else:
            remaining.append(i)
    counts = collections.Counter(builds[i].get("catalog") for i in remaining
                                 if builds[i].get("catalog"))
    for i in remaining:
        b = builds[i]
        cat, date = b.get("catalog") or "", iso_date(b.get("date") or "")
        if cat and counts[cat] == 1:
            out[i] = (cat, "catalogue number, unique among catalogued builds")
        elif date:
            out[i] = (date, "build date -- %s"
                      % ("%s is shared by %d catalogued builds"
                         % (cat, counts[cat]) if cat
                         else "no catalogue number is known"))
        elif b.get("media_id"):
            # **Rule 4 of the ladder, and it only fires where rule 2 stopped
            # discriminating.** A shared catalogue number names the title; the
            # media id names the pressing. Reached 2026-09-03, when a second
            # PAL Xbox 360 pressing of Burnout Revenge made region insufficient
            # and falsified the premise on which the 2026-08-19 audit left this
            # open (section 15.3: *"region already discriminates all five"*).
            out[i] = (b["media_id"],
                      "media id; the catalogue number %s is shared with %s "
                      "and names the title rather than this "
                      "pressing" % (cat or "(none)", counted(
                          max(counts[cat] - 1, 0), "other build")))
        elif cat:
            out[i] = (cat, "catalogue number, **shared with %s** "
                           "and no date is known to separate them"
                      % counted(counts[cat] - 1, "other build"))
        else:
            out[i] = ("", "neither a catalogue number nor a date is known")
    return out


#: What an identifier in a canonical name is known to name. **Recorded, never
#: enforced** — the scope is a measurement over the builds *currently held*, so
#: it can change when the corpus grows, and a directory name that was correct
#: when it was chosen stays correct. Written down 2026-08-19 because the naming
#: convention had been applying the distinction implicitly for a year and no
#: reader could tell which kind of identifier they were looking at.
#:
#: ``build``    exactly one held build carries it — it singles this build out
#: ``shared``   more than one held build carries it, so something else in the
#:              name is doing the work. A shared *catalog number* names the
#:              title (`EA-091` on three Burnout 3 Xbox pressings); a shared
#:              *date* names the day two builds were linked (`2002-08-31` on the
#:              NTSC-U and PAL Burnout 2 prototypes). Both are `shared` and
#:              neither is a defect — the region field separates them.
#: ``carrier``  it was read from a medium that is not this build's own — the
#:              component case, where a demo inside `/BURNOUT2` on a Sony
#:              sampler inherits the *sampler's* catalog number
#: ``none``     the build states no identifier of any kind
IDENTIFIER_SCOPES = ("build", "shared", "carrier", "none")


def identifier_scope(identifier, all_identifiers, is_component=False):
    """Which of `IDENTIFIER_SCOPES` this identifier occupies.

    `all_identifiers` is every identifier assigned across the corpus, so that
    uniqueness is measured over the set rather than asserted per row — the same
    reasoning `identifiers()` applies one level up.

    **A component's identifier is `carrier` even when it is unique.** Uniqueness
    is not the question there: `Burnout Revenge (Demo) ... (2005-06-21) (PS2)`
    carries `SCED-50748`, which is the catalog number of *Official
    PlayStation 2 Magazine Demo Disc 26* — a completely different disc from
    three years earlier — because the component's registry row read the serial
    off the host's boot executable. That number is real, it is worth keeping,
    and it names the carrier.
    """
    if not identifier:
        return "none"
    if is_component:
        return "carrier"
    n = sum(1 for x in all_identifiers if x and x == identifier)
    return "build" if n <= 1 else "shared"


def _is_host_catalogue(build, identifier):
    """Is the chosen identifier the *host's* catalog number?

    Only a catalog number can be inherited from a host. A component's build
    **date** is its own — it was read from the component's executable or from
    its dump — so a component named by a date is not carrier-scoped, and the
    first version of this rule marked one anyway. Measured: exactly one corpus
    build is a component whose registry row carries a catalog, and its name
    uses a date, so the corpus has **no** carrier-scoped name today. The rule
    stays because the next component acquired may not have a date.
    """
    return bool(build.get("component")) and bool(identifier)         and identifier == (build.get("catalog") or "")


def identifier_scopes(builds, assigned=None):
    """`{index: (scope, why)}` over a whole corpus of build dicts.

    `builds` carries `catalog`, `date`, `build_type` as `identifiers()` wants,
    plus an optional `component` truthy when the build is a subtree of a host
    carrier. `assigned` is `identifiers()`'s answer; it is recomputed when not
    supplied so a caller cannot pass a stale one by omission.
    """
    if assigned is None:
        assigned = identifiers(builds)
    chosen = [assigned.get(i, ("", ""))[0] for i in range(len(builds))]
    out = {}
    for i, b in enumerate(builds):
        ident = chosen[i]
        scope = identifier_scope(ident, chosen, _is_host_catalogue(b, ident))
        if scope == "none":
            why = "the build states no catalogue number, date or media id"
        elif scope == "carrier":
            why = ("read from the host carrier this build is a component of, "
                   "so it names that disc and not this software")
        elif scope == "build":
            why = "no other held build carries %r" % ident
        else:
            why = ("%d held builds carry %r, so the other name fields are "
                   "what separate them"
                   % (sum(1 for x in chosen if x == ident), ident))
        out[i] = (scope, why)
    return out


def scopes_for_registry(rows):
    """`{index: (scope, why)}` from **final** registry rows.

    `identifier_scopes()` classifies what `identifiers()` chose; this
    classifies what the registry actually carries, which is not always the
    same thing and twice was not:

    * `corpus.identifiers()` returns `ULES-00125` for both Burnout Legends PAL
      UMDs and `tools.corpusreg` then appends the disc version, so the stored
      identifier is `ULES-00125 v1.01` — **unique**, and therefore
      `build`-scoped, while the pre-version answer was `shared`.
    * `tools.reconcile --apply` replaces an identifier the discs disagree with:
      `ABOE` becomes `NTR-ABOE-USA`. A scope computed before that edit
      described a value the row no longer holds.

    So the scope is derived from the field it describes, once, at the end --
    and re-derived by anything that edits the field. That is the same rule the
    identifier itself follows, one level up: **uniqueness is a property of the
    set, so it is computed over the set and never carried.**
    """
    idents = [(r.get("identifier") or "") for r in rows]
    out = {}
    for i, r in enumerate(rows):
        ident = idents[i]
        host = bool(r.get("component")) and bool(ident)             and ident == (r.get("catalog") or "")
        scope = identifier_scope(ident, idents, host)
        if scope == "none":
            why = "the build states no catalogue number, date or media id"
        elif scope == "carrier":
            why = ("read from the host carrier this build is a component of, "
                   "so it names that disc and not this software")
        elif scope == "build":
            why = "no other held build carries %r" % ident
        else:
            why = ("%d held builds carry %r, so the other name fields are "
                   "what separate them"
                   % (sum(1 for x in idents if x == ident), ident))
        out[i] = (scope, why)
    return out


def region_of_serial(serial):
    """(region, territory) implied by a catalog serial, or ("", "")."""
    m = re.match(r"^([SU][LC][A-Z]{2}|NPJH)",
                 os.path.basename(serial or "").upper())
    if not m:
        return "", ""
    p = m.group(1)
    return SERIAL_REGION.get(p, ""), SERIAL_TERRITORY.get(p, "")


#: The issuing arm a serial prefix names, where the project can actually say
#: which one. **Only what was already asserted**: the two Korean prefixes.
#: `SERIAL_TERRITORY` also holds five Asian prefixes and no issuer is claimed
#: for them, because none is evidenced -- see `serial_region_evidence`.
SERIAL_ISSUER = {"SLKA": "SCEK", "SCKA": "SCEK",
                 "ULKS": "SCEK", "UCKS": "SCEK"}


def serial_region_evidence(serial):
    """The one sentence saying what a catalog serial proves about region.

    **Three functions wrote this sentence and they did not agree.**
    `tools.corpusreg` (registration) and `core.buildid` (identity) emitted the
    same text; `tools.reconcile` (repair) then overwrote the row with
    `"serial prefix SLKA [content]; territory Korea"`, which names the market
    and drops the signal region -- inside the very function that exists to stop
    a market being stored in `region`. A build card reads the repaired row, so
    the card could not state the signal its own content declares.

    **The two that agreed were also both wrong for Asia.** Each hardcoded
    `"SCEK (Korea)"` on the mere presence of a territory, and
    `SERIAL_TERRITORY` holds `SLAJ`, `SCAS`, `SLAS`, `ULAS` and `UCAS` as
    `Asia`. An Asian disc was therefore described as issued by Sony's Korean
    arm. The issuer is now looked up, and where none is evidenced the sentence
    says "the authority for <territory>" rather than inventing one.

    Returns `""` when the serial implies no region at all, so a caller keeps
    whatever evidence it had instead of replacing it with a sentence about
    nothing.
    """
    region, territory = region_of_serial(serial)
    if not region:
        return ""
    prefix = os.path.basename(serial or "").upper()[:4]
    if not territory:
        return ("serial prefix %s is issued by the authority for %s"
                % (prefix, region))
    return ("serial prefix %s is issued by %s; its signal region is %s"
            % (prefix, serial_issuer_phrase(prefix, territory), region))


def serial_issuer_phrase(prefix, territory):
    """"SCEK (Korea)" where an issuer is evidenced, else "the authority for X".

    Split out because the UMD sentence in `tools.corpusreg` says "UMD product
    id", not "serial prefix" -- a different witness with the same issuer rule,
    and it carried the same hardcoded `SCEK` for every territory including
    Asia.
    """
    issuer = SERIAL_ISSUER.get((prefix or "").upper()[:4])
    return ("%s (%s)" % (issuer, territory) if issuer
            else "the authority for %s" % territory)


#: Byte 3 of a Nintendo game code is the territory the disc was pressed for.
#: `GBOP51` → `P` → PAL. Only the codes this corpus can encounter are listed;
#: an unknown letter returns "" so the caller says UNK rather than guessing.
GC_REGION_BYTE = {"E": "NTSC-U", "P": "PAL", "J": "NTSC-J", "U": "PAL",
                  "D": "PAL", "F": "PAL", "S": "PAL", "I": "PAL",
                  "K": "Korea", "X": "PAL", "Y": "PAL"}


def gamecube_disc_id(disc_id):
    """`(catalogue, region)` for a GameCube/Wii disc id, or `("", "")`.

    A disc id is six characters — four of game code plus a two-character
    maker code (`GBOP` + `51`, Acclaim) — and the registry catalogs the
    **game code**, so `GB4P` and `BOER` are what the corpus already holds.
    Carrying all six would have made a fifth Burnout 1 build that no existing
    row could match.
    """
    code = (disc_id or "").strip().upper()
    if len(code) < 4 or not code[:4].isalnum():
        return "", ""
    return code[:4], GC_REGION_BYTE.get(code[3], "")


def is_demo_serial(serial):
    m = re.match(r"^(S[LC][A-Z]{2})", os.path.basename(serial or "").upper())
    return bool(m) and m.group(1) in DEMO_PREFIXES


# ------------------------------------------------- a build instance ----------
#: Files the project writes into a build folder. They are on no disc, so they
#: never make a folder look like something other than what it is.
PROJECT_FILES = frozenset(("ACCESSION.json", "EXTRACTION_LEDGER.json",
                           "DISC_MANIFEST.json", "QUARANTINE.json"))

#: Where those files live once a build directory has been normalized, and where
#: downloadable content lives beside them.
#:
#: **The build root states what the source medium held, and nothing else.**
#: Everything this project wrote about a build goes in `META_DIR`; content that
#: belongs with the build and was never on its medium goes in `DLC_DIR`. Both
#: begin with a dot, which **no ISO 9660, XDVDFS, GameCube FST or UMD directory
#: record can produce**, so neither can ever collide with disc content.
#:
#: `.srcsdk` rather than `.claude`: the repository root already has a `.claude/`
#: meaning Claude Code's own configuration, and one name for two things is how a
#: glob starts lying. `srcsdk` is this project's namespace already — the
#: package, and the `schema` string in every record these directories hold.
META_DIR = ".srcsdk"
DLC_DIR = ".DLC"
RESERVED_DIRS = frozenset((META_DIR, DLC_DIR))

#: Titles that are **deliberately outside this corpus**, decided
#: on 2026-08-19 and recorded here rather than in prose so that a check
#: can be written against it.
#:
#: These are not missing, not undumped and not an acquisition target. They must
#: not enter the corpus, appear in a build inventory, count toward a corpus
#: statistic, influence a variant or carrier rule, or make a document
#: contradict the registry merely by being absent. Artifacts of theirs are held
#: in the image library and stay there.
#:
#: **Out of scope is not "uninteresting".** Either may still be *inspected*
#: outside the corpus where there is a concrete reason to think it carries
#: evidence about another problem — which is a research act, not an
#: accession. Authority and the full statement:
#: `Reversing/Documentation/CORPUS_SCOPE.md`.
OUT_OF_SCOPE_TITLES = ("Burnout CRASH!", "Burnout Paradise")


def in_scope(name):
    """Is this build or title name inside the corpus's declared scope?

    Matched on the title prefix, because a directory is named
    `<title> (<type>) (<region>) (<id>) (<platform>)` and every out-of-scope
    entry is a whole title. `Burnout Paradise: The Ultimate Box` and
    `Burnout Paradise Remastered` are the same title and are caught by the
    prefix; `Burnout 3: Takedown` is not, and a test asserts it.
    """
    n = (name or "").strip().casefold()
    return not any(n.startswith(t.casefold()) for t in OUT_OF_SCOPE_TITLES)


def meta_path(build_dir, name):
    """Where `name` lives for this build directory.

    **One owner for a location fourteen modules had spelled themselves.** The
    2026-08-19 normalization moved every project file out of the build root, so
    a module that joins `build_dir` and `"ACCESSION.json"` reads a file that is
    no longer there — the exact failure `core.corpus` exists because of, in a
    new place. Callers ask here.

    A directory that has not been normalized yet still answers correctly: the
    legacy root path is returned when the file is there and the new one is not,
    so both layouts are readable and only one is written.
    """
    new = os.path.join(build_dir, META_DIR, name)
    if os.path.exists(new):
        return new
    old = os.path.join(build_dir, name)
    if os.path.exists(old):
        return old
    return new


#: The pre-2026-08-19 subdirectory a build's extracted content lived in.
#:
#: Retained so a checkout still holding the old layout keeps working; nothing
#: writes it. Measured 2026-08-20: **0 of 106 build directories have one.**
LEGACY_CONTENT_DIR = "Assets"


def content_root(build_dir):
    """Where this build's own content is — the counterpart of `meta_path`.

    `meta_path` answers *"where are our records about this build?"*; this
    answers *"where is the build?"*. They were one question until the
    2026-08-19 shape normalization split them, and only the first got an
    owner.

    **The build root IS the content root, and that is the whole of the new
    layout**: `<build root>/` holds exactly what the source medium held, at
    the depth it held it, with `.srcsdk/` and `.DLC/` beside it. Before that
    the content sat one level down in `Assets/`, and **every module that
    joined `build_dir` and `"Assets"` began resolving a directory that does
    not exist** — `validate.corpus.asset_roots()` returned `[]` on a corpus of
    106 builds, which is the same failure `meta_path` was written for, in the
    other direction. A directory that has not been normalized yet still
    answers correctly, because the legacy path is returned when it is there.

    Returns `build_dir` unchanged for anything that is not a build directory,
    so a caller may pass a path it is not sure about.
    """
    legacy = os.path.join(build_dir, LEGACY_CONTENT_DIR)
    return legacy if os.path.isdir(legacy) else build_dir


def content_dir(build_dir, *parts):
    """A path *inside* a build's content. **Never spell `Assets` yourself.**

    `content_root` answers *"where does this build's content start?"*; almost
    nobody wants only that. What a caller actually holds is a build directory
    and a disc-relative path — `"TRACKS", "FORWARD", "APTS"` — and the join
    between them is where the retired level kept getting respelled. Measured
    2026-08-21 across the whole tree: **16 of the 49 remaining live defects
    were this one expression**, written out by hand in eight modules, and
    every one of them addressed a directory that does not exist.

    `srcsdk.tests._corpus.content_dir` had the same body a day earlier and
    could not be reached from `Reversing/Documentation/`, because a helper in
    a test package is not available to the code the tests are about. This is
    the production owner; the test helper now delegates here.

    Joins without checking, exactly like `os.path.join`, so the caller decides
    whether a missing directory is a skip, a refusal or a build step — and
    `""` for a falsy `build_dir`, so a locator that failed upstream does not
    become a path relative to the current directory.
    """
    if not build_dir:
        return ""
    base = content_root(build_dir)
    return os.path.join(base, *parts) if parts else base


def walk_content(root, reserved=RESERVED_DIRS):
    """`os.walk(root)` with this project's own containers pruned.

    **A count is a statement about the walk that produced it.** `META_DIR`
    holds records *about* a build and `superseded-copies/` holds, by
    construction, a second copy of a file already at its disc path — so a
    walk that does not prune it counts this project's bookkeeping as shipped
    content. That defect has been found twice: once in `corpus.scan`, which
    chose `<build>/.srcsdk/superseded-copies/EBOOT.BIN` as **20 builds'
    primary executable**, and once in `tools.videodump`, whose census counted
    **27 files twice**.

    Both times the repair was a line in one walk and both times the walk was
    written somewhere new. This is the owner. Deterministic: directory and
    file names are sorted, so two runs over one tree agree.

    `reserved` is a parameter because *what counts as content* is the
    caller's question and not this function's: a batch export takes `.DLC`
    (downloadable content is content), and a round-trip gate certifying what
    a disc shipped does not.
    """
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in reserved)
        yield dirpath, dirnames, sorted(filenames)


def settle(root, rel, listings=None):
    """`rel` under `root`, **each component spelled as the host already holds it.**

    A disc path and a held tree name the same file under different spellings
    more often than not: a PS2 pressing says `DATA/GLOBAL.TXD`, the Xbox one
    `Data/Global.txd`, the Korean Xbox 360 Revenge `Data/` where five other
    pressings say `data/` — and a mod that targets *every* build of a title
    carries one spelling for all of them. Joining that spelling straight onto a
    host directory works on a host that folds case and nowhere else, and it
    cannot say which of the two it is relying on.

    So each component is looked up in its parent's listing on the folded name.
    One that is held comes back as held; one that is not keeps the spelling it
    was given, which is what a writer wants for a name it is about to create.
    Returns a `/`-separated relative path; nothing is created or touched.

    `listings` caches `os.listdir` per directory across calls. A caller that
    *creates* entries between calls passes the same dict and sees them, because
    a spelling handed out once is remembered for the directory it was under.
    """
    if listings is None:
        listings = {}
    here, settled = root, []
    for part in [x for x in re.split(r"[\\/]", rel or "") if x]:
        if here not in listings:
            try:
                listings[here] = {n.upper(): n for n in os.listdir(here)}
            except OSError:
                listings[here] = {}
        name = listings[here].setdefault(part.upper(), part)
        settled.append(name)
        here = os.path.join(here, name)
    return "/".join(settled)


#: A version subfolder inside a build folder: `v1.00`, `v1.01`, `v2.00`.
VERSION_DIR = re.compile(r"^v(\d+\.\d+)$", re.I)

#: One addressable build. `reldir` is what every consumer joins to the corpus
#: root; `folder` is the human-facing acquisition folder; `version` is the disc
#: version when the folder holds more than one, and `""` when it does not.
BuildInstance = collections.namedtuple("BuildInstance", "reldir folder version")


def build_instances(root):
    """`[BuildInstance]` under `root` — **one entry per build, not per folder.**

    **The same catalog number can be stamped on more than one disc.** Two
    Burnout Legends UMDs read `ULES-00125` and two more `ULUS-10025`; within
    each pair the later pressing replaces `EBOOT.BIN` and adds forty files.
    The archive files each pair in *one* folder with the disc version as a
    subfolder, because that is how a person wants to find them — and every
    consumer that treats a folder as a build then sees one of the two and
    silently loses the other.

    So the folder is not the unit. This function is, and it is here rather
    than in an audit script because the same answer is owed to the registry,
    to the extractor, to the inventory and to the explorer — four consumers
    that disagreed about it for as long as each derived it privately.

    **A same-serial pair must stay discriminated.** The serial cannot separate
    them: `PARAM.SFO`'s `DISC_VERSION` is what differs, so the version is what
    singles the build out and `corpus.identifiers` appends it to the
    identifier slot. Two versions with *different* serials are two ordinary
    builds and never reach this path.

    The "only" in the rule below matters: a folder holding an image *and* a
    `v2.00` subfolder is malformed rather than versioned, and is reported as
    itself so the problem surfaces instead of half of it going missing.
    """
    out = []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return out
    for name in names:
        d = os.path.join(root, name)
        if not os.path.isdir(d):
            continue
        versions = version_dirs(d)
        if versions:
            for v in versions:
                out.append(BuildInstance(os.path.join(name, v), name,
                                         VERSION_DIR.match(v).group(1)))
        else:
            out.append(BuildInstance(name, name, ""))
    return out


def version_dirs(folder):
    """The version subfolders of a versioned build folder, or `[]`.

    `build_instances`' rule, given a door of its own on 2026-10-24 so the
    Explorer's *is this a game?* asks the same rule rather than a copy of it
    (`model.gamesource.describe`): a folder is versioned when **every** item
    of content in it is a `VERSION_DIR` directory. Anything else -- one image
    beside a `v2.00` -- is malformed, not versioned, and answers `[]`.
    """
    try:
        kids = sorted(os.listdir(folder))
    except OSError:
        return []
    versions = [k for k in kids
                if VERSION_DIR.match(k) and os.path.isdir(os.path.join(folder, k))]
    # A project file is ours and is on no disc, so it cannot make a folder
    # malformed. Measured: both multi-version folders carry `ACCESSION.json`
    # beside their version subfolders, and counting it as content made the
    # rule below reject the exact case it was written for.
    # A reserved directory is ours for exactly the same reason a project
    # file is, and leaving it out of this list was not optional: a
    # normalized versioned folder holds `v1.00`, `v2.00` **and**
    # `.srcsdk`, and counting the third as content makes the folder
    # malformed — which silently loses *both* versions, the failure the
    # rule below was written to prevent.
    content = [k for k in kids if k not in PROJECT_FILES
               and k not in RESERVED_DIRS
               and not k.startswith("EXTRACTION_LEDGER.")]
    if versions and len(versions) == len(content):
        return versions
    return []


def instance_of(reldir):
    """Split a corpus-relative directory into `BuildInstance` fields.

    Accepts either separator, because a link store written on Windows and read
    on a POSIX box is the same store.
    """
    parts = re.split(r"[\\/]", str(reldir or "").strip("\\/"))
    if len(parts) >= 2 and VERSION_DIR.match(parts[1]):
        return BuildInstance(os.path.join(parts[0], parts[1]), parts[0],
                             VERSION_DIR.match(parts[1]).group(1))
    return BuildInstance(parts[0] if parts else "", parts[0] if parts else "", "")



# --------------------------------------------------------------- the index ----
Executable = collections.namedtuple(
    "Executable", "path relpath name size sha256 directory")


def sha256_of(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
            if limit and h.block_size and fh.tell() > limit:
                break
    return h.hexdigest()


class Index(object):
    """Every executable under a root, addressed by content and by name."""

    def __init__(self, root, entries):
        self.root = root
        self.entries = entries
        self.by_sha = collections.defaultdict(list)
        self.by_name = collections.defaultdict(list)
        for e in entries:
            self.by_sha[e.sha256].append(e)
            self.by_name[e.name.lower()].append(e)

    def find(self, sha256=None, name=None):
        """[Executable] matching a hash, then a filename. Hash wins."""
        if sha256:
            hit = self.by_sha.get(sha256.lower())
            if hit:
                return hit
        if name:
            return list(self.by_name.get(os.path.basename(name).lower(), ()))
        return []

    def duplicates(self):
        """{sha256: [Executable]} for content present in more than one place.

        A health check, not a curiosity: two directories holding the same bytes
        means one of their names is wrong, and the corpus census counts the build
        twice.
        """
        return dict((h, v) for h, v in self.by_sha.items() if len(v) > 1)

    def to_json(self):
        return {
            "root": self.root.replace("\\", "/"),
            "executables": sorted(
                ({"relpath": e.relpath.replace("\\", "/"), "name": e.name,
                  "size": e.size, "sha256": e.sha256,
                  "directory": e.directory.replace("\\", "/")}
                 for e in self.entries),
                key=lambda d: d["relpath"]),
        }


def scan(root, min_size=100000):
    """Walk `root` and index every executable-looking file.

    One pass, hashing as it goes. On this corpus that is 44 files out of ~10,000
    and takes about a second, so nothing here is lazy or clever.

    **`RESERVED_DIRS` are skipped, and leaving them in was a live defect.** The
    2026-08-19 shape normalization moved every duplicate copy of an executable
    into `.srcsdk/superseded-copies/`, and this walk indexed those copies as
    ordinary corpus content — so the next regeneration of the registry chose
    `<build>/.srcsdk/superseded-copies/EBOOT.BIN` as **20 builds' primary
    executable**, and a component build's anchor moved out of its own subtree.
    The bytes are identical, so nothing failed; the *path* recorded as the
    build's identity was a project file. `.srcsdk` is ours and is on no disc,
    and `.DLC` was never on the build's medium either, so neither can be what a
    medium boots.
    """
    entries = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [x for x in dn if x not in RESERVED_DIRS]
        for f in fn:
            if not EXECUTABLE.match(f):
                continue
            p = os.path.join(dp, f)
            try:
                sz = os.path.getsize(p)
                if sz < min_size:
                    continue
                digest = sha256_of(p)
            except OSError:
                continue
            rel = os.path.relpath(p, root)
            entries.append(Executable(p, rel, f, sz, digest,
                                      os.path.relpath(dp, root)))
    return Index(root, entries)


def load(path):
    """A cached index, or None. Never raises on a bad cache."""
    try:
        with io.open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return None
    root = d.get("root") or ""
    entries = []
    for r in d.get("executables", ()):
        p = os.path.join(root, r.get("relpath", ""))
        entries.append(Executable(p, r.get("relpath", ""), r.get("name", ""),
                                  r.get("size", 0), r.get("sha256", ""),
                                  r.get("directory", "")))
    return Index(root, entries)


def save(index, path):
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(index.to_json(), indent=1, sort_keys=True,
                            ensure_ascii=False))


# ------------------------------------------------------------ resolution ----
Resolution = collections.namedtuple("Resolution", "path route detail")


def resolve(declared, sha256=None, index=None, root=None):
    """Find a build's executable. Returns `Resolution` (path may be None).

    `route` is one of `declared`, `sha256`, `name`, or `unresolved`, and it is the
    point of the function: a caller that needs to know how much to trust the
    answer can ask, and a report can say *"12 builds found by hash after the
    move"* instead of silently working.
    """
    if declared and os.path.isfile(declared):
        return Resolution(declared, "declared", "the declared path exists")
    if index is None and root:
        index = scan(root)
    if index is None:
        return Resolution(None, "unresolved",
                          "the declared path is gone and no corpus index was "
                          "available to search")
    if sha256:
        hit = index.find(sha256=sha256)
        if len(hit) == 1:
            return Resolution(hit[0].path, "sha256",
                              "found by content at %s" % hit[0].relpath)
        if len(hit) > 1:
            return Resolution(hit[0].path, "sha256",
                              "found by content in %d places (%s); the first is "
                              "used and the duplication is a corpus health issue"
                              % (len(hit), ", ".join(e.directory for e in hit)))
    if declared:
        hit = index.find(name=os.path.basename(declared))
        if len(hit) == 1:
            return Resolution(hit[0].path, "name",
                              "found by filename at %s -- weaker than a hash, "
                              "because a serial does not identify a build "
                              "uniquely" % hit[0].relpath)
        if len(hit) > 1:
            return Resolution(None, "unresolved",
                              "%d files are called %s and no hash was declared, "
                              "so the build cannot be told apart from its "
                              "siblings" % (len(hit), os.path.basename(declared)))
    return Resolution(None, "unresolved",
                      "no file matches the declared path, hash or name")
