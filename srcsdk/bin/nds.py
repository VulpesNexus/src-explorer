"""
srcsdk.bin.nds — a Nintendo DS cartridge, read as a filesystem.

    from srcsdk.bin import nds
    head = nds.parse(open(rom, "rb").read(nds.HEADER_SIZE))
    for path, size, offset in nds.walk(reader):
        ...

Why this exists
---------------
A cartridge is an archival carrier in exactly the way a disc image is: the
`.nds` is the artifact, and the build's actual file tree is *inside* it. Until
this module existed the SDK could **identify** a DS ROM — `bin.discimage`
checks its header CRC-16 — and could not read a single file out of it, so
`disc_links.json` recorded `image_files: 0` for both DS builds and every
instrument that asks *"is this held file on the medium?"* had to refuse them
**by construction**. Two builds, 1,426 files, permanently unanswerable.

The layout, and where each number comes from
--------------------------------------------
Every offset below is read from the ROM's own header, never assumed:

=========================  ==================================================
`0x20` / `0x2C`            ARM9 ROM offset and size
`0x30` / `0x3C`            ARM7 ROM offset and size
`0x40` / `0x44`            **FNT** — the filename table
`0x48` / `0x4C`            **FAT** — the file allocation table
`0x50` / `0x54`            ARM9 overlay table
`0x58` / `0x5C`            ARM7 overlay table
`0x68`                     icon/banner
=========================  ==================================================

The **FAT** is a flat array of `(start, end)` byte offsets, eight bytes per
entry, indexed by *file id*. The **FNT** is two structures in one blob: a main
table of eight-byte directory records, and a stream of sub-tables holding the
names. A directory record gives the offset of its sub-table (relative to the
FNT), the **first file id** its sub-table allocates, and — for directory 0
only — the total number of directories. A sub-table entry is a length byte:
`0x00` ends the directory, `0x01..0x7F` is a file of that name length, and
`0x81..0xFF` is a subdirectory whose name is `len & 0x7F` bytes and which is
followed by a `u16` directory id. File ids are handed out *in sub-table
order*, which is why the walk has to keep a running counter rather than
looking one up.

What `walk` deliberately does not return
----------------------------------------
**ARM9, ARM7, the banner, the FNT and the FAT are not files.** They are byte
ranges of the carrier, and the cartridge declares no path for any of them.
`ndstool` writes them out as `arm9.bin`, `arm7.bin`, `banner.bin`, `fnt.bin`
and `fat.bin` — names that tool invented, and which appear on no medium.

This is a real difference from `bin.discimage`'s GameCube walker, which *does*
synthesize `main.dol` and `apploader.img`: a GCM's boot files are named by
long-standing convention *and* by the disc header, and there is no other
channel for them. Here there is one — `regions()` and `header_record()`
return the same ranges as **structured metadata**, with a digest each. So a
DS build root holds exactly the paths the FNT declares, and the ROM's
non-filesystem structure is preserved as a record rather than as loose files
somebody would later mistake for game content.

Overlays are a third case: they *are* FAT-allocated files with real file ids,
but they have no FNT name. `overlays()` returns them with their ids so a
caller can resolve their extents; `walk` does not invent `overlay_0000.bin`
for them either. Burnout Legends allocates none — both DS builds declare an
empty overlay table — so this path is exercised only by the unit tests.

Stdlib-only, and reads nothing it was not asked for: the walk touches the
header, the FNT and the FAT, which together are under 32 KB of a 32 MB ROM.
"""
import collections
import hashlib
import struct

#: The header the DS boot ROM loads. The first `0x160` bytes are the part
#: covered by the CRC; `0x200` is what the hardware reads and what every
#: header dump contains.
HEADER_SIZE = 0x200

#: CRC-16 over `[0, 0x15E)`, stored at `0x15E`. Reflected IBM/ARC polynomial
#: `0xA001`, initial value `0xFFFF` — the check the console itself performs.
CRC_LENGTH = 0x15E
OFF_HEADER_CRC = 0x15E
OFF_LOGO_CRC = 0x15C

OFF_TITLE = 0x00
OFF_GAME_CODE = 0x0C
OFF_MAKER_CODE = 0x10
OFF_UNIT_CODE = 0x12
OFF_DEVICE_CAPACITY = 0x14
OFF_ROM_VERSION = 0x1E
OFF_ARM9 = 0x20            # rom_offset, entry, ram_address, size
OFF_ARM7 = 0x30
OFF_FNT = 0x40             # offset, size
OFF_FAT = 0x48             # offset, size
OFF_ARM9_OVERLAY = 0x50    # offset, size
OFF_ARM7_OVERLAY = 0x58
OFF_BANNER = 0x68
OFF_SECURE_CRC = 0x6C
OFF_USED_ROM_SIZE = 0x80
OFF_HEADER_LENGTH = 0x84

#: `banner_size` is not in the header. Version 1 banners are `0x840` bytes;
#: later versions add language blocks and an animated icon. The version word
#: at the start of the banner decides, and an unknown version falls back to
#: the smallest — under-reading a region is a shorter digest, over-reading it
#: is a digest of the next structure.
BANNER_SIZES = {0x0001: 0x0840, 0x0002: 0x0940, 0x0003: 0x0A40,
                0x0103: 0x23C0}
BANNER_DEFAULT = 0x0840

#: The 4th character of a game code is its region. `bin.discimage` owns the
#: mapping used for *identification*; this module needs only to expose the
#: code itself, so the table is not duplicated here.

#: A directory id in a sub-table is `0xF000 | index`.
DIR_ID_MASK = 0x0FFF

#: Guards. A malformed FNT can describe a cycle, and a walk that trusts it
#: never returns. Both limits are far above anything a real cartridge needs:
#: the DS filesystem allows 4,096 directories, and no retail cartridge nests
#: more than a handful deep.
MAX_DIRS = 4096
MAX_DEPTH = 64

Header = collections.namedtuple(
    "Header",
    "title game_code maker_code unit_code rom_version device_capacity "
    "arm9_offset arm9_entry arm9_ram arm9_size "
    "arm7_offset arm7_entry arm7_ram arm7_size "
    "fnt_offset fnt_size fat_offset fat_size "
    "arm9_overlay_offset arm9_overlay_size "
    "arm7_overlay_offset arm7_overlay_size "
    "banner_offset used_rom_size header_length "
    "header_crc logo_crc secure_crc crc_ok")

Region = collections.namedtuple("Region", "name offset size why")

Overlay = collections.namedtuple(
    "Overlay",
    "table index overlay_id ram_address ram_size bss_size "
    "static_start static_end file_id flags")


def crc16(data):
    """The CRC-16 the DS uses: of its header, and of its banner."""
    crc = 0xFFFF
    for byte in bytearray(data):
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def header_crc(blob):
    """The CRC-16 the DS checks, over the first `CRC_LENGTH` bytes."""
    return crc16(blob[:CRC_LENGTH])


def _text(blob, offset, length):
    return blob[offset:offset + length].decode("latin-1", "replace").strip("\0 ")


def parse(blob):
    """A `Header` from the first `HEADER_SIZE` bytes, or `None`.

    `crc_ok` is measured, not asserted: the header is parsed either way so a
    caller can report *what* a bad ROM claims, but nothing downstream should
    walk a cartridge whose header does not check out.
    """
    if len(blob) < 0x160:
        return None
    u32 = lambda o: struct.unpack_from("<I", blob, o)[0]      # noqa: E731
    u16 = lambda o: struct.unpack_from("<H", blob, o)[0]      # noqa: E731
    stored = u16(OFF_HEADER_CRC)
    return Header(
        title=_text(blob, OFF_TITLE, 12),
        game_code=_text(blob, OFF_GAME_CODE, 4),
        maker_code=_text(blob, OFF_MAKER_CODE, 2),
        unit_code=bytearray(blob)[OFF_UNIT_CODE],
        rom_version=bytearray(blob)[OFF_ROM_VERSION],
        device_capacity=bytearray(blob)[OFF_DEVICE_CAPACITY],
        arm9_offset=u32(OFF_ARM9), arm9_entry=u32(OFF_ARM9 + 4),
        arm9_ram=u32(OFF_ARM9 + 8), arm9_size=u32(OFF_ARM9 + 12),
        arm7_offset=u32(OFF_ARM7), arm7_entry=u32(OFF_ARM7 + 4),
        arm7_ram=u32(OFF_ARM7 + 8), arm7_size=u32(OFF_ARM7 + 12),
        fnt_offset=u32(OFF_FNT), fnt_size=u32(OFF_FNT + 4),
        fat_offset=u32(OFF_FAT), fat_size=u32(OFF_FAT + 4),
        arm9_overlay_offset=u32(OFF_ARM9_OVERLAY),
        arm9_overlay_size=u32(OFF_ARM9_OVERLAY + 4),
        arm7_overlay_offset=u32(OFF_ARM7_OVERLAY),
        arm7_overlay_size=u32(OFF_ARM7_OVERLAY + 4),
        banner_offset=u32(OFF_BANNER),
        used_rom_size=u32(OFF_USED_ROM_SIZE),
        header_length=u32(OFF_HEADER_LENGTH),
        header_crc=stored, logo_crc=u16(OFF_LOGO_CRC),
        secure_crc=u16(OFF_SECURE_CRC),
        crc_ok=(stored == header_crc(blob)))


def _reader(source):
    """`read(offset, length) -> bytes` for bytes, a path, a file object — or
    an already-made reader, so the internal functions can be handed the one
    the caller built instead of reopening the ROM once per structure."""
    if callable(source):
        return source
    if isinstance(source, (bytes, bytearray)):
        blob = bytes(source)

        def read(offset, length):
            return blob[offset:offset + length]
        return read
    if hasattr(source, "seek") and hasattr(source, "read"):
        def read(offset, length):
            source.seek(offset)
            return source.read(_held(source, length))
        return read

    def read(offset, length):
        with open(source, "rb") as fh:
            fh.seek(offset)
            return fh.read(_held(fh, length))
    return read


def _held(fh, length):
    from . import discimage                   # it imports this module
    return discimage.held(fh, length)


def banner_size(read, head):
    """Length of the banner region, from the banner's own version word."""
    if not head.banner_offset:
        return 0
    blob = read(head.banner_offset, 2)
    if len(blob) < 2:
        return 0
    return BANNER_SIZES.get(struct.unpack_from("<H", blob, 0)[0],
                            BANNER_DEFAULT)


def regions(source, head=None):
    """The carrier's non-filesystem byte ranges, each with its own reason.

    These are what `ndstool` writes out as loose `.bin` files. Returned as
    ranges so a caller can digest them **in place** and prove that a held
    `arm9.bin` is a copy of the ROM rather than something else with that name.
    """
    read = _reader(source)
    head = head or parse(read(0, HEADER_SIZE))
    if head is None:
        return []
    out = [
        Region("header", 0, min(head.header_length or HEADER_SIZE, HEADER_SIZE),
               "the header the console loads; header_length at 0x84"),
        Region("arm9", head.arm9_offset, head.arm9_size,
               "ARM9 binary; rom offset 0x20, size 0x2C"),
        Region("arm7", head.arm7_offset, head.arm7_size,
               "ARM7 binary; rom offset 0x30, size 0x3C"),
        Region("fnt", head.fnt_offset, head.fnt_size,
               "filename table; offset 0x40, size 0x44"),
        Region("fat", head.fat_offset, head.fat_size,
               "file allocation table; offset 0x48, size 0x4C"),
    ]
    if head.arm9_overlay_size:
        out.append(Region("arm9_overlay_table", head.arm9_overlay_offset,
                          head.arm9_overlay_size,
                          "ARM9 overlay table; offset 0x50, size 0x54"))
    if head.arm7_overlay_size:
        out.append(Region("arm7_overlay_table", head.arm7_overlay_offset,
                          head.arm7_overlay_size,
                          "ARM7 overlay table; offset 0x58, size 0x5C"))
    size = banner_size(read, head)
    if size:
        out.append(Region("banner", head.banner_offset, size,
                          "icon/banner; offset 0x68, length from its own "
                          "version word"))
    return [r for r in out if r.offset and r.size or r.name == "header"]


def fat(source, head=None):
    """`[(start, end)]` — one byte range per file id, in id order."""
    read = _reader(source)
    head = head or parse(read(0, HEADER_SIZE))
    if head is None or not head.fat_size:
        return []
    blob = read(head.fat_offset, head.fat_size)
    n = min(len(blob), head.fat_size) // 8
    return [struct.unpack_from("<II", blob, 8 * i) for i in range(n)]


def _fnt_names(fnt, dir_id, prefix, out, depth, seen):
    """Append `(path, file_id)` for one directory and everything under it."""
    if depth > MAX_DEPTH or dir_id in seen or 8 * dir_id + 8 > len(fnt):
        return
    seen.add(dir_id)
    sub, first = struct.unpack_from("<IH", fnt, 8 * dir_id)
    pos = sub
    while 0 <= pos < len(fnt):
        kind = bytearray(fnt)[pos]
        pos += 1
        if kind == 0:
            return
        length = kind & 0x7F
        name = fnt[pos:pos + length].decode("latin-1", "replace")
        pos += length
        if len(name) < length:
            return
        if kind < 0x80:
            out.append((prefix + name, first))
            first = (first + 1) & 0xFFFF
        else:
            if pos + 2 > len(fnt):
                return
            child = struct.unpack_from("<H", fnt, pos)[0] & DIR_ID_MASK
            pos += 2
            _fnt_names(fnt, child, prefix + name + "/", out, depth + 1, seen)


def files(source, head=None):
    """`[(path, file_id)]` for every named file the FNT declares.

    Paths use `/`, have no leading slash, and keep the case the cartridge
    stores — a DS filename table is case-preserving and the names really are
    lowercase on both Burnout Legends cartridges.
    """
    read = _reader(source)
    head = head or parse(read(0, HEADER_SIZE))
    if head is None or not head.fnt_size:
        return []
    fnt = read(head.fnt_offset, head.fnt_size)
    if len(fnt) < 8:
        return []
    dirs = struct.unpack_from("<H", fnt, 6)[0]
    if not 0 < dirs <= MAX_DIRS:
        return []
    out = []
    _fnt_names(fnt, 0, "", out, 0, set())
    return out


def overlays(source, head=None):
    """`[Overlay]` from both overlay tables. Empty on both DS Burnout builds.

    An overlay is FAT-allocated and has a file id, so its bytes are reachable;
    it has no FNT name, so it has no path. Both facts are returned.
    """
    read = _reader(source)
    head = head or parse(read(0, HEADER_SIZE))
    if head is None:
        return []
    out = []
    for table, off, size in (("arm9", head.arm9_overlay_offset,
                              head.arm9_overlay_size),
                             ("arm7", head.arm7_overlay_offset,
                              head.arm7_overlay_size)):
        if not off or not size:
            continue
        blob = read(off, size)
        for i in range(min(len(blob), size) // 32):
            f = struct.unpack_from("<8I", blob, 32 * i)
            out.append(Overlay(table, i, f[0], f[1], f[2], f[3], f[4], f[5],
                               f[6], f[7]))
    return out


def walk(source, limit=200000):
    """`[(path, size, offset)]` for every file the cartridge's FNT names.

    The third element is a **byte offset into the ROM**, not a sector — a
    cartridge has no sectors, and `bin.discimage.data_offset` knows to pass
    an NDS value through unchanged for exactly that reason.

    A name whose file id has no FAT entry is dropped rather than reported at
    offset zero: an entry that cannot be located is not a file, and giving it
    the ROM header's address would make every consumer digest the header.
    """
    read = _reader(source)
    head = parse(read(0, HEADER_SIZE))
    if head is None or not head.crc_ok:
        return []
    table = fat(read, head)
    out = []
    for path, fid in files(read, head):
        if fid >= len(table):
            continue
        start, end = table[fid]
        if end < start:
            continue
        out.append((path, end - start, start))
        if len(out) >= limit:
            break
    out.sort()
    return out


def _digest(read, offset, size):
    """SHA-256 of one range, or "" when the ROM ends inside it."""
    h = hashlib.sha256()
    left = size
    pos = offset
    while left > 0:
        block = read(pos, min(1 << 22, left))
        if not block:
            break
        h.update(block)
        pos += len(block)
        left -= len(block)
    return h.hexdigest() if not left else ""


def _declared_dirs(read, head):
    """Directory count from the FNT root record, or 0 if it does not parse."""
    if not head.fnt_size:
        return 0
    fnt = read(head.fnt_offset, min(head.fnt_size, 8))
    if len(fnt) < 8:
        return 0
    return struct.unpack_from("<H", fnt, 6)[0]


def header_record(source, digests=True):
    """A JSON-serializable description of everything that is not a file.

    This is the answer to *"where did `arm9.bin` go?"*. The corpus keeps a
    DS build root as the filesystem the cartridge declares; this record keeps
    the header fields, the region ranges and the overlay table, each with a
    SHA-256 measured from the ROM, so the loose extraction files are
    reproducible and identifiable without being mistaken for game content.
    """
    read = _reader(source)
    head = parse(read(0, HEADER_SIZE))
    if head is None:
        return None
    rows = []
    for r in regions(read, head):
        row = {"name": r.name, "offset": r.offset, "size": r.size,
               "why": r.why}
        if digests:
            row["sha256"] = _digest(read, r.offset, r.size)
        rows.append(row)
    named = files(read, head)
    return {
        "schema": "srcsdk/nds-header/1",
        "header": dict(head._asdict()),
        "regions": rows,
        "overlays": [dict(o._asdict()) for o in overlays(read, head)],
        "filesystem": {
            "files": len(named),
            # Two different questions, and they disagree by one on both
            # Burnout Legends cartridges: the FNT's root record declares 21
            # directories, and only 20 of them hold a file directly. A single
            # "directories" figure would have to pick one and be wrong about
            # the other.
            "declared_directories": _declared_dirs(read, head),
            "directories_holding_files":
                1 + len({p.rsplit("/", 1)[0] for p, _f in named if "/" in p}),
            "fat_entries": len(fat(read, head))},
        "why": ("the cartridge's non-filesystem structure, kept as a record "
                "because the ROM declares no path for any of it"),
    }
