"""
srcsdk.core.titleprobe — does this executable belong to the engine we study?

The question sounds trivial until a directory contains someone else's game. The
corpus held one build directory whose boot executable is **Sony's demo-disc
shell** — `SCED_507.48`, the front end of *Official PlayStation 2 Magazine Demo
Disc 26*, credited in its own `CREDITS.TXT` to SCEE's demo team and copyright
1999/2002 Sony — with a Burnout demo in a subdirectory and *Red Faction II* in
another file. That directory was registered as a Burnout Revenge build, anchored
on Sony's executable, with 217 files counted as Burnout's. Thirty-nine of them
were not.

So this module answers the question by **measuring the image**, and it reports
what it matched. It is not a title identifier — `core.buildid` does that from
content hashes — it is the coarser question that has to be answered first:
*whose code is this?*

What it looks for, and why each marker is admissible
----------------------------------------------------
Every marker below was observed in this corpus, in an image whose identity was
already established by other means:

* `Burnout`, `Burnout 3`, `Burnout4`, `BurnoutLap`, `Burnout Points` — the title
  names itself. `Burnout4` is Revenge's internal name and appears in menu resource
  paths such as `../Burnout4/Menu/Demo/pause`.
* `Shiny Red Car` — Burnout 1's development title, from which this SDK is named.
* `CGt…`, `CB2…`, `CB3…`, `CB4…` — Criterion's own engine/title class prefixes.
* `RenderWare` — the middleware, including the `RenderWare Audio B3 edition`
  banner.
* `alienbrainWork`, `GameSource/Game/`, `Criterion` — Criterion's build paths and
  studio name.

And the negative markers, which matter just as much:

* `SCEE_DD`, `SCE_DD`, `Demo disc` — Sony's demo-disc shell names its own
  directory in the paths it loads from.
* `Electronic Arts` and `Acclaim` are **publishers, not evidence of the engine**:
  EA published Burnout 3 onward *and* a great many other games. A publisher string
  is recorded as context, never as a verdict.

Stdlib-only. Reads at most the whole file once; never raises at the caller.
"""
import collections
import os
import re

#: (regex, what it shows, weight). Weight is not a probability — it says how hard
#: the marker is to explain any other way. A class-name prefix is much harder to
#: get wrong than the bare word "Burnout".
ENGINE_MARKERS = (
    (rb"Shiny ?Red ?Car", "Burnout 1's development title", 5),
    (rb"CGt[A-Z][A-Za-z]{3,}", "a Criterion engine class name (CGt...)", 5),
    (rb"CB[234][A-Z][A-Za-z]{3,}", "a Criterion title-layer class name "
                                   "(CB2/CB3/CB4...)", 5),
    (rb"alienbrainWork", "Criterion's Alienbrain build path", 4),
    (rb"GameSource/Game/", "Criterion's source layout", 4),
    # A studio *copyright* string, not the bare word. `Criterion Software
    # Limited, All Rights ...` is the legal notice a Criterion image carries, and
    # it is what lifts the Burnout 1 demo above the threshold: that image names no
    # `CGt` class and no `Shiny Red Car`, so before this it read as "too little to
    # say" while being unambiguously Criterion's.
    (rb"Criterion (?:Games|Software) [A-Za-z]", "Criterion's own copyright or "
                                                "credit string", 4),
    (rb"Burnout ?[0-9]", "the title names itself with a number", 3),
    # `Burnout Dominator`, `Burnout Revenge`, `Burnout Legends`, `Burnout
    # Paradise`. The later titles are named, not numbered, and Dominator's retail
    # PS2 image scored below the threshold for exactly that reason.
    (rb"Burnout (?:Dominator|Revenge|Legends|Paradise|Takedown)",
     "the title names itself", 3),
    (rb"BurnoutLap|Burnout Points|Burnout Lap", "Burnout gameplay identifiers",
     3),
    (rb"RenderWare", "the RenderWare middleware banner", 2),
    (rb"Criterion", "the studio name", 2),
    (rb"\bBurnout\b", "the title name", 2),
)

#: Markers that this image belongs to something else. Same idea, opposite sign.
FOREIGN_MARKERS = (
    (rb"cdrom0:\\SCEE?_DD\\", "it loads from Sony's demo-disc directory "
                              "(SCEE_DD), so it is the demo-disc shell", 5),
    (rb"SCEE_DD|SCE_DD", "Sony's demo-disc directory", 3),
    (rb"Demo disc", "a demo-disc shell string", 2),
)

#: Publishers. Context, never a verdict: EA published Burnout 3 onward and
#: hundreds of other games, and Burnout 2 was published by Acclaim.
PUBLISHERS = (
    (rb"[\x20-\x7e]{0,12}Electronic Arts[\x20-\x7e]{0,20}", "Electronic Arts"),
    (rb"[\x20-\x7e]{0,12}Acclaim[\x20-\x7e]{0,20}", "Acclaim"),
    (rb"[\x20-\x7e]{0,12}Sony Computer Entertainment[\x20-\x7e]{0,24}",
     "Sony Computer Entertainment"),
)

Verdict = collections.namedtuple(
    "Verdict", "engine score foreign_score markers foreign publishers")

#: How much engine evidence is enough to call an image ours. Two independent
#: heavy markers, or a heavy one plus corroboration. Deliberately not 1: the bare
#: word "Burnout" appears in a demo-disc menu that merely *lists* the game.
THRESHOLD = 6


def _read(path, limit=None):
    try:
        with open(path, "rb") as fh:
            return fh.read() if limit is None else fh.read(limit)
    except OSError:
        return b""


#: Streamed in chunks with an overlap, so a 108 MB prototype does not have to be
#: held in memory or read to the end once the answer is already certain. The
#: overlap is generous relative to the longest pattern a marker can match.
CHUNK = 4 << 20
OVERLAP = 4096


def _scan(chunks):
    """Fold marker matches over a sequence of byte blocks."""
    markers, foreign, pubs = {}, {}, {}
    score = fscore = 0
    for b in chunks:
        for pat, what, weight in ENGINE_MARKERS:
            if what in markers:
                continue
            m = re.search(pat, b)
            if m:
                score += weight
                markers[what] = m.group().decode("latin1", "replace")
        for pat, what, weight in FOREIGN_MARKERS:
            if what in foreign:
                continue
            m = re.search(pat, b)
            if m:
                fscore += weight
                foreign[what] = m.group().decode("latin1", "replace")
        for pat, who in PUBLISHERS:
            if who in pubs:
                continue
            m = re.search(pat, b)
            if m:
                pubs[who] = m.group().decode("latin1", "replace").strip()
        # Enough is enough: once the engine threshold is passed *and* a publisher
        # is known, reading further cannot change the verdict, only lengthen the
        # evidence list.
        if score >= THRESHOLD and pubs:
            break
    return score, fscore, markers, foreign, pubs


def probe(path, blob=None):
    """`Verdict` for one file. `engine` is True when this is Criterion's code.

    `markers` and `foreign` are lists of `(what it shows, example match)`, so a
    caller can print *why* rather than assert.
    """
    if blob is not None:
        if not blob:
            return Verdict(False, 0, 0, (), (), ())
        score, fscore, markers, foreign, pubs = _scan([blob])
    else:
        try:
            with open(path, "rb") as fh:
                score, fscore, markers, foreign, pubs = _scan(_blocks(fh))
        except OSError:
            return Verdict(False, 0, 0, (), (), ())
    if not (markers or foreign or pubs) and not score:
        try:
            if os.path.getsize(path) == 0:
                return Verdict(False, 0, 0, (), (), ())
        except OSError:
            return Verdict(False, 0, 0, (), (), ())
    # Foreign evidence does not veto engine evidence, because a Criterion image
    # launched by a demo-disc shell may legitimately name that shell. It only wins
    # where nothing says Criterion.
    return Verdict(score >= THRESHOLD, score, fscore,
                   tuple(sorted(markers.items(),
                                key=lambda kv: -_weight(kv[0]))),
                   tuple(foreign.items()), tuple(pubs.items()))


def _blocks(fh):
    tail = b""
    while True:
        block = fh.read(CHUNK)
        if not block:
            return
        yield tail + block
        tail = block[-OVERLAP:]


_WEIGHTS = dict((what, weight) for _p, what, weight in ENGINE_MARKERS)


def _weight(what):
    return _WEIGHTS.get(what, 0)


def explain(verdict):
    """One sentence a user can read, citing what was matched."""
    if verdict.engine:
        return ("Criterion's code: %s"
                % "; ".join("%s (%r)" % m for m in verdict.markers[:3]))
    if verdict.foreign:
        return ("not Criterion's code: %s"
                % "; ".join("%s (%r)" % m for m in verdict.foreign[:2]))
    if verdict.markers:
        return ("too little to say it is Criterion's code -- only %s"
                % "; ".join("%s" % m[0] for m in verdict.markers))
    return "nothing in this image names the engine, the studio or the title"


#: {directory: {relpath: Verdict}} — surveying reads every executable in a build,
#: which for the Revenge prototype is 108 MB, so it is done once per process.
_SURVEYS = {}


def forget():
    _SURVEYS.clear()


def survey(directory):
    """{relpath: Verdict} for every executable-looking file under `directory`.

    Used by the corpus registry to choose a build's content anchor. A directory
    that holds more than one product — a magazine demo disc — is exactly the case
    where the *first* executable found is the wrong one.
    """
    key = os.path.abspath(directory)
    if key in _SURVEYS:
        return _SURVEYS[key]
    from . import corpus
    out = collections.OrderedDict()
    for dp, _dn, fn in os.walk(directory):
        for f in sorted(fn):
            if not corpus.EXECUTABLE.match(f):
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, directory).replace("\\", "/")
            out[rel] = probe(p)
    _SURVEYS[key] = out
    return out


#: The file each platform boots, by convention. Checked in this order at the
#: shallowest depth found, and `SYSTEM.CNF` overrides all of it when present
#: because the disc states its own boot target outright.
BOOT_NAMES = ("default.xbe", "default.xex", "main.dol", "eboot.bin", "rom.nds")

#: The one file that does not boot anything and names what does. Exported
#: because `core.title.boot_file` has to know which of `title.BOOT_MARKERS` is
#: a declaration rather than an executable, and a second spelling of the name
#: is how the two would drift (RC-C2).
DECLARING_FILE = "SYSTEM.CNF"

def parse_declared_boot(text):
    '''One actual BOOT/BOOT2 assignment's normalized internal path, or empty.

    Comments and other configuration paths are not boot declarations. Multiple
    assignments, traversal, malformed devices/versions and oversized records
    are refused. The full declared path is preserved, without ISO version.
    '''
    if isinstance(text,bytes):
        text=text.decode('latin-1')
    if not isinstance(text,str) or len(text)>4096:
        return ''
    rows=[line for line in text.splitlines()
          if re.match(r'(?i)^[ \t]*BOOT2?[ \t]*=',line)]
    if len(rows)!=1:
        return ''
    row=rows[0].split('#',1)[0].strip()
    match=re.fullmatch(r'(?i)BOOT2?[ \t]*=[ \t]*(?:cdrom[0-9]*:)?[\\/]+([^;\s]+)(?:;[0-9]+)?',row)
    if not match:
        return ''
    parts=re.split(r'[\\/]+',match.group(1))
    if any(part in ('','.','..') or ':' in part or any(ord(c)<32 for c in part) for part in parts):
        return ''
    return '/'.join(parts)


def declared_boot(directory):
    """The executable `SYSTEM.CNF` says this disc boots, or "".

    Read rather than inferred: `BOOT2 = cdrom0:\\SCED_507.48;1` is the disc telling
    us which of its several executables is the one the console runs.
    """
    p = os.path.join(directory, DECLARING_FILE)
    if not os.path.isfile(p):
        for cand in ("system.cnf", "SYSTEM.cnf"):
            q = os.path.join(directory, cand)
            if os.path.isfile(q):
                p = q
                break
        else:
            return ""
    try:
        if os.path.getsize(p)>4096:
            return ''
    except OSError:
        return ''
    return parse_declared_boot(_read(p,4096))


def boot_image(directory, surveyed=None):
    """(relpath, why) for the file this build boots, or ("", why not)."""
    s = surveyed if surveyed is not None else survey(directory)
    declared = declared_boot(directory)
    if declared:
        for rel in s:
            if rel.replace("\\","/").lower() == declared.lower():
                return rel, "SYSTEM.CNF boots %s" % declared
    from . import corpus
    best, best_depth = "", 10 ** 6
    for rel in s:
        name = rel.split("/")[-1]
        depth = rel.count("/")
        serial = bool(corpus.re.match(r"^[A-Z]{4}_\d{3}\.\d{2}$", name,
                                      corpus.re.I))
        if serial or name.lower() in BOOT_NAMES:
            if depth < best_depth:
                best, best_depth = rel, depth
    if best:
        return best, "the platform's conventional boot executable"
    return "", "no boot executable was found by name or by SYSTEM.CNF"


Anchoring = collections.namedtuple("Anchoring", "anchor verdict host why")


def best_anchor(directory, surveyed=None):
    """(relpath, Verdict) for the image that should anchor this build.

    Thin wrapper over `anchoring()`, kept because most callers want only these.
    """
    a = anchoring(directory, surveyed)
    return a.anchor, a.verdict


def anchoring(directory, surveyed=None):
    """Which image identifies this build, and whose disc it arrived on.

    The rule, and the case that forced it:

    1. **The build's own boot executable anchors it.** Not the strongest engine
       evidence — an Xbox 360 `default.xex` is compressed, so `B4Extern.pe` beside
       it scores far higher while being a debug artifact rather than the build.
    2. **Unless that boot executable is somebody else's.** One directory boots
       `SCED_507.48`, which is Sony's demo-disc shell: it loads from
       `cdrom0:\\SCEE_DD\\`, names no Criterion class, and its own `CREDITS.TXT`
       credits SCEE's demo team. Then the build is a **component** of a host
       container: the anchor moves to the strongest engine image, and the boot
       executable is recorded as the `host` rather than thrown away.

    `why` always says which branch was taken, because the difference decides what
    the build's file count and asset statistics mean.
    """
    s = surveyed if surveyed is not None else survey(directory)
    if not s:
        return Anchoring("", None, "", "the directory holds no executable")
    boot, boot_why = boot_image(directory, s)
    bv = s.get(boot)
    if boot and bv is not None and (bv.engine or not bv.foreign):
        return Anchoring(boot, bv, "", boot_why)
    ours = sorted(((v.score, rel) for rel, v in s.items() if v.engine),
                  reverse=True)
    if ours and boot:
        rel = ours[0][1]
        return Anchoring(
            rel, s[rel], boot,
            "%s boots %s, which is not this engine's code (%s), so this build is "
            "a component of that container and is anchored on %s instead"
            % (os.path.basename(directory), boot, explain(bv) if bv else "-",
               rel))
    if ours:
        rel = ours[0][1]
        return Anchoring(rel, s[rel], "",
                         "no boot executable was identified; anchored on the "
                         "strongest engine image")
    ranked = sorted(((v.score, -v.foreign_score, rel)
                     for rel, v in s.items()), reverse=True)
    rel = ranked[0][2]
    return Anchoring(rel, s[rel], "",
                     "nothing here is recognisably this engine's code; anchored "
                     "on %s so the build still has a content identity" % rel)
