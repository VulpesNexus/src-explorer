"""
srcsdk.codecs.iso9660 — the ISO 9660 disc container codec.

**Scope: this is a standard, not a title.** The codec reads any ISO 9660 image,
and it is named for the standard rather than for the game it was written to
open. That distinction matters in a reference implementation: a researcher
reading "the Burnout 2 disc codec" — which is what this line used to say --
would reasonably assume the knowledge does not transfer, and every classic
Burnout PS2 disc is plain ISO 9660.

T0 result [OBS, retail GTFSDVD.IRX]: the Burnout 2 PS2 disc filesystem is
standard ISO 9660. GTFSDVD reads the disc's ISO 9660 directory tree itself
(PVD at LBA 16 → root directory record at PVD+156 → recursive directory-record
walk: byte[0]=record length, +2=extent LBA (LE), +10=data length (LE), +25=file
flags bit1=directory, +32=name length, +33=name) and flattens it into its runtime
`_gaTableOfContents` (28-byte records, cap 850 files / 160 dirs). There is no
proprietary catalog format — which is why the retail dump extracts with an
ordinary ISO tool, and why its 797 files sit under the 850 cap.

This codec mirrors that read path exactly, and additionally authors a canonical
ISO 9660 image so a modded disc can be repacked. Round-trip proven on canonical
images (see srcsdk/tests/test_iso9660.py).

Stdlib-only. Reusable by SRC Explorer (list/extract) and the disc repacker.
"""
import struct
import collections
from .base import Codec, register
from ..bin.binio import BinaryError, OutOfBounds

SECTOR = 2048
PVD_LBA = 16

#: Xbox game discs use **XDVDFS**, whose volume descriptor sits at sector 32 and
#: announces itself. Checked before anything else in `parse`, because an Xbox
#: disc *also* carries a well-formed ISO 9660 descriptor — a stub the format
#: requires, with a zeroed volume id and a `len=0 lba=0 size=0` root record --
#: and would otherwise parse into a 3.25 GB image of nothing.
XDVDFS_MAGIC = b"MICROSOFT*XBOX*MEDIA"
XDVDFS_AT = 0x10000
ROOT_RECORD_OFFSET = 156        # within the PVD sector (T0: _makeInt(158)=+156+2)
FLAG_DIR = 0x02                 # ISO 9660 file-flags bit 1 (T0: andi 0x2 at +25)

IsoFile = collections.namedtuple("IsoFile", "path is_dir lba size")


class IsoImage:
    """Domain model: the flattened file tree plus optional file payloads.

    `entries` is the ordered list of IsoFile (dirs and files), path is '/'-joined
    and uppercased as on an ISO 9660 disc. `payloads` maps file path → bytes when
    the image was parsed with data, so it can be rebuilt.
    """
    def __init__(self, entries, payloads=None, volume_id="BURNOUT2"):
        self.entries = entries
        self.payloads = payloads or {}
        self.volume_id = volume_id

    def files(self):
        return [e for e in self.entries if not e.is_dir]

    def _asdict(self):  # for validate.roundtrip structural compare
        return {"entries": [tuple(e) for e in self.entries],
                "volume_id": self.volume_id}


# ---------- helpers ----------
def _both_le_be_32(v):
    return struct.pack("<I", v) + struct.pack(">I", v)


def _both_le_be_16(v):
    return struct.pack("<H", v) + struct.pack(">H", v)


def _read_le32(b, o):
    return struct.unpack("<I", b[o:o + 4])[0]


def _dir_record(name_bytes, lba, size, is_dir):
    """Encode one ISO 9660 directory record (even-padded)."""
    lenfi = len(name_bytes)
    rec = bytearray(33 + lenfi)
    rec[1] = 0                                   # EAR length
    rec[2:10] = _both_le_be_32(lba)              # extent LBA
    rec[10:18] = _both_le_be_32(size)            # data length
    rec[18:25] = bytes(7)                        # date/time (zeroed, canonical)
    rec[25] = FLAG_DIR if is_dir else 0          # file flags
    rec[26] = 0                                  # file unit size
    rec[27] = 0                                  # interleave gap
    rec[28:32] = _both_le_be_16(1)               # volume seq number
    rec[32] = lenfi                              # LEN_FI
    rec[33:33 + lenfi] = name_bytes
    if len(rec) % 2:                             # pad to even length
        rec.append(0)
    rec[0] = len(rec)                            # LEN_DR
    return bytes(rec)


@register
class Iso9660Codec(Codec):
    name = "iso9660"
    ext = (".iso",)
    # `.bin` and `.img` are the most generic extensions on the disc — an Xbox
    # effects blob, an IOP module archive and a GameCube image all use them.
    # Declared weak: they route here only when `CD001` is actually present.
    weak_ext = (".bin", ".img")
    magic = b"CD001"
    magic_offset = PVD_LBA * SECTOR + 1          # 'CD001' at start of the PVD
    platform = "ps2"
    schema = "@anon3"                            # the runtime TOC record it feeds
    # **False since 2026-07-29, and it should have been from the start.**
    #
    # This declared True while never having round-tripped a real disc image: the
    # corpus's only `.iso` was 0 bytes. When a real 3.25 GB image finally arrived,
    # `round_trip()` reported `ok=True` having emitted **43,008 bytes** — a
    # vacuous pass, because semantic equality between two *empty* models is
    # trivially true. The harness now refuses that (`validate.roundtrip`), and
    # this flag waits for a disc this codec can actually read.
    round_trip_proven = False

    # ---- parse: mirror GTFSDVD's read path ----
    def parse(self, blob, ctx=None):
        # Every read is bounds-checked and every failure carries an offset
        # (SDK_SPEC 7). A file too short to hold a PVD is the common case for
        # anything mis-routed here, and it must produce a diagnosis, not an
        # IndexError from a silently-empty slice.
        pvd_at = PVD_LBA * SECTOR
        if len(blob) < pvd_at + SECTOR:
            raise OutOfBounds(
                "file is %d bytes; an ISO 9660 volume descriptor needs at "
                "least %d" % (len(blob), pvd_at + SECTOR),
                offset=pvd_at, path="iso/pvd")
        # **An Xbox disc is checked for first, because it passes every test below
        # and means nothing.** See XDVDFS_MAGIC.
        if (len(blob) >= XDVDFS_AT + len(XDVDFS_MAGIC)
                and blob[XDVDFS_AT:XDVDFS_AT + len(XDVDFS_MAGIC)]
                == XDVDFS_MAGIC):
            root_sector = _read_le32(blob, XDVDFS_AT + len(XDVDFS_MAGIC))
            raise BinaryError(
                "this is an Xbox XDVDFS disc, not an ISO 9660 one. The 'CD001' "
                "descriptor at 0x%X is a stub the format requires; the real "
                "filesystem is at 0x%X ('MICROSOFT*XBOX*MEDIA') with its root "
                "directory at sector %d, and this codec does not read it"
                % (pvd_at, XDVDFS_AT, root_sector),
                offset=XDVDFS_AT, path="iso/xdvdfs")
        pvd = blob[pvd_at:pvd_at + SECTOR]
        if pvd[0] != 1 or pvd[1:6] != b"CD001":
            raise BinaryError("no ISO 9660 Primary Volume Descriptor "
                              "(expected type 1 + 'CD001')",
                              offset=pvd_at, path="iso/pvd")
        volume_id = pvd[40:72].decode("latin1").rstrip(" \0")
        root = pvd[ROOT_RECORD_OFFSET:ROOT_RECORD_OFFSET + 34]
        root_lba = _read_le32(root, 2)
        root_size = _read_le32(root, 10)
        # A descriptor whose root record is empty names no filesystem. Saying so
        # is the difference between "this disc is empty" and "this is not a disc
        # I can read", and only the second is true.
        if not root_lba or not root_size:
            raise BinaryError(
                "the Primary Volume Descriptor's root directory record is empty "
                "(len=%d lba=%d size=%d), so this descriptor names no filesystem"
                % (root[0], root_lba, root_size),
                offset=pvd_at + ROOT_RECORD_OFFSET, path="iso/root")

        entries = []
        payloads = {}
        # BFS over directories, exactly like _GetDirDetails' queue.
        queue = [("", root_lba, root_size)]
        seen = set()
        while queue:
            base, lba, size, = queue.pop(0)
            if (lba, base) in seen:
                continue
            seen.add((lba, base))
            data = blob[lba * SECTOR: lba * SECTOR + size]
            off = 0
            idx = 0
            while off < len(data):
                rec_len = data[off]
                if rec_len == 0:
                    # advance to next sector boundary (ISO 9660 records never span)
                    nxt = ((off // SECTOR) + 1) * SECTOR
                    if nxt <= off:
                        break
                    off = nxt
                    continue
                rec = data[off:off + rec_len]
                ext_lba = _read_le32(rec, 2)
                data_len = _read_le32(rec, 10)
                flags = rec[25]
                lenfi = rec[32]
                name = rec[33:33 + lenfi]
                is_dir = bool(flags & FLAG_DIR)
                # idx 0/1 are the "." and ".." self/parent entries → skip
                if idx >= 2 and lenfi:
                    nm = name.split(b";")[0].decode("latin1")  # strip ;version
                    path = base + "/" + nm
                    entries.append(IsoFile(path, is_dir, ext_lba, data_len))
                    if is_dir:
                        queue.append((path, ext_lba, data_len))
                    else:
                        payloads[path] = blob[ext_lba * SECTOR:
                                              ext_lba * SECTOR + data_len]
                off += rec_len
                idx += 1
        entries.sort(key=lambda e: e.path)
        # **No fallback volume id.**
        #
        # This read `volume_id or "BURNOUT2"` until 2026-07-29, so a disc with a
        # blank label was reported as `BURNOUT2` — a fabricated field presented
        # as read data, and Explorer displayed it for the one real disc image the
        # project owns. An empty label is a fact about the disc.
        return IsoImage(entries, payloads, volume_id)

    # ---- outline: what SRC Explorer displays ----
    def outline(self, img, ctx=None):
        from ..core import formats
        from ..core.outline import OutlineNode, CONTAINER, DIR, FILE
        from ..core import provenance

        root = OutlineNode("ISO 9660 image", kind=CONTAINER,
                           grade=provenance.OBS, claim="T0",
                           detail=img.volume_id,
                           fields=[("volume id", img.volume_id),
                                   ("entries", len(img.entries)),
                                   ("files", len(img.files()))], obj=img)
        nodes = {"": root}
        for e in sorted(img.entries, key=lambda x: x.path):
            parent = nodes.get(e.path.rsplit("/", 1)[0], root)
            name = e.path.rsplit("/", 1)[-1]
            fmt = formats.by_ext(name[name.rfind("."):]) if "." in name else None
            fields = [("path", e.path), ("LBA", e.lba), ("size", e.size),
                      ("sector offset", e.lba * SECTOR)]
            if fmt:
                fields += [("format", fmt.label), ("subsystem", fmt.subsystem),
                           ("codec", fmt.codec or "none yet")]
            n = OutlineNode(name, kind=DIR if e.is_dir else FILE,
                            offset=e.lba * SECTOR,
                            size=None if e.is_dir else e.size,
                            grade=provenance.OBS, claim="T0",
                            detail=(fmt.label if fmt else
                                    ("directory" if e.is_dir else "%d B" % e.size)),
                            fields=fields, obj=e)
            parent.add(n)
            if e.is_dir:
                nodes[e.path] = n
        return root

    # ---- build: author a canonical ISO 9660 image ----
    def build(self, img, ctx=None):
        # Canonical layout: [0..15] system area, 16 PVD, 17 terminator,
        # 18 L-path table, 19 M-path table, 20.. directory extents then files.
        # Directory tree is rebuilt from img.entries (+ payloads for files).
        dirs, files = self._tree(img)
        # assign LBAs
        lba = 20
        dir_lba = {}
        for d in dirs:                            # root first (path "")
            dir_lba[d] = lba
            lba += self._dir_sectors(d, dirs, files)
        file_lba = {}
        for f in files:
            file_lba[f] = lba
            payload = img.payloads.get(f, b"")
            lba += (len(payload) + SECTOR - 1) // SECTOR or 1
        total_sectors = lba

        out = bytearray(total_sectors * SECTOR)
        # directory extents
        for d in dirs:
            ext = self._encode_dir(d, dirs, files, dir_lba, file_lba, img)
            out[dir_lba[d] * SECTOR: dir_lba[d] * SECTOR + len(ext)] = ext
        # file payloads
        for f in files:
            p = img.payloads.get(f, b"")
            out[file_lba[f] * SECTOR: file_lba[f] * SECTOR + len(p)] = p
        # path tables (minimal, valid; our parser ignores them like GTFSDVD)
        lpt, mpt = self._path_tables(dirs, dir_lba)
        out[18 * SECTOR:18 * SECTOR + len(lpt)] = lpt
        out[19 * SECTOR:19 * SECTOR + len(mpt)] = mpt
        # PVD + terminator
        out[16 * SECTOR:17 * SECTOR] = self._pvd(
            img, total_sectors, dir_lba[""], len(lpt))
        term = bytearray(SECTOR)
        term[0] = 255
        term[1:6] = b"CD001"
        term[6] = 1
        out[17 * SECTOR:18 * SECTOR] = term
        return bytes(out)

    # ---- build helpers ----
    def _tree(self, img):
        dirs = [""]                               # root
        files = []
        for e in sorted(img.entries, key=lambda x: x.path):
            (dirs if e.is_dir else files).append(e.path)
        return dirs, files

    def _children(self, d, dirs, files):
        prefix = d + "/"
        depth = d.count("/") + 1 if d else 1
        subdirs = [x for x in dirs if x and x.startswith(prefix)
                   and x.count("/") == depth]
        subfiles = [x for x in files if x.startswith(prefix)
                    and x.count("/") == depth]
        # root ("") children have depth 1 → count("/")==1
        if d == "":
            subdirs = [x for x in dirs if x and x.count("/") == 1]
            subfiles = [x for x in files if x.count("/") == 1]
        return sorted(subdirs), sorted(subfiles)

    def _dir_records(self, d, dirs, files, dir_lba, file_lba, img):
        recs = [_dir_record(b"\x00", dir_lba.get(d, 20), SECTOR, True),   # .
                _dir_record(b"\x01", dir_lba.get(d, 20), SECTOR, True)]   # ..
        subdirs, subfiles = self._children(d, dirs, files)
        for sd in subdirs:
            nm = sd.rsplit("/", 1)[-1].upper().encode("latin1")
            recs.append(_dir_record(nm, dir_lba.get(sd, 20), SECTOR, True))
        for sf in subfiles:
            nm = (sf.rsplit("/", 1)[-1].upper() + ";1").encode("latin1")
            size = len(img.payloads.get(sf, b""))
            recs.append(_dir_record(nm, file_lba.get(sf, 20), size, False))
        return recs

    def _pack_records(self, recs):
        """Lay records into sectors; none may span a 2048-byte boundary, and
        none may end exactly on one: the GTFS modules stop a sector's walk only
        at a zero length byte (see `model.isoemit._pack`)."""
        out = bytearray()
        sec = bytearray()
        for r in recs:
            if len(sec) + len(r) >= SECTOR:
                sec.extend(bytes(SECTOR - len(sec)))
                out.extend(sec)
                sec = bytearray()
            sec.extend(r)
        sec.extend(bytes(SECTOR - len(sec)))
        out.extend(sec)
        return bytes(out)

    def _encode_dir(self, d, dirs, files, dir_lba, file_lba, img):
        return self._pack_records(
            self._dir_records(d, dirs, files, dir_lba, file_lba, img))

    def _dir_sectors(self, d, dirs, files):
        # recompute record sizes to count sectors (names known; lbas irrelevant)
        recs = [_dir_record(b"\x00", 20, SECTOR, True),
                _dir_record(b"\x01", 20, SECTOR, True)]
        subdirs, subfiles = self._children(d, dirs, files)
        for sd in subdirs:
            recs.append(_dir_record(sd.rsplit("/", 1)[-1].upper().encode("latin1"),
                                    20, SECTOR, True))
        for sf in subfiles:
            recs.append(_dir_record((sf.rsplit("/", 1)[-1].upper() + ";1")
                                    .encode("latin1"), 20, 0, False))
        return len(self._pack_records(recs)) // SECTOR

    def _path_tables(self, dirs, dir_lba):
        def enc(be):
            out = bytearray()
            order = sorted(dirs, key=lambda d: (d.count("/"), d))
            index = {d: i + 1 for i, d in enumerate(order)}
            for d in order:
                nm = (b"\x00" if d == "" else d.rsplit("/", 1)[-1].upper()
                      .encode("latin1"))
                parent = "" if "/" not in d else d.rsplit("/", 1)[0]
                rec = bytearray()
                rec.append(len(nm))
                rec.append(0)
                rec += struct.pack(">I" if be else "<I", dir_lba[d])
                rec += struct.pack(">H" if be else "<H", index[parent])
                rec += nm
                if len(rec) % 2:
                    rec.append(0)
                out += rec
            return bytes(out)
        return enc(False), enc(True)

    def _pvd(self, img, total_sectors, root_lba, path_table_size):
        pvd = bytearray(SECTOR)
        pvd[0] = 1
        pvd[1:6] = b"CD001"
        pvd[6] = 1
        pvd[8:40] = b" " * 32                         # system id
        vid = (img.volume_id.upper()[:32]).ljust(32).encode("latin1")
        pvd[40:72] = vid                              # volume id
        pvd[80:88] = _both_le_be_32(total_sectors)    # volume space size
        pvd[120:124] = _both_le_be_16(1)              # volume set size
        pvd[124:128] = _both_le_be_16(1)              # volume seq number
        pvd[128:132] = _both_le_be_16(SECTOR)         # logical block size
        pvd[132:140] = _both_le_be_32(path_table_size)
        pvd[140:144] = struct.pack("<I", 18)          # L-path table LBA
        pvd[148:152] = struct.pack(">I", 19)          # M-path table LBA
        pvd[156:190] = _dir_record(b"\x00", root_lba, SECTOR, True).ljust(34, b"\0")[:34]
        pvd[881] = 1                                  # file structure version
        return bytes(pvd)
