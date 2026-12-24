"""
srcsdk.codecs.rwaudio — semantic decoding of RenderWare Audio wave banks.

The second semantic decoder, and the first one whose layout was recovered from
the game itself rather than from any reference implementation. RenderWare Audio
is vendor 8; it appears in no public RenderWare documentation and in no
clean-room reimplementation. Every field below was read out of the August 5 2002
PS2 prototype, which is a full CodeWarrior debug build:

    _rwaWaveDictStreamRead  @0x273400   the bank reader
    _rwaWaveStreamRead      @0x269F80   the per-wave reader
    _rwaWaveCreateFromPack  @0x269B70   the wave record reader
    _rwaWaveFormatSerialize @0x273CE0   the format record, both directions
    _rwaWaveFormatGetSize   @0x273E00   its serialized size, exactly
    _rwaGwaveFormats        @0x2BB8B0-  the eight data-type UUIDs, by name
    _rwaGblockAlign         set to 16 by RwaCoreOpen@0x2698C4

Shape, from those functions:

    0x0809  bank
      0x080A  dictionary record   (uuid flag, name flag, flags, then the blobs)
      0x080C  contents            u32 waveCount, then waveCount x 0x0802
        0x0802  wave
          0x0803  wave record     (formats, name, uuids)
          0x0804  sample data     raw bytes, uploaded to the sound RAM in blocks

Two things about this format are worth stating plainly, because they are the
kind of detail that silently breaks a decoder written from a guess:

  * **The records are a memory image.** They are moved by `RwStreamRead`, which
    copies bytes without byte-swapping, so their scalars are in the *authoring
    host's* endianness — big-endian in the GameCube banks. The chunk headers
    around them are little-endian everywhere, because those go through the
    RenderWare stream API, which does swap. This module sniffs the record
    endianness and reports which it used; it never assumes from the platform.
    (One GameCube bank, Racecars/usmus/usmuse.rws, is little-endian: a bank
    built on the Xbox side and shipped in the GameCube build.)

  * **Pointer fields survive into the file as presence flags.** `RwaWaveFormat`
    has `RwaUUID *dataType` and `void *miscData`; what the file stores is the
    dead pointer value, and the loader treats non-zero as "the blob follows".
    Modeled here as flags, which is what they are, with the stale addresses
    kept in the fields view rather than hidden.

Read-only by construction, like `rwgeometry`: no `build()`. Editing a `.rws`
goes through `rwstream`, which preserves every byte it does not model, so a
decode error here can never corrupt a file. Correctness is self-checked by exact
consumption at three levels — the dictionary record, every wave record, and the
tiling of the contents chunk — which is what a wrong field order cannot survive.

Stdlib-only.
"""
import array
import collections
import struct
import sys

from ..bin import rwchunk
from ..core import outline, provenance, decodecontrol
from ..core.outline import OutlineNode
from ..model.audio import Waveform, interleaved
from ..validate.framework import Checker
from . import xadpcm

# ------------------------------------------------------------------ ids ------
ID_WAVE = rwchunk.ID_RWA_WAVE            # 0x0802  per-wave container
ID_WAVERECORD = rwchunk.ID_RWA_WAVERECORD  # 0x0803  wave descriptor
ID_SAMPLEDATA = rwchunk.ID_RWA_SAMPLEDATA  # 0x0804  raw sample bytes
ID_BANK = rwchunk.ID_RWA_WAVEBANK        # 0x0809
ID_DICT = rwchunk.ID_RWA_WAVEDICT        # 0x080A
ID_CONTENTS = rwchunk.ID_RWA_CONTENTS    # 0x080C

# _rwaGblockAlign, set to 16 by RwaCoreOpen. Names inside a wave record are
# NUL-terminated and then padded up to this.
NAME_ALIGN = 16

# RwaWaveDict is 36 bytes (DWARF); only its first 12 (the RwaUniqueID) survive
# the trip through the file — the rest is list linkage the loader overwrites.
DICT_RECORD_SIZE = 36
FORMAT_RECORD_SIZE = 28     # _rwaWaveFormatGetSize's base, before the blobs

# The eight data-type UUIDs, read from the pointer table _rwaGwaveFormats and
# named by the symbols it points at. This is the whole cross-platform codec set.
DATA_TYPES = {
    "d9ea9798bbbc447b96b2654759102e16": "VAG",       # PS2 SPU2 ADPCM
    "d01bd21735874eedb9d9b8e86ea9b995": "PCM",
    "da1e43822c994c61ad997f364b211537": "FLOAT",
    "f86215b031d54c29bd37cdbf9bd10c53": "GCNADPCM",  # GameCube DSP ADPCM
    "632fa22b11dd458faa27a5c346e9790e": "XADPCM",    # Xbox ADPCM
    "a30db39058a943c4b9d255d84d3ae754": "AC3",
    "3f1d8147b7c441e6a69b3cc0025b33c7": "WMA",
    "bacfb36e529d4692bf53324256b0734f": "MP3",
}
# Wave-implementation ids, from the same build. A file names the implementation
# it was built for; the loader substitutes the target's own at load time.
WAVE_DEFS = {
    "ca5e5be6b36647398fa5f3c8bbd5e529": "NULLWAVE",
    "3a673c83c5e64eaeb01863bb6788aeed": "SPU2WAVE",
}
KNOWN_UUIDS = dict(DATA_TYPES)
KNOWN_UUIDS.update(WAVE_DEFS)

# Bits of the wave record's leading flag word, from _rwaWaveCreateFromPack.
PACK_UUID = 0x1
PACK_NAME = 0x2
PACK_WAVEDEF = 0x4
PACK_OBJDEF = 0x8
PACK_FLAG_NAMES = collections.OrderedDict([
    (PACK_UUID, "UUID"), (PACK_NAME, "NAME"),
    (PACK_WAVEDEF, "WAVEDEF"), (PACK_OBJDEF, "OBJDEF"),
])

# _rwaVAGDecodeCoeff @0x2BB8B0: five valid {i32 f0, i32 f1} entries in 16.16
# fixed point (the table's tail is adjacent data the decoder never indexes,
# because a legal predictor index is 0–4). Verified against the executable by
# srcsdk/tests/test_rwaudio.py when the Aug 5 build is present.
VAG_COEFF = ((0, 0), (61440, 0), (117760, -53248), (100352, -56320),
             (124928, -61440))
VAG_BLOCK = 16              # bytes in; 28 samples out


def _vag_steps(shift):
    """What each data byte adds, at one shift: its low nibble, then its high."""
    up = 28 - shift
    step = [(n - 16 if n > 7 else n) << up for n in range(16)]
    return tuple((step[b & 15], step[b >> 4]) for b in range(256))


_VAG_STEPS = tuple(_vag_steps(shift) for shift in range(16))
VAG_SAMPLES = 28


class RwaDecodeError(Exception):
    """The bank did not decode cleanly. The message says where it stopped."""


# ---------------------------------------------------------------- helpers ----
def _uuid_key(blob, off, endian):
    """RwaUUID is {u32 time_low; u16 time_mid; u16 time_hi; u8 node[8]} — the
    three scalars follow the record's endianness, the node is raw bytes."""
    if off + 16 > len(blob):
        raise RwaDecodeError("UUID at %d runs past the record" % off)
    tl, tm, th = struct.unpack_from(endian + "IHH", blob, off)
    return "%08x%04x%04x%s" % (tl, tm, th, blob[off + 8:off + 16].hex())


def uuid_text(key):
    """Canonical 8-4-4-4-12 rendering of a UUID key."""
    return "%s-%s-%s-%s-%s" % (key[0:8], key[8:12], key[12:16],
                               key[16:20], key[20:32])


def _cstring(blob, off):
    end = blob.find(b"\0", off)
    if end < 0:
        raise RwaDecodeError("unterminated name at %d" % off)
    return blob[off:end].decode("latin1"), end - off


def _pad(n, align=NAME_ALIGN):
    return (n + align - 1) & ~(align - 1)


def _bytes(n):
    if n >= 1 << 20:
        return "%.1f MB" % (n / float(1 << 20))
    if n >= 1 << 10:
        return "%.1f KB" % (n / float(1 << 10))
    return "%d B" % n


# ------------------------------------------------------------------ model ----
class WaveFormat(object):
    """One serialized RwaWaveFormat. `size` is what it occupied in the file."""

    __slots__ = ("sample_rate", "data_type", "data_type_uuid", "length",
                 "bit_depth", "channels", "misc_size", "flags",
                 "data_type_ptr", "misc_ptr", "size")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def known(self):
        return self.data_type is not None

    def summary(self):
        return "%s %d Hz, %d-bit, %d ch" % (
            self.data_type or "unknown codec", self.sample_rate or 0,
            self.bit_depth or 0, self.channels or 0)

    def fields(self):
        f = collections.OrderedDict()
        f["sample rate"] = "%d Hz" % (self.sample_rate or 0)
        f["codec"] = self.data_type or (
            "unknown (%s)" % uuid_text(self.data_type_uuid)
            if self.data_type_uuid else "none")
        f["bit depth"] = self.bit_depth
        f["channels"] = self.channels
        f["data length"] = "%d B" % (self.length or 0)
        f["format flags"] = "0x%02X" % (self.flags or 0)
        if self.misc_size:
            f["misc data"] = "%d B" % self.misc_size
        f["dataType pointer (stale)"] = "0x%08X" % (self.data_type_ptr or 0)
        f["record size"] = "%d B" % self.size
        return f

    def __repr__(self):
        return "WaveFormat(%s)" % self.summary()


class Wave(object):
    """One sound: its two format records, its identity, and its sample bytes."""

    __slots__ = ("name", "uuid", "source", "target", "is_3d", "wave_def",
                 "obj_def", "pack_flags", "data", "offset", "size",
                 "record_offset", "record_size", "data_offset", "endian",
                 "missing")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def label(self):
        return self.name or "wave@0x%X" % (self.offset or 0)

    def decode(self):
        """Sample bytes → Waveform, or None when the codec is not implemented.

        Returning None rather than raising is deliberate: a bank of Xbox ADPCM
        must still open, list and export its metadata. The Explorer says which
        codec it cannot draw instead of refusing the file.
        """
        return decode_samples(self)

    def summary(self):
        return "%s, %d B" % (self.source.summary() if self.source else "?",
                             len(self.data or b""))

    def __repr__(self):
        return "Wave(%s, %s)" % (self.label, self.summary())


class WaveBank(object):
    """A whole 0x0809 bank: the dictionary record plus its waves."""

    __slots__ = ("name", "uuid", "flags", "waves", "endian", "offset", "size",
                 "dict_offset", "dict_size", "contents_offset",
                 "declared_count", "unmodelled_bytes")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))
        self.waves = list(kw.get("waves") or ())

    @property
    def endian_name(self):
        return "big" if self.endian == ">" else "little"

    def total_sample_bytes(self):
        return sum(len(w.data or b"") for w in self.waves)

    def codec_histogram(self):
        return collections.Counter(
            (w.source.data_type if w.source and w.source.known else "unknown")
            for w in self.waves)

    def find(self, name):
        for w in self.waves:
            if w.name == name:
                return w
        return None

    def __repr__(self):
        return "WaveBank(%r, %d waves, %s-endian records)" % (
            self.name, len(self.waves), self.endian_name)


# ------------------------------------------------------------------ decode ---
def is_bank(chunk):
    return chunk is not None and chunk.type_id == ID_BANK and chunk.is_container


def sniff_endian(bank_chunk):
    """Endianness of the records inside a bank.

    Decisive rather than heuristic: the contents chunk states a wave count, and
    the same payload tiles into exactly that many 0x0802 chunks (whose headers
    are little-endian regardless). Only one interpretation of the count word can
    agree with the tiling.
    """
    contents = bank_chunk.child(ID_CONTENTS)
    if contents is None or contents.is_container:
        raise RwaDecodeError("bank has no 0x080C contents leaf")
    body = contents.leaf_bytes()
    if len(body) < 4:
        raise RwaDecodeError("contents chunk is %d bytes" % len(body))
    n, off = 0, 4
    while off + rwchunk.HEADER_SIZE <= len(body):
        t, sz, _ = struct.unpack_from("<III", body, off)
        if t != ID_WAVE or off + rwchunk.HEADER_SIZE + sz > len(body):
            break
        n += 1
        off += rwchunk.HEADER_SIZE + sz
    counts = [(struct.unpack_from(endian + "I", body, 0)[0], endian)
              for endian in ("<", ">")]
    for count, endian in counts:
        if count == n:
            return endian, n
    if contents.missing and n <= min(counts)[0]:
        # A cut file has fewer waves than it counts. The count read the wrong
        # way round is in the millions.
        return min(counts)[1], n
    raise RwaDecodeError(
        "declared wave count matches neither endianness (%d chunks tile the "
        "contents chunk)" % n)


def _decode_format(blob, off, endian):
    """A serialized RwaWaveFormat at `off` → (WaveFormat, next offset).

    Mirrors _rwaWaveFormatSerialize's read path exactly, including the detail
    that an unrecognised data-type UUID leaves the cursor *unadvanced* — the
    game resolves the UUID against its own table and only skips the 16 bytes
    when it matched, so a decoder that always skipped would disagree with the
    loader on the very files where it matters.
    """
    if off + FORMAT_RECORD_SIZE > len(blob):
        raise RwaDecodeError("format record at %d runs past the record" % off)
    rate, dt_ptr, length = struct.unpack_from(endian + "III", blob, off)
    bit_depth = blob[off + 12]
    channels = blob[off + 13]
    misc_ptr, misc_size = struct.unpack_from(endian + "II", blob, off + 16)
    flags = blob[off + 24]
    start = off
    off += FORMAT_RECORD_SIZE

    key = name = None
    if dt_ptr:
        key = _uuid_key(blob, off, endian)
        name = DATA_TYPES.get(key)
        if name is not None:
            off += 16
    if misc_ptr:
        if off + misc_size > len(blob):
            raise RwaDecodeError("misc data at %d claims %d bytes"
                                 % (off, misc_size))
        off += misc_size
    return WaveFormat(sample_rate=rate, data_type=name, data_type_uuid=key,
                      length=length, bit_depth=bit_depth, channels=channels,
                      misc_size=misc_size, flags=flags, data_type_ptr=dt_ptr,
                      misc_ptr=misc_ptr, size=off - start), off


def decode_wave_record(blob, endian):
    """A 0x0803 payload → the fields of one wave. Consumption must be exact."""
    if len(blob) < 4:
        raise RwaDecodeError("wave record is %d bytes" % len(blob))
    pack_flags = struct.unpack_from(endian + "I", blob, 0)[0]
    source, off = _decode_format(blob, 4, endian)
    target, off = _decode_format(blob, off, endian)
    if off + 4 > len(blob):
        raise RwaDecodeError("wave record ends before its 3D flag")
    is_3d = struct.unpack_from(endian + "I", blob, off)[0]
    off += 4

    uuid = name = wave_def = obj_def = None
    if pack_flags & PACK_UUID:
        uuid = _uuid_key(blob, off, endian)
        off += 16
    if pack_flags & PACK_NAME:
        name, n = _cstring(blob, off)
        off += _pad(n + 1)
    if pack_flags & PACK_WAVEDEF:
        wave_def = _uuid_key(blob, off, endian)
        off += 16
    if pack_flags & PACK_OBJDEF:
        obj_def = _uuid_key(blob, off, endian)
        off += 16

    if off != len(blob):
        raise RwaDecodeError(
            "wave record not consumed exactly: %d of %d bytes left over"
            % (len(blob) - off, len(blob)))
    return dict(pack_flags=pack_flags, source=source, target=target,
                is_3d=bool(is_3d), uuid=uuid, name=name, wave_def=wave_def,
                obj_def=obj_def)


def decode_dict_record(blob, endian):
    """A 0x080A payload → (name, uuid, flags, bytes consumed)."""
    if len(blob) < DICT_RECORD_SIZE:
        raise RwaDecodeError("dictionary record is %d bytes, need %d"
                             % (len(blob), DICT_RECORD_SIZE))
    uuid_ptr, name_ptr, flags = struct.unpack_from(endian + "III", blob, 0)
    off = DICT_RECORD_SIZE
    uuid = name = None
    if uuid_ptr:
        uuid = _uuid_key(blob, off, endian)
        off += 16
    if name_ptr:
        name, n = _cstring(blob, off)
        off += _pad(n + 1)
    return name, uuid, flags, off


def decode_bank(bank_chunk):
    """A 0x0809 chunk → WaveBank. Raises RwaDecodeError on any inexact read."""
    if not is_bank(bank_chunk):
        raise RwaDecodeError("not a wave bank chunk")
    dict_chunk = bank_chunk.child(ID_DICT)
    contents = bank_chunk.child(ID_CONTENTS)
    if dict_chunk is None or dict_chunk.is_container:
        raise RwaDecodeError("bank has no 0x080A dictionary leaf")
    if contents is None or contents.is_container:
        raise RwaDecodeError("bank has no 0x080C contents leaf")

    endian, tiled = sniff_endian(bank_chunk)
    drec = dict_chunk.leaf_bytes()
    name, uuid, flags, used = decode_dict_record(drec, endian)

    body = contents.leaf_bytes()
    base = contents.offset + rwchunk.HEADER_SIZE     # absolute, for hex sync
    declared = struct.unpack_from(endian + "I", body, 0)[0]

    waves = []
    off = 4
    for i in range(declared):
        if off + rwchunk.HEADER_SIZE > len(body):
            if contents.missing:
                break                       # the file is cut before this one
            raise RwaDecodeError("wave %d starts past the contents chunk" % i)
        t, sz, _ = struct.unpack_from("<III", body, off)
        if t != ID_WAVE:
            raise RwaDecodeError("wave %d: expected 0x0802, found 0x%04X"
                                 % (i, t))
        off += rwchunk.HEADER_SIZE
        if off + sz > len(body):
            if contents.missing and off + sz <= len(body) + contents.missing:
                try:
                    waves.append(_decode_one_wave(body, off, sz, base, endian,
                                                  i, cut=True))
                except (RwaDecodeError, struct.error):
                    pass                    # cut before its first sample
                break
            raise RwaDecodeError("wave %d claims %d bytes, %d remain"
                                 % (i, sz, len(body) - off))
        waves.append(_decode_one_wave(body, off, sz, base, endian, i))
        off += sz

    if off != len(body) and not contents.missing:
        raise RwaDecodeError(
            "contents chunk not consumed exactly: %d of %d bytes left over"
            % (len(body) - off, len(body)))

    return WaveBank(
        name=name, uuid=uuid, flags=flags, waves=waves, endian=endian,
        offset=bank_chunk.offset, size=bank_chunk.total_size,
        dict_offset=dict_chunk.offset, dict_size=dict_chunk.total_size,
        contents_offset=contents.offset, declared_count=declared,
        unmodelled_bytes=len(drec) - used)


def _decode_one_wave(body, off, size, base, endian, index, cut=False):
    """One 0x0802 payload → Wave. `base` maps `body` back to file offsets.
    Of a `cut` one, the samples that are there; `missing` counts the rest."""
    end = off + size
    cur = off
    t, sz, _ = struct.unpack_from("<III", body, cur)
    if t != ID_WAVERECORD:
        raise RwaDecodeError("wave %d: expected 0x0803, found 0x%04X"
                             % (index, t))
    cur += rwchunk.HEADER_SIZE
    rec_off, rec_size = cur, sz
    fields = decode_wave_record(bytes(body[cur:cur + sz]), endian)
    cur += sz

    if cur + rwchunk.HEADER_SIZE > end:
        raise RwaDecodeError("wave %d has no 0x0804 sample chunk" % index)
    t, sz, _ = struct.unpack_from("<III", body, cur)
    if t != ID_SAMPLEDATA:
        raise RwaDecodeError("wave %d: expected 0x0804, found 0x%04X"
                             % (index, t))
    cur += rwchunk.HEADER_SIZE
    data_off = cur
    data = bytes(body[cur:cur + sz])
    cur += sz
    if cur != end:
        raise RwaDecodeError("wave %d: %d bytes left inside its 0x0802 chunk"
                             % (index, end - cur))

    if cut and not data:
        raise RwaDecodeError("wave %d is cut before its samples" % index)
    return Wave(data=data, missing=sz - len(data),
                offset=base + off - rwchunk.HEADER_SIZE,
                size=size + rwchunk.HEADER_SIZE, endian=endian,
                record_offset=base + rec_off, record_size=rec_size,
                data_offset=base + data_off, **fields)


#: The streamed-music root and its two children. Named here because `rwchunk`
#: already names them and a second table would be a second owner.
ID_MUSICBANK = rwchunk.ID_RWA_MUSICBANK     # 0x080D
ID_MUSICDICT = rwchunk.ID_RWA_MUSICDICT     # 0x080E
ID_MUSICSTREAM = 0x080F                     # the payload; unnamed by RenderWare


#: A UUID appears in a file in one of two byte orders and **the SDK's table
#: holds only one of them**, which is why a first sweep of every music bank in
#: the corpus reported *"no known codec"* on 1,068 of 1,132 files. RenderWare
#: writes an `RwaUUID` as a Microsoft GUID — the first three fields are
#: little-endian on a little-endian host and big-endian on a big-endian one --
#: so PS2 and Xbox store `d9ea9798-bbbc-...` as `9897ead9 bcbb ...` while
#: GameCube stores it straight. Matching one order finds GameCube and misses
#: the other two platforms entirely.
def _uuid_orders(hexstr):
    raw = bytes.fromhex(hexstr)
    return (raw, raw[3::-1] + raw[5:3:-1] + raw[7:5:-1] + raw[8:])


#: `{bytes: (name, order)}` over both orders of every known UUID.
UUID_BYTES = {}
for _h, _name in KNOWN_UUIDS.items():
    for _order, _b in zip(("straight", "guid-le"), _uuid_orders(_h)):
        UUID_BYTES.setdefault(_b, (_name, _order))


#: Where a music bank's samples begin, measured: the `0x080E` dictionary is
#: sized so that the `0x080F` payload starts exactly on the 2,048-byte sector
#: the dictionary's own `+0x30` declares. 1,132 of 1,132 files.
MUSIC_SECTOR = 0x800

#: *Superseded 2026-10-11 (XAD-S006): this paragraph describes the constant
#: as it was used before the rate field was located; see the last paragraph.*
#:
#: The rate the dictionary carries most often (886 of 1,132 readings). **Used
#: only for playback, and labeled as an assumption wherever it is shown** --
#: the field is inside a variable-length record whose start is not solved, so
#: it reads at `+0x0F8` on 65% of files and elsewhere on the rest. *A plausible
#: mapping is not a measured one*, so this is not stored as the wave's rate.
#:
#: **No decode reads it since 2026-10-11:** the rate is each substream's
#: `RwaWaveFormat.sampleRate` (lane xadpcm, XAD-S006), and VAG and PCM now
#: decode at it as XADPCM does; 82 of the 2,679 held VAG/PCM banks state a
#: rate other than 32,000 Hz. Kept for the listing of a bank whose stream
#: format did not walk, which no held bank is.
MUSIC_ASSUMED_RATE = 32000


class MusicBank(object):
    """A `0x080D` streamed music bank — **described, not decoded**.

    *Superseded (2026-10-11/12): the heading above is the class's first state
    and is kept as written. Every held music bank's codec now decodes: 3,067
    of 3,068 play, and the one that does not is a truncated XADPCM copy. See
    the dated paragraphs below and `decode()`.*

    **This class exists so the Explorer can stop saying nothing.** A music
    bank opens, its chunk tree walks, and `banks_in()` finds no wave bank in
    it — so the Audio tab was grayed out with no explanation at all, on the
    format that is **98.43% of every `.rws` byte in this corpus**. Silence is
    a worse answer than a limitation, and it is the one thing the diagnosis
    vocabulary was written to prevent.

    What is measured, corpus-wide over 1,766 `.rws` (634 wave banks, 1,132
    music banks):

    * the layout is `0x080D -> {0x080E dictionary, 0x080F payload}` on
      **1,131 of 1,132** — the exception is one truncated file, below;
    * the dictionary is **2,012 bytes on 1,048 files, 4,060 on 79, 8,156 on
      4**, and all three are `2**n - 36`, so it is a 36-byte header over a
      2/4/8 KiB table. An earlier note recorded it as *"2,012 bytes and
      constant across every file"*; that is right for the common case and
      too strong as stated — **state the denominator**;
    * Burnout 2 PS2 ships **0** of them (309 wave banks, 0 music banks): its
      music is `.ivs`. Xbox 174, GameCube 64. The 624 PS2 music banks in the
      corpus are Burnout 3, Revenge and Dominator.

    So this is **implementation, not archaeology**: the container is read, the
    dictionary is a fixed-size record nobody has typed, and the payload codec
    is named by the wave dictionary idiom `decode_dict_record` already reads.

    **The dictionary is typed now** (2026-10-11): it is an `RwaStreamFormat`
    memory image, walked by `xadpcm.read_stream_format` and self-checked to
    the byte on 3,068 of 3,068 held music banks. It says the payload
    is fixed-size packets, each holding a slice of every substream, and it
    carries each substream's rate and channel count as fields. XADPCM decodes
    through it; VAG and PCM still take the continuous read below.

    **VAG and PCM decode through it too** (2026-10-11, lane musicfields): the
    "continuous read" of the sentence above read stereo music as mono at an
    assumed 32,000 Hz, and two-substream banks as one stream. Every codec now
    takes the same path: one substream, gathered out of the packets, split
    into its channels at `channelInterleaveSize`, at its own field rate. The
    counts this was measured on are in `decode()`.

    **GCNADPCM too** (2026-10-12, lane gcnadpcm): the Burnout 2 GameCube
    music, GameCube DSP ADPCM by `decode_gcnadpcm`, through the same path;
    each substream's coefficients and initial history are its own
    `RwaWaveFormat` misc data (`gcn_header`). See `decode()`.
    """

    __slots__ = ("chunk", "dict_size", "payload_size", "truncated",
                 "codec", "uuid_order", "stream_name", "payload",
                 "stream_format", "format_error", "decode_error")

    def __init__(self, chunk, dict_size=0, payload_size=0, truncated=False,
                 codec="", uuid_order="", stream_name="", payload=b"",
                 stream_format=None, format_error=""):
        self.chunk = chunk
        self.dict_size = dict_size
        self.payload_size = payload_size
        self.truncated = truncated
        #: The codec the dictionary names, e.g. `"VAG"`. `""` if none matched.
        self.codec = codec
        self.uuid_order = uuid_order
        #: The stream's own name, from `+0x50`. Matches the filename on 884
        #: of 1,132 files, so it is worth showing rather than deriving.
        self.stream_name = stream_name
        self.payload = payload
        #: The walked `0x080E` record (`xadpcm.StreamFormat`), or None with
        #: `format_error` saying why the walk was refused.
        self.stream_format = stream_format
        self.format_error = format_error
        self.decode_error = ""

    #: The codecs `decode()` reads through the walked stream format.
    #: GCNADPCM since 2026-10-12 (lane gcnadpcm): the 128 Burnout 2
    #: GameCube music banks, the last held music banks that did not play.
    FIELD_CODECS = ("VAG", "PCM", "XADPCM", "GCNADPCM")

    @property
    def measured_rate(self):
        """Substream 0's sample rate as its own `RwaWaveFormat` states it, for
        the codecs whose decode reads it (VAG, PCM, XADPCM, GCNADPCM); None
        otherwise."""
        if self.codec in self.FIELD_CODECS and self.stream_format is not None:
            return self.stream_format.substreams[0].wave.sample_rate
        return None

    @property
    def substream_count(self):
        return len(self.stream_format.substreams) if self.stream_format else 0

    @property
    def label(self):
        return "streamed music bank"

    @property
    def decodable(self):
        """Can `decode()` produce a waveform for this bank's codec? A bank
        that is `truncated` plays up to where its file ends (until 2026-12-23
        it did not play at all)."""
        return (self.codec in self.FIELD_CODECS
                and self.stream_format is not None)

    def decode(self, rate=None, channels=None, substream=0, segment=None):
        """The payload as a `Waveform`, or `None` with `reason()` saying why.

        **The container was the blocker, never the codec.** Every music bank
        in the corpus names a codec the SDK already has a name for — PS2 621
        VAG and 3 PCM, Xbox 279 PCM and 165 XADPCM, GameCube 64 GCNADPCM,
        1,132 of 1,132 — and `decode_vag` and `decode_pcm16` have been able
        to read two of those for as long as they have existed. What nobody had
        done was locate the samples.

        Four independent checks settle that the PS2 payload is one continuous
        VAG stream beginning at the sector boundary, not an interleaved set:
        block-flag validity **1.000**; no discontinuity at the 2,048-byte
        seams (ratio 1.01); continuous decoding beats de-interleaving at both
        16- and 2,048-byte granularity; and its mean sample delta matches a
        known-good `0x0809` wave from the same build.

        **XADPCM is not one continuous stream** and is decoded through the
        walked stream format instead: `substream` picks one of the bank's 1, 2,
        3 or 6 (Burnout 2) substreams, gathered out of every packet; its rate
        and channel count are its own `RwaWaveFormat` fields (48,000 Hz stereo
        on Burnout 2, 32,000 Hz on the Burnout 3 prototype), so `rate` and
        `channels` are only overrides. `segment` picks one segment (a track,
        on the Burnout 3 demo's 30-segment DJ playlist); None plays them all
        in order.

        **Superseded for VAG and PCM (2026-10-11, lane musicfields).** The four
        checks above tested 16- and 2,048-byte boundaries; the stream format
        states 4,096-byte VAG channel units (8,192 on mono Revenge and
        Dominator banks) inside 16,384-byte packets that hold two substreams
        on 1,815 of the 2,679 held VAG/PCM banks. Read continuously, the
        decoded VAG jumps 1.53x the normal step at every 4,096-byte boundary,
        stereo PCM read as mono has 2.3x the normal step, and Burnout 3 Xbox
        PCM jumps 2.56x entering substream 1 (lane xadpcm, XAD-S007). Over
        all 2,679 held VAG/PCM banks (lane musicfields, verify-fields): the
        step into each 4,096-byte unit is 1.26-1.33x the mean step read
        continuously and 0.985-0.997x read by the fields (per-bank medians,
        by title); stereo PCM read as mono steps 2.2-5.1x its first
        substream's channels and puts 14-26% of its power in the top tenth of
        the band, against 0.2% by the fields. VAG and
        PCM now take the XADPCM path: `substream` and `segment` as above, the
        channels split by `xadpcm.channel_bytes` at the substream's
        `channelInterleaveSize`, each channel decoded on its own (VAG state
        carried across that channel's units, reset per segment), PCM samples
        in the record's byte order, at the field rate. `channels` is accepted
        for compatibility and ignored, as it always was for XADPCM.

        **GCNADPCM (2026-10-12, lane gcnadpcm).** The 128 Burnout 2 GameCube
        music banks (64 NTSC-U, 64 PAL, byte-identical in pairs) take the same
        path: 4,096-byte channel units, each channel one continuous DSP ADPCM
        stream (`decode_gcnadpcm`), the coefficients and initial history from
        the substream's 96-byte misc data (`gcn_header`), segment 0 cut at
        the header's sample count. Measured over all 336 channels: the step
        into each frame is 0.99-1.01x the mean step and into each unit
        0.82-1.18x (median 0.997), against 2.8-18x at every unit when the
        history is reset per unit. Against the retail Xbox XADPCM release,
        each of the 168 channels of the 84 distinct substreams follows its
        own Xbox channel at lag 2 in two windows, ahead of the other channel
        in all 336 (|corr| median 0.9992, p05 0.998, minimum 0.989), and the
        one stream whose PCM source is held (the RF prototype's `creditspl`)
        matches it at 32 dB.
        """
        if not self.decodable or not self.payload:
            return None
        if self.codec == "XADPCM":
            return self._decode_xadpcm(rate, substream, segment)
        return self._decode_fields(rate, substream, segment)

    def _decode_fields(self, rate, substream, segment):
        """VAG, PCM or GCNADPCM, one substream, by the stream-format fields."""
        fmt = self.stream_format
        try:
            sub = fmt.substreams[substream]
            w = sub.wave
            ch = w.channels or 1
            gcn = None
            if w.data_type == "GCNADPCM":
                if w.bit_depth != 4 or sub.interleave % GCN_FRAME:
                    raise xadpcm.StreamFormatError(
                        "substream %d: GCNADPCM with bit depth %s and %d-byte "
                        "channel units is not the 4-bit, 8-byte-frame layout "
                        "this decodes" % (substream, w.bit_depth,
                                          sub.interleave))
                gcn = gcn_header(w.misc or b"", fmt.endian)
            elif w.data_type == "VAG":
                if w.bit_depth != 4 or sub.interleave % VAG_BLOCK:
                    raise xadpcm.StreamFormatError(
                        "substream %d: VAG with bit depth %s and %d-byte "
                        "channel units is not the 4-bit, 16-byte-block layout "
                        "this decodes" % (substream, w.bit_depth,
                                          sub.interleave))
            elif w.data_type == "PCM":
                if w.bit_depth != 16 or sub.interleave % 2:
                    raise xadpcm.StreamFormatError(
                        "substream %d: %s-bit PCM in %d-byte channel units; "
                        "only 16-bit is decoded" % (substream, w.bit_depth,
                                                    sub.interleave))
            else:
                raise xadpcm.StreamFormatError(
                    "substream %d is %s, which this bank's %s path does not "
                    "decode" % (substream, w.data_type, self.codec))
            segs = range(len(fmt.segments)) if segment is None else (segment,)
            samples = array.array("h")
            for k in segs:          # per segment: a segment is its own track
                decodecontrol.poll()
                part = interleaved(*self._lanes(w, gcn, substream, k))
                if samples:
                    samples.extend(part)
                else:
                    samples = part
        except (xadpcm.StreamFormatError, RwaDecodeError, IndexError,
                struct.error) as e:
            self.decode_error = str(e)
            return None
        return Waveform(sub.name or self.stream_name or "music", samples,
                        rate or w.sample_rate, ch)

    def _lanes(self, w, gcn, substream, segment):
        """`(frames, one iterator of pieces per channel)` of one segment."""
        fmt = self.stream_format
        size, chans = xadpcm.channel_lanes(self.payload, fmt, substream,
                                           segment, self.truncated)
        if gcn is not None:
            # The header describes segment 0 (the wave format's length is
            # segment 0's size). Every held GCNADPCM bank has one segment, so
            # a later segment's start state is unmeasured: taken as zero, and
            # not cut.
            frames = size // GCN_FRAME * GCN_SAMPLES
            h1, h2 = (gcn.hist1, gcn.hist2) if segment == 0 else (0, 0)
            if segment == 0:
                frames = min(frames, gcn.samples)
            return frames, [gcnadpcm_pieces(c, gcn.coefs, h1, h2)
                            for c in chans]
        if w.data_type == "VAG":
            return size // VAG_BLOCK * VAG_SAMPLES, [vag_pieces(c)
                                                     for c in chans]
        return size // 2, [_pcm16_pieces(c, fmt.endian) for c in chans]

    def _decode_xadpcm(self, rate, substream, segment):
        fmt = self.stream_format
        try:
            samples, frate, ch = xadpcm.decode_substream(
                self.payload, fmt, substream, segment, self.truncated)
        except (xadpcm.XAdpcmError, xadpcm.StreamFormatError,
                IndexError) as e:
            self.decode_error = str(e)
            return None
        sub = fmt.substreams[substream]
        return Waveform(sub.name or self.stream_name or "music", samples,
                        rate or frate, ch)

    def decode_substreams(self):
        """Every substream as its own `Waveform`, in the record's order; an
        empty list when `decode()` would return None for this codec. VAG, PCM,
        XADPCM and GCNADPCM alike (until 2026-10-11 XADPCM only, while VAG and
        PCM were still read as one stream; GCNADPCM since 2026-10-12)."""
        if not self.decodable:
            return []
        out = []
        for i in range(self.substream_count):
            wf = self.decode(substream=i)
            if wf is None:
                return []
            out.append(wf)
        return out

    def reason(self):
        """Why nothing plays, in the four parts a diagnosis owes a user."""
        if self.truncated and not self.decodable:
            return ("this file is shorter than its own header says, so the "
                    "stream is incomplete -- that is a fact about this copy "
                    "of the file, not about the format")
        if not self.codec:
            return ("its %d-byte dictionary at 0x080E names no codec this "
                    "SDK knows" % self.dict_size)
        if self.codec in self.FIELD_CODECS and self.stream_format is None:
            return ("its 0x080E stream format did not walk exactly (%s), so "
                    "the %s substreams cannot be located in the packets"
                    % (self.format_error or "no record", self.codec))
        if self.decode_error:
            return "decoding stopped: %s" % self.decode_error
        if self.decodable:
            return ""
        return ("its codec is %s, which this SDK identifies and does not "
                "decode yet. The container is read: the stream is named, the "
                "samples are located and they can be exported as raw %s."
                % (self.codec, self.codec))


def is_music_bank(chunk):
    return (chunk is not None and chunk.type_id == ID_MUSICBANK
            and chunk.is_container)


def _music_dictionary(blob):
    """`(codec, order, stream name)` read out of a `0x080E` payload.

    Three fields of the head are constant on **1,132 of 1,132** corpus files
    and are checked rather than assumed — `+0x04 = 0x14`, `+0x08 = 0x10`,
    `+0x0C = 0x24` — so a dictionary that is not this layout returns nothing
    instead of being read at the wrong offsets. `+0x30` is the sector size,
    `0x800` on every file.

    The codec UUID is **searched for rather than read at an offset**, and that
    is deliberate: it sits inside a variable-length record array whose start
    this has not solved, and GameCube carries it at +232, +276 and +420 in
    different files. A search finds it; a constant would find two thirds of
    them and silently mis-read the rest.
    """
    if len(blob) < 0x60:
        return "", "", ""
    for endian in ("<", ">"):
        try:
            a, b, c = struct.unpack_from(endian + "III", blob, 0x04)
        except struct.error:
            continue
        if (a, b, c) != (0x14, 0x10, 0x24):
            continue
        codec = order = ""
        for i in range(0, len(blob) - 15):
            hit = UUID_BYTES.get(blob[i:i + 16])
            if hit and hit[0] in DATA_TYPES.values():
                codec, order = hit
                break
        name = blob[0x50:0x50 + 64].split(b"\0")[0]
        return codec, order, name.decode("ascii", "replace")
    return "", "", ""


def music_banks_in(stream):
    """Every `0x080D` music bank in an RwStream, described and located.

    Parallel to `banks_in` and deliberately separate: a wave bank yields
    playable waves and a music bank yields one stream, and returning them
    through one list would force every caller to tell them apart by inspecting
    the result. Two questions, two functions.

    **Reads the chunks' own payloads, never the file.** `RwChunk` already
    holds a leaf's bytes, so asking the caller for the blob as well would have
    made every caller carry a second reference to data the model has — and
    the first draft of this did exactly that, which is the shape of defect
    `sdkaudit`'s ownership rules exist to catch.
    """
    out = []
    for node, _ in stream.walk():
        if not is_music_bank(node):
            continue
        dict_size = payload_size = 0
        codec = order = name = ""
        payload = b""
        fmt, fmt_error = None, "no 0x080E dictionary"
        for child in (node.children or ()):
            if child.type_id == ID_MUSICDICT:
                dict_size = child.size
                codec, order, name = _music_dictionary(child.payload or b"")
                try:
                    fmt = xadpcm.read_stream_format(child.payload or b"",
                                                    DATA_TYPES)
                    fmt_error = ""
                except (xadpcm.StreamFormatError, struct.error) as e:
                    fmt, fmt_error = None, str(e)
            elif child.type_id == ID_MUSICSTREAM:
                payload_size = child.size
                payload = child.payload or b""
        out.append(MusicBank(node, dict_size, payload_size,
                             truncated=len(payload) < payload_size,
                             codec=codec, uuid_order=order,
                             stream_name=name, payload=payload,
                             stream_format=fmt, format_error=fmt_error))
    return out


def banks_in(stream):
    """Every wave bank in an RwStream, decoded. Undecodable banks are dropped
    rather than fatal — validate() reports them."""
    out = []
    for node, _ in stream.walk():
        if not is_bank(node):
            continue
        try:
            out.append(decode_bank(node))
        except (RwaDecodeError, struct.error, ValueError):
            pass
    return out


# ----------------------------------------------------------- sample decode ---
def decode_vag(data, name="wave", sample_rate=22050, channels=1, *, hardware=True):
    """PS2 SPU2 4-bit ADPCM → Waveform.

    Straight from _RwaWaveConvVAGDecode@0x2704D0: each 16-byte block starts with
    a byte holding {predictor index in the high nibble, shift in the low}, then a
    flags byte, then 14 bytes of sample nibbles, low nibble first. Per sample the
    routine computes

        out = ((nibble << (28 - shift)) + prev1 * f0 + prev2 * f1) >> 16

    The game's CPU conversion helper stores with `sh`, but native SPU playback
    is different: it saturates the output sample and retains the wide predictor
    history. Wrapping that history produced audible discontinuities on shipped
    B3 coupe/muscle music. The playback path agrees with the independently
    encoded Xbox WMA twins and FFmpeg's ADPCM_PSX saturation/history rule.
    `hardware=False` retains the CPU helper's wrapping behavior for research.
    """
    wave = Waveform(name, interleaved(len(data) // VAG_BLOCK * VAG_SAMPLES,
                                      [vag_pieces([data], hardware)]),
                    sample_rate, channels)
    wave.loop = vag_loop(data)
    return wave


#: Blocks per piece of `vag_pieces`: 16 KiB of data, 28,672 samples.
_VAG_PIECE = 1024


def vag_pieces(stream, hardware=True):
    """`decode_vag`'s samples as `array('h')` pieces. `stream` is one channel
    in byte strings of whole blocks; the last may end in part of one."""
    prev1 = prev2 = 0
    known = len(VAG_COEFF)
    for data in stream:
        end = len(data) // VAG_BLOCK * VAG_BLOCK
        for start in range(0, end, _VAG_PIECE * VAG_BLOCK):
            decodecontrol.poll()
            out = []
            add = out.append
            for pos in range(start, min(start + _VAG_PIECE * VAG_BLOCK, end),
                             VAG_BLOCK):
                header = data[pos]
                index = header >> 4
                f0, f1 = VAG_COEFF[index] if index < known else (0, 0)
                steps = _VAG_STEPS[header & 0xF]
                if hardware:
                    for byte in data[pos + 2:pos + VAG_BLOCK]:
                        first, second = steps[byte]
                        prev2 = (first + prev1 * f0 + prev2 * f1) >> 16
                        add(prev2)
                        prev1 = (second + prev2 * f0 + prev1 * f1) >> 16
                        add(prev1)
                    continue
                for byte in data[pos + 2:pos + VAG_BLOCK]:
                    for step in steps[byte]:
                        v = (step + prev1 * f0 + prev2 * f1) >> 16
                        v = ((v + 0x8000) & 0xFFFF) - 0x8000
                        add(v)
                        prev2, prev1 = prev1, v
            # The history keeps what passes 16 bits, so it is cut here, not
            # above.
            if hardware and (max(out) > 32767 or min(out) < -32768):
                out = [32767 if v > 32767 else -32768 if v < -32768 else v
                       for v in out]
            yield array.array("h", out)


def vag_loop(data):
    """`(first sample, sample after the last)` of the loop these blocks state.

    The flag byte of each block is the SPU2's own: the block to return to has
    the loop-start bit, and the block to return from has both the end and the
    repeat bits. A wave with either one alone plays once.
    """
    flags = bytes(data[1:len(data) // VAG_BLOCK * VAG_BLOCK:VAG_BLOCK])
    end = next((i for i, f in enumerate(flags) if f & VAG_FLAG_LOOP_END), None)
    if end is None or not flags[end] & VAG_FLAG_LOOP_REGION:
        return None
    start = next((i for i in range(end, -1, -1)
                  if flags[i] & VAG_FLAG_LOOP_START), None)
    if start is None or flags[start] == VAG_FLAG_END:
        return None
    return start * VAG_SAMPLES, (end + 1) * VAG_SAMPLES



# ------------------------------------------------- GameCube DSP ADPCM ----
#: An 8-byte frame: {coefficient-pair index << 4 | scale}, then 14 4-bit
#: residuals, high nibble first.
GCN_FRAME = 8
GCN_SAMPLES = 14
#: Bytes of misc data `gcn_header` reads (through the history at +0x42).
GCN_HEADER_SIZE = 0x44


def _gcn_steps():
    """Per scale 0-15, per byte: both nibbles sign-extended and shifted."""
    rows = []
    for scale in range(16):
        row = []
        for byte in range(256):
            hi, lo = byte >> 4, byte & 15
            hi = hi - 16 if hi > 7 else hi
            lo = lo - 16 if lo > 7 else lo
            row.append((hi << scale, lo << scale))
        rows.append(row)
    return rows


_GCN_STEPS = _gcn_steps()


class GcnHeader(object):
    """The DSP ADPCM channel header a GCNADPCM substream's misc data holds."""

    __slots__ = ("samples", "nibbles", "coefs", "hist1", "hist2")

    def __init__(self, samples, nibbles, coefs, hist1, hist2):
        self.samples = samples
        self.nibbles = nibbles
        self.coefs = coefs
        self.hist1 = hist1
        self.hist2 = hist2


def gcn_header(misc, endian):
    """A GCNADPCM substream's 96-byte misc data -> `GcnHeader`.

    Nintendo's DSP ADPCM channel-header shape, in the record's byte order
    (big-endian on every held bank). Measured on all 168 held GCNADPCM
    substreams (lane gcnadpcm, receipts/verify-gc.jsonl, history-probe.json):

        +0x00  u32   sample count: 0-13 below what the whole frames hold, and
                     the frame count of the source where the source is held
        +0x04  u32   nibble count, 0-2 below the 16-per-frame figure
        +0x08..+0x1B zero (rate, loop flag, format, loop and current
                     addresses are not filled)
        +0x1C  16 x i16 coefficients, 8 pairs in 11-bit fixed point; one
                     table on all 168, whose first five pairs are the PS2
                     SPU2 VAG filters
        +0x3C  u16   gain and +0x3E u16 initial predictor/scale: zero on all
                     168 (the first frame's header byte is not copied here)
        +0x40  i16   history 2 and +0x42 i16 history 1: the source's first
                     two samples; the stream starts at the third, and decoded
                     from them its first frame meets the source (mean error
                     2.6 against 14.3 from zero, on the held source)
        +0x44..      zero (loop context and padding)

    One header per substream, not per channel, so the history is one
    channel's and is applied to every channel: against the Xbox twin it
    lowers the first-frame error on both (medians 29 against 46 on channel
    0, 13 against 29 on channel 1). Raises RwaDecodeError if `misc` is short.
    """
    if len(misc) < GCN_HEADER_SIZE:
        raise RwaDecodeError("GCNADPCM misc data is %d bytes; the DSP header "
                             "needs %d" % (len(misc), GCN_HEADER_SIZE))
    samples, nibbles = struct.unpack_from(endian + "2I", misc, 0)
    coefs = struct.unpack_from(endian + "16h", misc, 0x1C)
    hist2, hist1 = struct.unpack_from(endian + "2h", misc, 0x40)
    return GcnHeader(samples, nibbles, coefs, hist1, hist2)


def decode_gcnadpcm(data, coefs, hist1=0, hist2=0, name="wave",
                    sample_rate=48000, channels=1):
    """GameCube DSP ADPCM, one channel's continuous stream -> Waveform.

    The public DSP ADPCM recurrence: each 8-byte frame's first byte is
    {coefficient-pair index in the high nibble, scale in the low}; each of
    its 14 nibbles, high nibble first, sign-extended, gives

        sample = clamp16((nibble << scale)
                         + ((c1 * hist1 + c2 * hist2 + 1024) >> 11))

    `hist1` the previous output and `hist2` the one before, carried from
    frame to frame (and, on music, across the 4,096-byte channel units).

    **The variant is measured, not assumed** (lane gcnadpcm): on the one held
    stream whose PCM source is held (Burnout 2 `creditspl`, the RF prototype
    Xbox PCM bank), the constant 1024 makes 96.3% of the stored nibbles the
    nearest choice for the source sample, with the +-1 misses symmetric
    (152,349 and 148,052 on channel 0); 0 makes 87.8% with the misses 25:1
    one way, 512 and 1,536 92-93%. High nibble first is 32 dB against that
    source; low nibble first 8 dB. Clamped as the DSP clamps: 272 of the
    1.17 billion samples of the 64 distinct held banks reach the clamp.

    A trailing partial frame is ignored, as in `decode_vag`. A frame whose
    pair index is above 7 raises RwaDecodeError: the header has 8 pairs, and
    no held frame does.
    """
    return Waveform(name, interleaved(len(data) // GCN_FRAME * GCN_SAMPLES, [
        gcnadpcm_pieces([data], coefs, hist1, hist2)]), sample_rate, channels)


#: Frames per piece of `gcnadpcm_pieces`: 16 KiB of data, 28,672 samples.
_GCN_PIECE = 2048


def gcnadpcm_pieces(stream, coefs, hist1=0, hist2=0):
    """`decode_gcnadpcm`'s samples as `array('h')` pieces. `stream` is as in
    `vag_pieces`, of 8-byte frames."""
    steps, base = _GCN_STEPS, 0
    for data in stream:
        end = len(data) // GCN_FRAME * GCN_FRAME
        for start in range(0, end, _GCN_PIECE * GCN_FRAME):
            decodecontrol.poll()
            out = []
            append = out.append
            for pos in range(start, min(start + _GCN_PIECE * GCN_FRAME, end),
                             GCN_FRAME):
                ps = data[pos]
                idx = ps >> 4
                if idx > 7:
                    raise RwaDecodeError(
                        "GCNADPCM frame %d: coefficient pair %d; the "
                        "header carries 8" % ((base + pos) // GCN_FRAME, idx))
                c1 = coefs[2 * idx]
                c2 = coefs[2 * idx + 1]
                row = steps[ps & 15]
                for byte in data[pos + 1:pos + GCN_FRAME]:
                    a, b = row[byte]
                    v = a + ((c1 * hist1 + c2 * hist2 + 1024) >> 11)
                    if v > 32767:
                        v = 32767
                    elif v < -32768:
                        v = -32768
                    hist2 = hist1
                    hist1 = v
                    append(v)
                    v = b + ((c1 * hist1 + c2 * hist2 + 1024) >> 11)
                    if v > 32767:
                        v = 32767
                    elif v < -32768:
                        v = -32768
                    hist2 = hist1
                    hist1 = v
                    append(v)
            yield array.array("h", out)
        base += len(data)


#: How many shift values the encoder searches. The decoder computes
#: `s << (28 - shift)`, so a shift above 12 pushes a 4-bit sample below the
#: 16-bit result's least significant bit and cannot encode anything a smaller
#: shift does not encode better. Retail uses 0..12 and nothing above.
VAG_SHIFTS = 13


def encode_vag_block(samples, prev1=0, prev2=0, flags=0):
    """`(16 bytes, prev1, prev2, squared error)` for up to 28 samples.

    **The decoder's arithmetic, solved for the nibble.** For a candidate
    (predictor, shift) the decoder computes

        v = ((s << (28 - shift)) + prev1 * f0 + prev2 * f1) >> 16

    so the `s` that lands nearest a wanted sample is one division, clamped to
    the 4-bit signed range. Every pair is tried and the least-error one wins;
    the search stops early on an exact block, which is what every retail block
    turns out to be.

    Prediction is sequential — each sample's `prev1`/`prev2` are the *encoded*
    values, not the wanted ones — so an encoder that fed itself the source
    samples would drift. That is the single thing this gets right that a naive
    one does not.
    """
    want = list(samples[:VAG_SAMPLES])
    want += [0] * (VAG_SAMPLES - len(want))
    best = None
    for index in range(len(VAG_COEFF)):
        f0, f1 = VAG_COEFF[index]
        for shift in range(VAG_SHIFTS):
            p1, p2 = prev1, prev2
            nibbles, error = [], 0
            step = 1 << (28 - shift)
            for target in want:
                base = p1 * f0 + p2 * f1
                s = int(round(((target << 16) - base) / float(step)))
                s = -8 if s < -8 else (7 if s > 7 else s)
                v = ((s * step + base) >> 16)
                v = ((v + 0x8000) & 0xFFFF) - 0x8000
                error += (v - target) ** 2
                nibbles.append(s & 0xF)
                p2, p1 = p1, v
            if best is None or error < best[0]:
                best = (error, index, shift, nibbles, p1, p2)
            if error == 0:
                break
        if best[0] == 0:
            break
    error, index, shift, nibbles, p1, p2 = best
    out = bytearray(VAG_BLOCK)
    out[0] = (index << 4) | shift
    out[1] = flags & 0xFF
    for i in range(VAG_BLOCK - 2):
        out[2 + i] = nibbles[2 * i] | (nibbles[2 * i + 1] << 4)
    return bytes(out), p1, p2, error


#: The flag byte at block+1, and which values a **Burnout 3 vehicle bank**
#: actually uses.
#:
#: **Two of these appear on 0 of 761 waves and the encoder used to write both.**
#: Measured across the 134 Burnout 3 NTSC-U PS2 banks: `LOOP_START` alone
#: (`4`) never occurs — a loop start is `LOOP_START|LOOP_REGION`, `6`, on 630
#: of 761 — and `END` (`7`) never occurs either, because an engine note is a
#: loop and does not terminate. Every one of the 761 ends on `2` (626) or `3`
#: (135).
#:
#: An earlier version of this comment read *"the last block of every wave
#: carries `END`"*. That is true of a one-shot sample somewhere and false of
#: every wave in the population this codec was written for.
VAG_FLAG_NONE = 0x00
VAG_FLAG_LOOP_END = 0x01
VAG_FLAG_LOOP_REGION = 0x02
VAG_FLAG_LOOP_START = 0x04
VAG_FLAG_END = 0x07

#: What retail writes at a loop start, a loop body and a loop end.
VAG_LOOP_START = VAG_FLAG_LOOP_START | VAG_FLAG_LOOP_REGION      # 6
VAG_LOOP_BODY = VAG_FLAG_LOOP_REGION                             # 2
VAG_LOOP_END = VAG_FLAG_LOOP_END | VAG_FLAG_LOOP_REGION          # 3

#: Values no Burnout 3 vehicle wave carries. Kept as data so a writer can
#: assert it rather than a reader having to recall it.
VAG_FLAGS_UNUSED_BY_VEHICLES = (VAG_FLAG_LOOP_START, VAG_FLAG_END)


def encode_vag(samples, loop_start=None, loop_end=None):
    """PS2 SPU2 4-bit ADPCM for a whole waveform. Returns bytes.

    `samples` is signed 16-bit PCM, one channel. `loop_start` and `loop_end`
    are sample indices; both or neither.

    **The flags are the ones the target population uses, and two of them were
    not.** A loop start is `6` — `LOOP_START|LOOP_REGION` — on 630 of the
    761 waves in Burnout 3's vehicle banks, and a bare `4` occurs on none;
    `7` (`END`) occurs on none either, because an engine note is a loop. This
    function wrote `4` at the start block and `7` at the last block of an
    unlooped wave, so an authored vehicle wave carried two byte values that
    population never contains.

    A wave with no loop still ends on `VAG_FLAG_END` here, because that is
    what a one-shot sample is and this encoder serves more than one consumer;
    `model.vehiclesound` states a loop for a vehicle wave and never reaches
    that path.

    **A silent lead-in block is not written.** Some SPU2 writers emit one; no
    Burnout 3 vehicle bank does, and matching the corpus is what makes an
    authored bank indistinguishable from a shipped one to the walker.
    """
    data = list(samples)
    out = bytearray()
    prev1 = prev2 = 0
    blocks = (len(data) + VAG_SAMPLES - 1) // VAG_SAMPLES
    start_block = (loop_start // VAG_SAMPLES) if loop_start is not None else None
    end_block = ((loop_end - 1) // VAG_SAMPLES) if loop_end is not None else None
    for n in range(blocks):
        chunk = data[n * VAG_SAMPLES:(n + 1) * VAG_SAMPLES]
        if start_block is not None and n == start_block:
            flags = VAG_LOOP_START
        elif end_block is not None and n == end_block:
            flags = VAG_FLAG_LOOP_END | VAG_FLAG_LOOP_REGION
        elif start_block is not None and end_block is not None \
                and start_block < n < end_block:
            flags = VAG_FLAG_LOOP_REGION
        elif n == blocks - 1 and start_block is None and end_block is None:
            # **Only an unlooped wave terminates.** With a loop stated, the
            # blocks past its end carry `NONE` — which 125 of Burnout 3's
            # 761 vehicle waves open with and 0 of them terminate after.
            flags = VAG_FLAG_END
        else:
            flags = VAG_FLAG_NONE
        block, prev1, prev2, _err = encode_vag_block(chunk, prev1, prev2,
                                                     flags)
        out += block
    return bytes(out)

def decode_pcm16(data, name="wave", sample_rate=22050, channels=1,
                 endian="<"):
    return Waveform(name, _pcm16(data, endian), sample_rate, channels)


def _pcm16_pieces(stream, endian):
    for data in stream:
        yield _pcm16(data, endian)


def _pcm16(data, endian="<"):
    """16-bit samples as they lie in memory -> `array('h')`."""
    out = array.array("h")
    out.frombytes(memoryview(data)[:len(data) // 2 * 2])
    if (endian == ">") != (sys.byteorder == "big"):
        out.byteswap()
    return out


def decode_samples(wave):
    """Wave → Waveform, or None if its codec is not implemented yet."""
    fmt = wave.source
    data = wave.data or b""
    if fmt is None or not data:
        return None
    rate = fmt.sample_rate or 22050
    ch = fmt.channels or 1
    if fmt.data_type == "VAG":
        return decode_vag(data, wave.label, rate, ch)
    if fmt.data_type == "PCM" and fmt.bit_depth == 16:
        # 16-bit samples are a memory image like the records around them, so
        # they follow the bank's endianness rather than the chunk headers'.
        return decode_pcm16(data, wave.label, rate, ch, wave.endian or "<")
    return None


def decodes(wave):
    """Whether `decode_samples` gives samples, without making them."""
    fmt = wave.source
    return bool(fmt is not None and wave.data and (
        fmt.data_type == "VAG"
        or fmt.data_type == "PCM" and fmt.bit_depth == 16))


def wave_frames(wave):
    """How many frames that will be, from the sizes alone."""
    fmt, size = wave.source, len(wave.data or b"")
    if fmt.data_type == "VAG":
        return size // VAG_BLOCK * VAG_SAMPLES // max(1, fmt.channels or 1)
    return size // 2 // max(1, fmt.channels or 1)


def undecodable_reason(wave):
    """Why `decode_samples` returned None — phrased for a person, not a log."""
    fmt = wave.source
    if fmt is None:
        return "this wave has no format record"
    if not wave.data:
        return "this wave carries no sample data"
    if not fmt.known:
        return ("its codec is identified only by an unrecognised UUID (%s)"
                % uuid_text(fmt.data_type_uuid or ""))
    if fmt.data_type == "PCM":
        return ("%d-bit PCM is not decoded yet; only 16-bit is"
                % (fmt.bit_depth or 0))
    return ("the %s codec is not decoded yet -- the SDK can list and export its "
            "raw data but not play it" % fmt.data_type)


# -------------------------------------------------------------- validation ---
def validate_banks(banks, checker=None):
    """Cross-checks that a wrong layout would fail. Folded into the rwstream
    report so a user gets one verdict per file."""
    c = checker or Checker("rwaudio")
    for b in banks:
        where = "bank %s" % (b.name or "<unnamed>")
        c.error(b.declared_count == len(b.waves), "WAVE_COUNT",
                "bank declares %d waves, %d decoded"
                % (b.declared_count, len(b.waves)), "rwa.contents", where)
        for w in b.waves:
            wh = "%s/%s" % (where, w.label)
            src = w.source
            if src is None:
                continue
            c.error(src.length == len(w.data or b""), "DATA_LENGTH",
                    "format record says %d sample bytes, the 0x0804 chunk "
                    "holds %d" % (src.length, len(w.data or b"")),
                    "rwa.record", wh)
            c.error(bool(src.known), "UNKNOWN_CODEC",
                    "data-type UUID %s is not one of the eight RenderWare "
                    "Audio formats" % uuid_text(src.data_type_uuid or ""),
                    "rwa.datatypes", wh)
            c.warn(0 < (src.sample_rate or 0) <= 192000, "ODD_RATE",
                   "sample rate %d Hz is outside 1-192000"
                   % (src.sample_rate or 0), "rwa.record", wh)
            c.warn((src.channels or 0) in (1, 2), "ODD_CHANNELS",
                   "%d channels" % (src.channels or 0), "rwa.record", wh)
            if src.data_type == "VAG":
                c.warn(len(w.data or b"") % VAG_BLOCK == 0, "VAG_BLOCKS",
                       "%d sample bytes is not a whole number of 16-byte SPU2 "
                       "blocks" % len(w.data or b""), "rwa.vag", wh)
        if b.unmodelled_bytes:
            c.unmodelled(b.unmodelled_bytes, "dictionary record padding")
        c.count("waves", len(b.waves))
        c.count("wave_bytes", b.total_sample_bytes())
    c.count("wave_banks", len(banks))
    return c


# ----------------------------------------------------------------- outline ---
def _pack_flag_text(flags):
    got = [n for bit, n in PACK_FLAG_NAMES.items() if flags & bit]
    extra = flags & ~sum(PACK_FLAG_NAMES)
    if extra:
        got.append("0x%X?" % extra)
    return "0x%X (%s)" % (flags, " | ".join(got) or "none")


def outline_bank(bank_chunk, fallback):
    """OutlineNode for a 0x0809 chunk: the decoded bank if it decodes, else
    whatever the structural codec produced. Degrading here rather than raising
    is what lets an unfamiliar bank still open."""
    try:
        bank = decode_bank(bank_chunk)
    except (RwaDecodeError, struct.error, ValueError) as e:
        node = fallback()
        node.detail = "%s  (records not decoded: %s)" % (node.detail, e)
        return node
    return outline_of(bank, fallback)


def outline_of(bank, fallback=None):
    codecs = ", ".join("%s x%d" % (k, v)
                       for k, v in sorted(bank.codec_histogram().items()))
    root = OutlineNode(
        "0x%04X RWA_WAVEBANK" % ID_BANK, kind=outline.CONTAINER,
        offset=bank.offset, size=bank.size, grade=provenance.OBS,
        claim="rwa.bank",
        detail="%s - %d waves" % (bank.name or "wave bank", len(bank.waves)),
        fields=[
            ("bank name", bank.name or "(unnamed)"),
            ("waves", len(bank.waves)),
            ("codecs", codecs or "none"),
            ("sample data", "%d B" % bank.total_sample_bytes()),
            ("record endianness", bank.endian_name),
            ("bank UUID", uuid_text(bank.uuid) if bank.uuid else "(none)"),
            ("dictionary flags", "0x%08X" % (bank.flags or 0)),
        ], obj=bank)

    root.add(OutlineNode(
        "0x%04X RWA_WAVEDICT" % ID_DICT, kind=outline.LEAF,
        offset=bank.dict_offset, size=bank.dict_size, grade=provenance.OBS,
        claim="rwa.dict", detail="dictionary record",
        fields=[("name", bank.name or "(unnamed)"),
                ("UUID", uuid_text(bank.uuid) if bank.uuid else "(none)"),
                ("flags", "0x%08X" % (bank.flags or 0)),
                ("unmodelled padding", "%d B" % (bank.unmodelled_bytes or 0))]))

    for i, w in enumerate(bank.waves):
        root.add(_outline_wave(w, i))
    return root


def _outline_wave(w, index):
    src = w.source
    grade = provenance.OBS if (src and src.known) else provenance.INF
    detail = "%s %d Hz - %s" % (
        (src.data_type or "?") if src else "no format",
        (src.sample_rate or 0) if src else 0,
        _bytes(len(w.data or b"")))
    fields = collections.OrderedDict()
    fields["name"] = w.name or "(unnamed)"
    fields["index"] = index
    fields["3D positional"] = "yes" if w.is_3d else "no"
    fields["record flags"] = _pack_flag_text(w.pack_flags or 0)
    if w.uuid:
        fields["wave UUID"] = uuid_text(w.uuid)
    if w.wave_def:
        fields["built for"] = WAVE_DEFS.get(w.wave_def, uuid_text(w.wave_def))
    if w.obj_def:
        fields["object definition"] = KNOWN_UUIDS.get(w.obj_def,
                                                      uuid_text(w.obj_def))
    if src:
        for k, v in src.fields().items():
            fields["source " + k] = v
    if w.target and w.target is not src:
        fields["target format"] = w.target.summary()
    fields["sample bytes"] = len(w.data or b"")
    if src and src.known and src.sample_rate:
        frames = _frame_estimate(src, len(w.data or b""))
        if frames:
            fields["duration"] = "%.3f s" % (frames / float(src.sample_rate))

    node = OutlineNode(w.label, kind=outline.AUDIO, offset=w.offset,
                       size=w.size, grade=grade, claim="rwa.record",
                       detail=detail, fields=fields, obj=w)
    node.add(OutlineNode(
        "0x%04X RWA_WAVERECORD" % ID_WAVERECORD, kind=outline.LEAF,
        offset=w.record_offset - rwchunk.HEADER_SIZE,
        size=w.record_size + rwchunk.HEADER_SIZE,
        grade=provenance.OBS, claim="rwa.record",
        detail="%d B, consumed exactly" % w.record_size))
    node.add(OutlineNode(
        "0x%04X RWA_SAMPLEDATA" % ID_SAMPLEDATA, kind=outline.AUDIO,
        offset=w.data_offset - rwchunk.HEADER_SIZE,
        size=len(w.data or b"") + rwchunk.HEADER_SIZE,
        grade=provenance.OBS, claim="rwa.samples",
        detail="%d B of %s" % (len(w.data or b""),
                               src.data_type if src and src.known else "data"),
        obj=w))
    return node


def music_frame_estimate(bank, segment=None, substream=0, stated=False):
    """How many frames a music bank's payload holds — **without decoding it**.

    A `MusicBank` has no `RwaWaveFormat` record (that is the wave bank's shape),
    so `_frame_estimate` cannot serve it; what it has is a codec name and a
    payload extent, which is all the arithmetic needs. This exists so a browser
    can print a duration for a 176 MB stream in a listing, having decided not to
    decode one to fill a column.

    Of a file that is cut, it is what the file holds, or with `stated` what
    its header promises.
    """
    held = len(bank.payload or b"") \
        if getattr(bank, "truncated", False) and not stated else None
    n = bank.payload_size or len(bank.payload or b"")
    fmt = getattr(bank, "stream_format", None)
    segments = (tuple(enumerate(fmt.segments)) if segment is None else
                ((segment, fmt.segments[segment]),)) if fmt is not None else ()
    if bank.codec == "XADPCM" and fmt is not None:
        # Substream 0, what `decode()` plays: its bytes in every segment's
        # packets, capped by what those packets hold.
        sub = fmt.substreams[substream]
        return sum(xadpcm.frames(xadpcm.extent(fmt, substream, k, held),
                                 sub.wave.channels) for k, _seg in segments)
    if bank.codec == "GCNADPCM" and fmt is not None:
        # Substream 0 as `decode()` reads it: whole 8-byte frames per
        # channel, segment 0 cut at the header's sample count.
        sub = fmt.substreams[substream]
        ch = max(1, sub.wave.channels or 1)
        try:
            nsamp = gcn_header(sub.wave.misc or b"", fmt.endian).samples
        except RwaDecodeError:
            return 0
        total = 0
        for k, _seg in segments:
            per = xadpcm.extent(fmt, substream, k, held) // ch
            got = (per // GCN_FRAME) * GCN_SAMPLES
            total += min(got, nsamp) if k == 0 else got
        return total
    if bank.codec in ("VAG", "PCM") and fmt is not None:
        # Substream 0 by its fields, segment by segment as `decode()` reads
        # it: each channel holds `held // channels` bytes of every segment.
        sub = fmt.substreams[substream]
        ch = max(1, sub.wave.channels or 1)
        total = 0
        for k, _seg in segments:
            per = xadpcm.extent(fmt, substream, k, held) // ch
            total += ((per // VAG_BLOCK) * VAG_SAMPLES
                      if sub.wave.data_type == "VAG" else per // 2)
        return total
    # No walked stream format (a hand-built bank, or a dictionary the walk
    # refused): the payload extent as one mono stream, as before 2026-10-11.
    if bank.codec == "VAG":
        return (n // VAG_BLOCK) * VAG_SAMPLES
    if bank.codec == "PCM":
        return n // 2                       # 16-bit, mono, as `decode()` reads it
    return 0


def _frame_estimate(fmt, nbytes):
    if fmt.data_type == "VAG":
        return (nbytes // VAG_BLOCK) * VAG_SAMPLES
    if fmt.data_type == "PCM" and fmt.bit_depth:
        per = (fmt.bit_depth // 8) * max(1, fmt.channels or 1)
        return nbytes // per if per else 0
    return 0


# -------------------------------------------------------------- provenance ---
CLAIMS = (
    provenance.Claim(
        "rwa.bank",
        "A RenderWare Audio wave bank (chunk 0x0809) holds exactly two "
        "children: a 0x080A dictionary record and a 0x080C contents chunk.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype", "PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="_rwaWaveDictStreamRead@0x273400 in the Aug 5 debug build "
                 "reads a chunk header and requires type 2058 (0x080A), then "
                 "requires 2060 (0x080C). All 258 banks in the corpus have that "
                 "shape and decode with zero bytes left over at any level.",
        reproduce="python -m srcsdk.tools.rwdump --corpus --audio"),
    provenance.Claim(
        "rwa.dict",
        "The 0x080A payload is a RwaWaveDict memory image: {u32 uuid pointer, "
        "u32 name pointer, u32 flags} then 24 bytes of list linkage the loader "
        "overwrites, then the 16-byte UUID if its pointer was non-zero and the "
        "NUL-terminated bank name, padded to 16, if its pointer was.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype", "PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="_rwaWaveDictStreamRead allocates the chunk's own length, "
                 "RwStreamReads the whole payload into it, then rebuilds the "
                 "list head at +12 and calls _rwaUniqueIDAssignUUID with "
                 "dict+36 and _rwaUniqueIDAssignName 16 bytes later. RwaWaveDict "
                 "is 36 bytes in b2_dwarf.sqlite with uniqueID at 0. The bank "
                 "name recovered this way matches the file name in every "
                 "corpus bank.",
        reproduce="python -m srcsdk.tools.rwdump --audio <any bank .rws>"),
    provenance.Claim(
        "rwa.contents",
        "The 0x080C payload is a u32 wave count followed by that many 0x0802 "
        "chunks, each holding a 0x0803 wave record and a 0x0804 sample chunk.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype", "PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="_rwaWaveDictStreamRead RwStreamReads 4 bytes into a local, "
                 "loops that many times calling RwStreamFindChunk(stream, 2050) "
                 "then _rwaWaveStreamRead@0x269F80, which requires 2051 (0x0803) "
                 "and then 2052 (0x0804). Across the corpus the declared count "
                 "equals the number of 0x0802 chunks that tile the payload in "
                 "all 258 banks, with no remainder.",
        reproduce="python -m srcsdk.tools.rwdump --corpus --audio"),
    provenance.Claim(
        "rwa.record",
        "A 0x0803 wave record is {u32 flags}, a serialized source RwaWaveFormat, "
        "a serialized target RwaWaveFormat, {u32 is3D}, then -- each present "
        "only if its flag bit is set -- a 16-byte wave UUID, a NUL-terminated "
        "name padded to 16, a wave-implementation UUID and an object-definition "
        "UUID. A serialized RwaWaveFormat is the 28-byte struct, then the "
        "16-byte data-type UUID if its pointer field was non-zero, then "
        "miscDataSize bytes if its pointer field was.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype", "PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="_rwaWaveCreateFromPack@0x269B70 walks exactly this sequence, "
                 "using _rwaWaveFormatSerialize@0x273CE0 in its read direction "
                 "and _rwaWaveFormatGetSize@0x273E00 to advance; the name pad is "
                 "_rwaGblockAlign, set to 16 by RwaCoreOpen@0x2698C4. The u32 "
                 "after the two formats reaches RwaWave.flags bit 1, which "
                 "_rwaSPU2VoiceSetWave@0x276738 copies into "
                 "RwaSPU2VoiceState.Is3D. Self-check: all 1485 wave records in "
                 "the corpus are consumed to their last byte, and every "
                 "record's declared data length equals its 0x0804 chunk size.",
        reproduce="python -m srcsdk.tools.rwdump --corpus --audio"),
    provenance.Claim(
        "rwa.datatypes",
        "The eight RenderWare Audio data types are VAG, PCM, FLOAT, GCNADPCM, "
        "XADPCM, AC3, WMA and MP3, identified in the file by UUID.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype",),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="_rwaGwaveFormats@0x2BBB00 is a table of eight RwaUUID "
                 "pointers; the Aug 5 symbol table names each target "
                 "rwaWAVEFORMAT_VAG, _PCM, _FLOAT, _GCNADPCM, _XADPCM, _AC3, "
                 "_WMA, _MP3. Only VAG (PS2) and PCM (Xbox, GameCube) occur in "
                 "the shipped corpus, consistent with each platform's hardware. "
                 "Rescoped 2026-11-12: that sentence "
                 "holds for the 0x0809 wave banks only, and the music census "
                 "does not measure that half. Over the 3,068 held 0x080D music "
                 "banks the codecs are VAG 2,112, PCM 567, XADPCM 261 and "
                 "GCNADPCM 128, so XADPCM and GCNADPCM do occur in the shipped "
                 "corpus.",
        reproduce="python -m srcsdk.tools.rwdump --claims"),
    provenance.Claim(
        "rwa.endian",
        "Records inside a bank carry the authoring host's endianness, while the "
        "RenderWare chunk headers around them are little-endian on every "
        "platform.",
        provenance.OBS,
        builds=("PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="The records are moved by RwStreamRead, a byte copy that does "
                 "not swap, whereas chunk headers go through "
                 "RwStreamReadChunkHeaderInfo, which does. Observed: 85 of 86 "
                 "GameCube banks state their wave count big-endian and decode "
                 "exactly only when read that way; all PS2 and Xbox banks are "
                 "little-endian. The exception, Racecars/usmus/usmuse.rws, is "
                 "little-endian inside the GameCube build -- a bank carried "
                 "over from the Xbox side rather than rebuilt.",
        reproduce="python -m srcsdk.tools.rwdump --corpus --audio"),
    provenance.Claim(
        "rwa.samples",
        "The 0x0804 payload is the wave's sample data verbatim, in the codec "
        "named by its source format's data-type UUID.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype", "PS2 Retail", "Xbox Retail", "GC Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="_rwaWaveStreamRead reads the 0x0804 payload straight into a "
                 "buffer and hands it to RwaWaveUpload in <=64 KB blocks with no "
                 "transformation. Every record's declared data length equals its "
                 "0x0804 chunk size across all 1485 waves in the corpus.",
        reproduce="python -m srcsdk.tools.rwdump --corpus --audio"),
    provenance.Claim(
        "rwa.vag",
        "PS2 VAG sample data is 16-byte blocks of {predictor index in the high "
        "nibble and shift in the low, a flags byte, 14 bytes of 4-bit sample "
        "nibbles low first}, decoding to 28 signed 16-bit samples through a "
        "five-entry 16.16 predictor table.",
        provenance.SUP,
        builds=("PS2 Aug5 Prototype", "PS2 Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED, provenance.COMMUNITY),
        evidence="_RwaWaveConvVAGDecode@0x2704D0 indexes _rwaVAGDecodeCoeff@"
                 "0x2BB8B0 by the high nibble, sign-extends each 4-bit sample, "
                 "shifts by (28 - shift) and takes the high half, and accumulates "
                 "two multiplies of the previous outputs. The table's first five "
                 "entries are 0, 0.9375, 1.796875/-0.8125, 1.53125/-0.859375 and "
                 "1.90625/-0.9375 scaled by 65536. Graded [SUP] not [OBS] "
                 "because the instruction-level accumulator scheduling was read "
                 "as an algorithm rather than emulated; independently checked by "
                 "correlating PS2 VAG output against the same sound shipped as "
                 "16-bit PCM in the GameCube bank.",
        reproduce="python -m unittest srcsdk.tests.test_rwaudio"),
)
