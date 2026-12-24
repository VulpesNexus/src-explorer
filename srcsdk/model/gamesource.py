"""Where the user's own copy of the game is — a folder **or a disc image**.

WHY THIS EXISTS
---------------
Every authoring surface in this product asked the same question in the same
wrong way. *"Choose the folder you extracted the disc into"* assumes the user
has already extracted a disc, and the person this product is for has an **ISO**
-- that is the form a backup arrives in and the form an emulator wants. Being
told to go and extract it first, with no tool named and no explanation of which
subfolder is meant, is a dead end at step one of the flagship workflow.

The SDK has read disc images for a long time (`core.discfs`, `bin.discimage`),
so this was never a missing capability. It was a chooser that only offered one
of the two answers it already knew.

WHY THIS CACHES, WHEN `core.discfs` DELIBERATELY DOES NOT
---------------------------------------------------------
`core.discfs`'s own docstring says *"NOTHING HERE EXTRACTS — there is no copy,
no cache directory and no temporary file"*, and that is right for it: it exists
so a **reader** can open one file inside an image without anything downstream
learning that images exist.

The authoring writer is not a reader. `tools.carauthor` joins paths --
`os.path.join(build_root, "PVEH", "VLIST.BIN")` and a dozen siblings — and
hands them to codecs, subprocesses and Blender. Threading a locator through all
of that to save 91 MB would be a large change to a proven writer for no user
benefit. So this module is the one place that *does* copy, it says so, and it
copies once per disc.

WHAT IT COPIES, AND WHAT IT LEAVES BEHIND
------------------------------------------
A Burnout 3 PS2 disc is about 2.86 GB. Create vehicle reads none of the
three trees that make up 2.77 GB of it:

    TRACKS     1,751 MB   world geometry
    OVID         719 MB   full-motion video
    NFSUNDER     304 MB   another game's demo

so those are skipped and everything else is taken — vehicles, the parameter
database, audio, the front end, the executable, about 91 MB. The skip list is
stated rather than a size threshold because a threshold silently changes what
it means when a disc changes.

**A cache is not evidence.** It is reconstructible from the image at any time,
it records which image it came from, and it may be deleted without losing
anything. `ARTIFACT_RETENTION`'s protected boundary does not cover it.
"""
from __future__ import annotations

import collections
import hashlib
import io
import json
import os

from ..core import atomicwrite, discfs, settings

__all__ = ["Source", "SKIPPED_TREES", "is_image", "image_refusal", "is_build",
           "describe", "cache_root", "cached_for", "resolve", "extract",
           "image_sha1", "not_a_game_sentence"]

#: The trees a disc carries that no vehicle authoring path reads. Named, not
#: measured by size: a threshold would quietly change meaning on a PAL disc.
SKIPPED_TREES = ("TRACKS", "OVID", "NFSUNDER")

#: What makes a directory a Burnout build rather than any other folder. This is
#: the same test `vehicleauthorpanel` used inline, kept in one place so the two
#: choosers cannot drift apart.
BUILD_MARKER = "PVEH"

#: Names that *claim* to be a disc image. **Never a verdict** — the claim is
#: what makes a refusal worth explaining, because a file called `.iso` that is
#: not one is a user who thinks they chose their game (RC-C3).
_IMAGE_SUFFIXES = (".iso", ".bin", ".img", ".cso", ".chd", ".nrg", ".mdf")


class Source(object):
    """A resolved game, and an honest account of where it came from.

    `root` is always a real directory a writer can join paths onto. `kind` says
    whether the user pointed at that directory or at an image, and `origin` is
    the image when there was one — so a surface can say *"read from your
    disc image"* rather than showing a cache path the user never chose.
    """

    #: `health` is a `knowledge.sourcehealth.Health` once anything has asked,
    #: and `None` until then. It rides here rather than being re-derived by
    #: each surface, because the check reads a couple of hundred files and two
    #: panes asking separately is two answers to one question.
    __slots__ = ("root", "kind", "origin", "serial", "label", "extracted",
                 "bytes_copied", "health")

    def __init__(self, root, kind, origin="", serial="", label="",
                 extracted=0, bytes_copied=0):
        self.root = root
        self.kind = kind                  # "folder" | "disc"
        self.origin = origin              # the image, when kind == "disc"
        self.serial = serial
        self.label = label
        self.extracted = extracted        # files written this call
        self.bytes_copied = bytes_copied
        self.health = None

    @property
    def from_disc(self):
        return self.kind == "disc"

    def describe(self):
        """One sentence naming what the user actually chose."""
        if self.kind == "folder":
            return "Game folder: %s" % self.root
        base = os.path.basename(self.origin)
        if self.extracted:
            return ("Disc image: %s -- copied %d files (%.0f MB) that vehicle "
                    "authoring needs into a cache."
                    % (base, self.extracted, self.bytes_copied / 1e6))
        return "Disc image: %s -- already unpacked, nothing to copy." % base

    def __repr__(self):                                      # pragma: no cover
        return "Source(%r, %r)" % (self.root, self.kind)


# ----------------------------------------------------------------- probing
def is_image(path):
    """Whether this is a disc image. **By content, never by suffix.**

    `bin.discimage.identify` names a container from what is at sector 16,
    which is why a `.bin` that is really a raw 2352-byte CD track is
    recognized and a `.iso` that is actually a text file is not.

    **The one content door** (RC-C3). Explorer Next's
    `adapter/compose.is_image` asked by content while this asked by content
    *and then by suffix*, so `Session.open_source` held two answers to one
    question inside one function. The suffix fallback is gone rather than
    copied outward: it turned "this file could not be opened" into "this file
    is your game", and the case it was written for — a `.iso` on an unplugged
    drive — is a file `os.path.isfile` already answers False for.

    `image_refusal` is the same question with the reason attached; a caller
    that has to explain itself asks that one.
    """
    return not image_refusal(path)


def image_refusal(path):
    """Why `path` is not a disc image SRC can read, or `""` when it is one.

    **The renamed `.iso` gets a diagnosis, not a shrug.** Explorer Next's
    error walk chose a text file named `x.iso` and met *"that file is not a
    disc image SRC can read"* — true, and it leaves a person staring at a file
    whose name says otherwise. Where the name makes the claim, the refusal
    names the discrepancy and says which of the two SRC believes, so the next
    step (find the real dump) is obvious rather than deduced.
    """
    if not path:
        return "Nothing was chosen."
    if not os.path.isfile(path):
        return "There is no file at %s." % path
    claims = os.path.splitext(path)[1].lower() in _IMAGE_SUFFIXES
    try:
        from ..bin import discimage
        img = discimage.identify(path)
    except Exception:                                        # noqa: BLE001
        return ("%s is damaged, or it is not a disc image: SRC could not "
                "read how it begins." % os.path.basename(path))
    if img.container and img.container != discimage.UNKNOWN:
        return ""
    # `identify` never raises on a file it cannot read; it records why. That
    # sentence is the measurement, so it is quoted rather than summarized.
    why = img.evidence[-1] if img.evidence else "nothing was measured"
    if why.startswith("unreadable: "):
        return ("%s is damaged, or it is not a disc image: SRC could not "
                "read it (%s)." % (os.path.basename(path),
                                   why[len("unreadable: "):]))
    if claims:
        return ("%s is named like a disc image, but it is not one: %s. "
                "Choose the file your own disc was copied to (.iso, .bin, "
                ".cso, or .nds), or the folder you extracted it into."
                % (os.path.basename(path), why))
    return ("%s is not a game SRC can open: %s. Choose the file your own "
            "disc was copied to (.iso, .bin, .cso, or .nds), or the folder "
            "you extracted it into." % (os.path.basename(path), why))


def is_build(path):
    """Whether this directory is an extracted Burnout build."""
    return bool(path) and os.path.isdir(os.path.join(path, BUILD_MARKER))


#: What a caller is going to do with the source it is asking about.
#:
#: **Browsing is broader than authoring, and one of them is not the other's
#: subset by accident** (register RC-C21). `AUTHOR` is the older question and
#: keeps the older answer: *can the vehicle writer work here?*, which needs a
#: `PVEH` tree, because that is where the stock parts a new car is built from
#: live. `BROWSE` is *is this a game SRC can read?*, and the evidence for that
#: is the one thing every build in the corpus carries and no subdirectory of
#: one does — a boot artifact (`core.title.build_root_near`).
#:
#: A Burnout 2 folder is the case that separates them: it holds `RACECARS`,
#: `TRACKS`, `AUDIO` and `SLUS_204.97` and no `PVEH`, so it is a game to look
#: inside and not a game to author a Burnout 3 car from. Answering one
#: question with the other's rule is how a product either refuses to open
#: something it can read perfectly well, or offers a writer that has nothing
#: to write with.
AUTHOR = "author"
BROWSE = "browse"
PURPOSES = (AUTHOR, BROWSE)


def describe(path, purpose=AUTHOR):
    """What `path` is, for a chooser that must explain a refusal.

    Returns `("folder"|"disc"|"", reason)`. The reason is written for the
    person who chose it, and names the thing they should look for rather than
    the marker this module tests.

    `purpose` says which question is being asked; see :data:`PURPOSES`. It
    changes the answer for **folders only** — a disc image is a disc image
    whatever a caller means to do with it, and a path that is nothing is
    nothing.

    The `BROWSE` rule was the Qt adapter's, written inline beside its call to
    this function with the comment *"a build root by boot marker without a
    PVEH tree — a Burnout 2 folder, say. Browsable, not authorable"*. That is
    the right rule and the wrong place for it: a second module deciding what a
    game is is the shape this register keeps removing. It lives here now and
    the adapter asks (RC-C21, RC-C2/C3's *one door* applied to folders).
    """
    if not path:
        return "", "Nothing was chosen."
    if os.path.isdir(path):
        if is_build(path):
            return "folder", ""
        if purpose == BROWSE:
            from ..core import corpus, title
            if title.build_root_near(path, depth=1) == os.path.abspath(path):
                return "folder", ""
            # **A versioned folder is one game in several disc versions**
            # (`core.corpus.version_dirs`, the rule `build_instances` keeps):
            # `v1.00` and `v2.00` of one UMD, each a build root. The folder is
            # what a person chooses, so it opens and lists both.
            if any(title.build_root_near(os.path.join(path, v), depth=1)
                   for v in corpus.version_dirs(path)):
                return "folder", ""
            game = title.build_root_near(os.path.dirname(
                os.path.abspath(path)))
            if game:
                return "", ("%s is a folder inside a game, and not the whole "
                            "game. Choose %s." % (os.path.basename(
                                os.path.abspath(path)), game))
            return "", not_a_game_sentence()
        return "", ("That folder holds no vehicles. A Burnout 3 build has a "
                    "PVEH folder at its root, beside DATA and TRACKS -- if "
                    "you extracted the disc, choose the folder those are in. "
                    "You can also choose the disc image itself.")
    if os.path.isfile(path):
        # One call, not two: asking `is_image` and then composing a sentence
        # of its own is how a surface ends up explaining a verdict it did not
        # get (RC-C3).
        refusal = image_refusal(path)
        return ("", refusal) if refusal else ("disc", "")
    return "", "There is nothing at that path."


def not_a_game_sentence():
    """The refusal for a folder that holds no build, naming every platform.

    Composed from `core.title.PLATFORM_ROOTS`, the table that sits beside the
    markers the recognizer tests, so the sentence names what is recognized.

    SUPERSEDED 2026-10-24, kept: *"That folder is not a game SRC can read. A
    game folder has the executable the disc boots at its root -- SLUS_210.50
    for Burnout 3, SLUS_204.97 for Burnout 2, default.xbe on Xbox -- so if you
    extracted a disc, choose the folder that file is in. You can also choose
    the disc image itself."* It named three executables of two platforms and
    was shown for a PSP demo and a DS cartridge the corpus holds (hand-taken
    screenshots `18.png`, `19.png`).
    """
    from ..core import title
    holds = "; ".join("%s: %s" % (platform, what)
                      for platform, what in title.PLATFORM_ROOTS)
    return ("That folder is not a game SRC can read. Choose the folder that "
            "holds the whole disc or cartridge. These are at its top -- %s. "
            "You can also choose the disc image or the .nds file itself."
            % holds)


# ------------------------------------------------------------------ cache
def cache_root():
    """`%APPDATA%/SRCExplorer/discs`, beside the settings this app already writes.

    Asked of `core.settings.profile_root` rather than taken as the directory
    part of `settings.path()`: the profile root has one owner, and a test
    that isolates the settings file has to move the caches with it or it
    isolates half a profile (RC-P11).
    """
    base = (settings.profile_root()
            if hasattr(settings, "profile_root") else "")
    if not base:
        base = (os.environ.get("APPDATA")
                or os.path.join(os.path.expanduser("~"), ".config"))
        base = os.path.join(base, "SRCExplorer")
    return os.path.join(base, "discs")


def _key(image):
    """A stable folder name for one image: its serial and a digest of identity.

    **Not a digest of the whole image.** Hashing 2.8 GB to answer *"have I
    unpacked this before?"* would cost more than the unpack. The size, the
    volume id and the serial together separate every disc in this corpus, and
    a collision costs a re-extraction rather than a wrong answer — the cache
    records its origin and `resolve` checks it.
    """
    try:
        from ..bin import discimage
        img = discimage.identify(image)
        serial = (img.serial or "").replace("/", "-") or "DISC"
        stamp = "%s|%s|%d" % (img.serial, img.volume_id, img.size)
    except Exception:                                        # noqa: BLE001
        serial, stamp = "DISC", "%s|%d" % (os.path.basename(image),
                                           os.path.getsize(image))
    digest = hashlib.sha256(stamp.encode("utf-8", "replace")).hexdigest()[:12]
    return "%s-%s" % (serial, digest), serial


def _stale(receipt, image):
    """Is the cache in `receipt` about a different image from `image`?

    **This is the check `_key`'s docstring promised and nobody wrote.** That
    docstring says a key collision *"costs a re-extraction rather than a wrong
    answer — the cache records its origin and `resolve` checks it"*. The
    origin was recorded and never compared: `resolve` asked only whether the
    recorded SIZE matched, and the key itself is
    `sha256(serial|volume_id|size)`. So two DIFFERENT images of the same size
    with the same serial and volume id — which is precisely what patching one
    car into a disc twice produces — shared a cache directory, and the second
    one resolved to the FIRST one's files.

    **Measured, and it is a wrong answer, not a slow one.** RC12's final-proof
    run built G3 twice from the same base with two different edits. Both
    images were 2,867,828,736 bytes, serial SLUS-21050, volume id SLUS_21050.
    Read straight out of the ISO sectors, the second image's
    `PVEH/CUPE/CAR6.BGV` was `f151d225...`; `resolve` handed back
    `39f03e01...`, the first image's car. A modder who patches, looks, patches
    again and looks again is shown the previous patch and told nothing.

    Three questions, and any one of them failing re-extracts:

    * a different path — a second image is a second disc, whatever it weighs;
    * a different size — the original check, kept;
    * a different modification time — what separates two builds at one path.

    An image edited in place that preserves both size and timestamp would
    still slip through. Closing that costs a hash of 2.8 GB on every open,
    which `_key` declines for good reason; nothing in this product's workflows
    produces one, and the receipt says what it is a receipt for.
    """
    if not receipt:
        return True
    try:
        stat = os.stat(image)
    except OSError:
        return True
    if receipt.get("image_size") != stat.st_size:
        return True
    was = receipt.get("image")
    if was:
        here = os.path.normcase(os.path.abspath(image))
        there = os.path.normcase(os.path.abspath(was))
        if here != there:
            return True
    # **Absent means an older cache, so re-extract once.** Treating a missing
    # timestamp as "matches" would leave every cache written before this fix
    # exactly as wrong as it was.
    return receipt.get("image_mtime_ns") != stat.st_mtime_ns


def cached_for(image):
    """The cache directory for `image`, whether or not it exists yet."""
    name, _serial = _key(image)
    return os.path.join(cache_root(), name)


def _receipt_path(root):
    return os.path.join(root, ".srcsdk", "disc.json")


def _receipt(root):
    try:
        with io.open(_receipt_path(root), encoding="utf-8") as fh:
            return json.loads(fh.read())
    except Exception:                                        # noqa: BLE001
        return {}


# --------------------------------------------------------------- extraction
def _wanted(entries):
    """Files worth copying, and the bytes they cost.

    The skip is by top-level tree name, so a disc that names its trees
    differently copies more rather than silently copying less.
    """
    out = []
    for entry in entries:
        if entry.is_dir:
            continue
        rel = entry.internal_path.strip("/")
        if not rel:
            continue
        top = rel.split("/")[0].upper()
        if top in SKIPPED_TREES:
            continue
        out.append((rel, entry))
    return out


def extract(image, target=None, progress=None, refresh=False):
    """Copy the trees vehicle authoring reads out of `image` into `target`.

    Existing files are left alone and counted as already present, so a second
    call is cheap and an interrupted first call resumes. `progress` is called
    as `progress(done, total, rel)` and may raise to cancel — a partial cache
    is safe because the receipt is written last and `resolve` re-extracts
    whenever it is missing.

    **`refresh` turns that resume off, and there is one caller who needs it.**
    "Already present" is judged by the file's SIZE matching the disc's, which
    is right when the second call is about the same image and wrong when it is
    about a different one. A substitutive car patch writes a car of the same
    length into the same place, so refreshing a cache for the new image copied
    NOTHING and kept every byte of the old one — see `_stale` for the
    measurement. `resolve` passes `refresh=True` exactly when the receipt says
    this cache is about some other image; the whole tree is 88 MB, so the
    honest answer costs a second.
    """
    target = target or cached_for(image)
    entries = _wanted(discfs.entries(image))
    total = len(entries)
    written = copied = 0
    for index, (rel, entry) in enumerate(entries):
        dest = os.path.join(target, rel.replace("/", os.sep))
        if (not refresh and os.path.isfile(dest)
                and os.path.getsize(dest) == entry.size):
            if progress:
                progress(index + 1, total, rel)
            continue
        folder = os.path.dirname(dest)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder)
        # **Written to a neighbor and renamed.** A cache is judged complete by
        # a file's size matching the disc's; a half-written file of the right
        # length can never occur if the name only appears when the bytes are
        # all there.
        #
        # Until 2026-09-12 this read `if os.path.exists(dest): os.remove(dest)`
        # before the replace, which is the one thing the paragraph above says
        # cannot happen: between the remove and the replace the name does not
        # exist at all, so a refresh interrupted in that window left the cache
        # *missing* a file it had had a moment earlier, and `os.replace`
        # already overwrites on Windows — the remove bought nothing and opened
        # the window. `core.atomicwrite.write_bytes` also gives this write the
        # flush, the fsync and the cleanup on `BaseException` it never had.
        atomicwrite.write_bytes(dest, discfs.read(entry))
        written += 1
        copied += entry.size
        if progress:
            progress(index + 1, total, rel)
    meta = os.path.join(target, ".srcsdk")
    if not os.path.isdir(meta):
        os.makedirs(meta)
    with io.open(_receipt_path(target), "w", encoding="utf-8") as fh:
        fh.write(json.dumps({
            # **Canonical, not as the caller spelled it.** `resolve` is
            # reached with `E:/x/y.iso` from one harness and `E:\x\y.iso`
            # from another, and a receipt that recorded whichever came last
            # said the cache was about a different image every time the
            # spelling changed — which `_stale` would then act on. The
            # receipt is a record of WHICH image, so it records the one
            # spelling both callers mean.
            "image": os.path.abspath(image),
            "image_size": os.path.getsize(image),
            # **The size alone cannot tell two builds of one disc apart.**
            # See `_stale`. Written as an integer of nanoseconds because that
            # is what `os.stat` reports and rounding it to seconds is how a
            # rebuild inside the same second would slip through.
            "image_mtime_ns": os.stat(image).st_mtime_ns,
            "files": total,
            "skipped_trees": list(SKIPPED_TREES),
            "note": "A cache, not evidence. Delete it freely; SRC rebuilds it "
                    "from the image.",
        }, indent=1))
    return target, written, copied


def image_sha1(source):
    """The SHA-1 of the disc a `Source` came from, or ``""``.

    **A panel may not open a file.** This was a method on
    `vehicleauthorpanel`, which the Explorer's layer audit forbids — and the
    rule earns its keep here rather than merely being obeyed: a package's
    target digest is a claim about the user's disc, and the module that knows
    what a disc is should be the one to make it.

    Empty when the user chose a folder, because a folder is not an image and
    inventing a digest for one would put an unmeasured claim in a manifest.
    That costs nothing: the patcher still gates on every `sha256_before`,
    which is the check that protects the disc.
    """
    origin = getattr(source, "origin", "") if source is not None else ""
    if not origin:
        return ""
    try:
        h = hashlib.sha1()
        with io.open(origin, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 22), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


def resolve(path, progress=None):
    """Turn whatever the user chose into a `Source` with a real `root`.

    A folder resolves to itself. An image resolves to its cache, extracting
    first if the cache is absent or incomplete. Anything else raises
    `ValueError` carrying the sentence `describe` wrote for that case.
    """
    kind, reason = describe(path)
    if not kind:
        raise ValueError(reason)
    if kind == "folder":
        return Source(path, "folder", label=os.path.basename(path.rstrip("/\\")))
    target = cached_for(path)
    name, serial = _key(path)
    receipt = _receipt(target)
    if not _stale(receipt, path) and is_build(target):
        return Source(target, "disc", origin=path, serial=serial, label=name)
    # **A cache that exists and is about another image must be rewritten, not
    # topped up.** See `extract`'s `refresh`.
    root, written, copied = extract(path, target, progress,
                                    refresh=os.path.isdir(target))
    if not is_build(root):
        raise ValueError(
            "That disc image has no PVEH folder, so it is not a Burnout 3 "
            "disc SRC can author vehicles against. Its top-level folders are: "
            + ", ".join(sorted(set(
                e.internal_path.strip("/").split("/")[0]
                for e in discfs.entries(path) if not e.is_dir))[:12]))
    return Source(root, "disc", origin=path, serial=serial, label=name,
                  extracted=written, bytes_copied=copied)
