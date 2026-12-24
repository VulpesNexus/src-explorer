"""
srcsdk.knowledge.sourcehealth — is this game image the one SRC was measured on?

**Warn early, cheaply, and truthfully.** A modder can open a game, spend
twenty minutes in Blender and only then discover that their image is not one
SRC knows, or is one somebody has already patched — and the failure arrives
as a build refusal about their car. That is the wrong subject, at the wrong
time, and this module exists to say it at minute one instead.

Four states, and the distinction between the last two is the point
--------------------------------------------------------------------

``KNOWN_CLEAN``
    The boot executable is one this project has measured, and every file the
    vehicle authoring path reads matches the reference.

``KNOWN_MODIFIED``
    The boot executable is one this project has measured, and named files
    differ from it. **This is the only state that says the word modified**,
    and it says which files.

``SUPPORTED_UNVERIFIED``
    The executable is known, and the reference table carries no file digests
    for it -- so the build is supported and its cleanliness has not been
    established. Not a warning about the user's image; a statement about ours.

``UNKNOWN_BUILD``
    Nothing here recognizes the executable. **This is not "modded".** It is a
    build, region or revision nobody has fingerprinted, and calling it
    modified would be an accusation made out of our own ignorance — exactly
    the failure `core.identify` already refuses when it declines to let a
    structural sniff refute a filename.

What is checked, and why it is not the whole disc
-------------------------------------------------

Measured 2026-09-02 on an extracted retail SLUS-21050 tree (778 files,
2.67 GiB):

===============================================  =========  ==========
tier                                              files      cost
===============================================  =========  ==========
1  the boot executable — identity                       1     0.003 s
2  + every file under ``PVEH`` — the vehicles         243     0.157 s
3  + ``DATA`` — the value database and roster         256     0.461 s
===============================================  =========  ==========

So the whole answer costs under a fifth of a second, against roughly ten
seconds to hash the image. **The scope is what vehicle authoring reads**, not
the disc: a modder who has replaced a track has not invalidated their car
work, and telling them they have would be false. `scope` says so in the
result, so a widened scope later cannot be mistaken for a stricter finding on
the old one.

The reference table is `build_fingerprints.json` beside this module, generated
by `harnesses/hardening/fingerprints.py` from the corpus and shipped inside a
release — because a released Explorer has no corpus and this has to work
there, which is the only place it matters.

Every other held build (2026-10-24)
-----------------------------------
`build_fingerprints.json` carries eight builds, all Burnout 3 PS2, so every
other game -- retail discs included -- read *not checked*. A folder whose
boot executable that table does not carry is now checked against
`knowledge.heldbuilds` (`held_build_digests.json`), measured from the source
image of every build whose image link is PROVEN: every title, platform and
build type. Identification: the boot file `core.title.boot_file` names, by
digest; then the build's primary executable (a GameCube folder boots its
disc header, which an NKit extraction rewrites); then, for a DS cartridge
tree, which has no boot file, a sample of its files (`_by_witnesses`). A
versioned folder (`v1.00`, `v2.00`) is checked version by version.
`check_image` asks the same of a disc image or a `.nds`, file by file from
its extents. The default scope is the boot executable and every file of at
most `HELD_SCOPE_BYTES`; the sentence counts what it left out.

**Retail and held copy stay apart** (`Health.reference`): a retail build
that matches is *this release*; a prototype or demo that matches is named as
one, and its sentences never speak of a retail disc or of *the game as it
shipped*. The four states are unchanged: the reference is a
field, not a fifth state, because what a person may do next is the same.

Stdlib-only.
"""
import collections
import hashlib
import io
import json
import os
from ..core.counts import counted, plural

KNOWN_CLEAN = "KNOWN_CLEAN"
KNOWN_MODIFIED = "KNOWN_MODIFIED"
SUPPORTED_UNVERIFIED = "SUPPORTED_UNVERIFIED"
UNKNOWN_BUILD = "UNKNOWN_BUILD"

#: The states a user may keep working in. All of them: **browsing is never
#: blocked** and neither is authoring. What changes is what the user was told.
ALL_STATES = (KNOWN_CLEAN, KNOWN_MODIFIED, SUPPORTED_UNVERIFIED,
              UNKNOWN_BUILD)

# An unlisted build keeps UNKNOWN_BUILD as its state, with one of these
# evidence grades in Health.classification. The adapter badges both fields.
CLASSIFICATIONS = ("UNKNOWN_INTACT", "DAMAGED", "CANT_TELL")
ALL_WORDS = ALL_STATES + CLASSIFICATIONS

#: Only this one warrants an interruption. The other three are a line in the
#: status bar: a warning shown on the ordinary case is one users learn to
#: dismiss, and it is then unavailable for the case that matters — the same
#: argument `core.attestation` makes for not warning about polymorphism.
WARN_STATES = (KNOWN_MODIFIED,)

_HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = os.path.join(_HERE, "build_fingerprints.json")

#: How much of each SHA-256 the table stores. 16 hex characters is 64 bits;
#: this is a change detector over a few hundred files, not a signature, and
#: the full digest quadruples the table for nothing.
DIGEST_CHARS = 16

#: `reference` (2026-10-24) says what a verdict was measured against:
#: `"retail"` (the retail disc's files), `"held copy"` (the files of the copy
#: SRC holds of a prototype or a demo), or `""` (nothing was compared). A
#: match against a held prototype is not a statement about a retail disc, and
#: the field keeps the two apart for every reader rather than in the sentence
#: alone. It defaults to `""`, so a caller that builds a `Health` with the
#: eleven older fields is unchanged.
Health = collections.namedtuple(
    "Health", "state build serial region label checked differing missing "
              "scope seconds sentence reference classification evidence",
    defaults=("", "", ()))

#: The two values `Health.reference` takes when something was compared.
RETAIL_REFERENCE = "retail"
HELD_REFERENCE = "held copy"


def _sha(path, chars=DIGEST_CHARS):
    h = hashlib.sha256()
    with io.open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:chars]


def table(path=None):
    """The shipped reference table, or `{}` when it is not there."""
    try:
        with io.open(path or TABLE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:                                        # noqa: BLE001
        return {}


def _boot_of(root):
    """`(name, path)` of the build's boot executable, or `(None, None)`.

    Chosen by the shape a PlayStation 2 boot file has rather than by a list,
    so a region this table has never seen is still identified.
    """
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return None, None
    for name in names:
        stem = name.upper()
        if stem.startswith(("SLUS", "SLES", "SLPM", "SLAJ", "SLKA", "SCES",
                            "SCUS")) and os.path.isfile(
                                os.path.join(root, name)):
            return name, os.path.join(root, name)
    return None, None


def _row_for(ref, digest):
    """The reference row whose boot executable hashes to `digest`, or `None`.

    One lookup, read by `check` and by `identity`, so *"which build is this"*
    has one answer however it is asked.
    """
    for entry in ref.get("builds") or ():
        if (entry.get("boot") or {}).get("sha256") == digest:
            return entry
    return None


#: What a caller records so it can recognize a build again later.
#:
#: `serial` and `region` are the reference table's, and `""` when the table
#: does not carry the build -- they are what SRC has *measured* about it, and
#: neither is inferred from the folder or the file name here.
#:
#: `label` is the build's name for a person: the table's own, falling back to
#: the **boot executable's file name**, which every build states whether or
#: not anybody has fingerprinted it. That fall-back is why it is not
#: `Health.label`, which is always the file name; a sentence that has to tell
#: two builds apart on screen needs the best name available for each.
#:
#: `boot_sha256` is the identity. It is the same 16-character digest the
#: reference table is matched on (`DIGEST_CHARS`), so one primitive answers
#: both questions and a recorded digest can be compared with a table row's.
Identity = collections.namedtuple("Identity",
                                  "serial region label boot_sha256")


def identity(root, path=None):
    """Which build is in this extracted folder -- `Identity`, or `None`.

    **The public door in front of `_boot_of`.** A caller that wants to *keep*
    a build's identity -- `model.vehicleproject`'s `authored_against` header,
    and the Explorer comparing it with the game open today -- was reaching
    into the private helper and hashing the file itself, which is two owners
    for the one question this module exists to answer. `None` means there is
    no PlayStation 2 boot executable here, which is the same thing `check`
    reports as `UNKNOWN_BUILD` with no build named.

    **It hashes the boot executable every call and holds no cache**, and that
    is the point rather than an oversight. It is tier 1 of the table above:
    measured 0.0035 s on the 4,073,816-byte SLUS-21050 boot executable
    (2026-09-12, this machine), so a surface may ask on every refresh. The
    cache `check` keeps is keyed on `_stamp`, whose stated residual is that a
    size- and mtime-preserving replacement evades it; an identity that
    inherited that residual could answer *the same build* about a file that
    had been swapped, which is exactly the claim a caller asks this for.
    """
    name, boot = _boot_of(root)
    if boot is None:
        return None
    digest = _sha(boot)
    row = _row_for(table(path), digest) or {}
    return Identity(row.get("serial") or "", row.get("region") or "",
                    row.get("label") or name, digest)


#: `{(root, deep): (stamp, Health)}`. Cleared by `forget`.
_CACHE = {}


def _stamp(root, files):
    """What has to be the same for a previous answer to still hold.

    **A path is not a key.** Caching on the folder alone would let a modder
    replace a `.bgv` in the game they have open and go on being told the game
    is clean — which is the one sentence this module exists to get right. So
    the key is every checked file's `(path, size, mtime_ns)`, which a
    replacement changes.

    The residual, stated rather than hidden: a replacement that keeps both the
    byte count *and* the modification time evades this, as it evades every
    stat-based cache. Nothing here claims otherwise, and `check(..., fresh=
    True)` re-hashes.
    """
    parts = []
    for rel in sorted(files):
        p = os.path.join(root, rel.replace("/", os.sep))
        try:
            st = os.stat(p)
            parts.append("%s|%d|%d" % (rel, st.st_size, st.st_mtime_ns))
        except OSError:
            parts.append("%s|-" % rel)
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def forget(root=None):
    """Drop the cached answer for `root`, or for everything."""
    if root is None:
        _CACHE.clear()
        return
    key = os.path.abspath(root)
    for k in [k for k in _CACHE if k[0] == key]:
        del _CACHE[k]


def check(root, path=None, deep=False, fresh=False, held=None):
    """`Health` for an extracted build directory.

    `deep` widens the scope from the vehicle tree to every file the table
    carries. It is the "more information" button, not the default.

    `held` names another held-build table (`knowledge.heldbuilds.PATH` when
    `None`), for a test that plants one.

    **Cached on the files, not on the folder.** Measured 2026-09-02 on a
    242-file vehicle tree: 1.033 s cold, 0.155 s warm-from-the-OS, and
    0.0004 s from this cache — and the cache is invalidated by any checked
    file's size or modification time changing. `fresh=True` skips it.
    """
    import time
    started = time.time()
    ref = table(path)
    name, boot = _boot_of(root)
    scope = "every file the vehicle authoring path reads"
    digest = _sha(boot) if boot is not None else ""
    row = _row_for(ref, digest) if digest else None
    if row is None:
        # **Every other held build answers from `knowledge.heldbuilds`**
        # (2026-10-24). The table above is the vehicle-authoring scope of
        # eight Burnout 3 PS2 builds and keeps answering for them exactly as
        # it did; everything else -- every title, platform and build type SRC
        # holds a proven image of -- was *not checked* until then.
        held_answer = _held(root, deep, fresh, held, started)
        if held_answer is not None:
            return held_answer
    if boot is None:
        return Health(UNKNOWN_BUILD, None, None, None, None, 0, (), (),
                      scope, time.time() - started, NO_BOOT_SENTENCE)
    if row is None:
        return Health(
            UNKNOWN_BUILD, None, None, None, name, 1, (), (), scope,
            time.time() - started, UNMEASURED_SENTENCE)

    files = dict(row.get("files") or {})
    if not files:
        return Health(
            SUPPORTED_UNVERIFIED, row.get("id"), row.get("serial"),
            row.get("region"), name, 1, (), (), scope,
            time.time() - started,
            "SRC knows this release (%s) and has no fingerprints of its "
            "files, so it cannot say whether anything in it has been changed."
            % (row.get("label") or row.get("serial") or row.get("id")))

    if not deep:
        files = dict((rel, d) for rel, d in files.items()
                     if rel.upper().startswith("PVEH/"))
        if not files:
            files = dict(row.get("files") or {})
            scope = "every file SRC has a fingerprint of"
    else:
        scope = "every file SRC has a fingerprint of"

    key = (os.path.abspath(root), bool(deep))
    stamp = _stamp(root, files)
    if not fresh:
        cached = _CACHE.get(key)
        if cached is not None and cached[0] == stamp:
            return cached[1]._replace(seconds=time.time() - started)
    reference = (RETAIL_REFERENCE if "(Retail)" in (row.get("id") or "")
                 else HELD_REFERENCE)

    differing, missing, checked = [], [], 0
    for rel in sorted(files):
        p = os.path.join(root, rel.replace("/", os.sep))
        if not os.path.isfile(p):
            missing.append(rel)
            continue
        checked += 1
        if _sha(p) != files[rel]:
            differing.append(rel)

    seconds = time.time() - started
    if differing or missing:
        answer = Health(
            KNOWN_MODIFIED, row.get("id"), row.get("serial"), row.get("region"),
            name, checked, tuple(differing), tuple(missing), scope, seconds,
            _modified_sentence(row, differing, missing, checked)
            if reference == RETAIL_REFERENCE else
            _held_modified_sentence(row.get("label") or row.get("id"),
                                    _kind_word(row.get("id")), differing,
                                    missing, checked),
            reference, "DAMAGED",
            (_changed(differing, missing),))
    else:
        answer = Health(
            KNOWN_CLEAN, row.get("id"), row.get("serial"), row.get("region"),
            name, checked, (), (), scope, seconds,
            _retail_clean_sentence(checked, 0)
            if reference == RETAIL_REFERENCE else
            _held_clean_sentence(_kind_word(row.get("id")), checked, 0),
            reference)
    _CACHE[key] = (stamp, answer)
    return answer


# ------------------------------------------------- every other held build ---
#: The sentence for a folder in which nothing boots. It names every platform
#: SRC recognizes rather than only the PlayStation 2, and keeps the clause the
#: older sentence had, because the PS2 is still the first thing looked for.
NO_BOOT_SENTENCE = (
    "There is no PlayStation 2 boot executable in this folder, and no other "
    "boot file SRC recognizes -- default.xbe, default.xex, boot.bin, "
    "PSP_GAME/SYSDIR/EBOOT.BIN, or a DS cartridge's files -- so SRC cannot "
    "tell which build it is.")

#: The sentence for a boot executable no table carries (`UNKNOWN_BUILD`).
UNMEASURED_SENTENCE = (
    "SRC has not measured this build of the game. That is not the "
    "same as saying it has been modified -- it may be a region or a "
    "revision nobody has fingerprinted. SRC opens it like any other; "
    "it cannot tell you whether anything in it has already been "
    "changed.")

#: What a verdict means for somebody building from the game. A sentence of
#: its own since 2026-12-23: `Health.sentence` is what the game is, which a
#: surface that only shows files also says, and this is the consequence for a
#: surface that authors. `authoring_note` is the door.
AUTHORING_NOTES = {
    KNOWN_MODIFIED: (
        "You can carry on. What it means is that anything you author here "
        "starts from somebody else's changes rather than from the game as it "
        "shipped, and a patch built from it may refuse to apply to a clean "
        "copy.\n\n"
        "For authoring you can rely on, start from a clean copy of the game."),
}


def authoring_note(health):
    """What this verdict means for authoring, or `""`."""
    return AUTHORING_NOTES.get(getattr(health, "state", ""), "")

#: The held table's default scope: the boot executable and every file of at
#: most this many bytes. `deep=True` reads every file. Chosen on 2026-10-24
#: from the measurement in `knowledge.heldbuilds.SCOPE_NOTE`: it is what a
#: folder can be checked against in about a second cold, and it covers the
#: parameter, vehicle, front-end and text files a modder edits; it leaves
#: out world, video and audio streams, which the sentence then counts.
HELD_SCOPE_BYTES = 1 << 20


def _kind_word(build_id):
    """`prototype` or `demo`, from the corpus name, for a sentence."""
    text = build_id or ""
    if "(Demo)" in text:
        return "demo"
    if "(Prototype)" in text:
        return "prototype"
    return "pre-release"


def _changed(differing, missing):
    return counted(len(differing) + len(missing),
                   "fingerprinted file differs or is missing",
                   "fingerprinted files differ or are missing")


def _scope_tail(skipped):
    if not skipped:
        return ""
    return (" The %s on it (over %d MB: worlds, video, audio) "
            "%s not read for this answer."
            % (counted(skipped, "larger file"), HELD_SCOPE_BYTES >> 20,
               plural(skipped, "was", "were")))


# **SRC holds fingerprints and not the games** (2026-12-23). These sentences
# said *its own copy of this build* and *SRC's held copy*, and a person reads
# that as a copy of the game shipped with the program. What is compared is a
# table of digests, so that is the word. A clean sentence does not repeat the
# build's name: `Health.label` carries it and every page shows it.
def _all_match(checked):
    return ("the one file it checked matches its fingerprint" if checked == 1
            else "all %d files it checked match its fingerprints" % checked)


def _held_clean_sentence(kind, checked, skipped):
    return ("SRC knows this %s: %s. Being a %s, it differs from the game as "
            "it was sold.%s" % (kind, _all_match(checked), kind,
                                _scope_tail(skipped)))


def _retail_clean_sentence(checked, skipped):
    return ("SRC knows this release: %s.%s"
            % (_all_match(checked), _scope_tail(skipped)))


def _held_modified_sentence(label, kind, differing, missing, checked):
    """`_modified_sentence` for a prototype or a demo: same counts, same
    denominator rule, and no claim about a retail disc or *the game as it
    shipped*, which a pre-release build never was."""
    what = []
    if differing:
        what.append(counted(len(differing), "file differs", "files differ"))
    if missing:
        what.append(counted(len(missing), "file is not there",
                            "files are not there"))
    named = ", ".join((list(differing) + list(missing))[:4])
    if len(differing) + len(missing) > 4:
        named += ", and others"
    if missing:
        tail = "out of the %s SRC has fingerprints of; %d of those %s" % (
            counted(checked + len(missing), "file"), checked,
            plural(checked, "was there to compare", "were there to compare"))
    else:
        tail = "out of %d checked" % checked
    return (
        "This copy does not match SRC's fingerprints of %s, a %s: %s (%s), "
        "%s. A file was changed, damaged when it was extracted, or comes from "
        "another build, so what SRC says about this %s may not hold here. "
        "Extract the %s again to compare."
        % (label, kind, ", ".join(what), named, tail, kind, kind))


def _listing(root):
    """`{folded "/PATH": real path}` for every file under `root`, outside the
    project's reserved directories (`core.corpus.RESERVED_DIRS`)."""
    from ..core import corpus
    out = {}
    for base, dirs, names in os.walk(root):
        rel = os.path.relpath(base, root)
        if rel == ".":
            dirs[:] = [d for d in dirs if d not in corpus.RESERVED_DIRS]
            prefix = ""
        else:
            prefix = "/" + rel.replace(os.sep, "/")
        for n in names:
            out[(prefix + "/" + n).upper()] = os.path.join(base, n)
    return out


def _by_witnesses(listing, candidates):
    """The cartridge row a boot-less tree holds, judged as
    `knowledge.retaildigests.identify` judges a retail folder: a fixed sample
    of each row's small files, 85% of those present matching, at least
    `WITNESS_MIN` compared. Rows sharing the best share all come back."""
    from . import heldbuilds, retaildigests
    import hashlib as _h
    scored = []
    for row in candidates:
        picks = sorted(
            (_h.sha256(p.upper().encode("utf-8")).hexdigest(), p, sha)
            for p, (sha, size) in heldbuilds.files(row).items()
            if size <= retaildigests.WITNESS_BYTES)
        compared = matched = 0
        for _k, p, sha in picks[:retaildigests.WITNESSES]:
            real = listing.get(p.upper())
            if real is None:
                continue
            compared += 1
            matched += _sha(real) == sha
        if compared >= retaildigests.WITNESS_MIN and \
                matched >= retaildigests.IDENTIFY_SHARE * compared:
            scored.append((matched / float(compared), row))
    if not scored:
        return []
    best = max(s for s, _r in scored)
    return [r for s, r in scored if s == best]


def _by_primary(listing, rows):
    """The rows whose **primary executable** (`primary_path`, the file whose
    digest is the accession's primary build) this folder holds unchanged.

    Asked only when the boot file named no row. It is not the same question
    asked twice: on GameCube the boot file is `boot.bin`, the disc header,
    and the executable is `main.dol`; a header an extractor rewrote leaves the
    program the same. Each distinct path is hashed once."""
    from . import heldbuilds
    digests = {}
    out = []
    for row in rows:
        path = row.get("primary_path") or ""
        if not path or path == row.get("boot"):
            continue
        real = listing.get(path.upper())
        if real is None:
            continue
        if real not in digests:
            digests[real] = _sha(real)
        want = heldbuilds.files(row).get(path, ("", 0))[0]
        if want and digests[real] == want:
            out.append(row)
    return out


#: A GameCube disc's **layout records**, which `bin.discimage.walk`
#: synthesizes (they have no name on the medium) and whose bytes depend on
#: where the image placed each file rather than on any file. Measured
#: 2026-10-24 on the two NTSC-U GameCube folders (GB4E, GBOE), extracted from
#: NKit images: `boot.bin` differs from the held image's only by `NKIT v01`
#: at 0x200, and `fst.bin` only in each entry's offset field (2,536 bytes,
#: field 1 of 703 entries); every file both describe is the held image's.
#: They are not compared: a layout is not a build's content.
LAYOUT_RECORDS = {"gc": ("/BOOT.BIN", "/FST.BIN")}


def _scope(row, boot_rel, deep):
    """The reference files one check reads: all of them when `deep`, else
    the boot executable and every file of at most `HELD_SCOPE_BYTES`; never
    a platform's `LAYOUT_RECORDS`."""
    from . import heldbuilds
    ref = heldbuilds.files(row)
    layout = LAYOUT_RECORDS.get(row.get("platform") or "", ())
    if deep:
        return dict((p, v) for p, v in ref.items()
                    if p.upper() not in layout)
    return dict((p, v) for p, v in ref.items()
                if p.upper() not in layout
                and (v[1] <= HELD_SCOPE_BYTES
                     or p.upper() == (boot_rel or "").upper()))


def _skipped(row, scope):
    """How many files the default scope left out for their size."""
    from . import heldbuilds
    return sum(1 for p, (_d, size) in heldbuilds.files(row).items()
               if size > HELD_SCOPE_BYTES and p not in scope)


def _compare(row, listing, boot_rel, deep):
    """`(scope_files, checked, differing, missing, skipped)` for one row."""
    from . import heldbuilds
    ref = heldbuilds.files(row)
    scope = _scope(row, boot_rel, deep)
    differing, missing, checked = [], [], 0
    for p in sorted(scope, key=lambda q: q.upper()):
        real = listing.get(p.upper())
        if real is None:
            missing.append(p.lstrip("/"))
            continue
        checked += 1
        sha, size = scope[p]
        try:
            same = os.path.getsize(real) == size and _sha(real) == sha
        except OSError:
            same = False
        if not same:
            differing.append(p.lstrip("/"))
    return scope, checked, differing, missing, _skipped(row, scope)


def _unlisted(source, kind, held, started):
    """An unlisted build's bounded verdict, with its evidence in the result."""
    import time
    from . import buildsubmission
    a = buildsubmission.assess(source, kind=kind, held=held)
    if a.verdict == buildsubmission.UNKNOWN_INTACT:
        sentence = ("SRC has no record of this release, and found nothing "
                    "wrong in the %d files it read. That is not the same as "
                    "saying it has been modified. %s"
                    % (len(a.files), buildsubmission.INVITATION))
    elif a.verdict == buildsubmission.DAMAGED:
        sentence = ("This copy looks damaged: %s. Copy the disc again, or "
                    "extract it again, before you rely on it." % (
                        "its program is not whole" if a.files else
                        "some of its files cannot be read"))
    else:
        near = ""
        if a.closest:
            row, same, _shared, different, missing = a.closest
            near = (" Beside %s, the nearest release it knows, %d of its "
                    "files are the same, %d differ, and %d are missing." % (
                        row.get("serial") or "another release", same,
                        different, missing))
        sentence = ("SRC cannot tell whether this is a release it does not "
                    "know or a damaged copy of one.%s That is not the same as "
                    "saying it has been modified. If something does not open, "
                    "copy the disc again." % near)
    return Health(UNKNOWN_BUILD, None, a.serial or None, a.region or None,
                  a.boot.rsplit("/", 1)[-1] or None, len(a.files), (), (),
                  "every file SRC could walk in this build",
                  time.time() - started, sentence, "", a.verdict, a.evidence)


def _held(root, deep, fresh, held, started):
    """`Health` from the held-build table, or `None` when this folder has
    nothing a build is identified by (no boot file, no cartridge, no
    versions), which `check` then reports as it always has."""
    import time
    from ..core import corpus, title
    from . import heldbuilds
    if not root or not os.path.isdir(root):
        return None
    boot = title.boot_file(root)
    if not boot and not title.is_cartridge_tree(root):
        versions = corpus.version_dirs(root)
        if not versions:
            return None
        return _versions(root, versions, deep, fresh, held, started)
    listing = _listing(root)
    boot_rel = ""
    if boot:
        boot_rel = "/" + os.path.relpath(boot, root).replace(os.sep, "/")
        candidates = heldbuilds.by_boot(_sha(boot), held)
        if not candidates:
            candidates = _by_primary(listing, heldbuilds.rows(held))
    else:
        candidates = _by_witnesses(listing, [
            r for r in heldbuilds.rows(held) if r.get("cartridge")])
    name = os.path.basename(boot) if boot else None
    scope_words = ("every file SRC has a fingerprint of" if deep else
                   "the boot executable and every file of at most %d MB that "
                   "SRC has a fingerprint of" % (HELD_SCOPE_BYTES >> 20))
    if not candidates:
        return _unlisted(root, "folder", held, started)
    key = (os.path.abspath(root), bool(deep), "held")
    best = None
    for row in candidates:
        scope = _scope(row, boot_rel, deep)
        stamp = _stamp(root, [p.lstrip("/") for p in scope]) + row["id"]
        cached = _CACHE.get(key)
        if not fresh and cached is not None and cached[0] == stamp:
            return cached[1]._replace(seconds=time.time() - started)
        result = _compare(row, listing, boot_rel, deep)
        faults = len(result[2]) + len(result[3])
        if best is None or faults < best[0]:
            best = (faults, row, result, stamp)
    _faults, row, (scope, checked, differing, missing, skipped), stamp = best
    if _faults >= max(8, int(0.05 * max(1, checked))):
        # A shared boot executable does not turn a pervasively different disc
        # into a damaged copy of this row. Inspect the whole build instead.
        return _unlisted(root, "folder", held, started)
    retail = heldbuilds.is_retail(row)
    reference = RETAIL_REFERENCE if retail else HELD_REFERENCE
    label = heldbuilds.label(row)
    kind = _kind_word(row.get("id"))
    seconds = time.time() - started
    if differing or missing:
        sentence = (_modified_sentence({"label": label}, differing, missing,
                                       checked) if retail else
                    _held_modified_sentence(label, kind, differing, missing,
                                            checked))
        answer = Health(KNOWN_MODIFIED, row.get("id"), row.get("serial"),
                        row.get("region"), name, checked, tuple(differing),
                        tuple(missing), scope_words, seconds, sentence,
                         reference, "DAMAGED",
                         (_changed(differing, missing),))
    else:
        sentence = (_retail_clean_sentence(checked, skipped) if retail
                    else _held_clean_sentence(kind, checked, skipped))
        answer = Health(KNOWN_CLEAN, row.get("id"), row.get("serial"),
                        row.get("region"), name, checked, (), (),
                        scope_words, seconds, sentence, reference)
    _CACHE[key] = (stamp, answer)
    return answer


def check_image(image, deep=False, fresh=False, held=None):
    """`Health` for a **disc image or cartridge** against the held table.

    An image answered nothing until 2026-10-24 (`adapter.Session.
    check_health` returned no task for one), so a game opened as its `.iso`
    read *not checked* whatever it was. The image is walked
    (`bin.discimage.walk`, the walker the held table was measured with) and
    each file in scope is hashed from its own extent; nothing is extracted.

    Identification, strongest first: a cartridge's whole-ROM digest (its
    `PROVEN (cartridge)` identity); the boot file a row names, read from the
    image; the row's primary executable. A row of a **component** build (a
    demo inside a magazine disc's subdirectory) is matched only when the
    image is that build's own -- its paths are relative to the subdirectory,
    and a compilation disc opened whole is not that build.

    Cached on the image's size and modification time, the residual
    `model.gamesource._stale` states for the same key.
    """
    import hashlib
    import time
    from ..bin import discimage
    from . import heldbuilds
    started = time.time()
    try:
        st = os.stat(image)
        img = discimage.identify(image)
        walked = discimage.walk(img, fold=False)
    except Exception:                                        # noqa: BLE001
        walked = []
    scope_words = ("every file SRC has a fingerprint of" if deep else
                   "the boot executable and every file of at most %d MB that "
                   "SRC has a fingerprint of" % (HELD_SCOPE_BYTES >> 20))
    if not walked:
        return _unlisted(image, "disc", held, started)
    key = (os.path.abspath(image), bool(deep), "image")
    stamp = "%d|%d" % (st.st_size, st.st_mtime_ns)
    cached = _CACHE.get(key)
    if not fresh and cached is not None and cached[0] == stamp:
        return cached[1]._replace(seconds=time.time() - started)
    entries = {}
    for path, size, where in walked:
        p = "/" + path.lstrip("/")
        entries[p.upper()] = (p, int(size), discimage.data_offset(img, where))
    rows = heldbuilds.rows(held)
    with discimage.open_image(image) as fh:
        digests = {}

        def sha_of(folded):
            if folded not in digests:
                _p, size, offset = entries[folded]
                h = hashlib.sha256()
                fh.seek(offset)
                left = size
                while left > 0:
                    try:
                        block = fh.read(min(1 << 22, left))
                    except OSError:         # a damaged block of a compressed
                        break               # image: the file is not whole
                    if not block:
                        break
                    h.update(block)
                    left -= len(block)
                digests[folded] = h.hexdigest()[:DIGEST_CHARS] \
                    if left == 0 else ""
            return digests[folded]

        def on_image(r, p):
            """Where a row's path is on this image: below the component's
            directory, or (for a component folder that also holds the
            disc's root files) at the root; `None` when neither."""
            for key in (((r.get("component") or "") + p).upper(),
                        p.upper()):
                if key in entries:
                    return key
            return None

        candidates = []
        if img.container == discimage.NDS:
            whole = hashlib.sha256()
            fh.seek(0)
            for block in iter(lambda: fh.read(1 << 22), b""):
                whole.update(block)
            candidates = [r for r in rows if r.get("cartridge")
                          and r.get("primary_build") == whole.hexdigest()]
        for field, digest_field in (("boot", "boot_sha"),
                                    ("primary_path", None)):
            if candidates:
                break
            for r in rows:
                if not r.get(field):
                    continue
                path = on_image(r, r.get(field))
                if path is None:
                    continue
                want = (r.get(digest_field) if digest_field else
                        heldbuilds.files(r).get(r.get(field), ("", 0))[0])
                if want and sha_of(path) == want:
                    candidates.append(r)
        if not candidates:
            answer = _unlisted(image, "disc", held, started)
            _CACHE[key] = (stamp, answer)
            return answer
        best = None
        for r in candidates:
            scope = _scope(r, r.get("boot"), deep)
            differing, missing, checked = [], [], 0
            for p in sorted(scope, key=lambda q: q.upper()):
                where = on_image(r, p)
                got = entries.get(where) if where else None
                if got is None:
                    missing.append(p.lstrip("/"))
                    continue
                checked += 1
                sha, size = scope[p]
                if got[1] != size or sha_of(where) != sha:
                    differing.append(p.lstrip("/"))
            skipped = _skipped(r, scope)
            faults = len(differing) + len(missing)
            if best is None or faults < best[0]:
                best = (faults, r, checked, differing, missing, skipped)
    _f, row, checked, differing, missing, skipped = best
    if _f >= max(8, int(0.05 * max(1, checked))):
        return _unlisted(image, "disc", held, started)
    retail = heldbuilds.is_retail(row)
    reference = RETAIL_REFERENCE if retail else HELD_REFERENCE
    label = heldbuilds.label(row)
    kind = _kind_word(row.get("id"))
    name = (row.get("boot") or "").rsplit("/", 1)[-1] or None
    if differing or missing:
        sentence = (_modified_sentence({"label": label}, differing, missing,
                                       checked) if retail else
                    _held_modified_sentence(label, kind, differing, missing,
                                            checked))
        answer = Health(KNOWN_MODIFIED, row.get("id"), row.get("serial"),
                        row.get("region"), name, checked, tuple(differing),
                        tuple(missing), scope_words, time.time() - started,
                         sentence, reference, "DAMAGED",
                         (_changed(differing, missing),))
    else:
        sentence = (_retail_clean_sentence(checked, skipped) if retail
                    else _held_clean_sentence(kind, checked, skipped))
        answer = Health(KNOWN_CLEAN, row.get("id"), row.get("serial"),
                        row.get("region"), name, checked, (), (), scope_words,
                        time.time() - started, sentence, reference)
    _CACHE[key] = (stamp, answer)
    return answer


def _versions(root, versions, deep, fresh, held, started):
    """One answer for a versioned folder (`v1.00`, `v2.00`): each version is
    checked as the build it is, and the folder is clean only when every one
    is. Paths are named with their version, so a differing file says which
    disc it is on."""
    import time
    parts = []
    for v in versions:
        h = check(os.path.join(root, v), deep=deep, fresh=fresh, held=held)
        parts.append((v, h))
    states = [h.state for _v, h in parts]
    if KNOWN_MODIFIED in states:
        state = KNOWN_MODIFIED
    elif all(s == KNOWN_CLEAN for s in states):
        state = KNOWN_CLEAN
    else:
        state = UNKNOWN_BUILD
    refs = set(h.reference for _v, h in parts if h.reference)
    sentence = " ".join("%s: %s" % (v, h.sentence.replace("\n\n", " "))
                        for v, h in parts)
    return Health(
        state, os.path.basename(os.path.normpath(root)), None, None, None,
        sum(h.checked for _v, h in parts),
        tuple("%s/%s" % (v, p) for v, h in parts for p in h.differing),
        tuple("%s/%s" % (v, p) for v, h in parts for p in h.missing),
        "each version folder, as its own build: " + (parts[0][1].scope or ""),
        time.time() - started, sentence,
        refs.pop() if len(refs) == 1 else "")


def _modified_sentence(row, differing, missing, checked):
    """Plain English, naming what differs and what it means for the user.

    **The denominator is what the reference expects, and not what happened to
    be there** (register RC-A4; Stage 6 lane 6-4 finding 1). `checked` counts
    only the files that were present to compare -- the loop above increments
    it after the `isfile` test -- so a folder holding one of the reference's
    242 files read *"1 file(s) differ, 241 file(s) are not there, out of 1
    checked"*: a denominator that excludes the very files the same sentence
    has just counted, and one that made a mostly-empty folder read as an
    almost-complete check.

    The reference names `checked + len(missing)` files in this scope, and that
    is the number both counts are out of. How many of them were there to
    compare is a second fact and is carried beside the first rather than
    folded into it, so neither number has to stand for the other. A folder
    with nothing missing keeps the sentence it already had, because there the
    two denominators are the same number and a second clause would only be
    noise.
    """
    what = []
    if differing:
        what.append(counted(len(differing), "file differs", "files differ"))
    if missing:
        what.append(counted(len(missing), "file is not there",
                            "files are not there"))
    named = ", ".join((list(differing) + list(missing))[:4])
    if len(differing) + len(missing) > 4:
        named += ", and others"
    if missing:
        tail = "out of the %s SRC has fingerprints of; %d of those %s" % (
            counted(checked + len(missing), "file"), checked,
            plural(checked, "was there to compare", "were there to compare"))
    else:
        tail = "out of %d checked" % checked
    return (
        "This copy does not match SRC's fingerprints of %s: %s (%s), %s. "
        "What it shows is this copy, not the game as it shipped."
        % (row.get("label") or row.get("serial"), ", ".join(what), named,
           tail))
