"""
srcsdk.bin.discimage — identify a disc image by its contents, never its name.

The project's first rule applied to whole discs: **a folder name is a claim, a
hash is a fact.** An acquisition folder called `burnout-3-takedown-europe-...`
contained a 7.46 GB image, which is larger than any PS2 DVD5 and is exactly the
size of an Xbox XDVD — the name said one platform and the bytes said another.

What it reads
-------------
    ISO 9660    "CD001" at 0x8001. PS2/PS1 (SYSTEM.CNF), PSP (UMD_DATA.BIN).
    XDVDFS      "MICROSOFT*XBOX*MEDIA" at one of four known offsets.
    GameCube    0xC2339F3D at 0x1C.
    Wii         0x5D1C9EA3 at 0x18.

XDVDFS lives at a different byte offset per disc generation, and that offset is
itself evidence of which console the disc was pressed for:

    0x00010000   bare XDVDFS ("xiso") -- an extracted or rebuilt image
    0x18300000   XGD1  -- original Xbox retail pressing
    0x0FD90000   XGD2  -- Xbox 360
    0x02080000   XGD3  -- Xbox 360, later

so `Burnout Revenge (Europe).iso` at 7.47 GB with the magic at 0x18300000 is an
**Xbox** disc regardless of what any folder, database or listing says.

Deliberately read-only and deliberately shallow: this identifies and lists, it
does not extract. Extraction is a decision made after identification, and
`tools/discimport.py` makes it.

Stdlib-only. Reads a few kilobytes for identification; hashing is opt-in
because it costs a full pass over 7 GB.
"""
import collections
import hashlib
import os
import struct
import zlib

from . import nds

SECTOR = 2048

ISO9660 = "iso9660"
XDVDFS = "xdvdfs"
GAMECUBE = "gamecube"
WII = "wii"
NDS = "nds"
UNKNOWN = "unknown"

#: Where the XDVDFS **partition** starts, per disc generation, and what that
#: says about the console the disc was pressed for.
#:
#: The volume descriptor is not at the partition base: it is **32 sectors in**,
#: exactly as in a bare xiso where the base is 0 and the descriptor is at
#: 0x10000. Searching at the bases themselves found nothing, and six Xbox and
#: Xbox 360 discs fell back to the dummy ISO 9660 they carry for the DVD-video
#: partition — reported as "ISO 9660, platform unknown", which is the same
#: shape as a PS2 disc. Measured by scanning for the magic:
#: 0x0FDA0000 and 0x18310000, both exactly base + 0x10000.
XDVD_MAGIC = b"MICROSOFT*XBOX*MEDIA"
XDVD_DESCRIPTOR_SECTOR = 32
XDVD_BASES = collections.OrderedDict([
    (0x00000000, ("xiso", "bare XDVDFS -- an extracted or rebuilt image")),
    (0x18300000, ("xgd1", "XGD1 -- original Xbox retail pressing")),
    (0x0FD90000, ("xgd2", "XGD2 -- Xbox 360")),
    (0x02080000, ("xgd3", "XGD3 -- Xbox 360, later pressing")),
])

GC_MAGIC = 0xC2339F3D
WII_MAGIC = 0x5D1C9EA3

#: CISO — a PSP ISO with every 2048-byte block deflated independently.
#:
#: A `.cso` is not a different disc format; it is the same UMD image behind a
#: block index. Treating it as an unsupported *format* left one image in the
#: library permanently unidentifiable. Treating it as an unsupported *transport*
#: makes it a file handle, and every reader above works unchanged.
CISO_MAGIC = b"CISO"
#: The largest block a CISO image may state. They are 2 KB; one that says 2 GB
#: is damaged, and reading a block sets that much memory aside.
CISO_BLOCK_MAX = 1 << 20
ZISO_MAGIC = b"ZISO"        # lz4 variant — declined, not guessed at


# ------------------------------------------------------- extension owner ----
#: One reader `identify()` dispatches to, and the names its content wears.
#:
#: `ext` is the load-bearing field, and it is a claim about **naming**, not
#: about content: this module identifies by bytes and always will. The list
#: exists so that a file dialog, an accession sweep or a kind registry can ask
#: *"which suffixes should I offer for a disc image"* of the code that actually
#: opens one, instead of typing an answer of its own.
ImageReader = collections.namedtuple("ImageReader", "name label ext transport")

#: **The single owner of "which extensions name a disc image."**
#:
#: `LOST_DISCOVERIES.md` §3.3 counted **eleven** modules keeping their own list
#: and no two agreeing: the *Choose your game* dialog offered `.chd` and
#: `.nrg`, neither of which any reader here accepts, while omitting `.gcm`,
#: `.xiso` and `.nds`, which three readers here do. A GameCube, Xbox or DS disc
#: could not be chosen without *All files*. Eleven lists is eleven chances to
#: be wrong about a question this module already answers.
#:
#: Each row is a reader `identify()` dispatches to, in dispatch order, plus the
#: two **transports** `open_image()` interposes. A reader that lands appears in
#: every consumer by existing, which is the same rule `bin.container` gives
#: `core.openable.executable_patterns()`.
#:
#: `transport` separates the two kinds of row: a *format* row is a filesystem
#: `identify()` can name (`img.container`), a *transport* row is a wrapper
#: `open_image()` unwraps before any format reader sees a byte. Both belong in
#: a dialog and only the first can be a `container` verdict.
#:
#: **Measured 2026-09-03**, by running `identify()` over every file carrying
#: one of twelve candidate suffixes in the host's game library — 4,836 files,
#: 140 s — and recording which reader answered:
#:
#:     .iso  117   gamecube 5 · iso9660 89 (ps2 46, psp 22, 21 unplaced)
#:                 · xdvdfs 21 (xgd1 10, xgd2 6, xiso 5) · unknown 2
#:     .bin  4,658 iso9660 35 (ps2 18, ps1 11, 6 unplaced) · nds 2
#:                 · xdvdfs 1 · unknown 4,620
#:     .img  14    iso9660 2, **both through `RawCdReader` at offset 16**
#:     .mdf  4     iso9660 1 (a plain 2048-byte volume, not raw)
#:     .cso  1     iso9660 1 (psp), through `CisoReader`
#:     .nds  3     nds 3
#:     .cue  38    unknown 38 — a sidecar, and the census says so
#:     .nrg  1     unknown 1
#:
#: Two things in that table are not what a hand-typed list would have said.
#: **`.bin` reaches four verdicts**, one of them a DS ROM, and 4,620 of 4,658
#: are not images at all — a dialog offering `*.bin` is mostly offering assets.
#: And **`.mdf` opens**, which is why it is an `iso9660` name below rather than
#: an unsupported one.
#:
#: `.gcm` and `.xiso` have **zero samples within reach of this machine**; they
#: are carried on the authority of the seven other SDK sites that already name
#: them — `core.assetkind` roots a kind on both — and are marked here as
#: declaration rather than measurement so the next person knows which rows have
#: a denominator and which do not.
IMAGE_READERS = (
    ImageReader("gamecube", "GameCube disc image",
                (".iso", ".gcm"), False),
    ImageReader("wii", "Wii disc image", (".iso",), False),
    ImageReader("nds", "Nintendo DS ROM", (".nds", ".bin"), False),
    ImageReader("xdvdfs", "Xbox / Xbox 360 disc image (XDVDFS)",
                (".iso", ".xiso"), False),
    ImageReader("iso9660", "Disc image (ISO 9660)",
                (".iso", ".bin", ".img", ".mdf"), False),
    ImageReader("ciso", "CISO-compressed UMD image", (".cso",), True),
    ImageReader("rawcd", "Raw 2352-byte CD image", (".bin", ".img"), True),
)

#: Every extension any reader above accepts, deduplicated and sorted.
#: **Derived, never typed** — a row added to `IMAGE_READERS` reaches every
#: consumer without an edit anywhere else, and that is what the liveness test
#: in `tests/test_formats.py` proves by moving the owner and watching the
#: consumers move.
EXTENSIONS = tuple(sorted({e for r in IMAGE_READERS for e in r.ext}))

#: Suffixes SDK surfaces currently offer for a disc image that **no reader in
#: this module accepts**, each with its denominator. Stated rather than
#: silently dropped: a chooser that offers `.chd` and then cannot open one is a
#: worse defect than a chooser that does not offer it, and this is the list of
#: work that would move a row into `IMAGE_READERS`.
UNREAD_EXTENSIONS = (
    (".cue", "a sidecar text file, not an image; 0 of 38 identified -- the "
             "bytes are in the .bin beside it"),
    (".nrg", "Nero image; 0 of 1 identified -- the Nero header offset is not "
             "unwrapped by any transport here"),
    (".chd", "MAME compressed-hunks container; no reader, and no sample "
             "within reach -- unmeasured, not refused"),
    (".wbfs", "Wii backup wrapper; `_identify_nintendo` reads the Wii magic "
              "at 0x18 of a plain image and nothing unwraps WBFS. No sample "
              "within reach -- unmeasured, not refused"),
)


def extensions(reader=None):
    """Extensions for one reader, or for every reader when `reader` is None.

    Asking by name is the half that matters for a *measured* claim: the ISO
    9660 signature in `core.identify` must expect `.iso`/`.bin`/`.img`, not the
    whole union — a `.nds` never carries `CD001`, and widening that row would
    turn a measurement into a guess.
    """
    if reader is None:
        return EXTENSIONS
    for row in IMAGE_READERS:
        if row.name == reader:
            return tuple(row.ext)
    raise KeyError("no disc-image reader named %r" % (reader,))


def patterns(reader=None):
    """Glob patterns for a file dialog, from `extensions()`."""
    return ["*%s" % e for e in extensions(reader)]


Entry = collections.namedtuple("Entry", "name size is_dir lba")


class CisoReader(object):
    """A read-only, seekable view of the ISO inside a `.cso`.

    Implements just enough of the file protocol — `seek`, `read`, `tell`,
    `close`, the context manager — for every reader in this module, so CSO
    support is one class rather than a branch in each of them.
    """

    def __init__(self, path):
        self.path = path
        self._fh = open(path, "rb")
        head = self._fh.read(24)
        if len(head) < 24 or head[:4] != CISO_MAGIC:
            self._fh.close()
            raise ValueError("not a CISO image")
        (_magic, _hdr, self.total, self.block_size, self.version,
         self.align) = struct.unpack_from("<4sIQIBB", head, 0)
        # A damaged header states any size. Python sets aside what `read` is
        # asked for before it reads, so 4 KB of noise named .cso took 11.8 GB
        # (2026-12-23): the index has to fit in the file it is in.
        self.blocks = ((self.total + self.block_size - 1) // self.block_size
                       if self.block_size else 0)
        if not self.blocks or self.block_size > CISO_BLOCK_MAX or \
                24 + 4 * (self.blocks + 1) > os.path.getsize(path):
            self._fh.close()
            raise ValueError("a CISO image whose block index is not whole")
        raw = self._fh.read(4 * (self.blocks + 1))
        self._index = struct.unpack("<%dI" % (self.blocks + 1), raw)
        self._pos = 0
        self._cache = (-1, b"")
        #: Which block could not be read, in words; "" while all could.
        self.damage = ""

    # -- file protocol -----------------------------------------------------
    def seek(self, offset, whence=0):
        self._pos = (offset if whence == 0 else
                     self._pos + offset if whence == 1 else self.total + offset)
        return self._pos

    def tell(self):
        return self._pos

    def read(self, length=-1):
        if length < 0:
            length = self.total - self._pos
        out = []
        left = min(length, max(0, self.total - self._pos))
        while left > 0:
            n = self._pos // self.block_size
            within = self._pos % self.block_size
            block = self._block(n)
            take = block[within:within + left]
            if not take:
                break
            out.append(take)
            self._pos += len(take)
            left -= len(take)
        return b"".join(out)

    def close(self):
        self._fh.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # -- blocks ------------------------------------------------------------
    def _block(self, n):
        """Block `n`, decompressed. The high index bit means *stored plain*."""
        if n >= self.blocks:
            return b""
        if self._cache[0] == n:
            return self._cache[1]
        start = (self._index[n] & 0x7FFFFFFF) << self.align
        end = (self._index[n + 1] & 0x7FFFFFFF) << self.align
        plain = bool(self._index[n] & 0x80000000)
        self._fh.seek(start)
        # Stored plain, a block is its own size; deflated, hardly more.
        raw = self._fh.read(min(max(0, end - start) or self.block_size,
                                2 * self.block_size))
        if plain:
            data = raw[:self.block_size]
        else:
            # Raw deflate: no zlib header, hence wbits -15.
            try:
                data = zlib.decompressobj(-15).decompress(raw, self.block_size)
            except zlib.error:
                data = b""
        # Only the last block may be short. Zeros in place of what is missing
        # were read, and hashed, as if the disc held them.
        if len(data) < min(self.block_size, self.total - n * self.block_size):
            self.damage = ("block %d of the %d in this compressed image is "
                           "damaged or missing" % (n + 1, self.blocks))
            raise OSError(self.damage)
        self._cache = (n, data)
        return data


class RawCdReader(object):
    """A read-only, seekable 2048-byte view of a raw 2352-byte CD image.

    A `.bin` cut from a CD carries the whole 2352-byte sector — sync, header,
    subheader, user data, EDC/ECC — while every reader in this module counts
    in 2048-byte logical sectors. That is the **same distinction the CSO
    support already draws**: a raw `.bin` is not a different disc format, it is
    the same ISO 9660 volume behind a wider sector. Presenting it as a file
    handle keeps that knowledge in one class instead of a branch in each
    reader, exactly as `CisoReader` does.

    The user-data offset within the sector says which mode was burned:

        16    MODE1/2352      12 sync + 4 header
        24    MODE2/2352      the above + 8 bytes of XA subheader

    Both are probed against the `CD001` the ISO 9660 primary volume descriptor
    puts at logical sector 16, so the mode is **read from the image** rather
    than taken from the `.cue` — a cue sheet is a sidecar, and a sidecar is a
    claim about the bytes in the same way a folder name is.
    """

    RAW = 2352
    #: User-data offsets to probe, in order. MODE1 first: it is the commoner
    #: burn, and a MODE2 image cannot masquerade as one (the probe tests a
    #: magic string at a fixed place, not a plausible-looking structure).
    OFFSETS = (16, 24)

    def __init__(self, path, data_offset=None):
        self.path = path
        self._fh = open(path, "rb")
        self.data_offset = (data_offset if data_offset is not None
                            else self._probe())
        if self.data_offset is None:
            self._fh.close()
            raise ValueError("not a raw 2352-byte CD image")
        self.sectors = os.path.getsize(path) // self.RAW
        self.total = self.sectors * SECTOR
        self._pos = 0

    def _probe(self):
        for off in self.OFFSETS:
            self._fh.seek(16 * self.RAW + off)
            if self._fh.read(2048)[1:6] == b"CD001":
                return off
        return None

    # -- file protocol -----------------------------------------------------
    def seek(self, offset, whence=0):
        self._pos = (offset if whence == 0 else
                     self._pos + offset if whence == 1 else self.total + offset)
        return self._pos

    def tell(self):
        return self._pos

    def read(self, length=-1):
        if length < 0:
            length = self.total - self._pos
        out = []
        left = min(length, max(0, self.total - self._pos))
        while left > 0:
            n, within = divmod(self._pos, SECTOR)
            if n >= self.sectors:
                break
            self._fh.seek(n * self.RAW + self.data_offset + within)
            take = self._fh.read(min(left, SECTOR - within))
            if not take:
                break
            out.append(take)
            self._pos += len(take)
            left -= len(take)
        return b"".join(out)

    def close(self):
        self._fh.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def raw_cd_offset(path):
    """The user-data offset of a raw 2352-byte CD image, or `None`.

    `None` for every 2048-byte image, so this doubles as the test for whether
    `path` needs the raw transport at all.
    """
    try:
        with open(path, "rb") as fh:
            for off in RawCdReader.OFFSETS:
                fh.seek(16 * RawCdReader.RAW + off)
                if fh.read(2048)[1:6] == b"CD001":
                    return off
    except OSError:
        return None
    return None


def open_image(path):
    """A seekable handle on `path`, transparently decompressing a `.cso`.

    A raw 2352-byte CD image is presented as its 2048-byte logical volume for
    the same reason — see `RawCdReader`. The 2048-byte test runs **first**:
    a normal ISO must never be re-read through the raw transport just because
    some byte 16 sectors in happens to look like a descriptor.
    """
    try:
        with open(path, "rb") as probe:
            magic = probe.read(4)
            probe.seek(16 * SECTOR)
            plain = probe.read(2048)[1:6] == b"CD001"
    except OSError:
        return open(path, "rb")
    if magic == CISO_MAGIC:
        return CisoReader(path)
    if not plain and raw_cd_offset(path) is not None:
        return RawCdReader(path)
    return open(path, "rb")


class DiscImage(object):
    """What could be established about one image, and how."""

    def __init__(self, path):
        self.path = path
        self.size = os.path.getsize(path)
        self.container = UNKNOWN
        self.generation = ""        # xiso / xgd1 / xgd2 / xgd3
        self.platform = ""          # ps2, ps1, psp, xbox, x360, gc, wii
        self.volume_id = ""
        self.serial = ""            # SLES-51044, and so on
        self.boot = ""              # the raw boot line or executable name
        self.root = []              # [Entry] — top level only
        self.evidence = []          # every step, in order
        self.notes = []
        self.compression = ""       # "ciso" when the image is a .cso
        self.maker = ""             # DS maker code
        self.region = ""            # only where the image states it outright
        self.rom_version = None     # DS rom version byte
        #: Every filesystem found in this image, not only the one that
        #: answered. A pressed Xbox disc carries a stock ISO 9660 volume as
        #: well as XDVDFS, and `model.dualdisc` authors images carrying a PS2
        #: volume and an Xbox one over the same sectors — for those,
        #: `container` names one of two true answers and this names both.
        self.filesystems = []
        #: The `core.authored` record when this image says it was written by
        #: this project, else `None`. **An image that says so is never a
        #: dump**, whatever its filesystems look like.
        self.authored = None
        #: `DISC_VERSION` from a UMD's `PARAM.SFO` — "1.01", "2.00".
        #:
        #: **A serial does not always name one build.** `ULES-00125` is stamped
        #: on two Burnout Legends discs and `ULUS-10025` on two more, and in
        #: each pair the later one adds files: v2.00 carries a vehicle and a
        #: set of per-track sound banks that v1.01 does not. Anything keyed by
        #: catalog number alone silently merges them.
        self.disc_version = ""

    def say(self, text):
        self.evidence.append(text)

    def as_dict(self):
        return collections.OrderedDict([
            ("path", self.path), ("size", self.size),
            ("container", self.container), ("generation", self.generation),
            ("platform", self.platform), ("volume_id", self.volume_id),
            ("serial", self.serial), ("disc_version", self.disc_version),
            ("boot", self.boot),
            ("compression", self.compression), ("maker", self.maker),
            ("region", self.region), ("rom_version", self.rom_version),
            ("filesystems", list(self.filesystems)),
            ("authored", self.authored),
            ("root_entries", [e.name for e in self.root]),
            ("evidence", self.evidence), ("notes", self.notes),
        ])

    def __repr__(self):
        return "<DiscImage %s %s %s %s>" % (os.path.basename(self.path),
                                            self.platform or "?",
                                            self.container, self.serial or "-")


def held(fh, length):
    """`length`, or what is left of the file when that is less. `read` sets
    aside all it is asked for, and a damaged structure asks for anything."""
    if length <= 1 << 20:
        return length
    at = fh.tell()
    fh.seek(0, 2)
    left = max(0, fh.tell() - at)
    fh.seek(at)
    return min(length, left)


def _read_at(fh, offset, length):
    try:
        fh.seek(offset)
        return fh.read(held(fh, length))
    except OSError:
        return b""


# ------------------------------------------------------------- ISO 9660 ----
def _iso_dir_records(blob, with_offsets=False):
    """Directory records in one directory extent.

    `with_offsets` yields `(position_in_blob, Entry)` instead of `Entry`, for
    the one caller that has to **write** a record back — `model.discedit`,
    relocating a file, must change the extent and length in place and needs to
    know where they are.

    It is a parameter rather than a second parser because a directory record's
    layout is one fact: a relocator with its own copy of this loop would be
    free to disagree with the reader that validated it, and the two would
    diverge the first time either was touched.
    """
    out, pos = [], 0
    while pos < len(blob):
        length = blob[pos]
        if length == 0:
            # Records never span a sector; skip to the next one.
            pos = (pos // SECTOR + 1) * SECTOR
            if pos >= len(blob):
                break
            continue
        rec = blob[pos:pos + length]
        if len(rec) < 33:
            break
        lba = struct.unpack_from("<I", rec, 2)[0]
        size = struct.unpack_from("<I", rec, 10)[0]
        flags = rec[25]
        name_len = rec[32]
        name = rec[33:33 + name_len]
        if name not in (b"\x00", b"\x01"):
            entry = Entry(name.decode("latin-1").split(";")[0], size,
                          bool(flags & 0x02), lba)
            out.append((pos, entry) if with_offsets else entry)
        pos += length
    return out


def _identify_iso9660(fh, img):
    pvd = _read_at(fh, 16 * SECTOR, SECTOR)
    if len(pvd) < 190 or pvd[1:6] != b"CD001":
        return False
    img.container = ISO9660
    img.volume_id = pvd[40:72].decode("latin-1").strip()
    img.say("ISO 9660: 'CD001' at 0x8001, volume id %r" % img.volume_id)

    root = pvd[156:190]
    lba = struct.unpack_from("<I", root, 2)[0]
    size = struct.unpack_from("<I", root, 10)[0]
    img.root = _iso_dir_records(_read_at(fh, lba * SECTOR,
                                         min(size, 512 * 1024)))
    names = {e.name.upper(): e for e in img.root}

    if "SYSTEM.CNF" in names:
        e = names["SYSTEM.CNF"]
        text = _read_at(fh, e.lba * SECTOR,
                        min(e.size, 4096)).decode("latin-1", "replace")
        img.boot = text.strip().replace("\r", " ").replace("\n", " ")
        for line in text.splitlines():
            if "BOOT" not in line.upper():
                continue
            token = line.split("=", 1)[-1].strip()
            img.serial = _serial_from_boot(token)
            # BOOT2 is PS2; BOOT (no 2) is PS1.
            img.platform = "ps2" if "BOOT2" in line.upper() else "ps1"
            img.say("SYSTEM.CNF names %s -> serial %s"
                    % (token, img.serial or "?"))
            break
    elif "UMD_DATA.BIN" in names or "PSP_GAME" in names:
        img.platform = "psp"
        if "UMD_DATA.BIN" in names:
            e = names["UMD_DATA.BIN"]
            text = _read_at(fh, e.lba * SECTOR, 64).decode("latin-1", "replace")
            img.serial = text.split("|")[0].strip()
            img.say("UMD_DATA.BIN present -> PSP, id %s" % img.serial)
        else:
            img.say("PSP_GAME directory present -> PSP")
        # **A UMD states its own title.** `PARAM.SFO` carries `TITLE` and
        # `DISC_ID`, so a PSP disc never needs a filename to be identified --
        # unlike a PS2 disc, whose volume id is only the serial.
        sfo = _psp_param_sfo(fh, names.get("PSP_GAME"))
        if sfo:
            img.volume_id = sfo.get("TITLE", img.volume_id)
            # `DISC_ID` is written without a separator (`ULUS10236`); the
            # project's convention hyphenates (`ULUS-10236`), and the corpus
            # already holds `ULKS-46136` that way.
            img.serial = _hyphenate(sfo.get("DISC_ID", "")) or img.serial
            img.disc_version = str(sfo.get("DISC_VERSION", "") or "").strip()
            img.say("PSP_GAME/PARAM.SFO: TITLE=%r DISC_ID=%s DISC_VERSION=%s"
                    % (sfo.get("TITLE", ""), sfo.get("DISC_ID", ""),
                       img.disc_version or "(absent)"))
    return True


def _hyphenate(disc_id):
    """`ULUS10236` → `ULUS-10236`; anything else unchanged."""
    raw = (disc_id or "").strip().upper()
    if len(raw) > 4 and raw[:4].isalpha() and raw[4:].isdigit():
        return "%s-%s" % (raw[:4], raw[4:])
    return raw


def _psp_param_sfo(fh, psp_game_entry):
    """`{key: value}` from `PSP_GAME/PARAM.SFO`, or {}."""
    if psp_game_entry is None:
        return {}
    for e in _iso_dir_records(_read_at(fh, psp_game_entry.lba * SECTOR,
                                       min(psp_game_entry.size, 1 << 20))):
        if e.name.upper() != "PARAM.SFO" or e.is_dir:
            continue
        return parse_sfo(_read_at(fh, e.lba * SECTOR, min(e.size, 1 << 16)))
    return {}


def parse_sfo(blob):
    """Sony's PSF/SFO key-value table as `{key: value}`.

    The index entry is `<HHIII`: key offset (u16), format (u16), value length
    (u32), value max (u32), data offset (u32). Getting that struct wrong is a
    documented trap in this project — it is **not** `<IHHII`.
    """
    if len(blob) < 20 or blob[:4] != b"\x00PSF":
        return {}
    key_table, data_table, count = struct.unpack_from("<III", blob, 8)
    out = {}
    for i in range(min(count, 512)):
        off = 20 + i * 16
        if off + 16 > len(blob):
            break
        key_off, fmt, length, _maxlen, data_off = struct.unpack_from(
            "<HHIII", blob, off)
        k0 = key_table + key_off
        end = blob.find(b"\0", k0)
        key = blob[k0:end if end != -1 else k0].decode("latin-1", "replace")
        d0 = data_table + data_off
        raw = blob[d0:d0 + length]
        if fmt == 0x0404:                       # int32
            value = struct.unpack_from("<I", raw)[0] if len(raw) >= 4 else 0
        else:
            value = raw.split(b"\0")[0].decode("utf-8", "replace")
        out[key] = value
    return out


def _serial_from_boot(token):
    """`cdrom0:\\SLES_510.44;1` → `SLES-51044`."""
    raw = token.split("\\")[-1].split("/")[-1].split(";")[0].strip()
    core = raw.replace("_", "").replace(".", "")
    if len(core) >= 9 and core[:4].isalpha():
        return "%s-%s" % (core[:4].upper(), core[4:])
    return raw.upper()


# --------------------------------------------------------------- XDVDFS ----
def platform_of(img):
    """The platform an opened image's own bytes named, or `""`. Witness
    "content".

    A named entry point rather than a raw attribute read, so the one place that
    establishes a disc's platform is the one place anything asks. Every value
    `DiscImage.platform` can hold is set from content -- `SYSTEM.CNF`'s BOOT
    line, `UMD_DATA.BIN`, the XDVDFS descriptor and the executable beside it,
    the GameCube and Wii magics -- so the witness is `"content"` for all of
    them and a caller does not have to know which branch fired.

    **Not in `core.identify.PLATFORM_PROBES`**, deliberately: this answer costs
    a directory walk over the image, and an identification is taken on a
    window. A caller that has already opened the image asks here.
    """
    return img.platform if img is not None else ""


def _identify_xdvdfs(fh, img):
    for base, (gen, why) in XDVD_BASES.items():
        offset = base + XDVD_DESCRIPTOR_SECTOR * SECTOR
        blob = _read_at(fh, offset, 32)
        if len(blob) < 32 or not blob.startswith(XDVD_MAGIC):
            continue
        img.container = XDVDFS
        img.generation = gen
        img.platform = "x360" if gen in ("xgd2", "xgd3") else "xbox"
        img.say("XDVDFS magic at 0x%08X (partition base 0x%08X): %s"
                % (offset, base, why))
        root_lba, root_size = struct.unpack_from("<II", blob, 20)
        img.root = _xdvd_tree(fh, base, root_lba, root_size)
        names = {e.name.lower() for e in img.root}
        if "default.xex" in names:
            img.platform = "x360"
            img.boot = "default.xex"
            img.say("default.xex in the root -> Xbox 360")
        elif "default.xbe" in names:
            img.platform = "xbox"
            img.boot = "default.xbe"
            img.say("default.xbe in the root -> original Xbox")
        return True
    return False


def _xdvd_tree(fh, base, lba, size, limit=4096):
    """Top-level entries of an XDVDFS directory (its binary tree, in order)."""
    blob = _read_at(fh, base + lba * SECTOR, min(size, 512 * 1024))
    out = []
    seen = set()
    # What is left to do, last first: an offset to visit, or an entry to list.
    # A stack of its own, because a damaged tree can be deeper than Python's.
    todo = [0]
    while todo and len(out) < limit:
        off = todo.pop()
        if isinstance(off, Entry):
            out.append(off)
            continue
        if off in seen or off + 14 > len(blob):
            continue
        seen.add(off)
        left, right, sector, length, attr = struct.unpack_from("<HHIIB", blob,
                                                               off)
        name_len = blob[off + 13]
        name = blob[off + 14:off + 14 + name_len].decode("latin-1", "replace")
        if right:
            todo.append(right * 4)
        if name:
            todo.append(Entry(name, length, bool(attr & 0x10), sector))
        if left:
            todo.append(left * 4)
    return out


# ------------------------------------------------------ Nintendo optical ----
def _identify_nintendo(fh, img):
    head = _read_at(fh, 0, 0x40)
    if len(head) < 0x40:
        return False
    if struct.unpack_from(">I", head, 0x1C)[0] == GC_MAGIC:
        img.container = GAMECUBE
        img.platform = "gc"
        img.serial = head[0:6].decode("latin-1", "replace")
        img.volume_id = head[0x20:0x40].decode("latin-1", "replace").strip("\0")
        img.say("GameCube magic 0xC2339F3D at 0x1C; game id %s" % img.serial)
        return True
    if struct.unpack_from(">I", head, 0x18)[0] == WII_MAGIC:
        img.container = WII
        img.platform = "wii"
        img.serial = head[0:6].decode("latin-1", "replace")
        img.say("Wii magic 0x5D1C9EA3 at 0x18; game id %s" % img.serial)
        return True
    return False


# ---------------------------------------------------------- Nintendo DS ----
#: The 4th character of a DS game code is its region.
NDS_REGIONS = {"E": "NTSC-U", "P": "PAL", "J": "NTSC-J", "K": "Korea",
               "C": "China", "U": "PAL", "O": "World", "X": "PAL",
               "Y": "PAL", "V": "PAL", "D": "PAL", "F": "PAL", "I": "PAL",
               "S": "PAL", "H": "PAL"}


def _nds_header_crc(head):
    """CRC-16 over the first 0x15E bytes — the value the DS itself checks.

    Reflected IBM/ARC polynomial 0xA001, initial value 0xFFFF. This is what
    turns "the extension is .nds" into "the header is internally consistent",
    which is the difference between a claim and a fact.
    """
    crc = 0xFFFF
    for byte in bytearray(head[:0x15E]):
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _identify_nds(fh, img):
    """A Nintendo DS ROM. Verified by its own header CRC, not by extension."""
    head = _read_at(fh, 0, 0x160)
    if len(head) < 0x160:
        return False
    stored = struct.unpack_from("<H", head, 0x15E)[0]
    if stored != _nds_header_crc(head):
        return False
    img.container = NDS
    img.platform = "ds"
    img.volume_id = head[0x00:0x0C].decode("latin-1", "replace").strip("\0 ")
    img.serial = head[0x0C:0x10].decode("latin-1", "replace")
    img.maker = head[0x10:0x12].decode("latin-1", "replace")
    img.region = NDS_REGIONS.get(img.serial[3:4].upper(), "")
    img.rom_version = bytearray(head)[0x1E]
    img.say("DS header CRC-16 0x%04X at 0x15E matches the header" % stored)
    img.say("internal title %r, game code %s, maker %s, rom version %d"
            % (img.volume_id, img.serial, img.maker, img.rom_version))
    if img.region:
        img.say("game code ends '%s' -- region %s"
                % (img.serial[3:], img.region))
    return True


# ------------------------------------------------------------------ api ----
def identify(path):
    """A `DiscImage` for this file. Never raises on a file that exists and
    cannot be read: the last line of the evidence says why."""
    img = DiscImage(path)
    try:
        with open_image(path) as fh:
            if isinstance(fh, CisoReader):
                img.compression = "ciso"
                img.say("CISO block index: %d blocks of %d bytes, %d bytes "
                        "uncompressed" % (fh.blocks, fh.block_size, fh.total))
            # Nintendo first: its magic is at offset 0 and cannot be confused.
            # Then XDVDFS, whose offsets are unambiguous. ISO 9660 last,
            # because an Xbox disc can *also* carry a dummy ISO 9660 volume for
            # the DVD-video partition, and identifying one as PS2 would be
            # wrong in the most expensive way.
            if not _identify_nintendo(fh, img):
                if not _identify_nds(fh, img):
                    if not _identify_xdvdfs(fh, img):
                        if not _identify_iso9660(fh, img):
                            damage = getattr(fh, "damage", "")
                            img.say("unreadable: " + damage if damage else
                                    "it holds none of the disc formats SRC "
                                    "knows")
            _census(fh, img)
    except (OSError, ValueError, ZeroDivisionError, struct.error,
            zlib.error) as exc:
        img.say("unreadable: %s" % exc)
    _note_authored(img)
    if not img.platform and img.container == ISO9660:
        img.notes.append("ISO 9660 with no SYSTEM.CNF, UMD_DATA.BIN or "
                         "PSP_GAME: platform undetermined")
    return img


def _census(fh, img):
    """Every filesystem present, after the first one has answered.

    `identify` returns a single verdict and must: almost every image has one
    filesystem and a caller wants one answer. But *"which one answered"* and
    *"what is in here"* are different questions, and an image with two
    filesystems answers the second with a list.
    """
    found = []
    for base in XDVD_BASES:
        if _read_at(fh, base + XDVD_DESCRIPTOR_SECTOR * SECTOR,
                    len(XDVD_MAGIC)) == XDVD_MAGIC:
            found.append(XDVDFS)
            break
    pvd = _read_at(fh, 16 * SECTOR, SECTOR)
    if len(pvd) >= 190 and pvd[1:6] == b"CD001":
        root_lba = struct.unpack_from("<I", pvd, 158)[0]
        root_size = struct.unpack_from("<I", pvd, 166)[0]
        # An Xbox disc's ISO 9660 stub declares a root of `lba 0 size 0`; a
        # volume with a real root is a real volume, whoever else is on the
        # disc.
        if root_lba and root_size:
            found.append(ISO9660)
    if img.container in (GAMECUBE, WII, NDS) and img.container not in found:
        found.insert(0, img.container)
    img.filesystems = found
    if len(found) > 1:
        img.say("this image carries %d filesystems: %s -- `container` names "
                "the one that answered" % (len(found), ", ".join(found)))
    return found


def _note_authored(img):
    """Ask `core.authored` whether the image says this project wrote it."""
    try:
        from ..core import authored as _authored
        img.authored = _authored.detect(img.path)
    except Exception:                                       # noqa: BLE001
        return
    if img.authored:
        img.say("AUTHORED IMAGE -- this file carries %s's stamp and is not a "
                "dump of any disc" % _authored.SCHEMA)
        img.notes.append("AUTHORED, NOT A DUMP: no disc like this was pressed; "
                         "the files inside are byte-exact from their source "
                         "builds and the container was written by this "
                         "project. Do not accession it.")


#: The GameCube boot files `walk` synthesizes, as the corpus spells them on
#: disk. They are addressed by the disc header and have **no name on the
#: medium**, so the folded key is `/MAIN.DOL` and the spelling is the one every
#: held GameCube build already uses.
GC_BOOT_SPELLING = {"/BOOT.BIN": "/boot.bin", "/BI2.BIN": "/bi2.bin",
                    "/APPLOADER.IMG": "/apploader.img",
                    "/MAIN.DOL": "/main.dol", "/FST.BIN": "/fst.bin"}


def walk(img, limit=200000, fold=True):
    """`[(path, size, lba)]` for every file on an identified image.

    **The capability that turns asset questions into arithmetic.** Comparing
    two builds' assets used to mean extracting both trees — tens of gigabytes
    and a decision about storage — so questions like *"does the EA reissue
    differ from the original?"* stayed unresolved because answering them was
    expensive rather than because they were hard.

    A disc filesystem already states where every file is and how long. Walking
    it costs kilobytes, and hashing one file costs only that file. So the
    comparison is per-file, on demand, with nothing written.

    Paths use `/` and are upper-cased: ISO 9660 and XDVDFS disagree about case
    for the same disc pressed on two consoles, and a case difference is not an
    asset difference.

    **That folded path is a comparison key and not a name.** `fold=False`
    returns each path as the medium spells it, which is what anything that
    *writes* a name — to disk, to a ledger, into another image — has to use.
    `tools.discextract` used the key as the filename and wrote 36 build
    directories in capitals their discs do not carry (measured 2026-09-17:
    Xbox, Xbox 360, PSP and GameCube; no PS2 disc in the corpus holds a
    lowercase letter, which is how it went unseen). A DS cartridge's paths are
    never folded by `bin.nds`, in either mode.
    """
    out = []
    if img.container == ISO9660:
        with open_image(img.path) as fh:
            pvd = _read_at(fh, 16 * SECTOR, SECTOR)
            if len(pvd) < 190:
                return out
            root = pvd[156:190]
            lba = struct.unpack_from("<I", root, 2)[0]
            size = struct.unpack_from("<I", root, 10)[0]
            _iso_walk(fh, lba, size, "", out, limit, fold=fold)
    elif img.container == XDVDFS:
        base = next((b for b, (gen, _w) in XDVD_BASES.items()
                     if gen == img.generation), 0)
        with open_image(img.path) as fh:
            off = base + XDVD_DESCRIPTOR_SECTOR * SECTOR
            blob = _read_at(fh, off, 32)
            if len(blob) < 32 or not blob.startswith(XDVD_MAGIC):
                return out
            lba, size = struct.unpack_from("<II", blob, 20)
            _xdvd_walk(fh, base, lba, size, "", out, limit, fold=fold)
    elif img.container == GAMECUBE:
        with open_image(img.path) as fh:
            _gamecube_walk(fh, out, limit, fold=fold)
    elif img.container == NDS:
        # **A cartridge is a carrier like any other.** `bin.nds` owns the
        # FNT/FAT walk; this is the one line that makes every instrument
        # asking "is this held file on the medium?" able to answer for a DS
        # build instead of refusing it by construction.
        with open_image(img.path) as fh:
            out.extend(nds.walk(fh, limit))
    out.sort()
    return out


#: GameCube disc header fields. Big-endian, and all byte offsets rather than
#: sector numbers — a GCM addresses the disc directly.
GC_DOL_OFFSET = 0x0420
GC_FST_OFFSET = 0x0424
GC_FST_SIZE = 0x0428
GC_APPLOADER = 0x2440
GC_FST_ENTRY = 12


def _gc_dol_size(fh, dol):
    """True length of a DOL: the furthest section end its own header declares.

    **The gap to the next structure is not the file's length.** Sizing
    `main.dol` as `fst - dol` over-read it by 96 bytes of padding on the PAL
    Burnout 2 disc — and a digest of the wrong byte range is a digest of
    nothing, which `discaudit` would then have compared against every other
    build. A DOL states 7 text and 11 data sections; the file ends at the
    largest `offset + size`.
    """
    head = _read_at(fh, dol, 0xE4)
    if len(head) < 0xE4:
        return 0
    end = 0
    for i in range(18):
        off = struct.unpack_from(">I", head, 0x00 + i * 4)[0]
        size = struct.unpack_from(">I", head, 0x90 + i * 4)[0]
        if off and size and off + size > end:
            end = off + size
    return end if 0 < end <= (64 << 20) else 0


def _gc_apploader_size(fh):
    """True length of the apploader: `0x20` header + body + trailer."""
    head = _read_at(fh, GC_APPLOADER, 0x20)
    if len(head) < 0x20:
        return 0
    size, trailer = struct.unpack_from(">II", head, 0x14)
    total = 0x20 + size + trailer
    return total if 0x20 < total <= (16 << 20) else 0


def _gamecube_walk(fh, out, limit, fold=True):
    """Append `(path, size, offset)` for every file on a GameCube disc.

    **The boot files are not in the FST.** `main.dol`, `apploader.img` and the
    two header blobs are addressed directly by the disc header, so a walker
    that reported only the FST would omit the executable — the one file the
    accession protocol always wants. They are synthesized here under the names
    the corpus already uses for extracted GameCube builds.

    Offsets are byte offsets, not LBAs. The third element of the tuple is
    documented as an LBA for ISO 9660 and XDVDFS; here it is the byte offset,
    which is what `read_file` needs and what a GCM actually stores.
    """
    head = _read_at(fh, 0, 0x440)
    if len(head) < 0x440:
        return
    dol = struct.unpack_from(">I", head, GC_DOL_OFFSET)[0]
    fst = struct.unpack_from(">I", head, GC_FST_OFFSET)[0]
    fst_size = struct.unpack_from(">I", head, GC_FST_SIZE)[0]
    if not fst or fst_size < GC_FST_ENTRY or fst_size > (64 << 20):
        return
    def _boot(key):
        return key if fold else GC_BOOT_SPELLING[key]

    out.append((_boot("/BOOT.BIN"), 0x440, 0))
    out.append((_boot("/BI2.BIN"), 0x2000, 0x440))
    if dol > GC_APPLOADER:
        out.append((_boot("/APPLOADER.IMG"),
                    _gc_apploader_size(fh) or (dol - GC_APPLOADER),
                    GC_APPLOADER))
    if fst > dol > 0:
        out.append((_boot("/MAIN.DOL"),
                    _gc_dol_size(fh, dol) or (fst - dol), dol))
    out.append((_boot("/FST.BIN"), fst_size, fst))

    table = _read_at(fh, fst, fst_size)
    if len(table) < GC_FST_ENTRY:
        return
    count = struct.unpack_from(">I", table, 8)[0]
    if count < 1 or count * GC_FST_ENTRY > len(table):
        return
    strings = table[count * GC_FST_ENTRY:]

    def _name(entry):
        off = struct.unpack_from(">I", entry, 0)[0] & 0xFFFFFF
        end = strings.find(b"\0", off)
        raw = strings[off:end if end >= 0 else len(strings)]
        return raw.decode("latin-1", "replace")

    # The root's "next index" is the entry count, so one walk with a stack of
    # (end index, prefix) reconstructs the tree without recursion.
    stack = [(count, "")]
    i = 1
    while i < count and len(out) < limit:
        entry = table[i * GC_FST_ENTRY:(i + 1) * GC_FST_ENTRY]
        if len(entry) < GC_FST_ENTRY:
            break
        while len(stack) > 1 and i >= stack[-1][0]:
            stack.pop()
        prefix = stack[-1][1]
        a, b = struct.unpack_from(">II", entry, 4)
        name = _name(entry).upper() if fold else _name(entry)
        if entry[0]:                                    # directory
            stack.append((b, prefix + "/" + name))
        else:
            out.append((prefix + "/" + name, b, a))
        i += 1


def _iso_walk(fh, lba, size, prefix, out, limit, depth=0, fold=True):
    if depth > 12 or len(out) >= limit:
        return
    for e in _iso_dir_records(_read_at(fh, lba * SECTOR,
                                       min(size, 4 << 20))):
        path = prefix + "/" + e.name
        if fold:
            path = path.upper()
        if e.is_dir:
            _iso_walk(fh, e.lba, e.size, path, out, limit, depth + 1, fold)
        else:
            out.append((path, e.size, e.lba))


def _xdvd_walk(fh, base, lba, size, prefix, out, limit, depth=0, fold=True):
    if depth > 12 or len(out) >= limit:
        return
    for e in _xdvd_tree(fh, base, lba, size):
        path = prefix + "/" + e.name
        if fold:
            path = path.upper()
        if e.is_dir:
            _xdvd_walk(fh, base, e.lba, e.size, path, out, limit, depth + 1,
                       fold)
        else:
            out.append((path, e.size, e.lba))


def data_offset(img, lba):
    """Byte offset of a file located by `walk`'s third tuple element.

    **A GameCube disc addresses files by byte, not by sector.** ISO 9660 and
    XDVDFS both store an LBA, so every caller multiplied by `SECTOR`; a GCM's
    FST stores the offset outright, and multiplying it produces a seek far off
    the end of the image. Every reader goes through here so the difference is
    stated once instead of being rediscovered per call site.
    """
    if img.container in (GAMECUBE, NDS):
        # A GCM's FST and an NDS FAT both store a byte offset outright.
        return lba
    base = 0
    if img.container == XDVDFS:
        base = next((b for b, (gen, _w) in XDVD_BASES.items()
                     if gen == img.generation), 0)
    return base + lba * SECTOR


def regions(img):
    """`[(name, offset, size, why)]` — byte ranges of the carrier that are
    **not files**, for containers that have any.

    A cartridge has no boot sector and no filesystem entry for its ARM9
    binary, its filename table or its banner: those are ranges the header
    names, and `ndstool` writes them out under names it invented. Reporting
    them here lets a caller prove a held `arm9.bin` **is** a copy of the ROM
    rather than something else wearing that name, without any caller having to
    know what an NDS header looks like.

    Empty for every container whose structure is entirely reachable as files.
    Deliberately **not** merged into `walk`: a path that is on no medium must
    not be returned by the function that answers *"is this path on the
    medium?"*.
    """
    if img.container != NDS:
        return []
    with open_image(img.path) as fh:
        return [(r.name, r.offset, r.size, r.why) for r in nds.regions(fh)]


def file_digest(img, lba, size):
    """SHA-256 of one file on the image, read in place. Raises `OSError` when
    the image does not hold all of it: the digest of a part is no answer."""
    h = hashlib.sha256()
    left = size
    with open_image(img.path) as fh:
        fh.seek(data_offset(img, lba))
        while left > 0:
            block = fh.read(min(1 << 22, left))
            if not block:
                break
            h.update(block)
            left -= len(block)
    if left:
        raise OSError("%d of %d bytes are missing at offset %d"
                      % (left, size, data_offset(img, lba)))
    return h.hexdigest()


def read_file(img, name, limit=1 << 20):
    """Bytes of a **top-level** file on an identified image, or b"".

    Enough to reach `default.xbe`, `default.xex` and `SYSTEM.CNF`, which is
    where a disc's own identity lives. Not a general extractor — extraction is
    `tools.discimport`'s job and uses the platform's own tooling.
    """
    entry = next((e for e in img.root
                  if e.name.lower() == name.lower() and not e.is_dir), None)
    if entry is None and img.container == GAMECUBE:
        # A GCM has no root directory record to populate `img.root`; its boot
        # files are addressed by the disc header, which `walk` synthesizes.
        want = "/" + name.upper().lstrip("/")
        hit = next((f for f in walk(img) if f[0] == want), None)
        if hit is None:
            return b""
        with open_image(img.path) as fh:
            return _read_at(fh, data_offset(img, hit[2]), min(hit[1], limit))
    if entry is None:
        return b""
    with open_image(img.path) as fh:
        return _read_at(fh, data_offset(img, entry.lba), min(entry.size, limit))


#: Region codes in an XBE certificate, as a bit field.
XBE_REGIONS = ((0x00000001, "NTSC-U"), (0x00000002, "NTSC-J"),
               (0x00000004, "PAL"), (0x80000000, "manufacturing"))


def xbe_catalog(title_id):
    """`0x45410076` → `EA-118`: the publisher's own catalog number.

    **An Xbox title id is two fields, not one opaque number.** The high 16 bits
    are the publisher's ASCII code (`0x4541` = `EA`) and the low 16 are that
    publisher's title number, which is what appears on the disc and in every
    catalog. `0x0076` is 118, and the disc is `EA-118`.

    This matters beyond tidiness. The corpus registry named Xbox builds by
    catalog (from their extracted directories) and the disc ledger named the
    same discs by raw title id, so **every Xbox release existed twice** under
    two canonical names — inflating the build count, splitting the lineage and
    making two entries compete for one physical disc.

    Verified on three independent values before being relied on:
    `0x005B` = 91 = `EA-091` (Burnout 3), `0x0076` = 118 = `EA-118`
    (Revenge), `0x8081` = 32897 = `EA-32897` (Revenge, second title id).
    """
    publisher = bytes(((title_id >> 24) & 0xFF, (title_id >> 16) & 0xFF))
    number = title_id & 0xFFFF
    try:
        code = publisher.decode("ascii")
    except UnicodeDecodeError:
        return "%08X" % title_id
    if not code.isalpha():
        return "%08X" % title_id
    # **The high bit of the title number marks a demo or promo disc**, and the
    # published catalog number does not carry it. Burnout Revenge's Xbox
    # demos are `0x45418081`; `0x8081 & 0x7FFF` is 129, and Redump lists those
    # discs as **EA-129**. Without the mask they were named `EA-32897`, a
    # number no catalog has ever printed.
    #
    # Every retail id in the corpus has the bit clear (`0x005B` = EA-091,
    # `0x0076` = EA-118, `0x07DC` = EA-2012), so the rule discriminates.
    number &= 0x7FFF
    # Catalog numbers are conventionally zero-padded to three digits.
    return "%s-%03d" % (code.upper(), number)


def xbe_is_demo(title_id):
    """True when the title id's demo/promo bit is set."""
    return bool(title_id & 0x8000)


def xbe_identity(blob):
    """`{title_id, title_name, region, timestamp}` from an XBE, or {}.

    The certificate is reached through the image header, never assumed at a
    fixed offset — and the header's own `TimeDate` is the build stamp, not the
    certificate's, which is a distinction this project has already had to make
    once.
    """
    if len(blob) < 0x184 or blob[:4] != b"XBEH":
        return {}
    base = struct.unpack_from("<I", blob, 0x104)[0]
    cert_addr = struct.unpack_from("<I", blob, 0x118)[0]
    stamp = struct.unpack_from("<I", blob, 0x114)[0]
    off = cert_addr - base
    if off <= 0 or off + 0xB0 > len(blob):
        return {"header_timedate": stamp}
    title_id = struct.unpack_from("<I", blob, off + 8)[0]
    catalog = xbe_catalog(title_id)
    name = blob[off + 12:off + 12 + 80].decode("utf-16-le", "replace")
    name = name.split("\0")[0].strip()
    region = struct.unpack_from("<I", blob, off + 0xA0)[0]
    return {
        "title_id": "%08X" % title_id,
        "catalog": catalog,
        "publisher": blob[off + 8 + 2:off + 8 + 4].decode("latin-1", "replace"),
        "title_name": name,
        "region_flags": region,
        "region": "+".join(n for bit, n in XBE_REGIONS if region & bit) or "?",
        "header_timedate": stamp,
        "cert_timedate": struct.unpack_from("<I", blob, off + 4)[0],
    }


#: XEX game-region bit groups, tested most specific first.
#:
#: The region is **not** in the execution-info header where the title id lives;
#: it is in the security info's `GameRegions` word, at `security_info + 0x178`
#: (`ImageInfo` begins 8 bytes in, and `GameRegions` closes it after the RSA
#: signature, hashes, media id and image key). Without it all four Xbox 360
#: discs read `UNK`, and the only thing separating them would have been the
#: name of the folder they arrived in.
#: Each entry is a byte-group mask. **Region free is an exact equality**, not a
#: mask test: `0xFFFFFFFF` contains every other mask, so testing it as a mask
#: labeled all four Xbox 360 discs `RF` — including a PAL disc declaring
#: `0x00FF0000`. A predicate that matches everything is not a predicate.
XEX_REGION_FREE = 0xFFFFFFFF
XEX_REGIONS = ((0x000000FF, "NTSC-U"), (0x0000FF00, "NTSC-J"),
               (0x00FF0000, "PAL"), (0x01000000, "PAL"))


def xex_region(blob):
    """`(label, raw)` for an XEX's declared regions, or ("", 0).

    Observed on this corpus: `0x0000FD00` on the Japanese, Korean and Taiwanese
    discs — the NTSC-J group with one bit clear — and `0x00FF0000` on the
    European one. So three of the four declare the *same* region and are told
    apart only by their media id.
    """
    if len(blob) < 0x18 or blob[:4] != b"XEX2":
        return "", 0
    sec = struct.unpack_from(">I", blob, 0x10)[0]
    if sec + 0x17C > len(blob):
        return "", 0
    raw = struct.unpack_from(">I", blob, sec + 0x178)[0]
    if raw == XEX_REGION_FREE:
        return "RF", raw
    hits = [label for mask, label in XEX_REGIONS if raw & mask]
    if len(set(hits)) == 1:
        return hits[0], raw
    if hits:
        return "+".join(sorted(set(hits))), raw
    return "", raw


def xex_identity(blob):
    """`{title_id, media_id, region}` from an XEX2 header, or {}.

    Reads the execution-info optional header (id 0x00040006) for the media id,
    title id and disc number, and the security info for the game regions.
    """
    if len(blob) < 24 or blob[:4] != b"XEX2":
        return {}
    region, raw = xex_region(blob)
    count = struct.unpack_from(">I", blob, 0x14)[0]
    for i in range(min(count, 256)):
        off = 0x18 + i * 8
        if off + 8 > len(blob):
            break
        key, value = struct.unpack_from(">II", blob, off)
        if key == 0x00040006 and value + 24 <= len(blob):
            media_id, version, base_version, title_id = struct.unpack_from(
                ">IIII", blob, value)
            platform = blob[value + 16]
            disc, discs = blob[value + 18], blob[value + 19]
            return {"media_id": "%08X" % media_id,
                    "title_id": "%08X" % title_id,
                    # Same two-field encoding as the XBE: publisher ASCII in
                    # the high half, catalog number in the low.
                    "catalog": xbe_catalog(title_id),
                    "version": "%08X" % version,
                    "base_version": "%08X" % base_version,
                    "platform_byte": platform,
                    "region": region, "region_flags": "%08X" % raw,
                    "disc": "%d of %d" % (disc, discs)}
    return {"region": region, "region_flags": "%08X" % raw} if region else {}


def digest(path, algorithms=("sha1", "md5"), chunk=1 << 22, progress=None):
    """`{name: hexdigest}` — Redump publishes SHA-1 and MD5, so default to both.

    One pass over the file however many algorithms are asked for.
    """
    hs = {name: hashlib.new(name) for name in algorithms}
    total = os.path.getsize(path)
    done = 0
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            for h in hs.values():
                h.update(block)
            done += len(block)
            if progress:
                progress(done, total)
    return {name: h.hexdigest() for name, h in hs.items()}
