"""
srcsdk.tools.discimport — identify acquired disc images, name them, decide.

    python -m srcsdk.tools.discimport F:\\Downloads              # survey only
    python -m srcsdk.tools.discimport F:\\Downloads --json out.json
    python -m srcsdk.tools.discimport F:\\Downloads --hashes h.json

A museum accession desk. For every image in an acquisition folder it
establishes, **from the bytes**:

    container and generation      ISO 9660 / XDVDFS xgd1|xgd2|xgd3 / GCM
    platform                      never from the folder name
    serial or title id            SYSTEM.CNF, default.xbe, default.xex
    region                        the serial prefix or the XBE certificate
    canonical name                `core.corpus.canonical_name`
    what the corpus already has   by serial and by hash
    an extraction policy          with the reason attached

Why the platform must come from the bytes
-----------------------------------------
Of fourteen images in the first real run, **four folder names named the wrong
console**. `burnout-3-takedown-europe-en-es-nl-sv` is an original Xbox disc;
`burnout-revenge-europe-en-es-nl-sv-fi` and
`burnout-revenge-europe-es-it-nl-sv-da-fi` look like two PAL siblings and are
an Xbox 360 disc and an Xbox disc. Every one of them carries a dummy ISO 9660
volume for the DVD-video partition, so a naive reader calls them all PS2.

Extraction policy
-----------------
Three levels, and the default is the cheapest that answers a question:

    EXECUTABLE   the boot executable only. Always worth it — an executable is
                 megabytes, and every engine finding this project has ever made
                 came from one.
    SELECTED     the executable plus the asset directories that differ from a
                 build already held.
    FULL         everything, for a build whose assets are unrepresented.

The policy is *recommended* here and never applied: extraction is a write, and
a write against 72 GB of acquisitions is a decision a person makes once they
have read the reasons.
"""
import argparse
import collections
import io
import json
import os
import re

from ..bin import discimage
from ..core import corpus as corpus_mod
from ..core import registry

EXECUTABLE = "executable-only"
SELECTED = "executable + selected assets"
FULL = "full asset extraction"
DUPLICATE = "none — already held"

#: Suffixes offered beyond what a reader in `bin.discimage` accepts, each
#: because a *survey* is allowed to look at a file it may not be able to open:
#: reporting "this looks like a disc and no reader took it" is the finding, and
#: silently not looking is not.
#:
#: `.wbfs` and `.nkit.iso` are both wrappers `discimage.UNREAD_EXTENSIONS`
#: names as unmeasured rather than refused — no sample is within reach — so
#: they stay listed here and `_is_image` decides from the bytes.
_SURVEY_ALSO = (".wbfs", ".nkit.iso")

#: **Derived 2026-09-03.** This was typed as
#: `(".iso", ".gcm", ".wbfs", ".xiso", ".img", ".nkit.iso", ".bin")` and, of
#: the eleven sites that kept their own copy, no two agreed. It omitted `.cso`
#: and `.nds` — a UMD image and a DS ROM handed to this tool were not surveyed
#: at all, and both have readers: `discimage.CisoReader` and the `nds` row.
IMAGE_EXTS = tuple(sorted(set(discimage.EXTENSIONS) | set(_SURVEY_ALSO)))

#: Extensions this list shares with ordinary game data, which must therefore
#: earn their place by content. `.bin` is a CD image *and* the name of hundreds
#: of asset containers, boot files and sound banks in this corpus, so a `.bin`
#: is only surveyed when its own bytes carry an ISO 9660 descriptor — the same
#: rule as everywhere else here: the extension is a claim, the bytes decide.
AMBIGUOUS_EXTS = (".bin",)


def _is_image(path):
    """True when `path` should be surveyed as a disc image."""
    low = path.lower()
    if not low.endswith(AMBIGUOUS_EXTS):
        return True
    try:
        with open(path, "rb") as fh:
            fh.seek(16 * discimage.SECTOR)
            if fh.read(2048)[1:6] == b"CD001":
                return True
    except OSError:
        return False
    return discimage.raw_cd_offset(path) is not None

#: Acquisition artifacts: files whose only purpose was to deliver the image.
#: Everything else is left alone, including scans and cover art, which are
#: preservation material even though they are not research material.
JUNK_NAMES = ("__ia_thumb.jpg", "desktop.ini", "thumbs.db", ".ds_store")
JUNK_SUFFIXES = ("_meta.sqlite", "_meta.xml", "_files.xml", "_reviews.xml",
                 "_thumb.jpg", ".torrent")

#: Title id → the project's title name, for discs that carry no serial.
XBOX_TITLE_IDS = {
    "4541005B": "Burnout 3",
    "45410076": "Burnout Revenge",
    "454107DC": "Burnout Revenge",
}

#: Markers inside a PS2 boot executable that name its title, and the order they
#: are tested in.
#:
#: **A PS2 disc does not say what game it is.** Its volume id is the serial
#: (`SLUS_21050`), or empty, or the single word `BURNOUT` — which is how
#: `SLKA-25304`, a Burnout Revenge disc, was first identified as *Burnout 1*.
#: The title has to come from the executable.
#:
#: Counting title words does not work either: `Takedown` appears **113 times in
#: Revenge** and 73 in Dominator, because it is a game mechanic and not only a
#: title. What discriminates is each game's **internal** name, and each of
#: these markers is present in exactly one title and absent from the others
#: (measured over all seven PS2 discs in the first acquisition):
#:
#:     Burnout4     85   0   0     Revenge — the CB4 namespace this project
#:                                 already recovered from B4Extern.pdb
#:     Dominator     0   6   0     Dominator
#:     Burnout 3     0   0   2     Burnout 3
#:
#: Order matters: Dominator's executable descends from Revenge's codebase, so
#: `Burnout4` is tested first only after `Dominator` has been ruled out.
#:
#: **`BURNOUT` is last because it is the only thing Burnout 1 says about
#: itself.** Its PS2 executable carries no internal codename — retail
#: `SLUS-20307` and `SLES-50445` contain `SRC` **zero** times, so the
#: development title that names this project is not in the shipped image — and
#: both `BURNOUT` hits are content: the front end's own title string
#: (`BURNOUT\0Main Menu`) and the Value Database key
#: `kHEARTBEAT_MAX_BURNOUT_BONUS`. `BURNOUT` also occurs in every later title,
#: so it discriminates nothing on its own and is correct only in last place.
#: Measured over all 34 PS2 builds in the corpus: every non-Burnout-1 build
#: matches one of the four markers above with a non-zero count, and all three
#: Burnout 1 builds match none of them.
EXECUTABLE_MARKERS = (
    (b"Dominator", "Burnout Dominator"),
    (b"Burnout4", "Burnout Revenge"),
    (b"Burnout 3", "Burnout 3"),
    (b"Point of Impact", "Burnout 2"),
    (b"BURNOUT", "Burnout 1"),
)

#: How much of a boot executable to read when looking for those markers.
MARKER_WINDOW = 16 << 20


def title_from_executable(img):
    """`(title, evidence)` read out of the disc's own boot executable."""
    if not img.serial:
        return "", ""
    key = img.serial.replace("-", "").replace("_", "").replace(".", "")[:8]
    names = [e.name for e in img.root
             if e.name.upper().replace("_", "").replace(".", "").startswith(key)
             and not e.is_dir]
    if not names:
        return "", ""
    blob = discimage.read_file(img, names[0], MARKER_WINDOW)
    if not blob:
        return "", ""
    counts = {m: blob.count(m) for m, _t in EXECUTABLE_MARKERS}
    for marker, title in EXECUTABLE_MARKERS:
        if counts[marker]:
            return title, ("%s contains %r %d time(s); %s"
                           % (names[0], marker.decode(), counts[marker],
                              ", ".join("%r %d" % (m.decode(), counts[m])
                                        for m, _t in EXECUTABLE_MARKERS
                                        if m != marker)))
    return "", "%s contains none of the title markers" % names[0]

Candidate = collections.namedtuple(
    "Candidate", "path image title build_type region identifier canonical "
                 "policy reason held_by sha1")


def _title_of(img, xbe, xex):
    """`(title, evidence)` for an identified image, strongest source first."""
    tid = (xbe or {}).get("title_id") or (xex or {}).get("title_id") or ""
    if tid in XBOX_TITLE_IDS:
        return XBOX_TITLE_IDS[tid], "title id %s in the executable" % tid
    if img.platform == "ps2":
        title, why = title_from_executable(img)
        if title:
            return title, why
    # A UMD states its own title in PARAM.SFO, which `discimage` has already
    # read into `volume_id`. That is content, not a filename.
    if img.platform == "psp" and img.volume_id:
        title = _title_from_words(img.volume_id)
        if title:
            return title, "PSP_GAME/PARAM.SFO TITLE=%r" % img.volume_id
    # A GameCube disc states its own game name in `boot.bin`, which
    # `discimage` has already read into `volume_id`. That is content: the
    # header the console itself boots from, not a filename.
    if img.platform == "gc" and img.volume_id:
        title = _title_from_words(img.volume_id)
        if title:
            return title, "boot.bin game name %r" % img.volume_id
    # Last resort: the XBE certificate's own title string. Never the volume id
    # -- `BURNOUT` on a Revenge disc is how this went wrong the first time.
    name = ((xbe or {}).get("title_name") or "").strip()
    title = _title_from_words(name)
    if title:
        return title, "XBE certificate title %r" % name
    return "", "no title marker found"


#: Title words, **most specific first**. Order is the whole correctness
#: argument: every sequel's name contains the first game's, so a bare
#: `Burnout` may only be read as Burnout 1 once nothing longer has matched.
TITLE_WORDS = (("point of impact", "Burnout 2"), ("burnout 2", "Burnout 2"),
               ("burnout 3", "Burnout 3"), ("takedown", "Burnout 3"),
               ("revenge", "Burnout Revenge"),
               ("dominator", "Burnout Dominator"),
               ("legends", "Burnout Legends"),
               ("paradise", "Burnout Paradise"),
               ("burnout", "Burnout 1"))


def _title_from_words(text):
    """The title a self-declared name states, or "".

    **Burnout 1 declares itself as plain `Burnout`.** Nothing distinguishes it
    from the series name, so it can only be concluded after every longer title
    has been ruled out — which is why this is one ordered table rather than a
    test repeated per platform. Two builds arrived on 2026-07-31 that no
    existing branch could name: an Xbox disc whose certificate says `Burnout`
    and a GameCube disc whose `boot.bin` says `Burnout`.
    """
    low = (text or "").strip().lower()
    if not low:
        return ""
    for needle, title in TITLE_WORDS:
        if needle in low:
            return title
    return ""


#: Territory words an acquisition folder may carry. A **name** witness — the
#: weakest the project recognizes — and used only to separate discs whose
#: content declares the same region. Three of the four Xbox 360 discs declare
#: `NTSC-J` identically and differ only by media id, so without this they would
#: be three builds distinguished by nothing a reader can see.
NAME_TERRITORIES = (("kor", "Korea"), ("twn", "Asia"), ("asia", "Asia"),
                    ("jpn", "NTSC-J"), ("japan", "NTSC-J"))


def _name_territory(path):
    """A territory word in the file's own name or its folder's, or "".

    **Both, and the filename first.** Once an image is migrated into permanent
    storage its acquisition folder is gone — that is the point of migrating
    it — and the territory now lives in the canonical filename this project
    assigned. Reading only the folder threw the evidence away on the first
    re-survey and turned three discs back into `NTSC-J`.
    """
    for text in (os.path.basename(path),
                 os.path.basename(os.path.dirname(path))):
        low = text.lower()
        for needle, territory in NAME_TERRITORIES:
            if needle in low:
                return territory
        # The canonical name spells the territory outright.
        for territory in ("Korea", "Asia"):
            if "(%s)" % territory.lower() in low:
                return territory
    return ""


#: Words in a disc's own title string that mark it as not a retail release.
#: Read from `PARAM.SFO`/the XBE certificate — content, never a filename.
_NOT_RETAIL = (("prototype", "Prototype"), ("proto", "Prototype"),
               ("debug", "Debug"), ("review", "Review"),
               ("preview", "Demo"), ("demo", "Demo"), ("trial", "Demo"),
               ("sampler", "Demo"), ("beta", "Prototype"))

#: A four-digit year in the title, which a retail game does not carry.
_TITLE_DATE = re.compile(r"\b(19|20)\d{2}\b")


def build_type_of(img, xbe=None):
    """`(build_type, evidence)` from the disc's own metadata.

    **The pipeline assumed everything was Retail**, which is right for a
    shelf of retail discs and wrong the moment one is not. `ULET00100-GS`
    states its own nature: `PARAM.SFO` gives
    `TITLE = 'Burnout Legends (06-06-2005 "GS"...'` — a dated, quoted build
    name that no shipping game carries.
    """
    title = (img.volume_id or (xbe or {}).get("title_name") or "")
    low = title.lower()
    for needle, kind in _NOT_RETAIL:
        if needle in low:
            return kind, "the disc's own title says %r" % title[:48]
    if _TITLE_DATE.search(title):
        return "Prototype", ("the disc's own title carries a date (%r); a "
                             "shipping game does not" % title[:48])
    prefix = (img.serial or "")[:4].upper()
    if prefix in corpus_mod.DEMO_PREFIXES or prefix == "ULET":
        return "Demo", "serial prefix %s is a demo/trial range" % prefix
    return "Retail", "no evidence of a pre-release build"


def _region_of(img, xbe, xex=None, path=""):
    # A GameCube disc id carries its own territory in byte 3, and the registry
    # catalogs the four-character game code rather than all six.
    if img.platform == "gc" and img.serial:
        _cat, region = corpus_mod.gamecube_disc_id(img.serial)
        if region:
            return region, ("disc id %s, territory byte %r"
                            % (img.serial, img.serial[3]))
    if img.serial:
        region, territory = corpus_mod.region_of_serial(img.serial)
        # Territory wins for display: `Korea` and `Asia` are what separates
        # these discs from the Japanese release they share a region with.
        return territory or region or "UNK", "serial prefix %s" % img.serial[:4]
    if xex and xex.get("region"):
        base = xex["region"]
        territory = _name_territory(path)
        if territory and base == "NTSC-J":
            return territory, ("XEX game regions 0x%s = %s; territory from the "
                               "image name [name witness]"
                               % (xex.get("region_flags", "?"), base))
        return base, "XEX game regions 0x%s" % xex.get("region_flags", "?")
    if xbe:
        r = xbe.get("region", "")
        if r and r != "?":
            # **All three regions is region-free, manufacturing bit or not.**
            # The rule used to say `RF` only when the manufacturing bit was
            # set and otherwise took the *first* region of the list, silently
            # discarding the other two: a disc declaring
            # `NTSC-U+NTSC-J+PAL` (0x00000007) was labeled `NTSC-U`. That
            # filed the Burnout Revenge demo under a region it does not claim,
            # and split one disc across two names — the registry called it
            # `RF` and the image folder `NTSC-U`, for the same 173 files.
            flags = xbe.get("region_flags", 0)
            label = ("RF" if (flags & 0x7) == 0x7
                     else r.split("+")[0])
            territory = _name_territory(path)
            if territory and label == "NTSC-J":
                return territory, ("XBE certificate region %s; territory from "
                                   "the image name [name witness]" % r)
            return label, "XBE certificate region %s" % r
    return "UNK", "no region evidence"


def survey(root, hashes=None):
    """`[Candidate]` for every image under `root`."""
    hashes = hashes or {}
    rows = registry.rows()
    by_serial = {}
    for r in rows:
        key = (r.get("serial") or r.get("catalog") or "").upper()
        key = key.replace("_", "").replace(".", "").replace("-", "")
        if key:
            by_serial.setdefault(key, []).append(r)

    out = []
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            if not name.lower().endswith(IMAGE_EXTS):
                continue
            path = os.path.join(dirpath, name)
            if not _is_image(path):
                continue
            img = discimage.identify(path)
            xbe = xex = None
            if img.platform == "xbox":
                xbe = discimage.xbe_identity(
                    discimage.read_file(img, "default.xbe"))
            elif img.platform == "x360":
                xex = discimage.xex_identity(
                    discimage.read_file(img, "default.xex"))

            title, title_why = _title_of(img, xbe, xex)
            region, region_why = _region_of(img, xbe, xex, path)
            # **The catalog number, not the raw title id.** The canonical
            # naming rule prefers a catalog number where one identifies the
            # build, and an Xbox title id *contains* one (`0x45410076` is
            # `EA-118`). Using the raw id gave every Xbox release a second
            # canonical name, split from the registry entry for the same disc.
            # A GameCube disc id is a game code plus a maker code; the corpus
            # catalogs the game code (`GB4P`, `BOER`), so trim before naming.
            gc_serial = img.serial
            if img.platform == "gc" and gc_serial:
                gc_serial = (corpus_mod.gamecube_disc_id(gc_serial)[0]
                             or gc_serial)
            identifier = (gc_serial or (xbe or {}).get("catalog")
                          or (xex or {}).get("catalog")
                          or (xex or {}).get("media_id") or "")
            build_type, type_why = build_type_of(img, xbe)
            canonical = corpus_mod.canonical_name(
                title or "(unidentified)", build_type, region, identifier,
                img.platform)
            sha1 = (hashes.get(path) or {}).get("sha1", "")

            key = identifier.upper().replace("_", "").replace(".", "") \
                                    .replace("-", "")
            held = by_serial.get(key, [])
            policy, reason = _policy(img, held, title)
            img.say("title: %s (%s)" % (title or "undetermined", title_why))
            img.say("region: %s (%s)" % (region, region_why))
            img.say("build type: %s (%s)" % (build_type, type_why))
            out.append(Candidate(path, img, title, build_type, region,
                                 identifier, canonical, policy, reason,
                                 [h.get("canonical") for h in held], sha1))
    return out


def _policy(img, held, title):
    """Recommended extraction level, with the reason that produced it."""
    if held:
        return (EXECUTABLE,
                "the corpus already holds %s; the executable still differs by "
                "region and is worth the megabytes, the assets are not"
                % held[0])
    if img.platform in ("xbox", "x360"):
        return (EXECUTABLE,
                "first %s retail disc of this title in the corpus. The "
                "executable is the evidence; %s assets need XDVDFS extraction "
                "and the corpus already holds this title's assets on PS2"
                % (img.platform, img.platform))
    return (SELECTED,
            "new region on a platform the corpus already covers: take the "
            "executable, and the language and front-end directories where "
            "they are what a region actually changes")


def junk(root):
    """`[path]` — acquisition artifacts, and nothing ambiguous."""
    out = []
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            low = name.lower()
            if low in JUNK_NAMES or low.endswith(JUNK_SUFFIXES):
                out.append(os.path.join(dirpath, name))
    return out


def format_report(cands, root=""):
    lines = ["DISC IMPORT SURVEY%s" % (" — %s" % root if root else ""),
             "=" * 96]
    lines.append("%d image(s), %.1f GB"
                 % (len(cands),
                    sum(c.image.size for c in cands) / float(1 << 30)))
    lines.append("")
    lines.append("%-52s %-6s %-6s %-9s %s"
                 % ("canonical name", "plat", "gen", "size", "policy"))
    lines.append("-" * 96)
    for c in sorted(cands, key=lambda c: c.canonical):
        lines.append("%-52s %-6s %-6s %-9s %s"
                     % (c.canonical[:52], c.image.platform or "?",
                        c.image.generation or "iso",
                        "%.2f GB" % (c.image.size / float(1 << 30)),
                        c.policy))
    wrong = [c for c in cands
             if c.image.platform and c.image.platform not in
             os.path.basename(os.path.dirname(c.path)).lower()
             and _named_platform(c.path)
             and _named_platform(c.path) != c.image.platform]
    if wrong:
        lines.append("")
        lines.append("FOLDER NAMES THAT DISAGREE WITH THE BYTES")
        for c in wrong:
            lines.append("  %-48s says %-6s  is %s"
                         % (os.path.basename(os.path.dirname(c.path))[:48],
                            _named_platform(c.path), c.image.platform))
    return "\n".join(lines)


#: Platform words that may appear in an acquisition folder name.
_NAME_PLATFORM = (("x360", "x360"), ("xbox 360", "x360"), ("360", "x360"),
                  ("xbox", "xbox"), ("ps2", "ps2"), ("psp", "psp"),
                  ("gamecube", "gc"), ("gcn", "gc"))


def _named_platform(path):
    low = os.path.basename(os.path.dirname(path)).lower()
    for needle, plat in _NAME_PLATFORM:
        if needle in low:
            return plat
    return ""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("root", help="acquisition folder to survey")
    ap.add_argument("--hashes", help="JSON of precomputed image hashes")
    ap.add_argument("--json", help="write the survey as JSON")
    ap.add_argument("--junk", action="store_true",
                    help="list acquisition artifacts instead")
    a = ap.parse_args(argv)

    if a.junk:
        rows = junk(a.root)
        for p in rows:
            print(p)
        print("\n%d acquisition artifact(s)" % len(rows))
        return 0

    hashes = {}
    if a.hashes and os.path.isfile(a.hashes):
        with io.open(a.hashes, encoding="utf-8") as fh:
            hashes = json.load(fh)
    cands = survey(a.root, hashes)
    print(format_report(cands, a.root))
    if a.json:
        with io.open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"images": [
                dict(canonical=c.canonical, path=c.path, title=c.title,
                     build_type=c.build_type, region=c.region,
                     identifier=c.identifier, platform=c.image.platform,
                     container=c.image.container,
                     generation=c.image.generation, size=c.image.size,
                     sha1=c.sha1, policy=c.policy, reason=c.reason,
                     held_by=c.held_by, evidence=c.image.evidence)
                for c in cands]}, fh, indent=1)
        print("\nwrote %s" % a.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
