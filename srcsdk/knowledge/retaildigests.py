"""
srcsdk.knowledge.retaildigests -- every file on every held retail disc, by
digest, and the check an author's source files are held to.

    v = retaildigests.check("SLUS-20497", read, ["/SYSTEM.CNF",
                                                 "/RACECARS/SPORT/SPORT.RCX"])
    v.state         RETAIL | DIFFERS | NOT_RETAIL
    v.refuses       True only for DIFFERS
    v.differing     ((path, yours, retail), ...)
    v.sentence      what to tell the person, in full
    retaildigests.is_retail(sha256)    # a file of any held retail disc?
    retaildigests.where(sha256)        # [(build id, path)]

**Why this exists (2026-10-23).** The question was what happens to a mod
authored from a corrupt or incorrect rip. Measured that day on damaged copies
of the retail SLUS-20497 and SLUS-21050 folders: a Burnout 2 patch built from
a damaged model was refused at install, with a sentence that told a person
holding a clean disc to *"start again from a clean disc image"*; and a
Burnout 3 package built from a `.BGV` with one flipped byte installed onto
the clean retail image and reported *"Applied and verified"*, carrying the
damaged byte. Nothing compared an author's source with the retail disc, so
nothing could say which side was wrong. This module is that comparison.

The table is `retail_file_digests.json` beside this module, written by
`tools.retaildigesttable` from the eleven held retail images (five Burnout
2, six Burnout 3) and re-derived from them by `tests/test_retaildigests`.

Three states, and why the third is not the second
--------------------------------------------------
``RETAIL``
    The folder is identified as a retail build, and every source file the
    caller named is that disc's file.
``DIFFERS``
    The folder is identified as a retail build, and a named source file is
    not that disc's file, or is not there. **The only state that refuses**,
    and it names each file with both digests.
``NOT_RETAIL``
    The folder is not identified as any held retail build. **No retail
    comparison is claimed**: a prototype, a demo or an unmeasured region is
    not a damaged rip, and saying so would be an accusation made out of the
    table's ignorance (`sourcehealth.UNKNOWN_BUILD`'s argument). An advisory.

How a folder is identified, and the measurement that set the rule
------------------------------------------------------------------
A folder is a retail build when its boot executable's catalog number names
that build (the caller's `serial`, read from the boot file name, which a
damaged executable keeps) **and** at least `IDENTIFY_SHARE` of a fixed
sample of that build's small files hold that build's bytes. The sample is
`WITNESSES` files of at most `WITNESS_BYTES`, chosen by the digest of their
path so the choice is stable and spread over the disc, never including the
boot executable or `SYSTEM.CNF`. A sampled file that is not in the folder is
not counted, so a partial extraction is judged on what it holds, and fewer
than `WITNESS_MIN` compared files identifies nothing.

Measured 2026-10-23 over every held PS2 build of both titles whose boot
executable is named like a retail one, every file of at most 4 MiB compared
(the rule's own 48-file sample gives 1.000, 1.000, 0.604, 0.604, 0.256 and
0.263 for the same rows, and `NOT_RETAIL` for all eight demos and the
`DNAT-20045` prototype, which boot a catalog number no retail disc has):

====================================================  ==============  ======
build                                                 retail row      share
====================================================  ==============  ======
each of the eleven retail builds                      its own         1.000
Burnout 2 (Prototype) (NTSC-U) (2002-08-31)           SLUS-20497      0.998
Burnout 2 (Prototype) (PAL) (2002-08-31)              SLES-51044      0.998
Burnout 3 (Prototype) (PAL) (2004-07-20)              SLES-52584      0.678
Burnout 3 (Prototype) (NTSC-U) (2004-07-20)           SLUS-21050      0.679
Burnout 2 (Prototype) (NTSC-U) (2002-07-27), (-29)    SLUS-20497      0.247
Burnout 2 (Prototype) (NTSC-U) (2002-08-05)           SLUS-20497      0.233
====================================================  ==============  ======

**The two 2002-08-31 prototypes are the retail disc with another executable
of the same length** (every one of the other 797 files is the retail one;
`/SLUS_204.97` is 2,463,152 bytes on both and differs). From digests and
sizes that is exactly what a retail rip with a damaged executable looks
like, and nothing in this table can tell the two apart. So they are
identified, which is true of every file but one, and the sentence for a
differing boot executable says that a pre-release build sharing the retail
disc's other files looks the same. It never says *"your rip is damaged"* of
an executable alone.

Stdlib-only; `reader()` imports `core.discfs` when it is handed an image.
"""
import collections
import hashlib
import io
import json
import os

#: Where the table lives, beside this module.
PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "retail_file_digests.json")

RETAIL = "RETAIL"
DIFFERS = "DIFFERS"
NOT_RETAIL = "NOT_RETAIL"
STATES = (RETAIL, DIFFERS, NOT_RETAIL)

#: The identification rule (module docstring, measured 2026-10-23).
#:
#: SUPERSEDED the same day, kept: `IDENTIFY_SHARE = 0.95`. A partial
#: extraction holds few witnesses (15 of 48 in a copy without `TRACKS/`), and
#: at 0.95 one witness that differed for any reason made a retail folder read
#: as `NOT_RETAIL`. 0.85 allows two of fifteen and stays far above the
#: highest non-retail share measured (0.604 in the sample, 0.679 over every
#: file, the 2004-07-20 Burnout 3 prototypes).
IDENTIFY_SHARE = 0.85
WITNESSES = 48
WITNESS_BYTES = 1 << 20
WITNESS_MIN = 12


def _load():
    try:
        with io.open(PATH, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"builds": []}


TABLE = _load()


def rows():
    """Every build row, in the table's order."""
    return list(TABLE.get("builds") or ())


def row(build_id):
    for r in rows():
        if r.get("id") == build_id:
            return r
    return None


def _norm_serial(serial):
    return (serial or "").strip().upper().replace("_", "-").replace(".", "")


def for_serial(serial):
    """The rows whose disc boots `serial` (`SLUS-20497`)."""
    want = _norm_serial(serial)
    return [r for r in rows() if _norm_serial(r.get("serial")) == want]


def _key(path):
    return "/" + (path or "").replace("\\", "/").lstrip("/").upper()


def _files(build_row):
    """`{folded path: (spelled path, sha256, bytes)}` for one row."""
    out = {}
    for path, (sha, size) in (build_row.get("files") or {}).items():
        out[_key(path)] = (path, sha, size)
    return out


def entry(build_row, path):
    """`(path as the disc spells it, sha256, bytes)`, or `None`."""
    return _files(build_row).get(_key(path))


def digest_of(build_row, path):
    """That build's SHA-256 for `path`, or `None` when its disc has none."""
    got = entry(build_row, path)
    return got[1] if got else None


_INDEX = None


def _index():
    global _INDEX
    if _INDEX is None:
        index = collections.defaultdict(list)
        for r in rows():
            for path, (sha, _size) in (r.get("files") or {}).items():
                index[sha].append((r.get("id"), path))
        _INDEX = dict(index)
    return _INDEX


def is_retail(sha256):
    """Is `sha256` the digest of a file on any held retail disc?"""
    return (sha256 or "").lower() in _index()


def where(sha256):
    """`[(build id, path)]`: every retail disc file with this digest."""
    return list(_index().get((sha256 or "").lower(), ()))


def label(build_row):
    """A build's name for a person: *Burnout 2 (NTSC-U) (SLUS-20497)*."""
    bid = build_row.get("id") or ""
    bits = [b for b in bid.replace(" (Retail)", "").replace(" (PS2)", "")
            .split(" (") if b]
    if not bits:
        return build_row.get("serial") or "this build"
    return bits[0] + "".join(" (" + b for b in bits[1:])


# ------------------------------------------------------------------ reading
def _sha(data):
    return hashlib.sha256(data).hexdigest()


def reader(where_):
    """`read(disc path) -> bytes` (raises `OSError` when absent) for an
    extracted folder or a disc image, looked up case-insensitively."""
    if os.path.isdir(where_):
        listing = {}
        for base, dirs, names in os.walk(where_):
            rel = os.path.relpath(base, where_)
            if rel.split(os.sep)[0] in (".srcsdk", ".DLC"):
                dirs[:] = []
                continue
            for n in names:
                p = n if rel == "." else os.path.join(rel, n)
                listing[_key(p.replace(os.sep, "/"))] = os.path.join(base, n)

        def read(path):
            got = listing.get(_key(path))
            if got is None:
                raise OSError("%s is not in this folder" % path)
            with io.open(got, "rb") as fh:
                return fh.read()
        return read
    from ..core import discfs
    entries = dict((_key(e.internal_path), e) for e in discfs.entries(where_))

    def read_image(path):
        got = entries.get(_key(path))
        if got is None:
            raise OSError("%s is not on this image" % path)
        return discfs.read(got)
    return read_image


# ---------------------------------------------------------- identification
Identity = collections.namedtuple("Identity",
                                  "row matched compared share why")


def _witnesses(build_row, exclude=()):
    """The fixed sample of `build_row`'s small files (module docstring),
    never one of `exclude`: **a file under check is not a witness of the
    build it is checked against** (found 2026-10-23 by the damage rerun: a
    damaged `SPORT.RCX` was one of the 48, the copy held 15 of them, and
    14 of 15 fell under the share, so the very damage being checked for made
    the folder read as not retail and nothing was refused)."""
    boot = _key(build_row.get("boot"))
    skip = set(_key(p) for p in exclude) | {boot, "/SYSTEM.CNF"}
    picks = []
    for key, (path, sha, size) in _files(build_row).items():
        if key in skip or size > WITNESS_BYTES:
            continue
        picks.append((hashlib.sha256(key.encode("utf-8")).hexdigest(),
                      path, sha))
    picks.sort()
    return [(p, s) for _h, p, s in picks[:WITNESSES]]


def identify(serial, read, exclude=()):
    """`Identity` of the retail build `read` holds, or one with `row` `None`
    and `why` saying what was found instead. `exclude` is the files the
    caller is about to check, which never witness the build."""
    candidates = for_serial(serial)
    if not candidates:
        return Identity(None, 0, 0, 0.0,
                        "no retail disc SRC holds a reference for boots %s"
                        % (serial or "a catalog number SRC could read"))
    best = None
    for cand in candidates:
        matched = compared = 0
        for path, want in _witnesses(cand, exclude):
            try:
                data = read(path)
            except (OSError, ValueError, KeyError):
                continue
            compared += 1
            matched += _sha(data) == want
        share = (matched / float(compared)) if compared else 0.0
        if best is None or share > best.share:
            best = Identity(cand, matched, compared, share, "")
    if best.compared < WITNESS_MIN:
        return Identity(None, best.matched, best.compared, best.share,
                        "too few of the retail %s disc's files are here to "
                        "compare (%d)" % (best.row.get("serial"),
                                          best.compared))
    if best.share < IDENTIFY_SHARE:
        return Identity(None, best.matched, best.compared, best.share,
                        "it boots %s and only %d of the %d files SRC compared "
                        "are the retail disc's" % (best.row.get("serial"),
                                                   best.matched,
                                                   best.compared))
    return best


# --------------------------------------------------------------- the gate
Verdict = collections.namedtuple(
    "Verdict", "state build label serial checked differing identity "
               "sentence")


def _short(sha):
    return (sha or "")[:8] or "nothing"


def check(serial, read, sources, hint=""):
    """`Verdict` for the files an author is about to build from.

    `serial` is the catalog number the build's boot file name spells,
    `read` a `reader()`, and `sources` the disc paths the authoring reads.
    `hint` is one sentence appended to a `DIFFERS` refusal, for what only the
    caller knows (a Burnout 3 car edited in place, say).
    """
    ident = identify(serial, read, sources)
    if ident.row is None:
        return Verdict(NOT_RETAIL, "", "", serial or "", 0, (), ident,
                       not_retail_sentence(ident.why))
    r = ident.row
    differing, checked = [], 0
    for path in sources:
        want = digest_of(r, path)
        if want is None:
            # Not a file of the retail disc (an added car, say): nothing to
            # compare it with, and not this check's claim to make.
            continue
        checked += 1
        try:
            have = _sha(read(path))
        except (OSError, ValueError, KeyError):
            have = ""
        if have != want:
            differing.append((_files(r)[_key(path)][0], have, want))
    if not differing:
        return Verdict(RETAIL, r.get("id"), label(r), r.get("serial"),
                       checked, (), ident,
                       "Every file this is made from is the one on the "
                       "retail %s disc (%d checked)." % (label(r), checked))
    return Verdict(DIFFERS, r.get("id"), label(r), r.get("serial"), checked,
                   tuple(differing), ident,
                   differs_sentence(r, differing, hint, ident))


#: `{key: (stamp, Verdict)}`; `forget()` clears it.
_CACHE = {}


def _stamp(where_, sources):
    """What has to be unchanged for a previous answer to hold: the image's
    size and time, or each named source file's in a folder. The witnesses
    are not part of it: they identify the build, and a folder that changes
    a witness under an open project is not a case this check claims to
    follow (stated, as `sourcehealth._stamp` states its own residual)."""
    if not os.path.isdir(where_):
        try:
            st = os.stat(where_)
            return (st.st_size, st.st_mtime_ns)
        except OSError:
            return None
    out = []
    for path in sources:
        p = os.path.join(where_, *path.strip("/").split("/"))
        try:
            st = os.stat(p)
            out.append((path, st.st_size, st.st_mtime_ns))
        except OSError:
            out.append((path, None, None))
    return tuple(out)


def check_at(where_, serial, sources, hint=""):
    """`check` for an extracted folder or a disc image, cached on the files.

    A page that redraws asks this on every refresh. Measured 2026-10-23 over
    the 27 held PS2 folders of both titles, checking `SYSTEM.CNF` and the
    boot executable: 0.47 to 1.06 s cold (the folder walk, the 48
    witnesses and a 2.4 to 4.1 MB executable), and a stat per source when
    cached.
    """
    key = (os.path.abspath(where_), _norm_serial(serial), tuple(sources),
           hint)
    stamp = _stamp(where_, sources)
    held = _CACHE.get(key)
    if held is not None and stamp is not None and held[0] == stamp:
        return held[1]
    verdict = check(serial, reader(where_), sources, hint)
    _CACHE[key] = (stamp, verdict)
    return verdict


def forget():
    _CACHE.clear()


def differs_sentence(build_row, differing, hint="", ident=None):
    """The refusal: which files, both digests, and what to do.

    **The sentence states what was counted** (drill, 2026-10-23: with the
    share lowered to 0.50 the 2004-07-20 Burnout 3 prototypes were
    identified, and the sentence then said *"Every other file SRC checked is
    the retail disc's"* of a folder where 29 of 48 were). So "every other
    file" is said only when every witness matched, and the two counts
    otherwise.

    **A file that is ANOTHER retail disc's is named as such** (the damage
    rerun's case g2, 2026-10-23: the NTSC-J `SPORT.RCX` in an NTSC-U
    folder). It is not damaged, and saying so would send the person after
    the wrong fault; the folder mixes two builds' files."""
    name = label(build_row)
    boot = _key(build_row.get("boot"))
    parts, foreign = [], 0
    for path, have, want in differing:
        shown = path.lstrip("/")
        other = [b for b, _p in where(have) if b != build_row.get("id")] \
            if have else []
        if not have:
            parts.append("your copy has no %s, which the retail %s disc "
                         "holds" % (shown, name))
        elif other:
            foreign += 1
            parts.append("your copy of %s is the file on the retail %s disc, "
                         "not the one on the retail %s disc (yours is %s, "
                         "this disc's is %s)"
                         % (shown, label(row(other[0])), name, _short(have),
                            _short(want)))
        else:
            parts.append("your copy of %s is not the file on the retail %s "
                         "disc (yours is %s, the retail disc's is %s)"
                         % (shown, name, _short(have), _short(want)))
    text = "; ".join(parts)
    text = text[0].upper() + text[1:] + "."
    only_boot = all(_key(p) == boot for p, _h, _w in differing)
    if ident is None or ident.matched == ident.compared:
        counted = ("Every other file SRC checked%s is the retail disc's"
                   % (" (%d)" % ident.compared if ident is not None else ""))
    else:
        counted = ("Of %d other files SRC checked, %d are the retail disc's"
                   % (ident.compared, ident.matched))
    one = len(differing) == 1
    if foreign == len(differing):
        text += (" %s, so the folder mixes files from two builds. Extract "
                 "the disc again into a folder of its own, then start again: "
                 "a mod made from %s would not install on a clean copy of "
                 "this build." % (counted, "it" if one else "them"))
    else:
        text += (" %s, so %s damaged when the disc was ripped or extracted, "
                 "or changed since. Re-rip or re-extract the disc, then start "
                 "again: a mod made from %s would carry the difference, and "
                 "would not install on a clean copy of the game."
                 % (counted, "this file was" if one else "these files were",
                    "it" if one else "them"))
    if only_boot:
        text += (" A pre-release build that kept the retail disc's other "
                 "files looks exactly like this too; if that is what this "
                 "is, SRC has no reference for its executable and cannot "
                 "author from it.")
    if hint:
        text += " " + hint
    return text


def not_retail_sentence(why=""):
    """The advisory for a folder no held retail build matches."""
    return ("SRC does not recognize this as one of the retail discs it holds "
            "a reference for%s, so it cannot check that the files you author "
            "from are the retail ones. That is expected of a prototype, a "
            "demo or a region SRC has not measured. A patch made from it is "
            "made against these files, and installs only on a disc that "
            "holds the same ones." % ((": " + why) if why else ""))
