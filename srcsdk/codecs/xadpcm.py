"""
srcsdk.codecs.xadpcm — Xbox ADPCM music: the 0x080E stream format and the codec.

Two things a `0x080D` music bank needs before an Xbox one can play, and neither
was the codec:

1. **Where each substream's bytes are.** The `0x080F` payload is a sequence of
   fixed-size packets (`RwaStreamFormat.streamBlockSize`), and every packet holds
   one slice of *every* substream at that substream's
   `RwaSubStreamFormat.streamBlockOffset`, `streamBlockSize` bytes long. Reading
   the payload as one continuous stream — what `rwaudio.MusicBank` did, and what
   TODO.md T22's header sweep measured (peak legality 0.381) — interleaves two to
   six stereo tracks at packet granularity, so no block grid fits it.
2. **The rate and channel count**, which are fields of each substream's
   serialized `RwaWaveFormat`, not constants: B2 Xbox music says 48,000 Hz,
   the Burnout 3 prototype's crash streams say 32,000 Hz.

The 0x080E payload, little- or big-endian like every RWA record (a memory image
moved by RwStreamRead; sniffed, never assumed):

    +0x00  u32  serialized size of what follows +0x14 (the self-check below)
    +0x04  u32  0x14, 0x10, 0x24 (constant on every held bank; checked)
    +0x10  u32  (unmodelled)
    +0x14  RwaStreamFormat, 44 bytes:
             uniqueID {uuid*, name*, flags}   dead pointers = presence flags
             noSegments, segments*, noSubStreams, subStreams*,
             sectorSize, streamBlockSize (the packet), dataOffset, flags
           then its UUID (16) and NUL-terminated name padded to 16, if flagged
    then noSegments x RwaStreamSegmentFormat, 32 bytes:
             uniqueID, subStreamSizes*, noMarkers, markers*, stride, offset
           then per segment: noSubStreams x u32 subStreamSizes, the
           markers, its UUID and name
    then noSubStreams x RwaSubStreamFormat, 40 bytes:
             uniqueID, samplePerFrame, stride, waveFormat*,
             u16 channelInterleaveSize, u16 audioFrameSize,
             u16 repeatChannels, u16 pad, streamBlockSize, streamBlockOffset
    then noSubStreams x serialized RwaWaveFormat (28 bytes, its data-type UUID,
           its misc data), each rounded up to 16 bytes; the misc data is
           kept (`WaveFormat.misc`): 96 bytes on each of the 168 held
           GCNADPCM substreams, a DSP ADPCM channel header (lane gcnadpcm),
           and none on the 5,022 held VAG, PCM and XADPCM substreams
    then the substreams' UUIDs, then their names (padded to 16)

Field names and sizes are the `RwaStream*` / `RwaWaveFormat` records of
Burnout Revenge's PS2 `.mdebug` type dump
(`Reversing/Documentation/mdebug_revenge_rwa.json`), which is a later RWA than
Burnout 2's; the *sizes* match the Xbox banks exactly and the fields this module
relies on (counts, packet size, slice offset and size, substream byte sizes,
rate, channels, bit depth, codec UUID) are each cross-checked against another
field or against the payload extent. `channelInterleaveSize` is 4 bytes on
every XADPCM substream, 2 on PCM, 4,096 on VAG and GCNADPCM, and
`repeatChannels` is the number of interleave units per channel in one slice:
`streamBlockSize == repeatChannels * channelInterleaveSize * channels` on
5,190 of 5,190 held substream records, every codec. `samplePerFrame` (7 for
XADPCM, 28 VAG, 14 GCNADPCM, 1 PCM) is kept raw; for XADPCM it is not the
block's sample count.

**Self-check.** The walk must end exactly at `0x14 + size`; the substream's
`RwaWaveFormat.length` must equal segment 0's `subStreamSizes[i]`; the slice
must lie inside the packet and equal `repeatChannels * channelInterleaveSize *
channels`; every segment must be whole packets. A dictionary that fails any of
these is refused, so a wrong field order cannot decode. (`dataOffset` equals
the file offset of the `0x080F` payload on every held bank; the payload is
handed in already located, so it is not re-checked here.)

**The codec** is Xbox ADPCM: per channel a 4-byte header (i16 predictor, u8
step index 0–88, u8 0) and 32 bytes of IMA nibbles, low nibble first; channels
interleave in 4-byte words, so a stereo block is 72 bytes. A block yields 64
samples per channel: the header predictor, then 63 nibbles — the 64th nibble is
not decoded. IMA step/index tables and the expansion arithmetic are the public
IMA/DVI ADPCM ones (the shift-and-add form). Measured, not assumed: Burnout 2's
encoder carries the step index after 63 nibbles and Burnout 3's after 64, yet
both decode at 64 samples per block — against PCM twins of the same streams a
65-sample block drifts off the twin within seconds and a 64-sample block holds
a fixed lag at |corr| 0.99+ (lane xadpcm, receipts/twin-pcm.json and
receipts/b3-block-probe.json).

**Provenance.** The packet rule was first stated to this project by the MIT
Burnout 2 recompilation (timftw21/burnout2-recompilation, commit 020ebf03,
`knowledge/audio.txt`, copied there from its predecessor's
`tools/playability/host_audio.py`; MIT, (c) 2026 b2_recomp contributors). **No
code was adapted from it**: that implementation reads fixed file offsets
(0x40, 0x4C, 0x98 + 4i), pattern-searches the descriptor records and searches
the dictionary for a known rate; this module walks the record by its type, and
reads every one of those values as a named field.

Stdlib-only, like `rwaudio`.
"""
import array
import struct
from ..core import decodecontrol
from ..model.audio import interleaved

# -------------------------------------------------------------- the codec ----
#: IMA/DVI ADPCM step table (public standard), 89 entries.
STEP = (7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37,
        41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173,
        190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658,
        724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066,
        2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
        6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289,
        16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767)
#: IMA index adjustment by the nibble's low three bits.
INDEX = (-1, -1, -1, -1, 2, 4, 6, 8)

CHANNEL_BLOCK = 36          # bytes per channel per block
SAMPLES_PER_BLOCK = 64      # header sample + 63 decoded nibbles
NIBBLES_PER_BLOCK = 63
MAX_INDEX = 88


class XAdpcmError(Exception):
    """The data is not Xbox ADPCM in the layout stated. Says where."""


def expand(nibble, step):
    """IMA difference for one nibble: the shift-and-add form of the standard."""
    diff = step >> 3
    if nibble & 1:
        diff += step >> 2
    if nibble & 2:
        diff += step >> 1
    if nibble & 4:
        diff += step
    return -diff if nibble & 8 else diff


def _build_tables():
    """Per (step index, byte): both nibbles' differences and the indices after
    each, so the inner loop does one lookup per byte. Clamping the predictor
    still happens per sample, between the two nibbles."""
    pair = []
    single = []
    for idx in range(MAX_INDEX + 1):
        row = []
        srow = []
        for byte in range(256):
            lo, hi = byte & 15, byte >> 4
            d1 = expand(lo, STEP[idx])
            i1 = min(MAX_INDEX, max(0, idx + INDEX[lo & 7]))
            d2 = expand(hi, STEP[i1])
            i2 = min(MAX_INDEX, max(0, i1 + INDEX[hi & 7]))
            row.append((d1, d2, i2))
            srow.append((d1, i1))
        pair.append(row)
        single.append(srow)
    return pair, single


_PAIR, _SINGLE = _build_tables()


#: Channel blocks per piece of `_mono_pieces`: 16,384 samples.
_PIECE_BLOCKS = 256


def _mono_pieces(stream, nblocks, first_block=0):
    """`nblocks` 36-byte channel blocks, as `array('h')` pieces."""
    pair = _PAIR
    single = _SINGLE
    unpack = struct.unpack_from
    for piece in range(0, nblocks, _PIECE_BLOCKS):
        decodecontrol.poll()
        out = []
        append = out.append
        for b in range(piece, min(piece + _PIECE_BLOCKS, nblocks)):
            o = b * CHANNEL_BLOCK
            p, idx, res = unpack("<hBB", stream, o)
            if idx > MAX_INDEX:
                raise XAdpcmError("block %d: step index %d is outside 0-88"
                                  % (first_block + b, idx))
            append(p)
            for byte in stream[o + 4:o + 35]:
                d1, d2, idx = pair[idx][byte]
                p += d1
                if p > 32767:
                    p = 32767
                elif p < -32768:
                    p = -32768
                append(p)
                p += d2
                if p > 32767:
                    p = 32767
                elif p < -32768:
                    p = -32768
                append(p)
            d1, idx = single[idx][stream[o + 35]]   # 63rd nibble: low half only
            p += d1
            if p > 32767:
                p = 32767
            elif p < -32768:
                p = -32768
            append(p)
        yield array.array("h", out)


def split_channels(data, channels):
    """An interleaved Xbox ADPCM stream → one mono 36-byte-block stream per
    channel. Exact because a block is `9 * channels` 4-byte words whose
    channel is the word index modulo `channels` (headers included)."""
    if channels == 1:
        return [bytes(data)]
    words = memoryview(bytes(data)).cast("I")
    return [words[c::channels].tobytes() for c in range(channels)]


def lanes(data, channels=2):
    """`(frames, one iterator of array('h') pieces per channel)` of a stream,
    for `model.audio.interleaved`. Nothing is decoded until it is read."""
    if channels < 1:
        raise XAdpcmError("channel count %d" % channels)
    block = CHANNEL_BLOCK * channels
    nblocks = len(data) // block
    data = bytes(data[:nblocks * block])
    return nblocks * SAMPLES_PER_BLOCK, [
        _mono_pieces(s, nblocks) for s in split_channels(data, channels)]


def decode(data, channels=2):
    """Xbox ADPCM bytes → interleaved signed 16-bit samples, an `array('h')`.

    A trailing partial block is ignored, not guessed, as `decode_vag` does.
    """
    return interleaved(*lanes(data, channels))


def frames(nbytes, channels=2):
    """Frames a stream of `nbytes` holds, without decoding it."""
    return (nbytes // (CHANNEL_BLOCK * max(1, channels))) * SAMPLES_PER_BLOCK


# ----------------------------------------------------- the stream format ----
HEAD = 0x14                     # the format record starts here in 0x080E
HEAD_CONSTANTS = (0x14, 0x10, 0x24)
STREAM_FORMAT_SIZE = 44         # RwaStreamFormat
SEGMENT_FORMAT_SIZE = 32        # RwaStreamSegmentFormat
SUBSTREAM_FORMAT_SIZE = 40      # RwaSubStreamFormat
MARKER_SIZE = 20                # RwaStreamSegmentMarker
WAVE_FORMAT_SIZE = 28           # RwaWaveFormat
ALIGN = 16                      # _rwaGblockAlign: names and wave formats

XADPCM_UUID = "632fa22b11dd458faa27a5c346e9790e"


class StreamFormatError(Exception):
    """The 0x080E record did not walk exactly. The message says where."""


def _pad(n):
    return (n + ALIGN - 1) & ~(ALIGN - 1)


class _Walk(object):
    __slots__ = ("blob", "end", "off")

    def __init__(self, blob, endian, off):
        self.blob = blob
        self.end = endian
        self.off = off

    def take(self, fmt):
        fmt = self.end + fmt
        size = struct.calcsize(fmt)
        if self.off + size > len(self.blob):
            raise StreamFormatError("record runs past the dictionary at +0x%X"
                                    % self.off)
        v = struct.unpack_from(fmt, self.blob, self.off)
        self.off += size
        return v

    def uuid(self):
        if self.off + 16 > len(self.blob):
            raise StreamFormatError("UUID at +0x%X runs past the dictionary"
                                    % self.off)
        tl, tm, th = struct.unpack_from(self.end + "IHH", self.blob, self.off)
        key = "%08x%04x%04x%s" % (tl, tm, th,
                                  self.blob[self.off + 8:self.off + 16].hex())
        self.off += 16
        return key

    def name(self):
        stop = self.blob.find(b"\0", self.off)
        if stop < 0:
            raise StreamFormatError("unterminated name at +0x%X" % self.off)
        text = self.blob[self.off:stop].decode("latin1")
        self.off += _pad(stop - self.off + 1)
        return text


class WaveFormat(object):
    #: `misc` is the misc data's bytes (b"" when the record has none): kept
    #: because a GCNADPCM substream's misc data is its DSP ADPCM channel
    #: header, coefficients and initial history (see `rwaudio.gcn_header`).
    __slots__ = ("sample_rate", "length", "bit_depth", "channels", "flags",
                 "data_type", "misc_size", "offset", "misc")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


class SubStream(object):
    __slots__ = ("index", "name", "uuid", "sample_per_frame", "stride",
                 "interleave", "frame_size", "repeat", "block_size",
                 "block_offset", "wave", "offset")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def sample_rate(self):
        return self.wave.sample_rate

    @property
    def channels(self):
        return self.wave.channels


class Segment(object):
    __slots__ = ("name", "uuid", "sizes", "markers", "stride", "offset")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


class StreamFormat(object):
    """A walked 0x080E record. Offsets are relative to the 0x080E payload."""

    __slots__ = ("endian", "size", "name", "uuid", "sector_size",
                 "block_size", "data_offset", "flags", "segments",
                 "substreams", "consumed")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def codecs(self):
        return sorted(set(s.wave.data_type for s in self.substreams))


def read_stream_format(blob, known_uuids=None):
    """A 0x080E payload → StreamFormat. Raises StreamFormatError on any
    inexact walk. `known_uuids` maps data-type UUID keys to codec names
    (rwaudio.DATA_TYPES); an unknown one is kept as its key."""
    known_uuids = known_uuids or {XADPCM_UUID: "XADPCM"}
    if len(blob) < HEAD + STREAM_FORMAT_SIZE:
        raise StreamFormatError("dictionary is %d bytes" % len(blob))
    for endian in ("<", ">"):
        if struct.unpack_from(endian + "3I", blob, 4) == HEAD_CONSTANTS:
            break
    else:
        raise StreamFormatError("+0x04..+0x0F is not 0x14, 0x10, 0x24 in "
                                "either byte order")
    size, = struct.unpack_from(endian + "I", blob, 0)
    w = _Walk(blob, endian, HEAD)
    (uuid_p, name_p, _uflags, nseg, _seg_p, nsub, _sub_p, sector, block,
     data_off, flags) = w.take("11I")
    if not (1 <= nsub <= 64 and 1 <= nseg <= 4096 and block > 0):
        raise StreamFormatError("implausible counts: %d segments, %d "
                                "substreams, packet %d" % (nseg, nsub, block))
    uuid = w.uuid() if uuid_p else None
    name = w.name() if name_p else None

    # Grouped, not per record: every segment's struct, then every segment's
    # subStreamSizes, then every UUID, then every name. Measured on the
    # 30-segment Burnout 3 demo DJRACE.RWS, where the walk ends exactly.
    seg_heads = [w.take("3I5I") for _ in range(nseg)]
    if any(h[4] for h in seg_heads):
        # No held bank has a marker, so where their records go is unmeasured;
        # refusing is better than a walk that only happens to end right.
        raise StreamFormatError("segment markers present (%d): their layout "
                                "is not measured on any held bank"
                                % sum(h[4] for h in seg_heads))
    seg_sizes = [list(w.take("%dI" % nsub)) for _ in seg_heads]
    seg_uuids = [w.uuid() if h[0] else None for h in seg_heads]
    seg_names = [w.name() if h[1] else None for h in seg_heads]
    segments = [Segment(name=n, uuid=u, sizes=s, markers=(), stride=h[6],
                        offset=h[7])
                for h, s, u, n in zip(seg_heads, seg_sizes, seg_uuids,
                                      seg_names)]

    subs = []
    for i in range(nsub):
        at = w.off
        (u_p, n_p, _f, spf, stride, _wf_p, inter, fsize, rep, _pad16, sblock,
         soff) = w.take("3I3I4H2I")
        subs.append([i, u_p, n_p, spf, stride, inter, fsize, rep, sblock, soff,
                     at])
    for s in subs:
        at = w.off
        rate, dt_p, length = w.take("3I")
        depth, chans = w.take("2B")
        w.take("H")
        misc_p, misc_size = w.take("2I")
        wflags, _res = w.take("2B")
        w.take("H")
        dtype = None
        if dt_p:
            key = w.uuid()
            dtype = known_uuids.get(key, key)
        misc = b""
        if misc_p:
            if w.off + misc_size > len(blob):
                raise StreamFormatError("misc data at +0x%X claims %d bytes"
                                        % (w.off, misc_size))
            misc = bytes(blob[w.off:w.off + misc_size])
            w.off += misc_size
        w.off = at + _pad(w.off - at)
        s.append(WaveFormat(sample_rate=rate, length=length, bit_depth=depth,
                            channels=chans, flags=wflags, data_type=dtype,
                            misc_size=misc_size, offset=at, misc=misc))
    uuids = [w.uuid() if s[1] else None for s in subs]
    names = [w.name() if s[2] else None for s in subs]

    if w.off != HEAD + size:
        raise StreamFormatError("walk ended at +0x%X, the record says +0x%X"
                                % (w.off, HEAD + size))

    substreams = []
    for s, u, n in zip(subs, uuids, names):
        (i, _u, _n, spf, stride, inter, fsize, rep, sblock, soff, at,
         wave) = s
        if not (0 < sblock <= stride and soff + stride <= block):
            raise StreamFormatError(
                "substream %d: slice %d+%d (stride %d) does not fit the "
                "%d-byte packet" % (i, soff, sblock, stride, block))
        if sblock != rep * inter * wave.channels:
            raise StreamFormatError(
                "substream %d: slice %d != %d interleave units x %d bytes x "
                "%d channels" % (i, sblock, rep, inter, wave.channels))
        substreams.append(SubStream(
            index=i, name=n, uuid=u, sample_per_frame=spf, stride=stride,
            interleave=inter, frame_size=fsize, repeat=rep, block_size=sblock,
            block_offset=soff, wave=wave, offset=at))
    for s in substreams:
        # The wave format's length is the *first* segment's size: equal on
        # every held bank, single- or multi-segment.
        if s.wave.length != segments[0].sizes[s.index]:
            raise StreamFormatError(
                "substream %d: wave format says %d bytes, segment 0 says %d"
                % (s.index, s.wave.length, segments[0].sizes[s.index]))
    for k, seg in enumerate(segments):
        if seg.stride % block:
            raise StreamFormatError("segment %d: %d bytes is not a whole "
                                    "number of %d-byte packets"
                                    % (k, seg.stride, block))
    return StreamFormat(endian=endian, size=size, name=name, uuid=uuid,
                        sector_size=sector, block_size=block,
                        data_offset=data_off, flags=flags, segments=segments,
                        substreams=substreams, consumed=w.off)


# ------------------------------------------------- un-packetizing a stream ---
def segment_capacity(fmt, index, segment):
    """Bytes of substream `index` the packets of `segment` can hold."""
    return (fmt.segments[segment].stride // fmt.block_size
            * fmt.substreams[index].block_size)


def extent(fmt, index, segment, held=None):
    """Bytes of substream `index` in one segment: its stated size, or what the
    segment's packets hold if that is less.

    `held` is for a file that is cut: the bytes of the payload that are there.
    The answer is then what every channel has, so that they end together.
    """
    sub, seg = fmt.substreams[index], fmt.segments[segment]
    want = min(seg.sizes[index], segment_capacity(fmt, index, segment))
    if held is None or held >= seg.offset + seg.stride:
        return want
    packets, rest = divmod(max(0, held - seg.offset), fmt.block_size)
    part = max(0, min(rest - sub.block_offset, sub.block_size))
    ch, unit = sub.wave.channels or 1, sub.interleave or 1
    units, over = divmod(part, unit * ch)
    # A unit of a few bytes is one sample; a part of it is nothing.
    over = max(0, over - (ch - 1) * unit) if unit > 8 else 0
    return min(want, packets * sub.block_size + (units * unit + over) * ch)


def substream_bytes(payload, fmt, index, segment=None, cut=False):
    """The bytes of substream `index`, gathered out of every packet of one
    segment (or of every segment, in order, when `segment` is None).

    A segment yields `min(stated size, what its packets hold)`: on 119 of the
    226 Burnout 2 Xbox banks the stated size runs past the last packet, and
    nothing in the payload carries the difference, so it is not invented.
    `shortfall()` reports it. Raises StreamFormatError when the payload is
    shorter than the segment extent the format states — a truncated copy of
    the file, which is a fact about that copy. With `cut`, what is there is
    given (`extent`).
    """
    sub = fmt.substreams[index]
    segs = range(len(fmt.segments)) if segment is None else (segment,)
    out = bytearray()
    for k in segs:
        seg = fmt.segments[k]
        if seg.offset + seg.stride > len(payload) and not cut:
            raise StreamFormatError(
                "segment %d ends at payload byte %d; the payload holds %d "
                "(truncated copy)" % (k, seg.offset + seg.stride, len(payload)))
        want = extent(fmt, index, k, len(payload) if cut else None)
        base = seg.offset + sub.block_offset
        got = 0
        while got < want:
            decodecontrol.poll()
            take = min(sub.block_size, want - got)
            out += payload[base:base + take]
            got += take
            base += fmt.block_size
    return bytes(out)


def channel_bytes(payload, fmt, index, segment, cut=False):
    """One segment of substream `index`, split into its channels: a list of
    `channels` byte strings, each that channel's own continuous stream.

    Codec-neutral; what `rwaudio.MusicBank` uses for VAG and PCM. Inside every
    packet slice the channels alternate in units of `channelInterleaveSize`
    bytes, `repeatChannels` times (unit `u` of channel `c` at
    `(u * channels + c) * interleave`), so the whole slices of a segment,
    concatenated, are one unit-interleaved stream: unit `k` belongs to
    channel `k % channels`. Each channel holds `size // channels` bytes of the
    segment's stated size (capped by what its packets hold, as in
    `substream_bytes`), and is cut there.

    **Why whole slices and not `substream_bytes`:** a segment whose size is not
    a whole number of slices ends in a partial slice, and that slice keeps the
    full-slice layout. Measured on every held VAG bank (lane musicfields,
    receipts/tail-probe.json): with one 4,096-byte unit per channel per slice,
    a remainder of `r` bytes puts `r / 2` bytes at the head of *each* channel's
    unit, padded with silent `00 02` blocks — not `r` contiguous bytes, which
    is what `substream_bytes` returns and would hand channel 1 the tail of
    channel 0's padding. With 2-byte PCM units the two readings coincide.
    """
    size, channels = channel_lanes(payload, fmt, index, segment, cut)
    return [b"".join(pieces) for pieces in channels]


#: Bytes of one channel per piece of `channel_lanes`.
_LANE_PIECE = 1 << 16


def channel_lanes(payload, fmt, index, segment, cut=False):
    """`(bytes per channel, one iterator of byte pieces per channel)`: what
    `channel_bytes` joins, for a decoder that takes a stream piece by piece.
    Every piece but the last is a whole number of the channel's units."""
    sub = fmt.substreams[index]
    seg = fmt.segments[segment]
    ch = sub.wave.channels or 1
    inter = sub.interleave
    if not inter or sub.block_size % (inter * ch):
        raise StreamFormatError(
            "substream %d: %d-byte slice is not whole %d-byte units of %d "
            "channels" % (index, sub.block_size, inter, ch))
    if seg.offset + seg.stride > len(payload) and not cut:
        raise StreamFormatError(
            "segment %d ends at payload byte %d; the payload holds %d "
            "(truncated copy)" % (segment, seg.offset + seg.stride, len(payload)))
    want = extent(fmt, index, segment, len(payload) if cut else None)
    per = want // ch
    return per, [_lane_pieces(payload, fmt, sub, seg.offset + sub.block_offset,
                              -(-want // sub.block_size), per, c)
                 for c in range(ch)]


def _lane_pieces(payload, fmt, sub, base, nslices, per, channel):
    ch = sub.wave.channels or 1
    inter = sub.interleave
    # Slices per piece, so that a piece is about `_LANE_PIECE` bytes.
    step = max(1, _LANE_PIECE * ch // sub.block_size)
    left = per
    for first in range(0, nslices, step):
        decodecontrol.poll()
        data = b"".join(
            payload[base + k * fmt.block_size:
                    base + k * fmt.block_size + sub.block_size]
            for k in range(first, min(first + step, nslices)))
        if ch == 1:
            part = data
        elif inter in (1, 2, 4, 8):
            part = memoryview(data)[:len(data) // (inter * ch)
                                    * inter * ch].cast(
                {1: "B", 2: "H", 4: "I", 8: "Q"}[inter])[channel::ch].tobytes()
        else:
            part = b"".join(data[u:u + inter] for u in
                            range(channel * inter, len(data), inter * ch))
        yield part if len(part) <= left else part[:left]
        left -= min(left, len(part))


def shortfall(fmt, index):
    """Stated bytes of substream `index` that no packet holds, over all
    segments. Zero on a bank whose sizes fit its packets."""
    return sum(max(0, seg.sizes[index] - segment_capacity(fmt, index, k))
               for k, seg in enumerate(fmt.segments))


def check_xadpcm(sub):
    """Refuse a substream whose own format fields do not describe Xbox ADPCM
    as this module decodes it: 4-bit, 4-byte channel interleave."""
    w = sub.wave
    if w.data_type != "XADPCM":
        raise XAdpcmError("substream %d is %s, not XADPCM"
                          % (sub.index, w.data_type))
    if w.bit_depth != 4 or sub.interleave != 4 or not w.channels:
        raise XAdpcmError(
            "substream %d: bit depth %s, channel interleave %s, %s channels "
            "-- not the 4-bit, 4-byte-interleaved layout this decodes"
            % (sub.index, w.bit_depth, sub.interleave, w.channels))


def decode_substream(payload, fmt, index, segment=None, cut=False):
    """`(samples, sample_rate, channels)` for one XADPCM substream, all
    segments in order unless `segment` names one."""
    sub = fmt.substreams[index]
    check_xadpcm(sub)
    ch = sub.wave.channels
    segs = range(len(fmt.segments)) if segment is None else (segment,)
    samples = array.array("h")
    for k in segs:              # per segment, so a ragged end cannot misalign
        decodecontrol.poll()
        part = decode(substream_bytes(payload, fmt, index, k, cut), ch)
        if samples:
            samples.extend(part)
        else:
            samples = part
    return samples, sub.wave.sample_rate, ch


def pcm_bytes(samples):
    """Little-endian 16-bit PCM of a sample list (for WAV writers and tests)."""
    a = array.array("h", samples)
    if a.itemsize != 2:                                    # pragma: no cover
        raise XAdpcmError("platform short is not 16-bit")
    import sys
    if sys.byteorder != "little":                          # pragma: no cover
        a.byteswap()
    return a.tobytes()
