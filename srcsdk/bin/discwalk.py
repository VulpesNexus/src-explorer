"""
srcsdk.bin.discwalk — enumerate and read the files inside a disc image.

`bin.discimage` identifies an image and lists its **root**; it says of itself
that it "does not extract", and that boundary is right. What was missing is the
step between the two: a recursive walk that yields every file with its extent,
and a read that returns one file's bytes. Neither writes anything, so this stays
on the read-only side of that boundary and `tools.corpusextract` owns the
decision to put bytes on disc.

**Why this had to exist.** The corpus is the SDK's validation specification, and
until now nothing could answer *"is this build's extraction complete?"* — the
only way to know what a disc holds was to have already extracted it. So a build
whose companion assets were never pulled out looked exactly like a build that
has none, and a capability measured on the first kind was reported as working.
That is the failure this module is written to make impossible to repeat.

    ISO 9660    PS2, PSP, and every magazine coverdisc
    XDVDFS      original Xbox and Xbox 360, at all four partition bases
    GameCube    the FST at 0x424
    NDS         the cartridge's FNT and FAT, through `bin.nds.walk` (byte
                offsets, not sectors; since 2026-10-24)

Not read, and each says why rather than being silently absent:

    Wii         partitions are encrypted; the title key is not in the image

SUPERSEDED 2026-10-24, kept: NDS was listed here as not read, because "a
cartridge ROM's filesystem is a different structure and no Burnout DS asset
the SDK reads lives in it". `bin.nds` has read that structure since 2026-08-19.

Stdlib-only.
"""
import os
import struct

from . import discimage

SECTOR = discimage.SECTOR

#: A directory nest deeper than this is a malformed image or a cycle. The
#: deepest real path in this corpus is 6 (`PSP_GAME/USRDIR/TRACKS/AS/C1_V1/`).
MAX_DEPTH = 16

#: A single file larger than this is read in chunks rather than at once. Some
#: Burnout worlds are 93 MB and a PSP `.rws` bank is larger still.
CHUNK = 4 * 1024 * 1024


class DiscFile(object):
    """One file inside an image: where it is, how big, and its path."""

    __slots__ = ("path", "size", "lba", "base")

    def __init__(self, path, size, lba, base=0):
        self.path = path          # "/TRACKS/US/C2_V1/STREAMED.DAT"
        self.size = size
        self.lba = lba
        self.base = base          # the partition base, for XDVDFS

    @property
    def offset(self):
        return self.base + self.lba * SECTOR

    @property
    def name(self):
        return self.path.rsplit("/", 1)[-1]

    def __repr__(self):
        return "DiscFile(%s, %d bytes)" % (self.path, self.size)


class Unsupported(Exception):
    """This container cannot be walked, and the message says why."""


def walk(image, path=None, container=None):
    """Yield a `DiscFile` for every file in an image, depth first.

    `image` is a `discimage.DiscImage` or a path. Directories are traversed and
    not yielded: a caller wants files, and a directory with no files in it is
    not evidence of anything.

    `container` names which filesystem to read **when an image carries more
    than one**. A pressed Xbox disc already does — a stock ISO 9660 volume at
    LBA 16 and XDVDFS at 0x18300000 — and `model.dualdisc` authors images that
    carry a PS2 volume and an Xbox one over the same sectors. `identify()`
    returns a single verdict and probes XDVDFS before ISO 9660, so asking it
    for a dual image's *PS2* half silently returns the Xbox half's file list:
    the caller who knows which side it wants has to be able to say so.
    """
    img = image if isinstance(image, discimage.DiscImage) \
        else discimage.identify(image)
    target = path or img.path
    if container is not None:
        img = discimage.DiscImage(target)
        img.container = container
    if img.container == discimage.ISO9660:
        reader = _iso_walk
    elif img.container == discimage.XDVDFS:
        reader = _xdvd_walk
    elif img.container == discimage.GAMECUBE:
        reader = _gc_walk
    elif img.container == discimage.WII:
        raise Unsupported(
            "a Wii partition is AES-encrypted and the title key is not in the "
            "image; nothing in this corpus needs it")
    elif img.container == discimage.NDS:
        # SUPERSEDED 2026-10-24, kept: this raised `Unsupported("a DS
        # cartridge ROM's filesystem is a different structure, and no Burnout
        # DS asset this SDK reads lives inside it")`. The structure is read
        # now -- `bin.nds.walk` returns every path the cartridge's FNT names
        # with its byte range -- and refusing it left a DS cartridge the one
        # held build whose image opened in the Explorer and listed nothing.
        reader = _nds_walk
    else:
        raise Unsupported("container not identified: %s" % img.container)
    with discimage.open_image(target) as fh:
        for item in reader(fh, img):
            yield item


def read(image, disc_file, limit=None):
    """The bytes of one `DiscFile`. Reads only what the entry declares, and
    raises `OSError` when the image ends first: a part is not the file."""
    target = image.path if isinstance(image, discimage.DiscImage) else image
    n = disc_file.size if limit is None else min(limit, disc_file.size)
    with discimage.open_image(target) as fh:
        fh.seek(disc_file.offset)
        blob = fh.read(discimage.held(fh, n))
    if len(blob) < n:
        raise OSError("the disc image ends inside %s: %d of %d bytes are there"
                      % (disc_file.path, len(blob), n))
    return blob


def copy(image, disc_file, out_path):
    """Write one `DiscFile` to `out_path`. **The only write in this module's
    reach, and it is the caller who chose the path.**

    Chunked, because a Burnout world is 93 MB and reading a whole disc into
    memory to write it back out is how an extraction of 85 images becomes a
    machine nobody can use while it runs.

    Returns the bytes the image gave. `out_path` appears only when that is the
    whole file, so an image that ends early leaves nothing to be taken for it.
    """
    target = image.path if isinstance(image, discimage.DiscImage) else image
    parent = os.path.dirname(out_path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    left = disc_file.size
    tmp = "%s.%d.partial" % (out_path, os.getpid())
    try:
        with discimage.open_image(target) as fh:
            fh.seek(disc_file.offset)
            with open(tmp, "wb") as out:
                while left > 0:
                    block = fh.read(min(CHUNK, left))
                    if not block:
                        break
                    out.write(block)
                    left -= len(block)
        if not left:
            os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return disc_file.size - left


# ---------------------------------------------------------------- ISO 9660 --
def _iso_walk(fh, img):
    pvd = discimage._read_at(fh, 16 * SECTOR, SECTOR)
    if len(pvd) < 190 or pvd[1:6] != b"CD001":
        raise Unsupported("no ISO 9660 primary volume descriptor at 0x8000")
    root = pvd[156:190]
    lba = struct.unpack_from("<I", root, 2)[0]
    size = struct.unpack_from("<I", root, 10)[0]
    for item in _iso_dir(fh, lba, size, "", 0):
        yield item


def _iso_dir(fh, lba, size, prefix, depth):
    if depth > MAX_DEPTH or size <= 0:
        return
    blob = discimage._read_at(fh, lba * SECTOR, size)
    for entry in discimage._iso_dir_records(blob):
        path = "%s/%s" % (prefix, entry.name)
        if entry.is_dir:
            for item in _iso_dir(fh, entry.lba, entry.size, path, depth + 1):
                yield item
        else:
            yield DiscFile(path, entry.size, entry.lba)


# ------------------------------------------------------------------ XDVDFS --
def _xdvd_walk(fh, img):
    base = None
    for candidate in discimage.XDVD_BASES:
        off = candidate + discimage.XDVD_DESCRIPTOR_SECTOR * SECTOR
        if discimage._read_at(fh, off, 20) == discimage.XDVD_MAGIC:
            base = candidate
            break
    if base is None:
        raise Unsupported("no XDVDFS volume descriptor at any known base")
    desc = discimage._read_at(fh,
                              base + discimage.XDVD_DESCRIPTOR_SECTOR * SECTOR,
                              SECTOR)
    if len(desc) < 32:
        raise Unsupported("the XDVDFS volume descriptor is cut short")
    lba, size = struct.unpack_from("<II", desc, 20)
    for item in _xdvd_dir(fh, base, lba, size, "", 0):
        yield item


def _xdvd_dir(fh, base, lba, size, prefix, depth):
    if depth > MAX_DEPTH or size <= 0:
        return
    # **The whole directory, not the first 4,096 entries.** `discimage`'s own
    # tree reader caps at 4,096 because it only ever wanted the root; a walk
    # that silently stops at a cap reports a build as complete when it is not,
    # which is the exact defect this module exists to prevent.
    for entry in discimage._xdvd_tree(fh, base, lba, size, limit=1 << 30):
        path = "%s/%s" % (prefix, entry.name)
        if entry.is_dir:
            for item in _xdvd_dir(fh, base, entry.lba, entry.size, path,
                                  depth + 1):
                yield item
        else:
            yield DiscFile(path, entry.size, entry.lba, base)


# --------------------------------------------------------- Nintendo DS ROM --
def _nds_walk(fh, img):
    """Every file the cartridge's FNT names, through `bin.nds.walk`.

    A cartridge has no sectors: `nds.walk` returns a **byte** offset, which
    goes in `base` with `lba` zero, the normalization `_gc_walk` already uses
    for GameCube. The ARM9, ARM7, banner, FNT and FAT are byte ranges and not
    files (`bin.nds.regions`), so they are not yielded here either.
    """
    from . import nds
    for path, size, offset in nds.walk(fh):
        yield DiscFile("/" + path.lstrip("/"), size, 0, offset)


# ---------------------------------------------------------------- GameCube --
#: The GCM header states where its filesystem table is and how long. The FST is
#: a flat array of 12-byte entries followed by a string table; entry 0 is the
#: root and its `length` is the entry count, which is what bounds the walk.
GC_FST_OFFSET = 0x424
GC_FST_SIZE = 0x428
GC_FST_ENTRY = 12


def _gc_walk(fh, img):
    head = discimage._read_at(fh, 0, 0x440)
    if len(head) < 0x440:
        raise Unsupported("GameCube header is short")
    fst_off = struct.unpack_from(">I", head, GC_FST_OFFSET)[0]
    fst_len = struct.unpack_from(">I", head, GC_FST_SIZE)[0]
    if not fst_off or not fst_len:
        raise Unsupported("GameCube header declares no filesystem table")
    fst = discimage._read_at(fh, fst_off, fst_len)
    if len(fst) < GC_FST_ENTRY:
        raise Unsupported("GameCube filesystem table is unreadable")
    count = struct.unpack_from(">I", fst, 8)[0]
    strings = count * GC_FST_ENTRY
    if count <= 0 or strings > len(fst):
        raise Unsupported("GameCube FST declares %d entries in %d bytes"
                          % (count, len(fst)))

    def name_at(offset):
        end = fst.find(b"\0", strings + offset)
        if end < 0:
            end = len(fst)
        return fst[strings + offset:end].decode("latin-1", "replace")

    # A GameCube directory entry states the index one past its last child, so
    # the tree is walked with an explicit stack of those bounds rather than by
    # recursion into extents.
    stack = [("", count)]
    i = 1
    while i < count:
        raw = struct.unpack_from(">III", fst, i * GC_FST_ENTRY)
        is_dir = bool(raw[0] >> 24)
        name = name_at(raw[0] & 0xFFFFFF)
        while len(stack) > 1 and i >= stack[-1][1]:
            stack.pop()
        prefix = stack[-1][0]
        if is_dir:
            stack.append(("%s/%s" % (prefix, name), raw[2]))
        else:
            # `offset` is a byte offset on GameCube, not an LBA.
            yield DiscFile("%s/%s" % (prefix, name), raw[2], 0, raw[1])
        i += 1
