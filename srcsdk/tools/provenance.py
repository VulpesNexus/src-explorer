"""
srcsdk.tools.provenance — build the executable-keyed provenance database.

    python -m srcsdk.tools.provenance                 # report, writes nothing
    python -m srcsdk.tools.provenance --write         # regenerate the database
    python -m srcsdk.tools.provenance --wanted        # which discs still matter
    python -m srcsdk.tools.provenance --identify PATH # name one executable

What it measures, and what it merely carries
--------------------------------------------
Two halves, kept apart on purpose:

* The **build** half is *measured every run*. Every Criterion executable in
  the corpus is located, hashed, and asked for its own build date
  (`core.buildstamp`). Nothing about a build is taken from a directory name --
  a directory name is a claim, and this whole module exists because the corpus
  had been treating it as an identity.
* The **carrier** half is *research*, and research cannot be recomputed. It
  lives in `demo_carriers.json`, hand-maintained, and is merged in. Where a
  build's own `DISC_MANIFEST.json` records the host disc it came out of, that
  is used as an `OBS` carrier claim, because the file was measured out of that
  image.

The two are joined on the executable's SHA-256 and written to
`Reversing/Documentation/demo_provenance.json`, which `core.carrier` reads and
the Explorer displays.

Why `--write` is not the default
--------------------------------
`tools.corpusreg` has no `--apply` and rewrites the corpus registry from
directory names; run as if it were a report it silently reverted 41 fields
that had been taken from the discs. So this one reports by default and says so
in its own banner.
"""
import argparse
import collections
import hashlib
import io
import json
import os
import re
import sys
import zlib

from ..core import buildstamp, carrier as carrier_mod, corpus, titleprobe

#: The hand-maintained research overlay. Never generated.
RESEARCH = "demo_carriers.json"

#: A PS2/PSP boot executable is named for its catalog serial.
#: **Superseded 2026-08-19 — kept because the shape of the mistake is the
#: lesson.** This read `^[SNU][A-Z]{2,3}_\d{3}\.\d{2}$`, so it did not match
#: `DNAT_200.45` — the Sony *test* serial `Burnout 3 (Prototype) (2004-06-08)
#: (PS2)` boots. `core.corpus.EXECUTABLE` was widened to **any** four-letter
#: prefix for exactly that file, and this second copy of the same fact was
#: not, so for months the provenance audit reported *"no executable in this
#: directory passes core.titleprobe"* about a build whose boot ELF
#: `titleprobe` scores **16** and calls Criterion's. The statement was about
#: this filter, not about `titleprobe`, and it read as a fact about the disc.
#:
#: **A fact stated twice is a fact that will diverge, and silently.** The test
#: is `core.corpus.EXECUTABLE` now, which owns it.
_SERIAL = re.compile(r"^[SNU][A-Z]{2,3}_\d{3}\.\d{2}$", re.I)  # superseded

_NAMED_BOOTS = {"default.xbe", "boot.dol", "main.dol", "default.xex",
                "eboot.bin", "boot.bin", "rom.nds", "start.dol"}
_EXE_EXTS = (".elf", ".xbe", ".dol", ".xex", ".nds")

#: Payloads that ride along on a disc and belong to somebody else. Excluded by
#: **name**, which is admissible here only because each is a Sony, Microsoft or
#: EA module whose name is fixed by its owner — and every one of them is
#: independently refused by `titleprobe` as well, so the name is a shortcut and
#: never the decision.
_FOREIGN = {"dashupdate.xbe", "update.xbe", "ea_dash.elf", "netgui.elf",
            "dnas_eu.elf", "dnas_us.elf", "ntgui_eu.elf", "ntgui_uc.elf",
            "ntgui_ko.elf", "nfsunder.elf", "rwa.elf"}
_FOREIGN_DIRS = ("sysdir/update", "/update/")

#: Below this an executable is a stub, an icon or a loader fragment.
_MIN_EXE = 65536

#: Which generation a title belongs to, in the project's vocabulary.
GENERATION = {"Burnout 1": 0, "Burnout 2": 1, "Burnout 3": 2,
              "Burnout Revenge": 2, "Burnout Legends": 2,
              "Burnout Dominator": 3}


def _repo():
    from ..core import db
    return db.repo_root()


def corpus_root():
    return os.path.join(_repo(), "Reversing", "Source Files")


def docs():
    return os.path.join(_repo(), "Reversing", "Documentation")


# ---------------------------------------------------------------------------
# finding executables
# ---------------------------------------------------------------------------
def executables(build_dir):
    """Every candidate executable in a build directory, largest first.

    **Walked through `corpus.walk_content`, because this project's own
    bookkeeping is not this build's content.** An unpruned walk reached
    `.srcsdk/superseded-copies/` and `.DLC/`, and a superseded copy is by
    construction a byte-identical twin of a file already at its disc path --
    so it ties on size, `sort` is stable, and `os.walk` descends `.srcsdk`
    before any content directory. The reserved copy therefore *won*.

    Measured 2026-08-20, before the prune: **36 of 181 candidate rows across
    the corpus came out of a reserved container**, the largest-first answer
    was one in **13 of 40** builds that hold superseded copies, and
    `Reversing/Documentation/demo_provenance.json` — the generated database --
    carried **49** such paths, several as a build's *primary* `held_as[0]`.
    Two Burnout Legends DS builds had `.srcsdk/superseded-copies/root/ftc/
    rom.nds` as their only candidate at all.

    This is the fifth site of the same defect. `core.corpus.walk_content`'s
    docstring records the first four: `corpus.scan` choosing a superseded copy
    as **20 builds'** primary executable, `tools.videodump` counting 27 files
    twice, and the two `tools.accession` / `tools.geomfill` walks repaired on
    2026-08-19. Each was a line in one walk, and each walk was written
    somewhere new.
    """
    out = []
    for dd, _dirs, files in corpus.walk_content(build_dir):
        for f in files:
            low = f.lower()
            rel = os.path.relpath(os.path.join(dd, f),
                                  build_dir).replace("\\", "/")
            if low in _FOREIGN:
                continue
            if any(x in "/" + rel.lower() for x in _FOREIGN_DIRS):
                continue
            # One owner for "does this filename look like an executable":
            # `core.corpus.EXECUTABLE`. `_NAMED_BOOTS` adds the three it does
            # not carry (`boot.dol`, `start.dol`, `boot.bin`).
            if not (low in _NAMED_BOOTS or corpus.EXECUTABLE.match(f)):
                continue
            p = os.path.join(dd, f)
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            if size < _MIN_EXE:
                continue
            out.append((p, rel, size))
    out.sort(key=lambda t: -t[2])
    return out


def criterion_executables(build_dir):
    """Those `titleprobe` says are Criterion's, plus why each one qualified.

    An encrypted image — a PSP `EBOOT.BIN`, an Xbox 360 `default.xex` — can
    never reach the threshold, because the markers are inside the ciphertext.
    Those are admitted when a plaintext sibling in the same directory *does*
    reach it, and the admission is recorded rather than assumed.
    """
    cands = executables(build_dir)
    scored = []
    for p, rel, size in cands:
        v = titleprobe.probe(p)
        scored.append({"path": p, "rel": rel, "size": size,
                       "score": v.score, "engine": bool(v.engine)})
    if any(s["engine"] for s in scored):
        vouched = [s for s in scored if s["engine"]]
        # An encrypted boot image beside a plaintext one that *is* Criterion's
        # is Criterion's: the pair is the same program in two forms.
        for s in scored:
            if s["engine"]:
                continue
            base = os.path.basename(s["rel"]).lower()
            if base in ("eboot.bin", "default.xex"):
                s["vouched_by"] = vouched[0]["rel"]
                vouched.append(s)
        return vouched
    return scored


# ---------------------------------------------------------------------------
# measuring one build
# ---------------------------------------------------------------------------
def digests(path):
    h = hashlib.sha256()
    m = hashlib.md5()
    crc = 0
    with io.open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            m.update(chunk)
            crc = zlib.crc32(chunk, crc)
    return h.hexdigest(), m.hexdigest(), "%08X" % (crc & 0xFFFFFFFF)


#: `Title (Type) (Region) (Identifier) (Platform)` — the naming policy's shape.
_CANON = re.compile(r"^(?P<title>[^()]+?)\s*\((?P<type>[^()]+)\)\s*"
                    r"\((?P<region>[^()]+)\)\s*\((?P<ident>[^()]+)\)\s*"
                    r"\((?P<platform>[^()]+)\)\s*$")


def _from_directory_name(directory):
    """Title, type, region and platform read off a canonical directory name.

    **A `name`-strength witness, used only where the registry has no row.**
    `corpus_registry.json` holds 106 rows for 104 directories and still misses
    some — `Burnout Legends (Retail) (NTSC-U) (ULUS-10025) (PSP)` and
    `Burnout Revenge (Demo) (PAL) (2005-06-21) (PS2)` both return nothing --
    and reporting those builds as `Unattributed` states less than the folder
    already says. Regenerating the registry is not the fix: `tools.corpusreg`
    rewrites it from directory names and has previously reverted disc-derived
    fields, so this reads the same claim without touching the file.
    """
    m = _CANON.match(directory or "")
    if not m:
        return {}
    g = m.groupdict()
    return {"title": g["title"].strip(),
            "build_type": g["type"].strip(),
            "region": g["region"].strip(),
            "platform": g["platform"].strip().lower(),
            "_witness": "name"}


def _registry_row(directory):
    from ..core import registry
    row = registry.by_directory(directory)
    if row:
        return row
    return _from_directory_name(directory)


def measure(build_dir, directory_name):
    """[Build] for every Criterion executable in one corpus directory."""
    from ..core import program as program_mod
    out = []
    row = _registry_row(directory_name)
    for s in criterion_executables(build_dir):
        sha, md5, crc = digests(s["path"])
        stamps = buildstamp.of_executable(s["path"])
        # **Derived, and absent rather than empty-and-comparable.** The program
        # digest is what makes *"these two files are the same software"*
        # answerable; where no container reader can produce one — an encrypted
        # PSP `EBOOT.BIN`, a DS ROM — the field stays `""` and
        # `core.program.same_program` refuses to equate two blanks.
        prog = program_mod.of_path(s["path"])
        b = stamps.build()
        p = stamps.pressing()
        title = row.get("title") or ""
        out.append(carrier_mod.Build(
            sha, title, row.get("platform") or "",
            crc32=crc, md5=md5, size=s["size"],
            container=stamps.container,
            exe_name=os.path.basename(s["rel"]),
            generation=str(GENERATION.get(title, "")),
            region=row.get("region") or "",
            build_type=row.get("build_type") or "",
            build_date=stamps.build_date(),
            build_precision=b.precision if b else "",
            build_evidence=b.evidence if b else (stamps.refusal or ""),
            sign_date=p.when.strftime("%Y-%m-%d %H:%M:%S") if p else "",
            canonical=directory_name,
            program=prog.digest,
            configuration=prog.configuration,
            held_as=["%s/%s" % (directory_name, s["rel"])],
            notes=list(stamps.notes) +
                  (["admitted as Criterion's because %s in the same "
                    "directory is, and the two are one program in two forms"
                    % s["vouched_by"]] if s.get("vouched_by") else []),
        ))
    return out


def scan(root=None, empty=None):
    """Every build in the corpus, hash-first. Returns {sha256: Build}.

    `empty`, when a list is passed, receives the name of every build directory
    that yielded **no** Criterion executable. **A build with none has no key**,
    because this database is keyed by the executable's SHA-256 — so without
    this list it does not appear at all, and a reader cannot tell "this build
    holds no executable at a disc path" from "this build is not in the corpus".

    The two are different facts and one of them is real: on 2026-08-21 the two
    Burnout Legends DS builds became the first to have none, when
    `executables()` stopped reading `.srcsdk/superseded-copies/` and their
    `rom.nds` turned out to be held only there. Their rows had been in the
    database for months, keyed on a copy that is not on the medium.

    This module's own history says why a list like this earns its place: it
    spent months reporting *"no executable in this directory passes
    core.titleprobe"* about a build whose ELF scores 16 (see `_SERIAL`). The
    failure now would be quieter — saying nothing at all.
    """
    root = root or corpus_root()
    builds = {}
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if not os.path.isdir(d) or name == "Reference Only":
            continue
        found = measure(d, name)
        if not found and empty is not None:
            empty.append(name)
        for b in found:
            have = builds.get(b.sha256)
            if have is None:
                builds[b.sha256] = b
            else:
                # The same executable under two directories is one build with
                # two carriers — never two builds, and never a merge that
                # loses where it was found.
                for h in b.held_as:
                    if h not in have.held_as:
                        have.held_as.append(h)
    return builds


# ---------------------------------------------------------------------------
# carriers
# ---------------------------------------------------------------------------
def manifest_carriers(root=None):
    """Carrier evidence the corpus already measured out of host disc images.

    `DISC_MANIFEST.json` records which image a component was extracted from.
    That is an `OBS` claim — the bytes were read out of that disc — and it is
    the strongest carrier evidence available anywhere.
    """
    root = root or corpus_root()
    out = []
    for name in sorted(os.listdir(root)):
        p = corpus.meta_path(os.path.join(root, name), "DISC_MANIFEST.json")
        if not os.path.exists(p):
            continue
        try:
            with io.open(p, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            continue
        out.append((name, doc))
    return out


def load_research():
    p = os.path.join(docs(), RESEARCH)
    try:
        with io.open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"carriers": [], "appearances": [], "sources": [],
                "blocked_sources": []}


#: `core.release`'s verdict → `core.carrier`'s content relation, where the
#: first is decisive about the second.
#:
#: **These are two questions and only one of them had an answer.**
#: `release_verdict` is `core.release.compare` run over the *whole component
#: file set* — every path, every digest — and it is recorded on 60 of 60
#: appearances. `content_relation` asks *how equal is this carrier's copy to
#: the build's reference copy*, was added for the digital-edition case, and was
#: populated on **0 of 60** — which read as a gap in the carrier model and is
#: not one: the measurement had been taken and never carried across.
#:
#: `IDENTICAL RELEASE` means every content byte matches and only the carrier
#: differs, which is exactly `byte-identical`. `EXECUTABLE IDENTICAL / RELEASE
#: DIFFERENT` means a file inside the component differs -- `TLIST.BIN`, the
#: track list, on eleven Burnout Revenge carriers — which is `content-differs`
#: and emphatically not a packaging difference.
#:
#: The middle rungs of `CONTENT_RELATION` — `container-only`, `metadata-only`,
#: `layout-only` — are **not derivable from a release verdict** and stay
#: `unmeasured` here, because the appearance store contains no appearance of
#: that kind. The one measured instance in this project is a `.cso` and an
#: `.iso` of one dump, and it lives in `disc_links.related_carriers`.
_RELEASE_TO_RELATION = {
    "IDENTICAL RELEASE": (
        "byte-identical",
        "core.release.compare over the whole component file set: every path "
        "and every digest matches"),
    "EXECUTABLE IDENTICAL / RELEASE DIFFERENT": (
        "content-differs",
        "core.release.compare over the whole component file set: the boot "
        "executable is identical and a file inside the component differs"),
}


def _content_relation(d):
    """`(relation, evidence)` for one appearance record.

    A value stated by hand in the research store wins, because somebody who
    measured a container difference knows something this derivation cannot.
    Otherwise the release verdict decides, and where it decides nothing the
    answer stays `unmeasured` — which is **not** a polite `byte-identical`.
    """
    stated = (d.get("content_relation") or "").strip()
    if stated:
        return stated, (d.get("relation_evidence") or "").strip()
    verdict = (d.get("release_verdict") or "").strip()
    hit = _RELEASE_TO_RELATION.get(verdict)
    if not hit:
        return "unmeasured", ""
    relation, why = hit
    note = (d.get("release_note") or "").strip()
    return relation, "%s — %s" % (why, note) if note else why


def assemble():
    """The whole database: measured builds joined to researched carriers."""
    no_executable = []
    builds = scan(empty=no_executable)
    research = load_research()
    carriers, appearances = [], []
    seen_carrier = set()
    for d in research.get("carriers", ()):
        try:
            c = carrier_mod.Carrier.from_json(d)
        except carrier_mod.ModelError as exc:
            sys.stderr.write("carrier refused: %s\n" % exc)
            continue
        if c.id in seen_carrier:
            sys.stderr.write("duplicate carrier id %r\n" % c.id)
            continue
        seen_carrier.add(c.id)
        carriers.append(c)

    # Research appearances name a build by SHA-256 where one is known and by
    # canonical directory otherwise; resolve the second against the measurement
    # so a rename cannot break the join.
    by_dir = collections.defaultdict(list)
    for b in builds.values():
        by_dir[b.canonical].append(b)

    for d in research.get("appearances", ()):
        target = d.get("build", "")
        shas = []
        if len(target) == 64:
            shas = [target.lower()]
        else:
            for b in by_dir.get(target, ()):
                # a directory names its boot executable, not every executable
                # inside it
                shas.append(b.sha256)
            if len(shas) > 1:
                # Keep only the one the directory is *named* for: the largest
                # Criterion image is not necessarily it, so prefer the one
                # whose build date matches the directory's identifier.
                named = [b for b in by_dir[target]
                         if b.build_date and b.build_date in target]
                if named:
                    shas = [named[0].sha256]
        for sha in shas:
            try:
                relation, relation_why = _content_relation(d)
                appearances.append(carrier_mod.Appearance(
                    sha, d.get("carrier", ""),
                    d.get("acquisition", "unknown"),
                    d.get("confidence", "UNK"),
                    evidence=d.get("evidence", ""),
                    component_path=d.get("component_path", ""),
                    verified_from=d.get("verified_from", ""),
                    release_verdict=d.get("release_verdict", ""),
                    release_note=d.get("release_note", ""),
                    search=d.get("search", "unknown"),
                    priority=d.get("priority", ""),
                    content_relation=relation,
                    relation_evidence=relation_why,
                    notes=d.get("notes", [])))
            except carrier_mod.ModelError as exc:
                sys.stderr.write("appearance refused: %s\n" % exc)

    meta = {
        "generated_by": "python -m srcsdk.tools.provenance --write",
        "builds_measured": len(builds),
        "directories_with_no_executable": sorted(no_executable),
        "carriers_recorded": len(carriers),
        "appearances": len(appearances),
        "note": ("The build half is measured from the corpus on every run and "
                 "is keyed by the executable's SHA-256. The carrier half is "
                 "research and is edited by hand in %s." % RESEARCH),
        "sources": research.get("sources", []),
        "blocked_sources": research.get("blocked_sources", []),
    }
    return carrier_mod.Provenance(builds.values(), carriers, appearances, meta)


# ---------------------------------------------------------------------------
# reporting
# ---------------------------------------------------------------------------
def report(prov, out=sys.stdout):
    b = prov.builds
    out.write("%d executables, %d distinct builds\n"
              % (sum(len(x.held_as) for x in b.values()), len(b)))
    # A build with no executable has no key here, so it is named or it is
    # invisible. Printed rather than left to the JSON, because the report
    # is what a person reads.
    none_held = (prov.meta or {}).get("directories_with_no_executable") or []
    if none_held:
        out.write(("  %d build directories hold no Criterion executable "
                   "at a disc path:" % len(none_held)) + chr(10))
        for _name in none_held:
            out.write("      %s" % _name + chr(10))
    exact = [x for x in b.values() if x.build_precision == "exact"]
    bound = [x for x in b.values() if x.build_precision == "not before"]
    none = [x for x in b.values() if not x.build_date]
    out.write("  %d state their build date exactly (a linker wrote it)\n"
              % len(exact))
    out.write("  %d state a lower bound only\n" % len(bound))
    out.write("  %d state no date about themselves at all\n" % len(none))
    by_container = collections.Counter(x.container for x in b.values())
    out.write("  containers: %s\n"
              % ", ".join("%s %d" % kv for kv in sorted(by_container.items())))
    out.write("\n%d carriers, %d appearances\n"
              % (len(prov.carriers), len(prov.appearances)))
    owned = sum(1 for a in prov.appearances if a.owned)
    out.write("  %d appearances are held; %d are not\n"
              % (owned, len(prov.appearances) - owned))
    dups = prov.duplicate_candidates()
    if dups:
        out.write("\ncandidate duplicates (reported, never merged):\n")
        for what, key, who in dups:
            out.write("  %-28s %s -> %s\n" % (what, key[:16], ", ".join(who)))
    un = prov.unresolved()
    if un:
        out.write("\n%d appearance(s) unresolved:\n" % len(un))
        for a in un[:20]:
            out.write("  %-40s %-26s %s\n"
                      % (a.carrier[:40], a.acquisition, a.confidence))


def wanted(prov, out=sys.stdout):
    rows = prov.wanted()
    if not rows:
        out.write("Every recorded carrier is held.\n")
        return
    out.write("Carriers not held, most valuable first. A carrier supplying a "
              "build that NO held carrier supplies outranks one supplying a "
              "build the corpus already has from another disc. Note that "
              "'no held carrier' is not 'build not held' — the Burnout 1 PS2 "
              "demo executable is in the corpus and none of its seven known "
              "discs is.\n\n")
    for c, apps, novel in rows:
        out.write("%-72s %s\n" % (c.name[:72], c.catalog or ""))
        out.write("    kind %-16s region %-14s %d build(s), %d with no held "
                  "carrier\n"
                  % (c.kind, c.region or "?", len(apps), len(novel)))
        for a in apps:
            b = prov.build(a.build)
            out.write("      %-52s %-24s %s\n"
                      % ((b.label() if b else a.build[:16])[:52],
                         a.acquisition, a.confidence))
        out.write("\n")


def identify(path, out=sys.stdout):
    """Rule 9 and Rule 11, for one file anywhere on disc."""
    build, prov = carrier_mod.of_path(path)
    stamps = buildstamp.of_executable(path)
    out.write("%s\n" % os.path.abspath(path))
    sha, md5, crc = digests(path)
    out.write("  SHA-256 %s\n  MD5     %s\n  CRC32   %s\n" % (sha, md5, crc))
    if build is None:
        out.write("\nThis executable is not in the provenance database.\n")
    else:
        out.write("\n  %s\n" % build.label())
        out.write("  container %-8s generation %-3s type %s\n"
                  % (build.container, build.generation or "?",
                     build.build_type or "?"))
        if build.held_as:
            out.write("  held as   %s\n" % build.held_as[0])
    for line in buildstamp.explain(stamps):
        out.write("  %s\n" % line)
    if build is not None:
        out.write("\n")
        for line in prov.acquisition_report(build.sha256):
            out.write("  %s\n" % line)


def run_survey(target, digest=True, out=sys.stdout):
    """T229 — the acquisition survey, inside the SDK.

    Prints, and writes `demo_survey.json` beside the other generated data so
    the carrier half of the provenance database can be rebuilt from a
    measurement rather than from four scripts in somebody's scratchpad.
    """
    from ..core import discsurvey, release as rel_mod
    surveys = []

    def report(s):
        surveys.append(s)
        comps = ", ".join("%s(%d)" % (n, len(c))
                          for n, c in sorted(s.components.items()))
        out.write("%-62s %-8s files=%-6d %s%s\n"
                  % (os.path.basename(s.path)[:62], s.container or "-",
                     s.files_on_disc, comps or "-",
                     "  REFUSED: " + s.refusal if not s.readable else ""))
        out.flush()

    if os.path.isdir(target):
        discsurvey.survey_tree(target, digest=digest, on_image=report)
    else:
        report(discsurvey.survey(target, digest=digest))

    with_material = [s for s in surveys if s.components]
    out.write("\n%d image(s) opened, %d refused, %d carrying Criterion "
              "material\n" % (len(surveys),
                              sum(1 for s in surveys if not s.readable),
                              len(with_material)))

    # Group the releases by build, and say which carriers differ.
    releases = []
    for s in with_material:
        for name, c in s.components.items():
            r = c.release(os.path.basename(os.path.dirname(s.path)) or
                          os.path.basename(s.path))
            r.serial = s.serial
            r.platform = s.platform
            r.volume = s.volume_id
            md = s.mastering_date
            r.mastering_date = md.strftime("%Y-%m-%d") if md else ""
            releases.append(r)
    by_build = rel_mod.by_build(releases)
    out.write("%d release(s), %d distinct, %d distinct executable(s)\n"
              % (len(releases), len(rel_mod.group(releases)),
                 len([k for k in by_build if k])))
    for sha, group in sorted(by_build.items(), key=lambda kv: -len(kv[1])):
        fps = rel_mod.group(group)
        if len(fps) < 2:
            continue
        ordered = sorted(fps.values(), key=len, reverse=True)
        _v, diffs = rel_mod.compare(ordered[0][0], ordered[1][0])
        out.write("\n  EXECUTABLE IDENTICAL / RELEASE DIFFERENT  %s\n"
                  % (sha[:16] or "(no executable)"))
        for d in diffs[:8]:
            out.write("      %-46s %-12s %s\n" % (d.path[-46:], d.aspect,
                                                  d.detail))

    doc = {"generated_by": "python -m srcsdk.tools.provenance --survey",
           "target": os.path.abspath(target), "digested": bool(digest),
           "images": [{
               "path": s.path, "container": s.container,
               "platform": s.platform, "serial": s.serial,
               "volume_id": s.volume_id, "files_on_disc": s.files_on_disc,
               "readable": s.readable, "refusal": s.refusal,
               "medium_dates": dict(s.rows()), "notes": s.notes,
               "components": {
                   n: {"files": [{"path": f.path, "size": f.size,
                                  "lba": f.lba, "sha256": f.sha256,
                                  "recorded": f.recorded.strftime(
                                      "%Y-%m-%d %H:%M:%S")
                                  if f.recorded else "",
                                  "tz_quarters": f.tz_quarters}
                                 for f in c.files],
                       "boot": c.boot.sha256 if c.boot else "",
                       "date_evidence": [c.date_evidence()[0],
                                         c.date_evidence()[1].strftime(
                                             "%Y-%m-%d %H:%M:%S")
                                         if c.date_evidence()[1] else "",
                                         c.date_evidence()[2]]}
                   for n, c in s.components.items()}}
               for s in surveys]}
    p = os.path.join(docs(), "demo_survey.json")
    with io.open(p, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    out.write("\nwrote %s\n" % p)
    return 0


def _md_escape(text):
    return str(text or "").replace("|", "\\|")


def build_database(prov):
    """`DEMO_BUILD_DATABASE.md` — one row per distinct executable.

    Generated, because a hand-written table of 123 hashes is a table that will
    be wrong within a week and nobody will know which row.
    """
    L = []
    w = L.append
    w("# Demo build database")
    w("")
    w("*Generated by `python -m srcsdk.tools.provenance --markdown`. Do not "
      "edit by hand — every row is measured from the corpus, and the carrier "
      "half lives in `%s`.*" % RESEARCH)
    w("")
    w("**A build is its executable's SHA-256.** A directory is an "
      "acquisition, and the two are not the same thing: this corpus holds "
      "one directory with seven builds in it and two pairs of directories "
      "that hold one build each. See `DEMO_PROVENANCE.md` for the model and "
      "`DEMO_NAMING_POLICY.md` for what a build date is allowed to be.")
    w("")
    builds = sorted(prov.builds.values(),
                    key=lambda b: (b.title, b.platform, b.build_type,
                                   b.build_date or "zzzz", b.exe_name))
    exact = sum(1 for b in builds if b.build_precision == "exact")
    bound = sum(1 for b in builds if b.build_precision == "not before")
    w("| measurement | count |")
    w("|---|---:|")
    w("| distinct builds | %d |" % len(builds))
    w("| executables on disc | %d |"
      % sum(len(b.held_as) for b in builds))
    w("| builds whose linker wrote a date | %d |" % exact)
    w("| builds stating a lower bound only | %d |" % bound)
    w("| builds stating no date at all | %d |"
      % (len(builds) - exact - bound))
    w("")
    containers = collections.Counter(b.container for b in builds)
    w("Containers: " + ", ".join("**%s** %d" % kv
                                 for kv in sorted(containers.items())) + ".")
    w("")
    w("---")
    w("")
    last_title = None
    for b in builds:
        if b.title != last_title:
            last_title = b.title
            w("")
            w("## %s" % (b.title or "Unattributed"))
            w("")
            w("| Platform | Type | Region | Executable | Size | "
              "Build date | Precision | SHA-256 | Held as |")
            w("|---|---|---|---|---:|---|---|---|---|")
        w("| %s | %s | %s | `%s` | %s | %s | %s | `%s` | %s |" % (
            b.platform or "?", b.build_type or "?", b.region or "?",
            _md_escape(b.exe_name), "{:,}".format(b.size or 0),
            b.build_date or "*not stated*", b.build_precision or "--",
            b.sha256[:16], _md_escape("; ".join(b.held_as[:2]))))
    w("")
    w("---")
    w("")
    w("## Builds sharing one executable")
    w("")
    # **Two paths inside one directory are not two carriers.** Several PSP
    # trees were extracted twice, so `EBOOT.BIN` sits at the root *and* under
    # `PSP_GAME/SYSDIR/`. That is one acquisition holding one file twice, and
    # reporting it beside the genuine EA-129 case would bury the real finding
    # in twelve false ones.
    shared = [b for b in builds
              if len(set(h.split("/")[0] for h in b.held_as)) > 1]
    if not shared:
        w("None.")
    else:
        w("One build, several corpus directories. **Reported, never merged** "
          "-- the directories are different acquisitions and both records are "
          "true.")
        w("")
        for b in shared:
            w("* `%s` — %s" % (b.sha256[:16], b.label()))
            for h in b.held_as:
                w("    * `%s`" % h)
    w("")
    w("## Directories holding more than one build")
    w("")
    by_dir = collections.defaultdict(list)
    for b in builds:
        for h in b.held_as:
            by_dir[h.split("/")[0]].append(b)
    multi = {d: bs for d, bs in by_dir.items() if len(bs) > 1}
    if not multi:
        w("None.")
    for d in sorted(multi):
        w("* **%s** — %d executables" % (d, len(multi[d])))
        for b in sorted(multi[d], key=lambda x: x.build_date or ""):
            w("    * `%s` %-28s %s" % (b.sha256[:12], b.exe_name,
                                       b.build_date or "*undated*"))
    w("")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--write", action="store_true",
                    help="regenerate demo_provenance.json (nothing is written "
                         "without this)")
    ap.add_argument("--wanted", action="store_true",
                    help="which discs still matter")
    ap.add_argument("--identify", metavar="PATH",
                    help="name one executable from its bytes")
    ap.add_argument("--markdown", action="store_true",
                    help="regenerate DEMO_BUILD_DATABASE.md")
    ap.add_argument("--survey", metavar="DIR_OR_IMAGE",
                    help="open every disc image under a directory (or one "
                         "image) and report the Criterion releases on it")
    ap.add_argument("--no-digest", action="store_true",
                    help="with --survey: walk without hashing. Fast, and "
                         "every release is then INSUFFICIENT EVIDENCE.")
    args = ap.parse_args(argv)

    if args.survey:
        return run_survey(args.survey, digest=not args.no_digest)

    if args.identify:
        identify(args.identify)
        return 0

    prov = assemble()
    if args.wanted:
        wanted(prov)
        return 0
    if args.markdown:
        p = os.path.join(docs(), "DEMO_BUILD_DATABASE.md")
        with io.open(p, "w", encoding="utf-8") as fh:
            fh.write(build_database(prov))
        sys.stdout.write("wrote %s\n" % p)
        return 0
    report(prov)
    if args.write:
        p = os.path.join(docs(), carrier_mod.DATA)
        with io.open(p, "w", encoding="utf-8") as fh:
            json.dump(prov.to_json(), fh, indent=1, sort_keys=False)
            fh.write("\n")
        carrier_mod.forget()
        sys.stdout.write("\nwrote %s\n" % p)
    else:
        sys.stdout.write("\n(report only — pass --write to regenerate "
                         "%s)\n" % carrier_mod.DATA)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
