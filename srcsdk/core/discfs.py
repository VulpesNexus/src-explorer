"""
srcsdk.core.discfs — a disc image is an asset container, not a blob.

    discfs.entries(image)                 every file, with provenance
    discfs.listdir(image, "/TRACKS")      one level, for a tree widget
    discfs.locate("x.iso!/A/B.BGD")       one entry, by locator
    discfs.read(entry)                    its bytes

**This adds a surface, not a reader.** `bin.discwalk` already walks ISO 9660,
XDVDFS at all four partition bases and the GameCube FST, and already reads one
file; `bin.discimage` already identifies a container by content. What did not
exist is anything that turns *"a file inside an image"* into the same kind of
thing as *"a file on disk"*, so no editor could ever be handed one.

THE LOCATOR IS THE WHOLE EXTENSION POINT
----------------------------------------
`core.openable.read` is, in its own docstring, *"the one call that would have
to change the day content arrives from inside an archive, a disc image or a
network dump rather than from a file"*. A locator is what lets that stay true:

    C:/discs/BURNOUT2.iso!/TRACKS/FORWARD/APTL/APTL1.BGD

One string, so it travels anywhere a path travels — a recent-files list, a
window title, a command line, a bundle manifest — and `openable.read` resolves
it. **No editor, codec, panel or exporter learns that disc images exist.**

Splitting is by *measurement*, not by lexing. `!` can occur in a Windows path
and in an ISO 9660 name, so `split` tries each candidate separator and keeps
the one whose left half is a file. A rule that took the first `!` would break
on a directory called `x!`; a rule that took the last would break on an
internal path containing one. Both cases are in this corpus's reach.

NOTHING HERE EXTRACTS
---------------------
There is no `copy`, no cache directory and no temporary file. A tree that has
to spill 4 GB to be clickable is exactly the design the brief refuses, and
`bin.discwalk.copy` remains the only writer in this stack — called by
`tools.corpusextract`, which owns the decision to put bytes on disc.

Layer 1. Reads storage, describes content, writes nothing.

Stdlib-only.
"""
import itertools
import os

from ..bin import discimage, discwalk
from . import locator as locator_mod
from . import outline as outline_mod

__all__ = ["SEPARATOR", "Located", "NotOnDisc", "locator", "is_locator",
           "split", "locate", "entries", "listdir", "read", "build_ref",
           "container_of", "boot_entry", "DiscResolver", "DISC_RESOLVER"]

#: Chosen because no ISO 9660, Joliet, XDVDFS or GameCube name generator emits
#: it, and because it is not a legal Windows filename character — so a locator
#: can never be mistaken for a path that exists.
SEPARATOR = "!"

SECTOR = discimage.SECTOR


class NotOnDisc(KeyError):
    """This internal path is not in this image. Reported, never raised out of
    a walk: a stale locator in a recent-files list must not crash a menu."""


class Located(object):
    """One file inside a container, and everything needed to audit a change.

    The provenance list is the brief's, field for field: which image, which
    internal path, its size, its location, and which container spoke. The
    build identity is *not* stored per entry — see `build_ref`.
    """

    __slots__ = ("image", "internal_path", "size", "lba", "base", "container",
                 "is_dir")

    def __init__(self, image, internal_path, size=0, lba=0, base=0,
                 container="", is_dir=False):
        self.image = image
        self.internal_path = internal_path
        self.size = size
        self.lba = lba
        self.base = base
        self.container = container
        self.is_dir = is_dir

    @property
    def offset(self):
        """The byte offset of the payload in the image.

        GameCube stores a byte offset rather than an LBA, and `discwalk` already
        normalizes that by putting it in `base` with `lba` zero — so this
        expression is right for all three containers and there is no branch.
        """
        return self.base + self.lba * SECTOR

    @property
    def name(self):
        return self.internal_path.rsplit("/", 1)[-1]

    @property
    def locator(self):
        return locator(self.image, self.internal_path)

    @property
    def sectors(self):
        """Whole sectors the payload occupies. ISO 9660 allocates in sectors,
        so a file's real footprint is almost always larger than its size and
        the difference is where an in-place growth fits."""
        return (self.size + SECTOR - 1) // SECTOR

    def __repr__(self):
        return "Located(%s%s%s, %d bytes @ LBA %d)" % (
            os.path.basename(self.image), SEPARATOR, self.internal_path,
            self.size, self.lba)

    def __eq__(self, other):
        return (isinstance(other, Located)
                and self.locator == other.locator
                and self.size == other.size and self.lba == other.lba)

    def __hash__(self):
        return hash((self.locator, self.size, self.lba))


# ---------------------------------------------------------------- locators --
def locator(image, internal_path):
    """`image!/INTERNAL/PATH`, with the internal path normalized."""
    if not internal_path.startswith("/"):
        internal_path = "/" + internal_path
    return "%s%s%s" % (image, SEPARATOR, internal_path.replace("\\", "/"))


def is_locator(text):
    """True when this string names a file inside a container.

    Measured, not lexed: the left half has to be a file that exists. A path
    that merely contains the separator is still a path.
    """
    return split(text) is not None


def split(text):
    """`(image, internal_path)` or None.

    Tries every candidate separator, **longest left half first**, and keeps the
    first whose left half is a readable file. Preferring the longest means a
    locator whose *internal* path contains the separator still resolves, while
    an image whose own filename contains one is found by falling back to a
    shorter split.
    """
    if not text or SEPARATOR not in text:
        return None
    cuts = [i for i, ch in enumerate(text) if ch == SEPARATOR]
    for cut in reversed(cuts):
        image, internal = text[:cut], text[cut + 1:]
        if internal.startswith("/") and os.path.isfile(image):
            return image, internal
    return None


def container_of(image):
    """The container kind `bin.discimage` identifies, as a plain string."""
    return discimage.identify(image).container


def filesystems(image):
    """**Every** filesystem in the image, not only the one that answered.

    A pressed Xbox disc carries a stock ISO 9660 volume beside XDVDFS, and an
    image `model.dualdisc` authors carries a PS2 volume and an Xbox one over
    the same sectors. `container_of` names one; this names all of them, in
    probe order.
    """
    return list(discimage.identify(image).filesystems)


def authored_record(image):
    """The `core.authored` record if this image says this project wrote it.

    **A surface that lists an authored image beside a dump and does not say
    which is which is the failure the stamp exists to prevent.**
    """
    return discimage.identify(image).authored


# --------------------------------------------------------------- listing ---
def entries(image, refresh=False, container=None):
    """Yield a `Located` for every file in the image, depth first.

    A **generator**, deliberately: an Explorer tree draws the root long before
    a 798-file walk finishes, and materializing the list to hand back a length
    is how a 4 GB image comes to feel broken.

    `container` reads one named filesystem of an image that has more than one.
    **The default is unchanged and deliberately so**: yielding both halves of
    every pressed Xbox disc would add its seven `/VIDEO_TS` files to every
    extraction and every completeness figure in the corpus. A caller that
    wants the other half asks for it.
    """
    kind = container or container_of(image)
    for disc_file in discwalk.walk(image, container=container):
        yield Located(image, disc_file.path, disc_file.size, disc_file.lba,
                      disc_file.base, kind, False)


def listdir(image, directory="/"):
    """One level of the tree: `[Located]`, directories included.

    Built from the one walk rather than from a second reader, because two
    enumerations of one image are two things that can disagree about what is on
    it. The cost is that a deep tree is walked once per expansion; the
    alternative is a per-container directory reader, which is exactly the
    branch this module exists to avoid.

    **`directory` is matched on its folded form, as `locate` matches a file.**
    It was compared verbatim until 2026-09-17, so `/DATA` asked of a disc that
    says `/Data` returned an empty list and no error — and a caller cannot
    know which spelling to ask for without already having the listing: one
    title's pressings disagree (`Data` on the Korean Xbox 360 Revenge, `data`
    on the other five). What comes back is spelled as the image spells it.
    """
    prefix = directory if directory.endswith("/") else directory + "/"
    if not prefix.startswith("/"):
        prefix = "/" + prefix
    folded = prefix.upper()
    kind = container_of(image)
    seen_dirs = {}
    out = []
    for disc_file in itertools.chain(discwalk.walk(image), unlisted(image)):
        path = disc_file.path if isinstance(disc_file, discwalk.DiscFile) \
            else disc_file.internal_path
        if not path.upper().startswith(folded):
            continue
        rest = path[len(prefix):]
        if "/" in rest:
            name = rest.split("/", 1)[0]
            if name not in seen_dirs:
                seen_dirs[name] = Located(image, path[:len(prefix)] + name,
                                          0, 0, 0, kind, True)
                out.append(seen_dirs[name])
            continue
        out.append(Located(image, path, disc_file.size, disc_file.lba,
                           disc_file.base, kind, False))
    out.sort(key=lambda e: (not e.is_dir, e.name.upper()))
    return out


#: Folders for what a medium carries and its own file table does not name.
#: No disc in the corpus has either at its root.
CARTRIDGE = "/cartridge"
VIDEO_PARTITION = "/video partition"


def unlisted(image):
    """`[Located]` for the bytes of an image that its file table leaves out.

    A GameCube disc's header addresses `main.dol`, the apploader, and three
    small records directly; a DS cartridge's header addresses its two programs,
    their overlay tables, the banner, and the file table; a pressed Xbox disc
    holds a second, ordinary DVD volume. None is in the filesystem `entries`
    walks, so none could be opened from an image until 2026-12-23. They are
    apart from `entries` because the corpus counts files with that one.
    """
    key = _stamped(image)
    if key in _UNLISTED:
        return _UNLISTED[key]
    img = discimage.identify(image)
    out = []
    try:
        if img.container == discimage.GAMECUBE:
            boot = {k.upper() for k in discimage.GC_BOOT_SPELLING}
            out = [Located(image, path, size, 0, offset, img.container)
                   for path, size, offset in discimage.walk(img, fold=False)
                   if path.upper() in boot]
        elif img.container == discimage.NDS:
            from ..bin import nds
            with discimage.open_image(image) as fh:
                out = [Located(image, "%s/%s.bin" % (CARTRIDGE, r.name), r.size,
                               0, r.offset, img.container)
                       for r in nds.regions(fh) if r.size]
        elif img.container == discimage.XDVDFS and \
                discimage.ISO9660 in (img.filesystems or ()):
            out = [Located(image, VIDEO_PARTITION + f.path, f.size, f.lba,
                           f.base, discimage.ISO9660)
                   for f in discwalk.walk(image, container=discimage.ISO9660)]
    except Exception:                                        # noqa: BLE001
        out = []
    _UNLISTED[key] = out
    return out


_UNLISTED = {}


def _stamped(image):
    """What an image is remembered under: its path, and the size and time that
    change when another disc is put in its place."""
    path = os.path.abspath(image)
    try:
        now = os.stat(path)
    except OSError:
        return path, 0, 0
    return path, now.st_size, now.st_mtime_ns


def locate(text_or_image, internal_path=None):
    """A `Located` for one file, by locator or by `(image, path)`.

    Raises `NotOnDisc` when the path is not in the image, because a caller that
    asked for one specific file wants to know; `read` is where the Explorer's
    never-raise boundary sits, and it catches this.
    """
    if internal_path is None:
        parts = split(text_or_image)
        if parts is None:
            raise NotOnDisc("%r is not a locator" % (text_or_image,))
        image, internal_path = parts
    else:
        image = text_or_image
    want = internal_path.upper()
    for entry in itertools.chain(entries(image), unlisted(image)):
        if entry.internal_path.upper() == want:
            return entry
    raise NotOnDisc("%s holds no %s" % (os.path.basename(image),
                                        internal_path))


def read(entry, limit=None):
    """The bytes of one entry. Reads only what the directory record declares."""
    if isinstance(entry, str):
        entry = locate(entry)
    disc_file = discwalk.DiscFile(entry.internal_path, entry.size, entry.lba,
                                  entry.base)
    return discwalk.read(entry.image, disc_file, limit)


# ------------------------------------------------------------- provenance --
#: Identifying a disc means hashing it, and a 4 GB image hashed once per entry
#: is 798 passes over 3.3 TB. The ref is a property of the **image**, so it is
#: computed once and keyed by path. Same argument as `core.identify`'s window.
_REF_CACHE = {}


def build_ref(entry_or_image):
    """The `core.buildid.BuildRef` of the image an entry came from.

    Deliberately not a field on `Located`: a build identity belongs to the
    image, and putting a copy on every one of 798 entries would be 798 places
    for it to be stale.
    """
    image = getattr(entry_or_image, "image", entry_or_image)
    key = _stamped(image)
    if key not in _REF_CACHE:
        _REF_CACHE[key] = _identify(image)
    return _REF_CACHE[key]


def _identify(image):
    """A `BuildRef` for a disc image, anchored on its **boot executable**.

    `buildid.ref_of_path` hashes the file it is given, and for a disc that is
    the wrong subject twice over: the answer would be a fact about the
    *pressing* — two carriers of one build differ — and the filename an
    author cut (`... HOTSHOT BUS v18 (clean).iso`) is not a serial, so nothing
    else fills in.

    A build is its executable's hash. That rule is already this project's, and
    it is what makes the compatibility gate mean something: an asset authored
    against disc A may be written into disc B exactly when the two run the same
    program, whatever the images are called or how they were mastered.

    Reading it costs ~2.4 MB, not 4 GB, because `SYSTEM.CNF` names it and
    `discimage` has already parsed that.
    """
    from . import buildid, corpus
    img = discimage.identify(image)
    ident = buildid.BuildIdentity()
    if img.platform:
        ident.add("platform", img.platform, "content",
                  "the image's own volume structure identifies %s"
                  % img.platform)
    if img.serial:
        ident.add("catalog", img.serial, "catalog",
                  "SYSTEM.CNF on this image names %s" % img.serial)
        ident.add("identifier", img.serial, "catalog",
                  "SYSTEM.CNF on this image names %s" % img.serial)
        region, terr = corpus.region_of_serial(img.serial)
        if region:
            # **This one never named the territory at all.** It computed
            # `terr` for `canonical_region` and then wrote a sentence that
            # could not say Korea or Asia, so a disc image's own evidence was
            # weaker than the same disc's registry row.
            ident.add("region", buildid.canonical_region(terr or region),
                      "catalog", corpus.serial_region_evidence(img.serial))
    if img.volume_id:
        ident.add("volume", img.volume_id, "content",
                  "the ISO 9660 primary volume descriptor")

    boot = _boot_digest(image, img)
    if boot:
        ident.add("sha256", boot, "image",
                  "SHA-256 of the boot executable this image carries -- a "
                  "build is its executable, not its pressing")
        try:
            from . import registry as _reg
            row = _reg.by_sha256(boot)
        except Exception:                                    # noqa: BLE001
            row = None
        if row:
            for field in ("title", "platform", "region", "identifier",
                          "canonical", "build_type"):
                if row.get(field):
                    ident.add(field, row[field], "content",
                              "the corpus registry's row for this executable")
        # Outside a checkout there is no registry; the shipped title profile
        # still says which build this executable is (RC22 Candidate 2).
        buildid.profile_build_type(ident, boot)
    return buildid.BuildRef.from_identity(ident)


def _declared_boot_entry(image, img):
    '''Read the actual root SYSTEM.CNF and match its full declared boot path.

    DiscImage.boot is a flattened summary and cannot preserve comment/line
    ownership. A bounded raw read uses the same strict parser as local builds.
    Duplicate exact paths and absent/malformed declarations remain refused.
    The img argument is retained for the shared identity caller; its summary
    text never selects an entry.
    '''
    from . import titleprobe
    files=[entry for entry in entries(image) if not entry.is_dir]
    declarations=[entry for entry in files if entry.internal_path.replace('\\','/').casefold()=='/system.cnf']
    if len(declarations)!=1 or declarations[0].size>4096:
        return None
    declared=titleprobe.parse_declared_boot(read(declarations[0],limit=4096))
    if not declared:
        return None
    want='/'+declared.casefold()
    matches=[entry for entry in files if entry.internal_path.replace('\\','/').casefold()==want]
    return matches[0] if len(matches)==1 else None


def boot_entry(image):
    '''The uniquely declared boot file as a read-only Located entry, or None.'''
    return _declared_boot_entry(image,discimage.identify(image))


#: The file each console starts, where no SYSTEM.CNF declares one. The Xbox
#: names beside `default.xbe` are the game's own on discs that hold a launcher
#: or several games; the registry anchors those builds on them.
BOOT_FILES = {
    "gc": ("/main.dol",),
    "xbox": ("/default.xbe", "/burnout3.xbe", "/b4.xbe"),
    "x360": ("/default.xex",),
    "psp": ("/psp_game/sysdir/eboot.bin",),
}


def _boot_digest(image, img):
    '''SHA-256 of the image's boot file; empty when unavailable.

    The uniquely declared one on a PlayStation 2 disc, the console's fixed name
    elsewhere, and the whole cartridge on a DS, which is what the registry
    anchors each of them on. Only PlayStation 2 answered until 2026-12-23, so
    every other disc opened as "incomplete: no title".
    '''
    import hashlib
    from . import registry, title
    try:
        entry=_declared_boot_entry(image,img)
        if entry is not None:
            declared=hashlib.sha256(read(entry)).hexdigest()
            if registry.by_sha256(declared):
                return declared
            # A demo disc declares its menu and keeps the game one folder
            # down: `BURNOUT2/BURNOUT2.ELF` on the 2005-06-21 Revenge demo.
            for inner in entries(image):
                if inner.internal_path.count('/')==2 and \
                        inner.name.lower().endswith(title.BOOT_SUFFIXES):
                    digest=hashlib.sha256(read(inner)).hexdigest()
                    if registry.by_sha256(digest):
                        return digest
            return declared
        if img.container==discimage.NDS:
            whole=hashlib.sha256()
            with open(image,'rb') as fh:
                for block in iter(lambda: fh.read(1<<22),b''):
                    whole.update(block)
            return whole.hexdigest()
        found=''
        names=BOOT_FILES.get(img.platform,())
        held={e.internal_path.replace('\\','/').casefold():e for e in
              itertools.chain(entries(image),unlisted(image))
              if not e.is_dir} if names else {}
        for name in names:
            if name in held:
                digest=hashlib.sha256(read(held[name])).hexdigest()
                if registry.by_sha256(digest):
                    return digest
                found=found or digest
        return found
    except Exception:                                        # noqa: BLE001
        return ''


# ---------------------------------------------------------- the resolver ---
class DiscResolver(locator_mod.Resolver):
    """`core.locator`'s **storage** resolver: the files inside a disc image.

    §3.4 of `Reversing/Documentation/CONTAINER_LOCATOR_ARCHITECTURE.md`. The
    whole of it is a *surface*: every answer below comes from `entries`,
    `locate` and `discwalk` above, and **no new reader exists**. That is the
    point of the resolver protocol rather than a second enumeration — two
    walks of one image are two things that can disagree about what is on it,
    which is the same argument `listdir` makes one level down.

    `tree = True` (P2): every member carries a `/`-separated path, so this is
    the level a Disc pane draws, and §3.7 makes it the level a *nested* chain
    keeps drawing — a `.TXD` opened from a disc, and a texture opened from
    that `.TXD`, both still show the disc's tree, because only this resolver
    has one.

    **Selected by content, never by extension.** `bin.discimage.identify` is
    asked about the host *path*; a `.iso` that is not an image is refused and
    a `.bin` that is one is accepted, which is the standing rule
    `the-filename-is-evidence-the-content-is-truth` applied to a segment.
    """

    name = locator_mod.DISC
    tree = True

    # -- identification ----------------------------------------------------
    def claims(self, source, ctx=None):
        """Does `bin.discimage` identify the host as a container?

        A Source with no `path` is not a file on disk — a `RangeSource` over a
        member, a `BytesSource` of derived bytes — and this resolver has
        nothing to identify. Refusing is the honest answer and it is also the
        right one: a disc image nested inside another container is a case
        nothing in this corpus has, so claiming it would be a promise made on
        no evidence.
        """
        path = getattr(source, "path", "")
        if not path:
            return locator_mod.Claim(False, self.name, "")
        try:
            kind = discimage.identify(path).container
        except Exception:                                    # noqa: BLE001
            return locator_mod.Claim(False, self.name, "")
        if kind and kind != discimage.UNKNOWN:
            return locator_mod.Claim(True, self.name, kind)
        return locator_mod.Claim(False, self.name, "")

    # -- membership --------------------------------------------------------
    def members(self, source, ctx=None):
        """One `Member` per file the image holds. A **generator**.

        `entries` is a generator deliberately — an Explorer draws the root long
        before a 798-file walk finishes — and materialising it here to hand
        back a length would undo that. `find` below does not go through this at
        all, so enumerating is what a *listing* costs, not what an *address*
        costs.
        """
        path = getattr(source, "path", "")
        if not path:
            return
        for entry in entries(path):
            yield self.member_of(entry)

    @staticmethod
    def member_of(entry):
        """A `Member` for one `Located`.

        The key is the internal path **exactly as `discwalk` reports it**, case
        preserved; `normalize_key` is what makes the lookup case-insensitive,
        so the key stays a fact about the disc and the comparison stays a fact
        about ISO 9660.

        `extent` is None and `open` overrides. A disc member *is* a byte range
        — `base + lba * 2048`, normalised across all three containers by
        `Located.offset` — but where that range lives is the directory record's
        statement about the *volume*, and handing it to the default opener as
        an offset into the host would be asserting that the volume and the file
        are the same thing. They are for a plain `.iso` and not for a `.cso`.
        """
        return locator_mod.Member(
            entry.internal_path,
            label=entry.name,
            kind=outline_mod.DIR if entry.is_dir else outline_mod.FILE,
            path=entry.internal_path,
            opens=not entry.is_dir,
            size=entry.size,
            extent=None,
            obj=entry)

    def normalize_key(self, key):
        """Upper case — ISO 9660 is case-insensitive and `locate` already
        matches that way, so `Locator.__eq__` has to as well or two spellings
        of one member would be two members in a recent-files list."""
        return key.upper() if isinstance(key, str) else key

    def find(self, source, key, ctx=None):
        """`locate`'s early-exit scan, not `members()`'s full walk.

        The inherited `Resolver.find` compares every member's key; on a
        798-file image that reads every directory record to answer a question
        the first match settles. `NotOnDisc` becomes None — *"no member X in
        Y"*, which the walk turns into a refusal that keeps the container open
        — while `discwalk.Unsupported` is allowed through, because *"a Wii
        partition is AES-encrypted and the title key is not in the image"* is a
        better sentence than *"no member"* and it is not this layer's to
        summarise away.
        """
        path = getattr(source, "path", "")
        if not path:
            return None
        try:
            return self.member_of(locate(path, key))
        except NotOnDisc:
            return None

    def open(self, source, member, ctx=None):
        """A window on the entry's payload. **Reads nothing.**

        A `RangeSource` costs two integers, which is what lets one member of a
        4 GB image be opened without the image being anywhere near memory
        (§3.2). The bytes it addresses are the bytes `discwalk.read` returns:
        both go through `bin.discimage.open_image`, so a `.cso` and a raw
        2352-byte CD image address the same logical volume here as they do
        there — see `locator.FileSource`, which asks the transport for the
        length this window is clamped to.
        """
        entry = getattr(member, "obj", None)
        if entry is None:
            return None
        return locator_mod.RangeSource(source, entry.offset, entry.size)


#: Registered at import. **Nothing resolves a `disc` segment until this module
#: is imported** — which every consumer of a disc locator already does, and
#: which `core.locator` itself does not, because a resolver that imported its
#: own registry's users would close the cycle the lazy import in
#: `locator._legacy_split` exists to keep open.
DISC_RESOLVER = locator_mod.register(DiscResolver())
