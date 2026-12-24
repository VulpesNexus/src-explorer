"""
srcsdk.core.openable — what the SDK can open, and how to get bytes.

    openable.filters()          for a file dialog
    openable.read(path)         bytes, or a Diagnosis

Two small services that between them remove the last reasons an Explorer
surface had to know about storage.

**The file dialog.** Its filter list read
`"*.ELF *.elf SLUS* SLES* SLPS* SLKA* SLED* SLPM* *.xbe *.dol"` — eleven
patterns naming three executable containers and four Sony serial prefixes,
written out in the GUI. Adding a Dreamcast or PSP reader would have required
editing the Explorer, which is precisely the rule the architecture is supposed
to enforce. The list is now **derived**: `bin.container` says which executables
it reads, `bin.discimage` which images, `core.formats` which assets. A new
reader appears in the dialog by existing.

**Reading bytes.** `OpenAsset.__init__` did `open(path, "rb")`. That is Layer 0
from Layer 4, and it is the one call that would have to change the day content
arrives from inside an archive, a disc image or a network dump rather than from
a file. Routing it here means the Explorer asks *"give me this content"* and the
SDK decides what that means.

Stdlib-only.
"""
import collections
import os

#: How much of a large file to read when the caller only needs a window.
DEFAULT_LIMIT = 64 << 20

#: The cap that is not a cap. Larger than any file this project can hold and
#: small enough to be an ordinary `int` everywhere it is used.
WHOLE_FILE = 1 << 62

Content = collections.namedtuple("Content", "blob path size truncated problem")


def executable_patterns():
    """Glob patterns for every executable container the SDK reads.

    Serial-named PlayStation executables carry no extension, so their patterns
    come from the corpus's own serial prefixes rather than from a list typed
    into a dialog.

    **Derived from `container.READERS`, with no exceptions.** There used to be
    one: `xex` was skipped with the note *"identified, not readable — not
    offered"*, which was true and then quietly stopped being true when
    `bin.xex` landed. A hand-maintained exclusion beside a derived list is the
    frontend-lags-backend defect in miniature — **a reader that exists is a
    format the user may open**, and the dialog now says so by construction.
    """
    from ..bin import container
    from . import corpus
    out = []
    for reader in container.READERS:
        if reader.name == "elf":
            out.extend(["*.ELF", "*.elf"])
        else:
            out.append("*.%s" % reader.name)
    prefixes = getattr(corpus, "SERIAL_PREFIXES", None) or (
        "SLUS", "SLES", "SLPS", "SLPM", "SLKA", "SLED", "SLAJ", "SCED")
    out.extend("%s*" % p for p in sorted(set(prefixes)))
    return out


def image_patterns():
    """Glob patterns for every disc image container the SDK identifies.

    One line, and it is `bin.discimage.patterns()` — the readers' own answer.

    **Rewritten 2026-09-03, and the version it replaces is the cautionary
    case the liveness test in `tests/test_formats.py` was written for.** It
    read::

        out = ["*.iso", "*.bin", "*.cue", "*.img"]
        if hasattr(discimage, "CISO_MAGIC"):
            out.append("*.cso")
        if hasattr(discimage, "GC_MAGIC"):
            out.extend(["*.gcm", "*.dol"])
        if hasattr(discimage, "NDS"):
            out.append("*.nds")

    That called itself derived and was not. Every `hasattr` probe asks whether
    a **constant** is present, not whether a reader is — `CISO_MAGIC` is four
    bytes, and a module that deleted `CisoReader` and kept the magic would
    still have offered `*.cso`. Four of the eight suffixes were typed outright
    and could not follow the owner at all, and two of them were wrong in
    opposite directions: `*.cue` is a sidecar no reader accepts (0 of 38
    identified) and `*.dol` is a GameCube **executable**, which belongs to
    `executable_patterns()`; meanwhile `*.mdf` and `*.xiso`, which readers do
    accept, were never offered. The three sites downstream of this one — the
    Disc-image filter, the *choose your game* dialog and `image_phrase()` --
    all inherited both faults.
    """
    from ..bin import discimage
    return sorted(discimage.patterns())


def asset_patterns():
    """Glob patterns for every asset format a codec claims.

    **Extension-keyed, and that is not the whole product.** `formats.all_
    formats()` is keyed by suffix, so a family the SDK resolves by filename
    *stem* has no entry and never reached this list: all 807 `.dat` in the
    corpus open, and are **named** — `STREAMED.DAT` reads *Track world,
    streamed (B3+)* — while File > Open could not offer one without the user
    choosing *All files*. `stem_patterns()` is the other half.
    """
    from . import formats
    return sorted(set(["*%s" % f.ext for f in formats.all_formats() if f.ext]
                      + formats.stem_patterns()))


def stem_patterns():
    """Glob patterns for the extensions stem-named assets are found under."""
    from . import formats
    return formats.stem_patterns()


def image_filters():
    """`[(label, patterns)]` for a chooser that wants a DISC IMAGE.

    `filters()` above offers everything the SDK reads, which is right for
    *open an asset* and wrong for *choose your game*: a person picking a disc
    should not be offered a `.bgv`. Derived from `image_patterns` for the
    reason `image_phrase` is — a surface that spells `"*.iso"` has decided
    what this SDK reads, and the day a container arrives that sentence is
    wrong with nothing pointing at it.
    """
    return [("Disc image", " ".join(image_patterns())),
            ("All files", "*.*")]


def image_extension():
    """The suffix a NEW disc image should take. The commonest the SDK reads.

    Named here rather than at a call site so *"write the patched copy to"*
    does not have to know one.
    """
    patterns = image_patterns()
    return ".iso" if "*.iso" in patterns else patterns[0].lstrip("*")


def image_phrase():
    """The disc containers, spelled for a sentence: `".iso, .bin or .cso"`.

    **A surface that spells an extension has decided what this SDK reads.**
    `tools.discpanel` carried the literal `".iso, .bin or .cso"` inside a
    refusal, which `tools.layeraudit` flags for the reason it exists: the day
    a reader arrives or leaves, that sentence is wrong and nothing points at
    it. Composed from `image_patterns`, it cannot be.
    """
    exts = [p.lstrip("*") for p in image_patterns()]
    if len(exts) < 2:
        return "".join(exts)
    return "%s or %s" % (", ".join(exts[:-1]), exts[-1])


def filters():
    """`[(label, pattern string)]` for a file dialog, derived not written.

    Ordered widest-first so the default selection opens anything; a user who
    wants to narrow can, and a user who does not is never told their file is
    the wrong type by a dialog that has simply not heard of it.

    **The stem families get a row of their own**, because grouping them under
    *Assets* would be truthful and useless: a person looking for a Burnout 3
    track is looking for the word *track*, and `*.dat` tells them nothing. The
    row's label names the families rather than the extension, and the extension
    list behind it is measured (`formats.STEM_EXTENSIONS`) rather than assumed.
    """
    everything = ["*.*"]
    return [
        ("All files the SDK can open",
         " ".join(executable_patterns() + image_patterns() + asset_patterns())),
        ("Game executables", " ".join(executable_patterns())),
        ("Disc images", " ".join(image_patterns())),
        ("Assets", " ".join(asset_patterns())),
        ("Track worlds and data files (named by filename)",
         " ".join(stem_patterns())),
        ("All files", " ".join(everything)),
    ]


def read(path, limit=None):
    """`Content` — the bytes behind an **address**, or a stated problem.

    Never raises. A caller in the Explorer must be able to show *something*,
    and "this could not be read, because …" is more useful than a traceback.

    **`path` may be any locator** — a plain path, a disc member
    (`image!/INTERNAL/PATH`), or a chain of them
    (`image!/TRACKS/X/STATIC.DAT!gen2static:texture/0`). That is the change
    this module's own docstring predicted — *"the one call that would have to
    change the day content arrives from inside an archive, a disc image or a
    network dump rather than from a file"* — and it is the whole of it:
    nothing above here learns that containers exist, and every editor, codec,
    validator and exporter opens a container-resident asset unmodified.

    **Rewritten 2026-09-03 (stage 3) to `parse → resolve → the innermost
    Source`**, per `CONTAINER_LOCATOR_ARCHITECTURE.md` §3.3 and §6 row 6. The
    superseded implementation is kept in this note because its shape is the
    reason the model exists: it asked `_disc_entry` — *is there exactly one
    `!` whose left half is a file?* — and if so read through `discfs`, and
    otherwise opened the path. One container kind, one separator, one
    resolver, and no way for a second container to arrive without editing this
    function. `_disc_entry` and `_read_disc` are deleted; `core.discfs` is
    still the parser of the legacy form (`locator.parse` calls
    `discfs.split`'s measured rule) and still the reader behind it
    (`discfs.DiscResolver`), so **every stored `image!/INTERNAL/PATH` string
    resolves byte for byte as before** — pinned by
    `test_discfs.OpeningTests`.

    Three properties the old code had that this one keeps, because losing any
    of them is a data-loss defect and two of them have already been one:

    * `size` is the **member's declared size**, not the length read, so a
      windowed read reports `truncated=True` and `Codec.needs_whole_file`
      triggers the same re-read it does for an 89 MiB world on disk;
    * `limit=WHOLE_FILE` means the whole member, expressed as a number rather
      than a sentinel a `read()` would try to preallocate;
    * nothing is held in memory to resolve an address — a member of a 4 GB
      image is a `RangeSource`, which costs two integers (§3.2).
    """
    if not isinstance(path, str):
        try:
            path = os.fspath(path)
        except TypeError:
            return Content(b"", path, 0, False,
                           "%s is not an address" % type(path).__name__)
    from . import locator as locator_mod
    try:
        loc = locator_mod.parse(path)
    except locator_mod.LocatorError as exc:
        return Content(b"", path, 0, False, str(exc))
    load_resolvers(loc)
    resolved = locator_mod.resolve(loc)
    try:
        return _content_of(resolved, path, limit)
    finally:
        # A handle held on a disc image is a handle `tools.discreplace` cannot
        # write past on Windows, and `read` is called on every open.
        resolved.close()


def load_resolvers(loc):
    """Import the vocabularies this locator names, so they are registered.

    A resolver registers when its module is imported: `core.discfs` registers
    `disc`, and `codecs.base.register` registers one per codec that declares
    `members()`. `core.locator` imports neither — it is the registry, and a
    registry that imported its own users would close the cycle. So the walk's
    *entry point* is where the vocabulary is made present, and it is made
    present only when an address actually names it: an ordinary path imports
    nothing, and a `disc` segment does not drag in 40 codec modules.

    Failures are swallowed for the reason the old `_disc_entry` swallowed
    them: a caller opening `C:/x.bgd` may not be made to depend on
    `bin.discimage`, and an address naming a vocabulary this build does not
    have is `resolve`'s refusal to word — *"no resolver named X; this SDK
    knows …"* — not an exception out of a menu.

    **Public because `read` is not the only entry point.** The Explorer's
    `_track_container` asks a resolver whether its members form a tree, and an
    unregistered resolver would answer that question by absence — a disc member
    would silently stop being walkable in any process that had not yet read
    one. A caller that is about to consult `locator.RESOLVERS` for an address
    calls this first.
    """
    from . import locator as locator_mod
    names = set(seg.resolver for seg in loc.segments)
    if not names:
        return
    if locator_mod.DISC in names and locator_mod.DISC not in locator_mod.RESOLVERS:
        try:
            from . import discfs                              # noqa: F401
        except Exception:                                    # noqa: BLE001
            pass
    if names - {locator_mod.DISC} - set(locator_mod.RESOLVERS):
        try:
            from .. import codecs                             # noqa: F401
        except Exception:                                    # noqa: BLE001
            pass


def read_range(path, offset, length):
    """`(bytes, size)`: one range of the content behind an address.

    `read` answers with a window from the start, which is right for a parser
    and wrong for a person scrolling: with `DEFAULT_LIMIT` at 64 MiB, the byte
    view of a 180 MB movie ended at 64 MiB and said nothing. Raises `OSError`
    or `ValueError` with the resolver's own sentence.
    """
    from . import locator as locator_mod
    loc = locator_mod.parse(os.fspath(path))
    load_resolvers(loc)
    resolved = locator_mod.resolve(loc)
    try:
        if not resolved.ok or resolved.source is None:
            raise ValueError(resolved.problem or "there is nothing to read here")
        src = resolved.source
        start = max(0, min(int(offset), src.size))
        return src.read(start, max(0, min(int(length), src.size - start))), src.size
    finally:
        resolved.close()


class OpenSource(object):
    """The content behind an address, held open for many ranges.

    `read_range` walks the whole address for every call, which a scroll can
    afford and a movie of 9,000 pictures cannot.
    """

    def __init__(self, path):
        from . import locator as locator_mod
        loc = locator_mod.parse(os.fspath(path))
        load_resolvers(loc)
        self._resolved = locator_mod.resolve(loc)
        if not self._resolved.ok or self._resolved.source is None:
            problem = self._resolved.problem or "there is nothing to read here"
            self.close()
            raise ValueError(problem)
        self.size = self._resolved.source.size

    def read(self, offset, length):
        """Bytes of the range, short at the end of the content."""
        offset = min(offset, self.size)
        return self._resolved.source.read(offset,
                                          min(length, self.size - offset))

    def close(self):
        self._resolved.close()


def open_source(path):
    """`OpenSource` for an address. The caller closes it."""
    return OpenSource(path)


def _content_of(resolved, path, limit):
    """`Content` from a walked chain. The whole of `read`'s policy.

    `size` is the innermost **member's** declared size when there is a member,
    and the host Source's length when the address is a host. The second half
    is a correction the model brought with it: the old code took
    `os.path.getsize`, while the bytes came from `bin.discimage.open_image`,
    which presents a `.cso` as the volume it *decompresses to* and a raw
    2352-byte CD image as its 2048-byte logical volume. Size and blob
    therefore disagreed for both transports. `FileSource` asks the transport,
    so they agree now.

    **This was first written here as *"0 `.cso` and 0 raw CD images in this
    corpus, so a latent disagreement repaired"*, and the sentence is kept
    because measuring it refuted it.** Instrument: every file under
    `Authored`, `Reversing/Source Files`, `Public` and the PS2 library with a
    disc-image suffix — **3,171 candidates, 76 identified as containers** —
    each opened through `discimage.open_image` and its presented `total`
    compared with its length on disk. `.cso`: **0**. Files where the two
    differ: **15**, all raw 2352-byte CD images, and they include
    `BURNOUTDEMO.bin` and the PAL Burnout 1 demo. So this is an **observed**
    repair on 15 corpus files, not a latent one.

    Measured on `burnout.bin` (Burnout press kit, the smallest of the 15):
    59,761,968 bytes on disk, 52,037,632 presented. The superseded code
    answered `size=59,761,968 blob=52,037,632 truncated=True` — **for a file
    it had read completely**, and it answered the same with
    `limit=WHOLE_FILE`, so `Codec.needs_whole_file`'s re-read came back
    "truncated" too and the Explorer's *"only part of the file was read, so
    this reading is provisional"* was unavoidable on every raw CD image in the
    corpus. It now answers `size=52,037,632 blob=52,037,632 truncated=False`.
    """
    member = resolved.member
    declared = None
    if member is not None and getattr(member, "size", None) is not None:
        declared = int(member.size)

    # **A refusal is checked BEFORE the Source, and that ordering is the whole
    # of a defect measured while writing this.** `Resolved` keeps the partial
    # chain on purpose — a walk that refused at level 2 still says what level 1
    # was, which is what lets the Explorer keep the container open — so
    # `Resolved.source` on a refusal is the **host**, not the member. Reading
    # it returned the whole 193 MB image for `IMAGE!/NO/SUCH.BGD` with
    # `problem == ""`: a stale locator in a recent-files list answered with the
    # disc it named, silently, as if the file were there. Pinned by
    # `test_discfs.test_a_missing_internal_path_reads_as_a_problem_not_the_image`.
    if not resolved.ok:
        size = declared if declared is not None else _host_size(resolved)
        return Content(b"", path, size, False, resolved.problem)

    src = resolved.source
    if src is None:
        size = declared if declared is not None else _host_size(resolved)
        return Content(b"", path, size, False, "there is nothing to read here")
    if declared is None:
        declared = src.size

    cap = limit or DEFAULT_LIMIT
    want = src.size if cap >= WHOLE_FILE else min(cap, src.size)
    try:
        blob = src.read(0, want)
    except Exception as exc:                                 # noqa: BLE001
        return Content(b"", path, declared, False,
                       "%s: %s" % (type(exc).__name__, exc))
    return Content(blob, path, declared, declared > len(blob), "")


def _host_size(resolved):
    """The host's length when the walk produced no Source at all.

    Kept because the superseded `read` answered with it: `os.path.getsize`
    succeeded and the *open* failed, and a caller that is told the file is
    0 bytes long has been told something false about it.

    **Zero for an address that names a member**, though, because the host's
    length is then a fact about a different thing. `IMAGE!/NO/SUCH.BGD` reported
    `size = 214,433,792` — the image — for a file that is not in it, which is
    the size the *container* is and a number no caller of this function asked
    for. The superseded code answered `0` here and it was right to.
    """
    loc = getattr(resolved, "locator", None)
    if loc is None or getattr(loc, "segments", ()):
        return 0
    host = getattr(loc, "host", "")
    try:
        return os.path.getsize(host) if host else 0
    except OSError:
        return 0


#: A folder with more entries than this is a bulk directory, not an authored
#: grouping. The largest per-subject folder in the corpus is a track at 21
#: files; a whole-build asset dump runs to thousands, and treating one as a
#: grouping would say every file in it is part of every other.
MAX_SIBLINGS = 256


def siblings(path):
    """`[(name, path)]` — the files beside `path`, excluding itself.

    Listing a directory is storage's job, so it lives here rather than in the
    knowledge layer that consumes it: `knowledge.relations` states that a file
    belongs to the logical asset its folder names, and must not be the thing
    that opens the folder to find out. Never raises; an unreadable or oversized
    directory yields nothing, which the relation producers report as simply
    having no layout evidence.
    """
    if "!" in str(path):
        from . import locator
        try:
            loc = locator.parse(str(path))
            if len(loc.segments) == 1 and loc.last.resolver == locator.DISC:
                return _disc_siblings(loc)
        except (OSError, ValueError):
            return ()
    try:
        folder = os.path.dirname(os.path.abspath(path))
        names = os.listdir(folder)
    except OSError:
        return ()
    if len(names) > MAX_SIBLINGS:
        return ()
    me = os.path.basename(path).lower()
    out = []
    for name in sorted(names):
        full = os.path.join(folder, name)
        if name.lower() == me or not os.path.isfile(full):
            continue
        out.append((name, full))
    return tuple(out)


def directory_files(path):
    """Direct files in a folder or supported disc directory, with sibling budgets."""
    if "!" in str(path):
        from . import locator
        try:
            loc=locator.parse(str(path))
            if len(loc.segments)==1 and loc.last.resolver==locator.DISC:
                return _disc_siblings(loc,folder=True)
        except (OSError,ValueError):
            return ()
        return ()
    try:
        names=os.listdir(path)
        if len(names)>MAX_SIBLINGS:return ()
        return tuple((name,os.path.join(path,name)) for name in sorted(names)
                     if os.path.isfile(os.path.join(path,name)))
    except OSError:
        return ()


def _disc_siblings(loc,folder=False):
    """The files of one folder of a disc image, on any filesystem discs use.

    ISO 9660, Xbox, and GameCube images answer from the folder's own records
    (`_folder_siblings`). A DS cartridge keeps one table for the whole image,
    which `discfs` walks; it is read once per image and kept.
    """
    from ..bin import discimage
    from . import discfs
    if discfs.container_of(loc.host) != discimage.NDS:
        return _folder_siblings(loc, folder)
    import posixpath
    from . import locator
    key = loc.last.key.replace("\\", "/")
    where = (key if folder else posixpath.dirname(key)).strip("/").casefold()
    mine = "" if folder else posixpath.basename(key).casefold()
    here = _disc_folders(loc.host).get(where, ())
    if len(here) > MAX_SIBLINGS:
        return ()
    return tuple((posixpath.basename(path),
                  str(loc.parent.child(locator.DISC, path)))
                 for path in here if posixpath.basename(path).casefold() != mine)


#: `{(image, size, time): {folder: (paths)}}` for the few images last asked.
_DISC_FOLDERS = collections.OrderedDict()


def _disc_folders(image):
    import posixpath
    from . import discfs
    status = os.stat(image)
    stamp = (os.path.abspath(image), status.st_size, status.st_mtime_ns)
    if stamp not in _DISC_FOLDERS:
        folders = {}
        for entry in list(discfs.entries(image)) + list(discfs.unlisted(image)):
            path = "/" + entry.internal_path.strip("/")
            folders.setdefault(posixpath.dirname(path).strip("/").casefold(),
                               []).append(path)
        _DISC_FOLDERS[stamp] = {k: tuple(sorted(v, key=str.casefold))
                                for k, v in folders.items()}
        while len(_DISC_FOLDERS) > 4:
            _DISC_FOLDERS.popitem(last=False)
    return _DISC_FOLDERS[stamp]


def _xdvdfs_files(handle, directory):
    """`(folder as spelled, [file name])` from an Xbox disc, or None when the
    image has no Xbox filesystem. A missing folder is `([], [])`."""
    import struct
    from ..bin import discimage
    for base in discimage.XDVD_BASES:
        at = base + discimage.XDVD_DESCRIPTOR_SECTOR * discimage.SECTOR
        head = discimage._read_at(handle, at, len(discimage.XDVD_MAGIC) + 8)
        if head[:len(discimage.XDVD_MAGIC)] == discimage.XDVD_MAGIC:
            break
    else:
        return None
    lba, size = struct.unpack_from("<II", head, len(discimage.XDVD_MAGIC))
    actual = []
    for wanted in directory + [None]:
        entries = discimage._xdvd_tree(handle, base, lba, size) if size else []
        if wanted is None:
            return actual, [e.name for e in entries if not e.is_dir]
        entry = next((e for e in entries if e.is_dir
                      and e.name.casefold() == wanted.casefold()), None)
        if entry is None:
            return [], []
        actual.append(entry.name)
        lba, size = entry.lba, entry.size
    return [], []


def _nds_files(handle, directory):
    """The same for a Nintendo DS cartridge image, by its filename table."""
    from ..bin import nds
    def read(offset, length):
        handle.seek(offset)
        return handle.read(length)
    head = nds.parse(read(0, nds.HEADER_SIZE))
    if head is None or not head.crc_ok:
        return None
    wanted = [part.casefold() for part in directory]
    actual, names = [], []
    for path, _file_id in nds.files(read, head):
        parts = path.split("/")
        if [p.casefold() for p in parts[:-1]] == wanted:
            actual, names = parts[:-1], names + [parts[-1]]
    return actual, names


def _gcm_files(handle, directory):
    """`(folder as spelled, [file name])` from a GameCube disc, or None when
    the image has no GameCube header. A missing folder is `([], [])`.

    One read: the disc keeps its whole file table in one block of a few
    kilobytes (`bin.discimage._gamecube_walk`).
    """
    from ..bin import discimage
    if discimage._read_at(handle, 0x1C, 4) != b"\xc2\x33\x9f\x3d":
        return None
    listed = []
    discimage._gamecube_walk(handle, listed, 1 << 16, fold=False)
    actual, names = [], []
    for path, _size, _offset in listed:
        parts = path.split("/")[1:]
        if [p.casefold() for p in parts[:-1]] == [d.casefold() for d in directory]:
            actual = parts[:-1]
            names.append(parts[-1])
    return actual, names


def _folder_siblings(loc,folder=False):
    """Read only a disc member's ancestor directories, not the whole disc.

    ISO 9660, a GameCube disc's file table (`_gcm_files`), an Xbox disc's own
    filesystem (`_xdvdfs_files`), or a DS cartridge (`_nds_files`): an Xbox image
    can also carry a small ISO 9660 volume for its video partition, so the Xbox
    descriptor is asked for first, as `bin.discimage.identify` does.

    Uses the disc reader's existing directory-record parser and transport, so
    case aliases and raw/CD-compressed transports retain their established
    meaning. `_disc_siblings` answers for the other filesystem.
    """
    import posixpath
    import struct
    from ..bin import discimage
    from . import locator
    key = loc.last.key.replace("\\", "/")
    directory = [p for p in (key if folder else posixpath.dirname(key)).split("/") if p]
    if len(directory) > 16 or any(p in (".", "..") for p in directory):
        return ()
    with discimage.open_image(loc.host) as handle:
        found = _gcm_files(handle, directory)
        if found is None:
            found = _xdvdfs_files(handle, directory)
        if found is None:
            found = _nds_files(handle, directory)
        if found is not None:
            actual, entries = found
            if len(entries) > MAX_SIBLINGS:
                return ()
            mine = "" if folder else posixpath.basename(key).casefold()
            return tuple((name, str(loc.parent.child(
                locator.DISC, "/" + "/".join(actual + [name]))))
                for name in sorted(entries, key=str.casefold)
                if name.casefold() != mine)
        pvd = discimage._read_at(handle, 16 * discimage.SECTOR, discimage.SECTOR)
        if len(pvd) < 190 or pvd[1:6] != b"CD001":
            return ()
        lba = struct.unpack_from("<I", pvd, 158)[0]
        size = struct.unpack_from("<I", pvd, 166)[0]
        actual = []
        budget = 8 * 1024 * 1024
        for depth in range(len(directory) + 1):
            if not 0 < size <= min(2 * 1024 * 1024, budget):
                return ()
            raw = discimage._read_at(handle, lba * discimage.SECTOR, size)
            budget -= size
            if len(raw) != size:
                return ()
            entries = discimage._iso_dir_records(raw)
            if depth == len(directory):
                if len(entries) > MAX_SIBLINGS:
                    return ()
                mine = "" if folder else posixpath.basename(key).casefold()
                return tuple((entry.name, str(loc.parent.child(locator.DISC,
                              "/" + "/".join(actual + [entry.name]))))
                             for entry in sorted(entries, key=lambda e: e.name.casefold())
                             if not entry.is_dir and entry.name.casefold() != mine)
            entry = next((e for e in entries if e.is_dir
                          and e.name.casefold() == directory[depth].casefold()), None)
            if entry is None:
                return ()
            actual.append(entry.name)
            lba, size = entry.lba, entry.size
    return ()


# **`_open` was deleted 2026-09-03 (stage 3), and its job moved rather than
# vanished.** It read *"the handle for this path, routed through
# `bin.discimage.open_image`, which transparently decompresses a `.cso` — the
# day a reader for another transport lands, every caller gains it without being
# touched"*, and `read` was its only caller. `read` now resolves an address, and
# the handle is opened by `core.locator.FileSource._handle`, which routes
# through the same `open_image` for the same reason and additionally adopts the
# **transport's** length rather than the file's. Leaving `_open` here would have
# left a second, unexercised transport path with a test pointing at it —
# `test_architecture.test_reading_goes_through_the_transport_layer` now inspects
# the live one, because a test of a function nothing calls is a claim.


def read_bytes(path, limit=None):
    """The bytes behind `path`, raising `OSError` when there are none.

    **The locator-blind half of `read`.** `read` never raises because an
    Explorer pane must show something; a *codec* caller wants bytes or an
    exception, and every one of them wrote `open(path, "rb").read()` to get
    that — which is the one call this module exists to own. Builtin `open`
    cannot see a disc locator, so every such caller answered
    `FileNotFoundError` for an asset the SDK reads perfectly well.

    Measured, RC12 B-1: `Export for Blender`, `Open in Blender` and `Apply
    edits` all reported themselves available over
    `MSCLCAR11-CLONE.iso!/PVEH/COMP/CAR1.BGV` — because the *capability*
    gate went through `read` — and all three then raised
    `FileNotFoundError` out of a builtin `open` two frames further down.
    `read` had the same 436,224 bytes in hand at the time.

    The raised error is the ordinary one for the ordinary case, so nothing
    that already catches `OSError`/`FileNotFoundError` around a read changes
    behavior on a path that is a path.

    **`limit=None` means the WHOLE file, and that is the opposite of what
    `read` means by it.** `read` caps at `DEFAULT_LIMIT` because an Explorer
    pane must stay responsive on a 4.5 GB audio bank and can show a window;
    a codec cannot parse a window it did not ask for. Routing
    `assetexport._read` through the capped default would have silently
    truncated `USAM.PSW` — 89.4 MiB, the largest world in the corpus and the
    file `Codec.needs_whole_file` was written for — turning a fix for
    RC12 B-1 into a data-loss defect two orders of magnitude larger than the
    thing it repaired. A caller that wants a window says so.
    """
    got = read(path, limit or WHOLE_FILE)
    if got.problem:
        raise OSError(2, got.problem, path)
    if got.truncated and not limit:
        # A disc image that ends early: a codec handed the part would parse,
        # draw, or export it as the whole.
        raise OSError(5, "only %s of its %s bytes are there" % (
            format(len(got.blob), ","), format(got.size, ",")), path)
    return got.blob
