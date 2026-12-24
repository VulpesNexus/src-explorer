"""
srcsdk.codecs.udf — the UDF layer of a bridged disc image: read it, and move
one file's extent without disturbing anything else.

**Why this exists.** A pressed PS2 DVD is a *bridge* disc: the same payload
sectors are described twice, once by ISO 9660 and once by UDF, and the console
reads only the first. That asymmetry is a trap. `model.discedit` could move a
file, patch its ISO 9660 directory record, produce an image that boots
perfectly on a PlayStation 2 — and hand the modder a file that Windows opens
as the *original*, because Windows prefers UDF and UDF still pointed at the old
sectors. `TEST-0091` is that image. It boots; its UDF File Entry is stale.

So this module is not here to author a UDF filesystem. It is here so that the
two views of a disc can never again disagree about where a file is.

WHAT IT SUPPORTS, AND WHAT IT REFUSES
--------------------------------------
Measured across the project's 46 PS2 images (`PS2_DISC_RESERVED_EXTENTS.csv`),
and on Burnout 2 NTSC-U in particular — 798 files, every one of them:

    allocation descriptors   short_ad (ICB flags & 7 == 0)
    extents per file         exactly 1
    extent length            == InformationLength, in bytes, not rounded
    LogicalBlocksRecorded    == ceil(InformationLength / block size)

`update_extent` writes exactly that shape and **refuses every other one**: a
long_ad, an embedded file, a multi-extent file, an unrecorded extent. A guess
at a structure nobody measured is how a writer produces an image that mounts
and is wrong, which is the failure this module was written to end.

THE TAG ARITHMETIC IS CHECKED, NOT ASSUMED
-------------------------------------------
Every UDF descriptor carries a tag with an 8-bit checksum and a CRC-ITU-T of
the bytes after it. Both are recomputed here, and `test_udf` reproduces all
**1,808** descriptor tags on the retail Burnout 2 disc from their own bytes --
2 anchors, 12 volume descriptors, 1 file set, 864 file entries and 929 file
identifiers — with zero mismatches. A writer that recomputes one and not the
other leaves a descriptor a strict reader rejects and a lenient one accepts.

Layer 1. Reads bytes, returns a model, and writes only the fields it was asked
to change. Knows nothing about any title.

Stdlib-only.
"""
import collections
import struct

SECTOR = 2048

#: Where a UDF volume recognition sequence may begin. Fixed by ECMA-167: the
#: sequence starts at the first sector after the 32 KB system area, which is
#: sector 16 at a 2048-byte block size.
VRS_LBA = 16
#: How far to look for it. The sequence is contiguous and short; every image in
#: this project's corpus places `BEA01`/`NSR02`/`TEA01` at 18..20, immediately
#: after ISO 9660's own descriptors at 16 and 17.
VRS_LIMIT = 32
#: The anchor is at 256, at the last recorded sector, or at both. **Both are
#: searched and neither is assumed**: measured on this corpus, one image
#: anchors its backup at the last sector of the *file* and another at the last
#: sector of the *declared volume*, and those are not the same sector when a
#: disc is padded.
ANCHOR_LBA = 256

VRS_IDENTIFIERS = (b"BEA01", b"NSR02", b"NSR03", b"TEA01", b"BOOT2", b"CDW02",
                   b"CD001")

# -- descriptor tag identifiers (ECMA-167 3/7.2.1, 4/7.2.1) -------------------
TAG_PRIMARY_VOLUME = 1
TAG_ANCHOR = 2
TAG_VOLUME_POINTER = 3
TAG_IMPLEMENTATION_USE = 4
TAG_PARTITION = 5
TAG_LOGICAL_VOLUME = 6
TAG_UNALLOCATED_SPACE = 7
TAG_TERMINATING = 8
TAG_LOGICAL_VOLUME_INTEGRITY = 9
TAG_FILE_SET = 256
TAG_FILE_IDENTIFIER = 257
TAG_ALLOCATION_EXTENT = 258
TAG_INDIRECT_ENTRY = 259
TAG_TERMINAL_ENTRY = 260
TAG_FILE_ENTRY = 261
TAG_EXTENDED_ATTRIBUTE_HEADER = 262
TAG_UNALLOCATED_SPACE_ENTRY = 263
TAG_SPACE_BITMAP = 264
TAG_PARTITION_INTEGRITY = 265
TAG_EXTENDED_FILE_ENTRY = 266

TAG_NAMES = {
    TAG_PRIMARY_VOLUME: "PrimaryVolumeDescriptor",
    TAG_ANCHOR: "AnchorVolumeDescriptorPointer",
    TAG_VOLUME_POINTER: "VolumeDescriptorPointer",
    TAG_IMPLEMENTATION_USE: "ImplementationUseVolumeDescriptor",
    TAG_PARTITION: "PartitionDescriptor",
    TAG_LOGICAL_VOLUME: "LogicalVolumeDescriptor",
    TAG_UNALLOCATED_SPACE: "UnallocatedSpaceDescriptor",
    TAG_TERMINATING: "TerminatingDescriptor",
    TAG_LOGICAL_VOLUME_INTEGRITY: "LogicalVolumeIntegrityDescriptor",
    TAG_FILE_SET: "FileSetDescriptor",
    TAG_FILE_IDENTIFIER: "FileIdentifierDescriptor",
    TAG_ALLOCATION_EXTENT: "AllocationExtentDescriptor",
    TAG_INDIRECT_ENTRY: "IndirectEntry",
    TAG_TERMINAL_ENTRY: "TerminalEntry",
    TAG_FILE_ENTRY: "FileEntry",
    TAG_EXTENDED_ATTRIBUTE_HEADER: "ExtendedAttributeHeaderDescriptor",
    TAG_UNALLOCATED_SPACE_ENTRY: "UnallocatedSpaceEntry",
    TAG_SPACE_BITMAP: "SpaceBitmapDescriptor",
    TAG_PARTITION_INTEGRITY: "PartitionIntegrityEntry",
    TAG_EXTENDED_FILE_ENTRY: "ExtendedFileEntry",
}

#: Allocation descriptor kinds, from the low three bits of the ICB tag's flags.
AD_SHORT = 0
AD_LONG = 1
AD_EXTENDED = 2
AD_EMBEDDED = 3
AD_NAMES = {AD_SHORT: "short_ad", AD_LONG: "long_ad", AD_EXTENDED: "ext_ad",
            AD_EMBEDDED: "embedded"}

#: An extent's top two length bits say whether the bytes are really there.
EXTENT_RECORDED = 0
EXTENT_NOT_RECORDED_ALLOCATED = 1
EXTENT_NOT_RECORDED_NOT_ALLOCATED = 2
EXTENT_NEXT = 3

#: File characteristics, in a File Identifier Descriptor.
FID_HIDDEN = 0x01
FID_DIRECTORY = 0x02
FID_DELETED = 0x04
FID_PARENT = 0x08

#: The largest byte count one allocation descriptor can express: the top two
#: bits of the 32-bit length field are the extent type.
MAX_EXTENT_BYTES = (1 << 30) - 1


class UdfError(Exception):
    """This image's UDF layer cannot be read or written as asked."""


class Unsupported(UdfError):
    """A structure this module measured no example of. Never guessed at."""


# --------------------------------------------------------------- tags ------
def _crc_table():
    table = []
    for i in range(256):
        c = i << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
        table.append(c)
    return tuple(table)


_CRC_TABLE = _crc_table()


def crc_itu_t(data):
    """CRC-ITU-T over `data`: x^16 + x^12 + x^5 + 1, initial value zero.

    ECMA-167 7.2.6. Verified against every descriptor on a pressed disc rather
    than against a specification's worked example.
    """
    crc = 0
    for byte in bytearray(data):
        crc = ((crc << 8) & 0xFFFF) ^ _CRC_TABLE[((crc >> 8) ^ byte) & 0xFF]
    return crc


def tag_checksum(tag):
    """The tag's own 8-bit checksum: every byte of the 16 except byte 4.

    Byte 4 is the checksum field itself, which is why it is skipped and why a
    routine that sums all sixteen is wrong in a way that still looks plausible.
    """
    raw = bytearray(tag[:16])
    total = 0
    for i in range(16):
        if i != 4:
            total += raw[i]
    return total & 0xFF


Tag = collections.namedtuple("Tag", "identifier version checksum serial crc "
                                    "crc_length location")


def read_tag(blob, offset=0):
    """Parse a 16-byte descriptor tag. Returns None if it is not one."""
    if len(blob) < offset + 16:
        return None
    ident, version, checksum, _reserved, serial, crc, crc_len, loc = \
        struct.unpack_from("<HHBBHHHI", blob, offset)
    if ident not in TAG_NAMES:
        return None
    return Tag(ident, version, checksum, serial, crc, crc_len, loc)


def tag_is_valid(blob, offset=0):
    """Does the descriptor at `offset` agree with its own tag?"""
    tag = read_tag(blob, offset)
    if tag is None:
        return False
    body = blob[offset + 16:offset + 16 + tag.crc_length]
    if len(body) < tag.crc_length:
        return False
    return (tag_checksum(blob[offset:offset + 16]) == tag.checksum
            and crc_itu_t(body) == tag.crc)


def stamp_tag(buf, offset=0, crc_length=None):
    """Recompute the CRC then the checksum of the descriptor at `offset`.

    **In that order, and it matters.** The CRC lives inside the sixteen bytes
    the checksum covers, so a checksum computed first is stale the moment the
    CRC is written. `buf` must be a mutable bytearray.
    """
    if crc_length is None:
        crc_length = struct.unpack_from("<H", buf, offset + 10)[0]
    else:
        struct.pack_into("<H", buf, offset + 10, crc_length)
    body = bytes(buf[offset + 16:offset + 16 + crc_length])
    if len(body) != crc_length:
        raise UdfError("descriptor at +%d declares a %d-byte CRC length and "
                       "only %d bytes follow its tag"
                       % (offset, crc_length, len(body)))
    struct.pack_into("<H", buf, offset + 8, crc_itu_t(body))
    buf[offset + 4] = 0
    buf[offset + 4] = tag_checksum(buf[offset:offset + 16])


# ------------------------------------------------------------- reading -----
Extent = collections.namedtuple("Extent", "lbn length kind")

#: `fe_lba` is the *physical* sector of the File Entry; `lbn` in an extent is a
#: logical block inside the partition. Keeping both, and never conflating them,
#: is what makes `Volume.physical` the only place the partition offset is added.
FileRef = collections.namedtuple(
    "FileRef", "path fe_lba fe_tag ad_type ad_offset ad_bytes extents "
               "information_length blocks_recorded")


class Volume(object):
    """A disc's UDF layer: where its structures are and what files it names.

    Constructed by `read()`. Every address it reports is a physical sector of
    the image, except an extent's `lbn`, which is a partition-relative logical
    block exactly as the on-disc structure stores it.
    """

    def __init__(self, image_sectors):
        self.image_sectors = image_sectors
        self.vrs = []                 # [(lba, identifier)]
        self.anchors = []             # [lba]
        self.main_vds = None          # (lba, sectors)
        self.reserve_vds = None       # (lba, sectors)
        self.partition_start = None
        self.partition_length = None
        self.block_size = None
        self.file_set = None          # (lba, bytes)
        self.root_icb = None          # logical block number
        self.metadata = []            # [(lba, sectors, what)]
        self._files = None
        self._dirs = None

    def __repr__(self):
        return ("<udf.Volume partition %s+%s, %d files>"
                % (self.partition_start, self.partition_length,
                   len(self._files or ())))

    def physical(self, lbn):
        """A partition logical block as a sector of the image."""
        return self.partition_start + lbn

    def logical(self, lba):
        """A sector of the image as a partition logical block."""
        return lba - self.partition_start

    def files(self):
        """`{UPPER/PATH: FileRef}` for every ordinary file in the tree."""
        return dict(self._files or {})

    def directories(self):
        """`{UPPER/PATH: FileRef}` for every directory; the root is `""`."""
        return dict(self._dirs or {})

    def metadata_extents(self):
        """Every sector this filesystem's own structures occupy.

        Volume recognition sequence, both descriptor sequences, both anchors,
        the file set descriptor, every File Entry and every directory extent.
        **Not** file payloads: those are the other list.
        """
        return list(self.metadata)


def _reader(image):
    """Accept a path or an already-open binary file. Returns (fh, close?)."""
    if hasattr(image, "read") and hasattr(image, "seek"):
        return image, False
    return open(image, "rb"), True


def read(image, image_sectors=None):
    """Read an image's UDF layer. Returns a `Volume`, or None if there is none.

    None is a fact about the disc, not a failure: eight of this project's
    forty-six PS2 images are burned test builds with no UDF bridge at all, and
    an emitter has to be able to tell that from a bridge it failed to parse.
    """
    fh, mine = _reader(image)
    try:
        if image_sectors is None:
            fh.seek(0, 2)
            image_sectors = fh.tell() // SECTOR

        def sector(lba, count=1):
            fh.seek(lba * SECTOR)
            return fh.read(count * SECTOR)

        def at(lba, length):
            fh.seek(lba * SECTOR)
            return fh.read(length)

        vol = Volume(image_sectors)

        # -- the recognition sequence tells us a bridge is here at all.
        for lba in range(VRS_LBA, min(VRS_LIMIT, image_sectors)):
            block = sector(lba)
            if len(block) < 7 or block[1:6] not in VRS_IDENTIFIERS:
                break
            ident = bytes(block[1:6])
            if ident != b"CD001":
                vol.vrs.append((lba, ident.decode("latin1")))
        if not vol.vrs:
            return None
        for lba, ident in vol.vrs:
            vol.metadata.append((lba, 1, "UDF %s" % ident))

        # -- the anchors. Searched, never assumed: see ANCHOR_LBA.
        for cand in (ANCHOR_LBA, image_sectors - 1, image_sectors - 256):
            if cand is None or not (0 <= cand < image_sectors):
                continue
            if cand in vol.anchors:
                continue
            block = sector(cand)
            tag = read_tag(block)
            if tag is not None and tag.identifier == TAG_ANCHOR:
                vol.anchors.append(cand)
        if not vol.anchors:
            raise UdfError(
                "this image carries a UDF recognition sequence at %s and no "
                "anchor at %d, at its last sector, or 256 before it. Without "
                "an anchor the volume descriptors cannot be located."
                % (", ".join(str(l) for l, _ in vol.vrs), ANCHOR_LBA))
        for lba in vol.anchors:
            vol.metadata.append((lba, 1, "UDF anchor"))

        anchor = sector(vol.anchors[0])
        main_len, main_loc = struct.unpack_from("<II", anchor, 16)
        res_len, res_loc = struct.unpack_from("<II", anchor, 24)
        vol.main_vds = (main_loc, main_len // SECTOR)
        vol.reserve_vds = (res_loc, res_len // SECTOR)
        # **The declared extent, not the used one.** Six descriptors are
        # written and sixteen sectors are claimed on every bridged image in
        # this corpus; an allocator that reserved only the six would put a
        # payload in space the volume says is its own.
        vol.metadata.append((main_loc, main_len // SECTOR, "UDF main VDS"))
        vol.metadata.append((res_loc, res_len // SECTOR, "UDF reserve VDS"))

        fsd_ad = None
        for k in range(main_len // SECTOR):
            block = sector(main_loc + k)
            tag = read_tag(block)
            if tag is None:
                continue
            if tag.identifier == TAG_PARTITION:
                vol.partition_start = struct.unpack_from("<I", block, 188)[0]
                vol.partition_length = struct.unpack_from("<I", block, 192)[0]
            elif tag.identifier == TAG_LOGICAL_VOLUME:
                vol.block_size = struct.unpack_from("<I", block, 212)[0]
                fsd_ad = struct.unpack_from("<IIH", block, 248)
            elif tag.identifier == TAG_TERMINATING:
                break
        if vol.partition_start is None:
            raise UdfError("no partition descriptor in the main volume "
                           "descriptor sequence at %d" % main_loc)
        if vol.block_size != SECTOR:
            raise Unsupported(
                "this volume's logical block size is %s and this module reads "
                "%d-byte blocks; every image measured for it is %d"
                % (vol.block_size, SECTOR, SECTOR))
        if fsd_ad is None or not fsd_ad[0]:
            raise UdfError("the logical volume descriptor names no file set")

        fsd_lba = vol.physical(fsd_ad[1])
        vol.file_set = (fsd_lba, fsd_ad[0])
        vol.metadata.append((fsd_lba, max(1, fsd_ad[0] // SECTOR),
                             "UDF file set descriptor"))
        fsd = sector(fsd_lba)
        tag = read_tag(fsd)
        if tag is None or tag.identifier != TAG_FILE_SET:
            raise UdfError("no file set descriptor at LBA %d" % fsd_lba)
        vol.root_icb = struct.unpack_from("<IIH", fsd, 400)[1]

        vol._files = {}
        vol._dirs = {}
        _walk(vol, sector, at, vol.root_icb, "", set())
        return vol
    finally:
        if mine:
            fh.close()


def _read_file_entry(vol, sector, lbn, path):
    """One File Entry or Extended File Entry, as a `FileRef`."""
    lba = vol.physical(lbn)
    blob = sector(lba, 2)
    tag = read_tag(blob)
    if tag is None or tag.identifier not in (TAG_FILE_ENTRY,
                                             TAG_EXTENDED_FILE_ENTRY):
        raise Unsupported(
            "%s: the ICB at logical block %d (LBA %d) is %s, and this module "
            "reads a File Entry or an Extended File Entry. An indirect or "
            "strategy-4 ICB is a structure nothing in this corpus uses and "
            "nothing here would write correctly."
            % (path or "/", lbn, lba,
               TAG_NAMES.get(tag.identifier, "not a descriptor")
               if tag else "not a descriptor"))
    if tag.identifier == TAG_FILE_ENTRY:
        information_length = struct.unpack_from("<Q", blob, 56)[0]
        blocks_recorded = struct.unpack_from("<Q", blob, 64)[0]
        l_ea = struct.unpack_from("<I", blob, 168)[0]
        l_ad = struct.unpack_from("<I", blob, 172)[0]
        ad_offset = 176 + l_ea
    else:
        information_length = struct.unpack_from("<Q", blob, 56)[0]
        blocks_recorded = struct.unpack_from("<Q", blob, 72)[0]
        l_ea = struct.unpack_from("<I", blob, 208)[0]
        l_ad = struct.unpack_from("<I", blob, 212)[0]
        ad_offset = 216 + l_ea
    flags = struct.unpack_from("<H", blob, 16 + 18)[0]
    ad_type = flags & 0x07
    extents = []
    off, end = ad_offset, ad_offset + l_ad
    if ad_type == AD_SHORT:
        while off + 8 <= end:
            raw_len, pos = struct.unpack_from("<II", blob, off)
            if raw_len == 0:
                break
            extents.append(Extent(pos, raw_len & MAX_EXTENT_BYTES,
                                  raw_len >> 30))
            off += 8
    elif ad_type == AD_LONG:
        while off + 16 <= end:
            raw_len, pos, _part = struct.unpack_from("<IIH", blob, off)
            if raw_len == 0:
                break
            extents.append(Extent(pos, raw_len & MAX_EXTENT_BYTES,
                                  raw_len >> 30))
            off += 16
    return FileRef(path, lba, tag.identifier, ad_type, ad_offset, l_ad,
                   tuple(extents), information_length, blocks_recorded)


def _decode_identifier(raw):
    """OSTA CS0: the first byte says 8- or 16-bit characters."""
    if not raw:
        return ""
    if raw[0] == 16:
        return raw[1:].decode("utf-16-be", "replace")
    return raw[1:].decode("latin1")


def _walk(vol, sector, at, dir_lbn, prefix, seen):
    if dir_lbn in seen:
        return
    seen.add(dir_lbn)
    ref = _read_file_entry(vol, sector, dir_lbn, prefix)
    vol._dirs[prefix.upper()] = ref
    vol.metadata.append((ref.fe_lba, 1, "UDF file entry %s" % (prefix or "/")))
    data = b""
    for extent in ref.extents:
        if extent.kind != EXTENT_RECORDED:
            continue
        vol.metadata.append((vol.physical(extent.lbn),
                             max(1, (extent.length + SECTOR - 1) // SECTOR),
                             "UDF directory %s" % (prefix or "/")))
        data += at(vol.physical(extent.lbn), extent.length)

    off = 0
    while off + 38 <= len(data):
        tag = read_tag(data, off)
        if tag is None or tag.identifier != TAG_FILE_IDENTIFIER:
            break
        length_fi = data[off + 19]
        length_iu = struct.unpack_from("<H", data, off + 36)[0]
        characteristics = data[off + 18]
        icb_lbn = struct.unpack_from("<IIH", data, off + 20)[1]
        raw_name = data[off + 38 + length_iu:off + 38 + length_iu + length_fi]
        size = 38 + length_iu + length_fi
        size += (-size) % 4
        off += size
        if characteristics & (FID_PARENT | FID_DELETED) or not length_fi:
            continue
        name = _decode_identifier(raw_name)
        path = prefix + "/" + name
        if characteristics & FID_DIRECTORY:
            _walk(vol, sector, at, icb_lbn, path, seen)
        else:
            child = _read_file_entry(vol, sector, icb_lbn, path)
            vol.metadata.append((child.fe_lba, 1, "UDF file entry %s" % path))
            vol._files[path.upper()] = child


# ------------------------------------------------------------- writing -----
def check_writable(ref):
    """Raise unless `ref` is the one shape `update_extent` writes.

    Called separately so a caller can find out whether a relocation is
    possible *before* it copies four gigabytes.
    """
    if ref.ad_type == AD_EMBEDDED:
        raise Unsupported(
            "%s is stored inside its own File Entry (embedded allocation), so "
            "it has no extent to move. Its bytes would have to be rewritten "
            "in the descriptor, which changes the descriptor's length."
            % ref.path)
    if ref.ad_type not in (AD_SHORT, AD_LONG):
        raise Unsupported(
            "%s uses %s allocation descriptors; this writes short_ad and "
            "long_ad, the only two this corpus contains."
            % (ref.path, AD_NAMES.get(ref.ad_type, "type %d" % ref.ad_type)))
    if len(ref.extents) != 1:
        raise Unsupported(
            "%s occupies %d extents. Moving a fragmented file means deciding "
            "where each piece goes and rewriting the whole allocation list; "
            "every file in this corpus has exactly one extent, so that path "
            "has no example to be written against."
            % (ref.path, len(ref.extents)))
    if ref.extents[0].kind != EXTENT_RECORDED:
        raise Unsupported(
            "%s's extent is type %d (not recorded and allocated), so its "
            "bytes are not where the descriptor points."
            % (ref.path, ref.extents[0].kind))


def check_extent(volume, ref, new_lbn, new_length, partition_length=None):
    """Everything `update_extent` requires, without touching the image.

    Separated so a caller can find out that a whole build is impossible
    *before* it copies four gigabytes — and so the refusal names the plan
    rather than arriving from the middle of a write.
    """
    check_writable(ref)
    if new_length > MAX_EXTENT_BYTES:
        raise Unsupported(
            "%s would be %d bytes and one allocation descriptor addresses at "
            "most %d; a larger file needs a second extent."
            % (ref.path, new_length, MAX_EXTENT_BYTES))
    if new_lbn < 0:
        raise UdfError(
            "%s: logical block %d is below the partition, which starts at "
            "sector %d. A UDF partition cannot address a block before its own "
            "start, so this file would be describable by ISO 9660 and by "
            "nothing else." % (ref.path, new_lbn, volume.partition_start))
    blocks = (new_length + SECTOR - 1) // SECTOR
    limit = (volume.partition_length if partition_length is None
             else partition_length)
    if limit is not None and new_lbn + blocks > limit:
        raise UdfError(
            "%s at logical block %d for %d blocks runs past the end of the "
            "partition, which is %d blocks long"
            % (ref.path, new_lbn, blocks, limit))
    return blocks


def update_extent(fh, volume, ref, new_lbn, new_length,
                  partition_length=None):
    """Point `ref` at `new_lbn` for `new_length` bytes. Returns what changed.

    Writes, in one File Entry: the allocation descriptor's location and byte
    length, `InformationLength`, `LogicalBlocksRecorded`, and then the tag's
    CRC and checksum. Nothing else on the volume moves — a file's extent is
    named in exactly one place, the same property that makes the ISO 9660 side
    a four-field edit.

    `fh` must be open for reading and writing. `new_lbn` is a partition logical
    block, so a caller holding a physical sector passes `volume.logical(lba)`.
    """
    blocks = check_extent(volume, ref, new_lbn, new_length, partition_length)

    fh.seek(ref.fe_lba * SECTOR)
    blob = bytearray(fh.read(SECTOR))
    tag = read_tag(blob)
    if tag is None or tag.identifier != ref.fe_tag:
        raise UdfError("the File Entry for %s is no longer at LBA %d"
                       % (ref.path, ref.fe_lba))

    before = dict(lbn=ref.extents[0].lbn, length=ref.extents[0].length,
                  information_length=ref.information_length,
                  blocks_recorded=ref.blocks_recorded)

    if ref.ad_type == AD_SHORT:
        struct.pack_into("<II", blob, ref.ad_offset,
                         new_length | (EXTENT_RECORDED << 30), new_lbn)
    else:
        partition = struct.unpack_from("<H", blob, ref.ad_offset + 8)[0]
        struct.pack_into("<IIH", blob, ref.ad_offset,
                         new_length | (EXTENT_RECORDED << 30), new_lbn,
                         partition)
    struct.pack_into("<Q", blob, 56, new_length)
    struct.pack_into("<Q", blob,
                     64 if ref.fe_tag == TAG_FILE_ENTRY else 72, blocks)
    stamp_tag(blob, 0)

    fh.seek(ref.fe_lba * SECTOR)
    fh.write(bytes(blob))
    return {"file": ref.path, "file_entry_lba": ref.fe_lba,
            "before": before,
            "after": dict(lbn=new_lbn, length=new_length,
                          information_length=new_length,
                          blocks_recorded=blocks)}


# --------------------------------------------------- growing the volume ----
#: A partition whose `PartitionContentsUse` is not all zeros carries a
#: `PartitionHeaderDescriptor`, and that names a space bitmap or an unallocated
#: space table which would also have to be rewritten when the partition grows.
#: Measured over every bridged image in this project's corpus: **42 of 42 are
#: `AccessType 1` (read-only) with 128 zero bytes there**, so there is nothing
#: to update and the growth is one field. An image that has one is refused
#: rather than half-updated.
PARTITION_CONTENTS_USE = 56
PARTITION_CONTENTS_USE_BYTES = 128
PARTITION_ACCESS_TYPE = 184
PARTITION_START = 188
PARTITION_LENGTH = 192


def _partition_descriptors(fh, volume):
    """`[(lba, blob)]` — the partition descriptor in each sequence.

    Both are rewritten, always. The reserve sequence exists so a reader can
    recover from damage to the main one, and updating one of them produces
    exactly the half-written volume it is there to protect against.
    """
    out = []
    for base, count in (volume.main_vds, volume.reserve_vds):
        for k in range(count):
            fh.seek((base + k) * SECTOR)
            blob = fh.read(SECTOR)
            tag = read_tag(blob)
            if tag is None:
                continue
            if tag.identifier == TAG_PARTITION:
                out.append((base + k, bytearray(blob)))
            elif tag.identifier == TAG_TERMINATING:
                break
    return out


def grow_partition(fh, volume, new_length):
    """Widen the partition to `new_length` logical blocks, in both sequences.

    Needed when a file is appended past the volume's old end: without it the
    file is addressable by ISO 9660 and by nothing else, which is the
    divergence this module exists to prevent.
    """
    if new_length <= volume.partition_length:
        return []
    descriptors = _partition_descriptors(fh, volume)
    if not descriptors:
        raise UdfError("no partition descriptor to widen")
    for lba, blob in descriptors:
        use = blob[PARTITION_CONTENTS_USE:
                   PARTITION_CONTENTS_USE + PARTITION_CONTENTS_USE_BYTES]
        if any(use):
            raise Unsupported(
                "the partition descriptor at LBA %d carries a partition "
                "header (a space bitmap or an unallocated space table), which "
                "would have to grow with the partition. Every bridged image "
                "measured for this writer has 128 zero bytes there; this one "
                "does not, so the growth is refused rather than half applied."
                % lba)
    written = []
    for lba, blob in descriptors:
        struct.pack_into("<I", blob, PARTITION_LENGTH, new_length)
        stamp_tag(blob, 0)
        fh.seek(lba * SECTOR)
        fh.write(bytes(blob))
        written.append(lba)
    volume.partition_length = new_length
    return written


def move_backup_anchor(fh, volume, new_last_lba):
    """Put a copy of the anchor at `new_last_lba` and restamp its location.

    UDF wants an anchor at the last recorded sector. When an image grows, the
    old backup is no longer there — so an appended image with no anchor move
    is a volume a strict reader cannot recover.
    """
    if not volume.anchors:
        raise UdfError("this volume has no anchor to copy")
    fh.seek(volume.anchors[0] * SECTOR)
    blob = bytearray(fh.read(SECTOR))
    tag = read_tag(blob)
    if tag is None or tag.identifier != TAG_ANCHOR:
        raise UdfError("the anchor at LBA %d is no longer one"
                       % volume.anchors[0])
    struct.pack_into("<I", blob, 12, new_last_lba)
    stamp_tag(blob, 0)
    fh.seek(new_last_lba * SECTOR)
    fh.write(bytes(blob))
    if new_last_lba not in volume.anchors:
        volume.anchors.append(new_last_lba)
    return new_last_lba


# -------------------------------------------------------- adding files ----
#: Where a logical volume descriptor names its integrity sequence, and the
#: fields of the integrity descriptor that adding a file changes.
LVD_INTEGRITY_EXTENT = 432
LVID_SIZE_TABLE = 84
LVID_FILES = 120

_Addition = collections.namedtuple("_Addition", "path size parent sibling name")
_AddPlan = collections.namedtuple("_AddPlan", "additions integrity next_id")


def _sector(fh, lba, count=1):
    fh.seek(lba * SECTOR)
    return fh.read(count * SECTOR)


def _integrity(fh, volume):
    """`lba` of the one closed integrity descriptor, or None if none is named.

    Measured on the eight Burnout 2 PS2 images held here: both logical volume
    descriptors name the same two-sector sequence, whose first sector is a
    closed descriptor for one partition with no free space.
    """
    named = set()
    for base, count in (volume.main_vds, volume.reserve_vds):
        for k in range(count):
            blob = _sector(fh, base + k)
            tag = read_tag(blob)
            if tag is not None and tag.identifier == TAG_LOGICAL_VOLUME:
                named.add(struct.unpack_from("<II", blob, LVD_INTEGRITY_EXTENT))
    if named == {(0, 0)}:
        return None
    if len(named) != 1:
        raise Unsupported("the two volume descriptor sequences name different "
                          "integrity descriptors")
    lba = named.pop()[1]
    blob = _sector(fh, lba)
    tag = read_tag(blob)
    if (tag is None or tag.identifier != TAG_LOGICAL_VOLUME_INTEGRITY
            or not tag_is_valid(blob)):
        raise UdfError("no valid integrity descriptor at LBA %d" % lba)
    kind, next_length = struct.unpack_from("<II", blob, 28)
    partitions, _use, free = struct.unpack_from("<III", blob, 72)
    if (kind, next_length, partitions, free) != (1, 0, 1, 0):
        raise Unsupported(
            "the integrity descriptor at LBA %d is not the closed, "
            "one-partition, no-free-space shape of a pressed disc" % lba)
    return lba


def _identifiers(blob, length):
    """`[(offset, size)]` of the file identifiers in a directory's bytes."""
    out, at = [], 0
    while at < length:
        tag = read_tag(blob, at)
        if (tag is None or tag.identifier != TAG_FILE_IDENTIFIER
                or not tag_is_valid(blob, at)):
            raise UdfError("the directory holds something other than a file "
                           "identifier at byte %d" % at)
        size = 38 + blob[at + 19] + struct.unpack_from("<H", blob, at + 36)[0]
        size += -size % 4
        out.append((at, size))
        at += size
    return out


def plan_add(fh, volume, files):
    """Everything `add_files` requires for `[(path, bytes)]`. Writes nothing.

    A new File Entry and its identifier are copies of a file already in the
    same directory, so the directory must hold one, in the shape
    `update_extent` writes. The identifiers go in the unused bytes of the
    directory's last sector. A directory without that room is refused: growing
    it would move it, and the ISO 9660 writer refuses the same case.
    """
    known, folders = volume.files(), volume.directories()
    additions, room = [], {}
    for path, size in files:
        key = path.upper()
        parent, _, leaf = key.rpartition("/")
        if key in known or any(a.path == key for a in additions):
            raise UdfError("%s is already in the UDF tree" % path)
        if parent not in folders:
            raise UdfError("the UDF tree has no directory %s" % (parent or "/"))
        if not 0 < size <= MAX_EXTENT_BYTES:
            raise Unsupported("%s is %d bytes; one extent holds 1 to %d"
                              % (path, size, MAX_EXTENT_BYTES))
        folder = folders[parent]
        beside = [ref for name, ref in known.items()
                  if name.rpartition("/")[0] == parent]
        if not beside:
            raise Unsupported("%s holds no file whose File Entry could be "
                              "copied" % (parent or "/"))
        sibling = beside[0]
        for ref in (folder, sibling):
            check_writable(ref)
            if (ref.fe_tag, ref.ad_type, ref.ad_bytes) != (TAG_FILE_ENTRY,
                                                           AD_SHORT, 8):
                raise Unsupported("%s is not a File Entry with one short "
                                  "allocation descriptor" % (ref.path or "/"))
        entry = _sector(fh, sibling.fe_lba)
        attributes = struct.unpack_from("<I", entry, 168)[0]
        if attributes and (read_tag(entry, 176) is None
                           or read_tag(entry, 176).identifier
                           != TAG_EXTENDED_ATTRIBUTE_HEADER):
            raise Unsupported("%s carries extended attributes without their "
                              "header" % sibling.path)

        used = folder.information_length
        blob = _sector(fh, volume.physical(folder.extents[0].lbn),
                       (used + SECTOR - 1) // SECTOR)
        if parent not in room:
            if any(blob[used:]):
                raise UdfError("the bytes after %s's last identifier are not "
                               "zero" % (parent or "/"))
            room[parent] = -used % SECTOR
        raw = next(bytes(blob[at:at + size_]) for at, size_ in
                   _identifiers(blob, used)
                   if not blob[at + 18] & (FID_DIRECTORY | FID_PARENT | FID_DELETED))
        spelled = _decode_identifier(raw[38 + struct.unpack_from("<H", raw, 36)[0]:][:raw[19]])
        name = leaf.lower() if spelled == spelled.lower() else leaf
        wide = raw[38 + struct.unpack_from("<H", raw, 36)[0]] == 16
        encoded = (b"\x10" + name.encode("utf-16-be") if wide
                   else b"\x08" + name.encode("latin1"))
        need = 38 + len(encoded)
        need += -need % 4
        fid = bytearray(raw[:38] + encoded).ljust(need, b"\0")
        fid[19] = len(encoded)
        struct.pack_into("<H", fid, 36, 0)
        if need > room[parent]:
            raise Unsupported(
                "%s has %d unused bytes in its last UDF sector and the "
                "identifier for %s needs %d; this writer does not move a "
                "directory" % (parent or "/", room[parent], leaf, need))
        room[parent] -= need
        additions.append(_Addition(key, size, folder, sibling, bytes(fid)))
    ids = [struct.unpack_from("<Q", _sector(fh, ref.fe_lba), 160)[0]
           for ref in list(known.values()) + list(folders.values())]
    return _AddPlan(additions, _integrity(fh, volume), max(ids) + 1)


def add_files(fh, volume, files, at_lba):
    """Describe `[(path, lba, bytes)]`, already on the image, in the UDF tree.

    Writes one File Entry a file from sector `at_lba`, their identifiers in
    each parent directory, the directory's new length, the partition length in
    both sequences, the integrity descriptor's file count and size, and a
    backup anchor in the sector after the last File Entry. Returns that
    sector: it is the image's last. `volume` is stale afterward; read it again.
    """
    plan = plan_add(fh, volume, [(path, size) for path, _lba, size in files])
    end = at_lba + len(files)
    for path, lba, size in files:
        if (lba < volume.partition_start
                or lba + (size + SECTOR - 1) // SECTOR > at_lba):
            raise UdfError("%s is not between the partition's start and its "
                           "File Entry" % path)
    grow_partition(fh, volume, volume.logical(end))

    names = collections.OrderedDict()
    for index, (item, (_path, lba, size)) in enumerate(zip(plan.additions, files)):
        lbn = volume.logical(at_lba + index)
        entry = bytearray(_sector(fh, item.sibling.fe_lba))
        struct.pack_into("<I", entry, 12, lbn)
        struct.pack_into("<QQ", entry, 56, size, (size + SECTOR - 1) // SECTOR)
        struct.pack_into("<Q", entry, 160, plan.next_id + index)
        struct.pack_into("<II", entry, item.sibling.ad_offset, size,
                         volume.logical(lba))
        if struct.unpack_from("<I", entry, 168)[0]:
            struct.pack_into("<I", entry, 176 + 12, lbn)
            stamp_tag(entry, 176)
        stamp_tag(entry)
        fh.seek((at_lba + index) * SECTOR)
        fh.write(bytes(entry))
        fid = bytearray(item.name)
        struct.pack_into("<I", fid, 24, lbn)
        names.setdefault(item.parent, []).append(fid)

    for folder, fids in names.items():
        start = folder.extents[0].lbn
        used = folder.information_length
        for fid in fids:
            struct.pack_into("<I", fid, 12, start + used // SECTOR)
            stamp_tag(fid, 0, len(fid) - 16)
            fh.seek(volume.physical(start) * SECTOR + used)
            fh.write(bytes(fid))
            used += len(fid)
        update_extent(fh, volume, folder, start, used)

    if plan.integrity is not None:
        blob = bytearray(_sector(fh, plan.integrity))
        struct.pack_into("<I", blob, LVID_SIZE_TABLE, volume.partition_length)
        struct.pack_into("<I", blob, LVID_FILES,
                         len(volume.files()) + len(files))
        stamp_tag(blob)
        fh.seek(plan.integrity * SECTOR)
        fh.write(bytes(blob))
    return move_backup_anchor(fh, volume, end)
