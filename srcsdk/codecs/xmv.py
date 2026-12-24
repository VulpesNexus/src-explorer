"""srcsdk.codecs.xmv — Microsoft's Xbox video container (`.XMV`).

Burnout 3's and Burnout Revenge's Xbox discs put every attract movie, unlock
sting and crash-highlight replay in one: **631 files, 5.9 GB**, under `OVID\\`
and `TRACKS\\`. The extension is shared with something else entirely — 540
further `.xmv` on the Xbox 360 discs are ASF, and open with the ASF header GUID
-- so this codec identifies by the container's own tag and never by the name.
Three of the 631 are not named `.xmv` at all (`CrtGames.xmv.old` and two
siblings in the June 2004 prototype), which is the same rule read backward.

**Re-measured 2026-11-13; every "631" and "48,617" below is the 2026-08-19
walk and is kept as written.** The corpus now holds **759** files carrying
the tag: the 631, plus 118 on `Burnout 3 (Prototype) (RF) (2004-07-28)
(Xbox)`, which joined on 2026-10-17, plus 10 under *Reference Only*. Over all
759, by this module's own `parse`: 759 read to their last byte with no
problem, version 4 on 759, the extradata word on 759, 55,926 packets, the
frame walk tiling 55,887 of the 55,887 packets that declare frames, and 61
with an audio track. 1,374 names end `.xmv` (756 of them tagged, 615 ASF, 3
zero-byte); 75 of the new names are the ASF files of the Xbox 360 PAL
pressing `213B2D4C`, which joined on 2026-09-03. The 759 files total 4.61 GB.

**"5.9 GB" above is wrong, and is kept only as what was written.** The same
re-measurement, restricted to the builds held on 2026-08-19, returns that
walk's own figures exactly (631 files, 48,617 packets, 52 with audio) and
4.05 GB for those 631 files. An instrument that reproduces every other number
of the walk and not this one says the number was mistaken, not the corpus
changed; how 5.9 was arrived at is not recorded.

The file header
---------------
    +0   u32   next packet size
    +4   u32   this packet size
    +8   u32   max packet size
    +12  char[4]  `xobX`      -- the tag, on 631 of 631
    +16  u32   version        -- 4 on 631 of 631
    +20  u32   width          -- 640, 512, 320 …
    +24  u32   height
    +28  u32   duration, milliseconds
    +32  u16   audio track count  -- 0 on 579 files, 1 on 52
    +34  u16   (padding)
    +36  audio track descriptors, 12 bytes each: a WAVEFORMAT

**The file header lives inside the first packet.** It is not a preamble the
chain follows: packet 0's own header begins at `+36 + 12 * tracks`, and every
size identity below has to account for that or it fails by exactly 36 bytes on
one packet per file.

The packet, as the corpus settles it
-------------------------------------
    +0   u32   size of the next packet
    +4   u32   video word: size bits 0–22, frame count bits 23–30,
               extradata bit 31
    +8   u32   this packet's duration, milliseconds
    +12  u32   audio payload size          x one per declared track
    ...        the video region, then one audio run per track, in track order

and the identity that holds it together, on **48,617 of 48,617 packets in 631
of 631 files, with zero slack anywhere**:

    (bytes of this packet the file header took) + 12
        + video_size + sum(audio_size)  ==  this packet's size

**`video_size` counts from +12, not from the end of the header.** It therefore
covers the audio size slots as well as the video, and the video region is
`[+12 + 4*tracks, +12 + video_size)` — four bytes shorter per declared track
than the field reads. That single clause is what this module got wrong until
2026-08-19; see `packet_header_length`.

What this codec claims
-----------------------
**The packet chain tiles every file exactly**: walking `next_packet_size` from
the first packet lands on the final byte of all 631, 48,617 packets, no
overflow anywhere.

**The video region's offset and length are exact.** The identity above leaves
zero slack in every packet of every file — including the 52 that carry audio,
which the previous reading overflowed.

**The audio is linear PCM and it is exported.** All 52 audio-bearing files
declare one track of WAVE format tag 1, 2 channels, 44,100 Hz, 16-bit, and the
per-packet size field is a byte count after all: the bytes of PCM belonging to
this packet's slice of the timeline, reproduced exactly by

    floor(cumulative_ms * rate / 1000) * block
      - floor(previous_ms   * rate / 1000) * block

on **5,681 of 5,681 packets**. The field the old reading called "not a byte
count" was the packet *duration* one slot earlier — 101, 132, 100 are
milliseconds, and 101 ms of 44.1 kHz stereo 16-bit is the 17,816 bytes the
next field states.

**The video region's substructure is established too.** Bit 31 of the video
word is set on packet 0 of every file and on no other packet (631 of 631); it
introduces one 4-byte extradata word. **That word is WMV2 decoder
configuration**, not a container field: FFmpeg's `libavformat/xmv.c` unpacks
it as `mspel` (bit 0), `loop_filter` (1), `abt` (2), `j_type` (3),
`top_left_mv` (4), `per_mb_rl` (5) and a 3-bit `slice_count` (6–8), and
repacks those into standard WMV2 extradata. It belongs to the encoded stream,
so a byte-exact export keeps it where it lies and a repacker carries it
verbatim rather than computing it. After it, 4-byte frame headers walk the
region with `stride = (h & 0x1FFFF) * 4 + 8` and `timestamp_ms = h >> 17`, and
the walk consumes exactly the declared number of frames and then zeros, on
**48,578 of 48,578 packets that declare any**. The trailing zeros are real --
86,943,044 bytes of them corpus-wide — and they are inside the video region,
so a byte-exact export keeps them.

What this codec still refuses to claim
---------------------------------------
**The video codec is not named.** The container declares dimensions, a
duration and a version, and **no codec identifier**. The convention for
version 4 is widely held to be WMV2, and this SDK has no way to check that
from these bytes, so the export takes a neutral extension and the sidecar says
what it is: the video region of an Xbox XMV, byte for byte. Borrowing `.wmv`
for a stream that is not in an ASF container would produce a file that names a
format it is not.

Read-only. `build()` refuses: the container is fully specified here and the
video codec is not, so this SDK can describe an XMV writer and cannot yet
supply the elementary stream one would need. See
`Reversing/Documentation/VIDEO_AUTHORING_FEASIBILITY.md`.
"""
import struct

from .base import Codec, register
from ..bin.binio import BinaryError
from ..core import outline as outline_mod
from ..core import preview, provenance, videostream
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted

TAG = b"xobX"
TAG_OFFSET = 12
FILE_HEADER = 36            # up to and including the audio track count word
TRACK_DESCRIPTOR = 12
#: Low 23 bits of the packet's video word, counted from +12.
VIDEO_SIZE_MASK = 0x007FFFFF
#: Bits 23-30: how many coded frames this packet's video region holds.
FRAME_COUNT_SHIFT, FRAME_COUNT_MASK = 23, 0xFF
#: Bit 31: this packet's video region opens with a 4-byte extradata word.
EXTRADATA_BIT = 0x80000000
EXTRADATA_BYTES = 4

#: The fixed part of a packet header: next size, video word, duration.
PACKET_FIXED = 12
#: One 4-byte audio size slot per declared track follows it.
AUDIO_SLOT = 4

#: `WAVE_FORMAT_PCM`. The only tag any corpus file declares.
WAVE_FORMAT_PCM = 1

#: The per-frame header inside the video region, and how it packs.
FRAME_STRIDE_MASK, FRAME_STRIDE_UNIT, FRAME_HEADER = 0x1FFFF, 4, 8
FRAME_TIMESTAMP_SHIFT = 17

CLAIMS = (
    provenance.Claim(
        "xmv.chain",
        "An Xbox XMV is a chain of packets, each declaring the size of the "
        "next, and the chain tiles the file exactly.",
        provenance.OBS, ("Xbox EA-091 Retail", "Xbox EA-118 Retail",
                         "Xbox 2004-11-03 Demo", "Xbox 2004-06-22 Prototype"),
        "631 of 631 corpus files, 48,617 packets: walking next_packet_size "
        "from the first packet lands on the last byte of the file, with no "
        "packet overflowing its declared size.",
        "python -m srcsdk.tools.videodump --corpus",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "xmv.packet_identity",
        "A packet is exactly its 12-byte fixed header, one 4-byte audio size "
        "slot per declared track, a video region, and one audio run per "
        "track -- with the video word's size counting from +12, so that it "
        "covers the audio size slots too.",
        provenance.OBS, ("Xbox EA-091 Retail", "Xbox EA-118 Retail",
                         "Xbox 2004-11-03 Demo"),
        "48,617 of 48,617 packets in 631 of 631 files: file-header bytes + "
        "12 + video_size + sum(audio_size) equals the declared packet size "
        "with zero slack. The reading this replaced -- an 8-byte fixed header "
        "with one slot reserved even for no track -- agrees only where the "
        "track count is zero, and read four bytes of the audio size field as "
        "video on every packet of the 52 files that carry audio.",
        "python -m srcsdk.tools.videodump --corpus --verify",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "xmv.audio_pcm",
        "An XMV audio track is linear PCM, and the per-packet audio size "
        "field is its byte count.",
        provenance.OBS, ("Xbox EA-091 Retail", "Xbox EA-118 Retail"),
        "All 52 audio-bearing corpus files declare WAVE format tag 1, 2 "
        "channels, 44,100 Hz, 16-bit. On 5,681 of 5,681 packets the declared "
        "size equals floor(cumulative_ms * rate / 1000) * block_align minus "
        "the same quantity for the preceding packet -- whole sample frames of "
        "exactly that format, accumulated without drift. The PS2 twin of the "
        "same movie corroborates the timeline independently: COMPLOCK.M2V is "
        "509 coded pictures at 29.97 fps against COMPLOCK.XMV's 510 frames "
        "over 16,964 ms of packet duration.",
        "python -m srcsdk.tools.videodump --corpus --verify --private",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "xmv.frames",
        "The video region opens with a 4-byte extradata word on packet 0 "
        "only, and the rest of it is a walk of 4-byte frame headers of stride "
        "(h & 0x1FFFF) * 4 + 8, followed by zero padding.",
        provenance.OBS, ("Xbox EA-091 Retail", "Xbox EA-118 Retail",
                         "Xbox 2004-11-03 Demo"),
        "The extradata bit is set on packet 0 and on no other packet in 631 "
        "of 631 files. The walk consumes exactly the declared frame count and "
        "then only zero bytes on 48,578 of 48,578 packets that declare any -- "
        "86,943,044 padding bytes in total, every one of them zero.",
        "python -m srcsdk.tools.videodump --corpus --verify",
        witnesses=(provenance.BURNOUT,)),
)


class AudioTrack(object):
    """One declared audio track: a WAVEFORMAT, read and reported."""

    __slots__ = ("index", "compression", "channels", "sample_rate",
                 "bits_per_sample", "flags")

    def __init__(self, index, compression, channels, sample_rate,
                 bits_per_sample, flags):
        self.index = index
        self.compression = compression
        self.channels = channels
        self.sample_rate = sample_rate
        self.bits_per_sample = bits_per_sample
        self.flags = flags

    @property
    def is_pcm(self):
        return self.compression == WAVE_FORMAT_PCM

    @property
    def block_align(self):
        """Bytes per sample frame. 0 when the descriptor states no width."""
        return self.channels * (self.bits_per_sample // 8)

    @property
    def codec_name(self):
        """The payload's format, or `""` for a tag nothing here has measured.

        Empty is a measurement, not a gap: the extent stays exact either way.
        """
        return "Linear PCM" if self.is_pcm else ""

    @property
    def extension(self):
        return ".pcm" if self.is_pcm else videostream.NEUTRAL_EXT

    def describe(self):
        return "%s, %d ch, %d Hz, %d-bit" % (
            self.codec_name or "WAVE format tag %d" % self.compression,
            self.channels, self.sample_rate, self.bits_per_sample)


class Packet(object):
    """One packet: where its video region is, and where each audio run is."""

    __slots__ = ("offset", "size", "header_offset", "video_offset",
                 "video_size", "audio", "frames", "duration_ms", "has_extra",
                 "frame_bytes", "padding")

    def __init__(self, offset, size, header_offset, video_offset, video_size,
                 audio, frames, duration_ms, has_extra):
        self.offset = offset
        self.size = size
        #: Where this packet's own 12-byte header starts. Equal to `offset`
        #: for every packet but the first, whose header the file header
        #: precedes.
        self.header_offset = header_offset
        self.video_offset = video_offset
        #: **The region's length, not the field.** The video word's size
        #: counts from +12 and so includes the audio size slots; this is that
        #: number less `AUDIO_SLOT * tracks`.
        self.video_size = video_size
        #: `[(offset, length)]`, one per declared track, in track order.
        self.audio = tuple(audio)
        #: Bits 23–30 of the video word: coded frames in this region.
        self.frames = frames
        #: Milliseconds of timeline this packet covers.
        self.duration_ms = duration_ms
        #: Bit 31: the region opens with a 4-byte extradata word.
        self.has_extra = has_extra
        #: Bytes the frame walk consumed, and the zero padding after it.
        #: `-1` for both when the walk did not tile the region.
        self.frame_bytes = -1
        self.padding = -1

    @property
    def audio_bytes(self):
        return sum(n for _o, n in self.audio)

    @property
    def slack(self):
        """Bytes of this packet nothing above accounts for. Zero, everywhere."""
        return self.size - ((self.video_offset - self.offset) + self.video_size
                            + self.audio_bytes)


class XmvMovie(object):
    """A parsed `.XMV`: the header's fields and the packet chain."""

    def __init__(self, size):
        self.size = size
        self.version = 0
        self.width = 0
        self.height = 0
        self.duration_ms = 0
        self.tracks = []
        self.packets = []
        self.consumed = 0
        self.problem = ""
        self.truncated = False
        #: Where the packet the file ends in, or before, would end.
        self.ends_at = 0
        #: The 4-byte word packet 0's extradata bit introduces, or `None`.
        #: A writer must carry it; nothing here interprets it.
        self.extradata = None
        #: How many packets the frame walk tiled, of how many declare frames,
        #: and the zero padding it found inside the video regions.
        self.frames_tiled = 0
        self.frames_declaring = 0
        self.video_padding = 0
        #: How many audio size fields the cumulative-millisecond rule
        #: reproduces, of how many there are.
        self.audio_rule_ok = 0
        self.audio_rule_total = 0

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        return (self.ends_at, self.size) if self.ends_at > self.size else None

    @property
    def video_bytes(self):
        return sum(p.video_size for p in self.packets)

    @property
    def audio_bytes(self):
        return sum(p.audio_bytes for p in self.packets)

    @property
    def declared_frames(self):
        return sum(p.frames for p in self.packets)

    @property
    def packet_duration_ms(self):
        """The timeline the packets themselves declare.

        **Not the header's duration word**, which reads about twice this on
        every audio-bearing file and equals it on every silent one. The frame
        count divided by this gives 29.97; divided by the header's it does
        not, so this is the one a frame rate may be derived from.
        """
        return sum(p.duration_ms for p in self.packets)

    @property
    def frame_rate(self):
        """Frames per second from the declared frame count and the packets'
        own durations. Derived, and reported as derived."""
        ms = self.packet_duration_ms
        if not ms:
            return 0.0
        return self.declared_frames * 1000.0 / ms

    def _asdict(self):
        return {"version": self.version, "width": self.width,
                "height": self.height, "packets": len(self.packets)}


def packet_header_length(track_count):
    """Bytes of packet header before the video region: `12 + 4 * tracks`.

    Next packet size, the video word, this packet's duration in
    milliseconds, then one audio size slot per **declared** track and none
    when there are none.

    **Corrected 2026-08-19.** This function returned `8 + 4 * max(tracks, 1)`,
    which is the same number only when the track count is zero — and the
    oracle that had settled it, zero slack on the audio-free files, could only
    ever exercise that case. On the 52 files that do carry audio the old
    reading began the video region four bytes early, so every packet's export
    carried four bytes of the audio size field and dropped four bytes of
    video. The identity that settles it now runs over the whole corpus:
    file-header bytes + 12 + video_size + sum(audio_size) equals the packet
    size on 48,617 of 48,617 packets.

    Note that the video word's size counts from +12 rather than from here, so
    the region is `video_size - AUDIO_SLOT * tracks` bytes long. `walk()`
    subtracts it, and nothing else should have to.
    """
    return PACKET_FIXED + AUDIO_SLOT * track_count


def frame_stride(header):
    """Bytes one coded frame occupies, header included, from its header word."""
    return (header & FRAME_STRIDE_MASK) * FRAME_STRIDE_UNIT + FRAME_HEADER


def wmv2_setup(word):
    """The container's extradata word as the four bytes a WMV2 decoder reads.

    Bits 0 to 5 are mspel, loop filter, ABT, J type, top-left motion vector,
    and per-macroblock run level; bits 6 to 8 are the slice count. The
    standard setup holds the same fields from bit 15 down.
    """
    out = (word >> 6 & 7) << 7
    for i in range(6):
        out |= (word >> i & 1) << (15 - i)
    return struct.pack(">I", out)


def frame_timestamp(header):
    """Milliseconds from the picture before this one, from its header word.

    A step, not an offset into the packet: the values of one packet read 33,
    34, 33, 33 …, and their sum over a file is its packets' durations.
    """
    return header >> FRAME_TIMESTAMP_SHIFT


def audio_size_for(cumulative_ms, previous_ms, sample_rate, block_align):
    """The bytes of PCM a packet covering `previous_ms -> cumulative_ms` holds.

    The container's own rule, reproduced: whole sample frames, accumulated
    against the running total rather than rounded per packet, so the drift
    that per-packet rounding would introduce never appears. Exact on 5,681 of
    5,681 corpus packets. **Stated here because a writer needs it** — this
    module does not write, and this is the rule a writer would have to obey.
    """
    return ((cumulative_ms * sample_rate // 1000) * block_align
            - (previous_ms * sample_rate // 1000) * block_align)


def _walk_frames(blob, start, end, limit):
    """`(frames_seen, bytes_consumed)` walking at most `limit` frame headers.

    **`limit` is not an optimization.** The padding after the last frame is
    zeros, and `frame_stride(0)` is 8, so a walk with no stopping condition
    strides happily through the padding and reports a frame count far above
    the declared one. The container states how many frames the region holds;
    the walk consumes exactly that many, and whether the region tiles is then
    the question of whether what is left is zero.
    """
    cursor, n = start, 0
    while n < limit and cursor + 4 <= end:
        header = struct.unpack("<I", blob[cursor:cursor + 4])[0]
        step = frame_stride(header)
        if step <= 0 or cursor + step > end:
            break
        cursor += step
        n += 1
    return n, cursor - start


def walk(blob):
    """Parse an Xbox XMV. Returns an `XmvMovie`. Never raises past the header."""
    n = len(blob)
    if blob[TAG_OFFSET:TAG_OFFSET + 4] != TAG:
        raise BinaryError(
            "not an Xbox XMV: expected 'xobX' at +%d, found %s"
            % (TAG_OFFSET, blob[TAG_OFFSET:TAG_OFFSET + 4].hex(" ")),
            offset=TAG_OFFSET, path="xmv/tag")
    if n < FILE_HEADER:
        raise BinaryError("the file is %d bytes; the header alone is %d"
                          % (n, FILE_HEADER), offset=0, path="xmv/header")
    movie = XmvMovie(n)
    movie.version, movie.width, movie.height, movie.duration_ms = \
        struct.unpack("<4I", blob[16:32])
    count = struct.unpack("<H", blob[32:34])[0]
    at = FILE_HEADER
    for i in range(count):
        if at + TRACK_DESCRIPTOR > n:
            movie.truncated = True
            return movie
        comp, chans = struct.unpack("<2H", blob[at:at + 4])
        rate = struct.unpack("<I", blob[at + 4:at + 8])[0]
        bits, flags = struct.unpack("<2H", blob[at + 8:at + 12])
        movie.tracks.append(AudioTrack(i, comp, chans, rate, bits, flags))
        at += TRACK_DESCRIPTOR
    header = packet_header_length(count)
    slots = AUDIO_SLOT * count

    this = struct.unpack("<I", blob[4:8])[0]
    position = 0
    cursor = at                     # the first packet's header follows the
                                    # file header, *inside* the first packet
    cumulative_ms = 0
    while True:
        if cursor + header > n:
            movie.truncated = True
            break
        nxt = struct.unpack("<I", blob[cursor:cursor + 4])[0]
        word = struct.unpack("<I", blob[cursor + 4:cursor + 8])[0]
        duration = struct.unpack("<I", blob[cursor + 8:cursor + 12])[0]
        declared = word & VIDEO_SIZE_MASK
        frames = (word >> FRAME_COUNT_SHIFT) & FRAME_COUNT_MASK
        has_extra = bool(word & EXTRADATA_BIT)
        # The field counts from +12, so the audio size slots are inside it.
        video_size = declared - slots
        if video_size < 0:
            movie.problem = (
                "the packet at +%d declares %d bytes from +12, less than the "
                "%d bytes of audio size slots it must cover"
                % (position, declared, slots))
            break
        video_offset = cursor + header
        audio = []
        run = video_offset + video_size
        for i in range(count):
            slot = cursor + PACKET_FIXED + AUDIO_SLOT * i
            size = struct.unpack("<I", blob[slot:slot + 4])[0]
            audio.append((run, size))
            run += size
        audio_bytes = sum(size for _o, size in audio)
        used = (video_offset - position) + video_size + audio_bytes
        if used > this:
            movie.problem = (
                "the packet at +%d declares %d bytes of video and %d of "
                "audio, which do not fit its %d-byte packet"
                % (position, video_size, audio_bytes, this))
            break
        if run > n:
            movie.truncated = True
            movie.ends_at = run
            movie.problem = ("the packet at +%d runs past the end of the file"
                             % position)
            break
        packet = Packet(position, this, cursor, video_offset, video_size,
                        audio, frames, duration, has_extra)
        # The video region's substructure, measured per packet rather than
        # quoted: an extradata word only where the flag says so, then a frame
        # walk that must consume the declared count and leave only zeros.
        body = video_offset + (EXTRADATA_BYTES if has_extra else 0)
        if has_extra and movie.extradata is None and body <= n:
            movie.extradata = struct.unpack(
                "<I", blob[video_offset:video_offset + EXTRADATA_BYTES])[0]
        if frames:
            movie.frames_declaring += 1
            end = video_offset + video_size
            seen, consumed = _walk_frames(blob, body, end, frames)
            tail = blob[body + consumed:end]
            if seen == frames and not tail.strip(b"\x00"):
                movie.frames_tiled += 1
                packet.frame_bytes = consumed
                packet.padding = len(tail)
                movie.video_padding += len(tail)
        # The audio size rule, checked against the container's own numbers.
        previous_ms, cumulative_ms = cumulative_ms, cumulative_ms + duration
        for track, (_o, size) in zip(movie.tracks, audio):
            movie.audio_rule_total += 1
            if track.block_align and size == audio_size_for(
                    cumulative_ms, previous_ms, track.sample_rate,
                    track.block_align):
                movie.audio_rule_ok += 1
        movie.packets.append(packet)
        position += this
        movie.consumed = position
        if nxt == 0:
            break
        if position >= n:
            movie.ends_at = position + nxt
            movie.problem = ("the packet chain runs past the end of the file "
                             "at +%d" % position)
            break
        this = nxt
        cursor = position
    return movie


@register
class XmvCodec(Codec):
    name = "xmv"
    title = "Xbox video (XMV)"
    #: The extension is shared with ASF on the Xbox 360 discs, so it is not
    #: claimed: `magic` at +12 is what selects this reader, and an ASF file
    #: under the same name never matches it.
    ext = ()
    magic = TAG
    magic_offset = TAG_OFFSET
    platform = "xbox"
    #: The chain is walked to the last packet.
    needs_whole_file = True
    claims = CLAIMS

    #: What `audio_replacement()` accepts, in this codec's own words. **The
    #: one owner of that sentence**: `core.verbs.payload_scope` reads it for
    #: the capability ledger's `replace` row and `video_capabilities()` below
    #: passes it as its `remux` cell's scope, so the two reports cannot come
    #: to disagree about one operation. It lives here rather than in either of
    #: them because both are asking this module a question about itself.
    payload_scope = ("one declared PCM track, at the duration it already has, "
                     "back into the file it came from -- not a new container, "
                     "not another stream, and nothing played")

    def parse(self, blob, ctx=None):
        return walk(blob)

    # -- the video contract --------------------------------------------------
    def video_contract(self):
        return ("Xbox video (`.XMV`)", (".xmv",), videostream.LOSSLESS,
                "The video region of every packet is exported in packet "
                "order, byte for byte, and so is each declared audio track. "
                "The container names no video codec, so that stream takes a "
                "neutral extension and a sidecar; the audio is linear PCM and "
                "takes `.pcm`.",
                "631 corpus files, 48,617 packets: the chain tiles every file "
                "exactly and the packet identity leaves zero slack in every "
                "packet, audio-bearing or not")

    # -- the authoring contract ----------------------------------------------
    def video_population(self):
        """Which set of files each of this codec's counts is about.

        **The extension and the format are different populations here, and by
        the widest margin in the corpus.** This codec declares no extension at
        all and claims on the `xobX` tag at +12, so dispatch follows content
        rather than names — which is exactly why 540 ASF files wearing
        `.xmv` never reach it.

            named       1,171   files whose name ends `.xmv`
            identified    631   files carrying the `xobX` tag
            readable      631   every one of them parses
            editable       52   files with an audio track to replace

        Of the 1,171 names: **628** are both named and identified, **540** are
        ASF, and **3 are zero-byte**. Of the 631 identified, **3 are not
        named `.xmv`** — two `.old` and one `.new`, all on the Burnout 3
        Xbox prototype. So neither population contains the other, which is the
        case `core.population` refuses to let a ladder hide.

        `editable` is 52 rather than 631 because `audio_replacement()` needs a
        track to replace and 579 of these files are silent — a measurement,
        and the reason the two numbers must not share a slot.

        **The counts returned are the 2026-11-13 re-measurement**, and the
        table and sentences above are the 2026-08-19 walk, kept as written:
        named 1,374, identified 759, readable 759, editable 61; 756 files are
        both, 615 more named `.xmv` are ASF, 3 are zero-byte, and 3 tagged
        files wear `.old` or `.new`. The module docstring says which builds
        joined.
        """
        from ..core import population
        return population.Population(
            named=1374, identified=759, readable=759, editable=61,
            note="756 files are both; 615 more named .xmv are ASF and 3 are "
                 "zero-byte, while 3 xobX files wear .old or .new")

    def video_capabilities(self):
        """The six verbs of `core.videocontract`, for the Xbox XMV container.

        **The container is settled except for one field, and the codec inside
        it is named only by an outside reader**, which is close to the shape
        the six verbs exist to express: a repacker is feasible from measured
        structure, an encoder is not this SDK's to supply, and byte-exact
        reproduction is blocked on a single header word rather than on the
        payload.
        """
        from ..core import videocontract as vc
        rows = {
            "read": vc.answer(
                "read", vc.PROVEN,
                "631 of 631 files carrying the `xobX` tag: the chain tiles "
                "the file and every packet's identity leaves zero slack. "
                "Three structures agree on the packet layout -- the size "
                "identity, the audio-size rate rule read at +12, and the "
                "frame walk, which tiles from +12+4*tracks on 5,642 of 5,642 "
                "packets and from +12 on 68. Checked against FFmpeg's "
                "`libavformat/xmv.c`, read from source: same 4-byte-per-track "
                "subtraction, same `(h & 0x1FFFF) * 4 + 4` frame size "
                "advanced by `frame_size + 4`, same `h >> 17` timestamp."),
            "extract": vc.answer(
                "extract", vc.PROVEN,
                "The video region and every audio run are copied verbatim in "
                "packet order, and `videostream.verify()` reads each export "
                "back off disk and compares it against the source ranges. "
                "One difference from FFmpeg is deliberate and documented: "
                "FFmpeg excludes the 4-byte extradata word from the video "
                "payload (`data_size -= 4; data_offset += 4`) and this codec "
                "keeps it, because a byte-exact export of the region must "
                "contain every byte the region holds."),
            "remux": vc.answer(
                "remux", vc.PROVEN,
                "**For one stream, at one duration, into the container it "
                "came from.** `codecs.xmvaudio` replaces an XMV's PCM track "
                "with equal-duration PCM as a range overwrite: the packet "
                "schedule fixes the byte count exactly, so every packet size, "
                "the whole `next_packet_size` chain and every video byte stay "
                "where they are. Measured on real files -- an identity "
                "replacement reproduces the source byte for byte, and a "
                "different signal of the same length changes bytes only "
                "inside the declared audio ranges, with the video ranges "
                "compared byte for byte and the extracted audio compared "
                "against what was supplied. **What is not proven**: nothing "
                "has been played by a console or an emulator; a "
                "different-duration replacement is refused (packet sizes are "
                "4,096-byte multiples and would have to be re-quantized); "
                "and the video bitstream is still not named, so there is no "
                "second container to move it into.",
                # **One sentence, one owner.** The capability ledger's
                # `replace` row and this matrix cell restrict the same
                # operation, and spelling it twice is the defect that would
                # have them disagree after the first edit to either.
                scope=self.payload_scope),
            "author": vc.answer(
                "author", vc.DERIVED,
                "Every field a writer must emit is measured except one, and "
                "that one need not be computed. Measured: the packet "
                "identity, the video word's three parts, the per-frame "
                "stride and timestamp, the zero padding, and the audio size "
                "rule (`audio_size_for`, exact on 5,681 of 5,681 packets). "
                "The extradata word is WMV2 decoder configuration, one per "
                "movie on 631 of 631 and always in packet 0, so it belongs "
                "to the encoded stream and is carried rather than derived. "
                "The file header's duration at +28 is **not** derivable on "
                "audio-bearing files (see `reproduce`); a new file can be "
                "given the sum of its packet durations, which is what all "
                "579 silent files hold. The muxer is not implemented and the "
                "elementary stream would have to come from elsewhere. "
                "**Audio replacement working is not this.** `remux` above is "
                "a substituting write into a container that already exists; "
                "building one from nothing is a different operation and "
                "nobody has run it."),
            "encode": vc.answer(
                "encode", vc.REFUSED,
                "**By this SDK: refused and enforced.** "
                "`videostream.transcode` raises and a test walks the import "
                "closure to keep `tools.media` unreachable from the lossless "
                "path. **Externally: an encoder very likely exists.** The "
                "container names no codec, but FFmpeg's demuxer assigns "
                "`AV_CODEC_ID_WMV2` and unpacks the extradata word as WMV2 "
                "configuration bits (mspel, loop_filter, abt, j_type, "
                "top_left_mv, per_mb_rl, a 3-bit slice count), and FFmpeg "
                "ships a WMV2 encoder. Nobody has tested whether an Xbox "
                "player accepts its output. Microsoft's `xmvtool` (Xbox XDK) "
                "is not redistributable and is not present here. "
                "**This cell is about the video.** The audio track is linear "
                "PCM, which is a byte layout rather than a codec -- there is "
                "nothing to encode, and `codecs.xmvaudio` writes it."),
            "reproduce": vc.answer(
                "reproduce", vc.UNSETTLED,
                "For the 579 silent files this is DERIVED: every byte is "
                "either a field this codec reads or zero padding "
                "(86,943,044 padding bytes corpus-wide, all zero), and the "
                "header duration at +28 is exactly the sum of the packet "
                "durations on 579 of 579. **For the 52 audio-bearing files "
                "it is not.** There the file's own three clocks agree with "
                "each other exactly -- sum of packet durations, sum of frame "
                "timestamps, and the PCM byte count divided by its own rate "
                "and block -- and the header states roughly twice that, with "
                "a residual constant within a title family and unexplained "
                "across them (158 on the Burnout 3 unlock set, 115 on the "
                "attract set, 482 on the June 2004 prototype). Eleven "
                "candidate rules fit no file. A writer must therefore carry "
                "the field verbatim from the source; it cannot compute it. "
                "**The audio writer does not move this cell**: replacing a "
                "track with its own bytes reproduces the file exactly, and "
                "that is a property of copying rather than of a model -- the "
                "same argument that took ASF's `extract` cell back to NOT "
                "ATTEMPTED. Reproduction means rebuilding the container from "
                "what the SDK understands, and the header duration is still "
                "outside that."),
        }
        return rows, "759 (Burnout 3 and Revenge, Xbox)"

    def video_streams(self, movie, ctx=None):
        columns = [
            ("container version", "%d" % movie.version),
            ("dimensions", "%d x %d" % (movie.width, movie.height)),
            ("declared duration", preview.format_duration(
                movie.packet_duration_ms / 1000.0)),
            ("packets", "%d" % len(movie.packets)),
            ("declared frames", "%d" % movie.declared_frames),
            ("codec identifier", "the container declares none"),
        ]
        if movie.extradata is not None:
            columns.append(("extradata word",
                            "0x%08X, the first four bytes of this stream"
                            % movie.extradata))
        if movie.frames_declaring:
            columns.append(
                ("frame framing",
                 "%d of %d packets walk to their declared frame count and "
                 "then zeros (%d padding bytes)"
                 % (movie.frames_tiled, movie.frames_declaring,
                    movie.video_padding)))
        streams = [videostream.Stream(
            "video.0", videostream.VIDEO,
            tuple((p.video_offset, p.video_size) for p in movie.packets
                  if p.video_size),
            codec="",
            label="Video -- Xbox XMV region (codec not declared)",
            extension=videostream.NEUTRAL_EXT, standard=False, playable=False,
            header_bytes_removed=0, transform="",
            note="Extraction, not conversion: the video region of every "
                 "packet, in packet order, exactly as the container holds it "
                 "-- the 4-byte extradata word that opens packet 0 and the "
                 "zero padding that ends each region included, because both "
                 "are inside the region the container delimits. The container "
                 "names no codec and this SDK does not infer one, so the "
                 "result keeps a neutral extension and a metadata sidecar "
                 "rather than borrowing a name it cannot verify. It is not "
                 "independently playable.",
            container=self.title, columns=columns,
            truncated=movie.truncated)]
        for track in movie.tracks:
            streams.append(self._audio_stream(movie, track))
        return tuple(streams)

    def _audio_stream(self, movie, track):
        """One declared audio track, exported as the container holds it.

        **Raw PCM, and deliberately raw.** A WAV header is a container, and
        wrapping one round the payload here would make "lossless extraction"
        mean two different things depending on which stream you asked for.
        `tools.media.wav` puts this exact byte string in a RIFF box for a
        player, from the parameters the sidecar already states.
        """
        ranges = tuple((offset, size)
                       for packet in movie.packets
                       for i, (offset, size) in enumerate(packet.audio)
                       if i == track.index and size)
        named = bool(track.codec_name)
        if not ranges:
            # **Declared and empty is a third state.** Not "the extent is not
            # established", which is what this said before the size field was
            # read, and not silence the container never mentioned: the track
            # descriptor is there and no packet carries a byte of it.
            return videostream.Stream(
                "audio.%d" % track.index, videostream.AUDIO, (),
                codec=track.codec_name,
                label="Audio %d -- declared, and empty in this file"
                      % track.index,
                extension=track.extension, standard=False, playable=False,
                note="The container declares this track (%s) and no packet "
                     "carries any of it: every per-packet audio size in this "
                     "file is zero. There is nothing to export, which is a "
                     "fact about the file rather than a limit of the SDK."
                     % track.describe(),
                container=self.title, columns=[
                    ("compression", "%d" % track.compression),
                    ("channels", "%d" % track.channels),
                    ("sample rate", "%d Hz" % track.sample_rate),
                    ("bits per sample", "%d" % track.bits_per_sample),
                    ("payload", "0 bytes across %s"
                     % counted(len(movie.packets), "packet")),
                ], truncated=movie.truncated)
        note = (
            "Extraction, not conversion: the packets' audio runs "
            "concatenated in packet order, exactly as the container holds "
            "them. This is a headerless elementary stream -- %d Hz, %s, "
            "%d-bit, %s -- so a player has to be told those "
            "parameters; the sidecar states them, and tools.media.wav will "
            "put this byte string in a RIFF box without altering it."
            % (track.sample_rate, counted(track.channels, "channel"),
               track.bits_per_sample,
               "signed little-endian" if track.is_pcm
               else "framing per the declared WAVE tag"))
        if not named:
            note += (" The WAVE format tag is %d, which nothing here has "
                     "measured, so the payload is not named and takes a "
                     "neutral extension. Its extent is exact all the same: "
                     "the container states it per packet."
                     % track.compression)
        columns = [
            ("compression", "%d%s" % (track.compression,
                                      " (WAVE_FORMAT_PCM)" if track.is_pcm
                                      else "")),
            ("channels", "%d" % track.channels),
            ("sample rate", "%d Hz" % track.sample_rate),
            ("bits per sample", "%d" % track.bits_per_sample),
            ("block align", "%d bytes per sample frame" % track.block_align),
            ("flags", "0x%04X" % track.flags),
        ]
        if movie.audio_rule_total:
            columns.append(
                ("per-packet size rule",
                 "%d of %d sizes are floor(cumulative ms * rate / 1000) * "
                 "block, differenced against the preceding packet"
                 % (movie.audio_rule_ok, movie.audio_rule_total)))
        return videostream.Stream(
            "audio.%d" % track.index, videostream.AUDIO, ranges,
            codec=track.codec_name,
            label="Audio %d -- %s" % (track.index, track.describe()),
            extension=track.extension, standard=named, playable=False,
            header_bytes_removed=0, transform="", note=note,
            container=self.title, columns=columns, truncated=movie.truncated)

    def movie(self, movie, read, ctx=None):
        """WMV2 pictures and PCM sound, as `libavformat/xmv.c` reads them.

        The container stores each picture as little-endian words where a WMV2
        decoder reads a big-endian bit stream, so every four bytes are turned
        round. The extradata word is repacked the same way: its flags in the
        order a WMV2 decoder's own setup has them.
        """
        import array
        from ..core import matroska, movie as movie_mod
        if movie.extradata is None:
            raise BinaryError("the movie carries no decoder setup", offset=0,
                              path="xmv/extradata")
        frames = []
        shown = 0                       # each header states the step from the last
        for packet in movie.packets:
            cursor = packet.video_offset + (EXTRADATA_BYTES if packet.has_extra
                                            else 0)
            end = packet.video_offset + packet.video_size
            for _ in range(packet.frames):
                if cursor + 4 > end:
                    break
                word = struct.unpack("<I", read(cursor, 4))[0]
                step = frame_stride(word)
                if cursor + step > end:
                    break
                shown += frame_timestamp(word)
                frames.append((shown, cursor + 4, step - 4))
                cursor += step

        def pictures(clock=None):
            for when, offset, size in frames:
                words = array.array("I", read(offset, size))
                words.byteswap()
                data = words.tobytes()
                yield matroska.Packet(when, data, not data[0] & 0x80)
            if clock is not None:
                clock["duration_ms"] = movie.packet_duration_ms

        track = matroska.VideoTrack(
            "V_MS/VFW/FOURCC", movie.width, movie.height,
            matroska.bitmap_info(b"WMV2", movie.width, movie.height,
                                 wmv2_setup(movie.extradata)),
            movie.frame_rate)
        sounds = []
        for audio in movie.tracks:
            ranges = [p.audio[audio.index] for p in movie.packets
                      if p.audio[audio.index][1]]
            if ranges and audio.is_pcm and audio.bits_per_sample == 16:
                sounds.append(movie_mod.pcm_sound(
                    "Sound" if len(movie.tracks) == 1
                    else "Sound %d" % (audio.index + 1),
                    lambda a=audio, r=ranges: (
                        a.sample_rate, a.channels,
                        b"".join(read(o, n) for o, n in r)),
                    about=("PCM", audio.sample_rate, audio.channels,
                           sum(n for _o, n in ranges))))
        return movie_mod.Movie(
            track, pictures, sounds,
            same="the Xbox keeps each picture's bytes in groups of four, "
                 "turned round; they are turned back, as a player needs them")

    # -- the substituting write ----------------------------------------------
    def audio_replacement(self, source, track=0):
        """What this file will accept in place of `track`'s audio, or a refusal.

        **The one route from this codec to `codecs.xmvaudio`**, and the reason
        it is a method rather than an import somewhere upstream: a frontend
        asks the codec, and a codec that cannot answer simply does not define
        this. `tools.videoedit` finds it with `getattr` — the same discovery
        `core.videostream.video_codecs()` uses for `video_contract` — so
        nothing above the codec layer holds a list of formats with a
        replaceable audio track.

        `source` is a path or a bytes blob. Returns an object which

          * states `ok`, and when it is false, `refusal` and `refusal_kind`;
          * states `form` (`channels`, `sample_rate`, `bits`, `describe()`),
            `ranges`, `total_bytes`, `total_samples` and
            `packet_duration_ms`, which is everything a caller needs to show
            the requirement and to write the existing track out;
          * offers `plan_for(replacement, form=None)`, whose result offers
            `write_to(out_path, force=False)`.

        **Never raises.** "This file has no audio track to replace" is an
        ordinary answer to a user opening one of the 579 silent XMV, and a
        frontend that had to catch an exception to learn it would have to
        decide for itself whether the exception meant "no" or "broken".
        """
        from . import xmvaudio
        return xmvaudio.requirements(source, track)

    # -- validate ------------------------------------------------------------
    def validate(self, movie, ctx=None):
        c = Checker(self.name)
        c.error(bool(movie.packets), "NO_PACKETS",
                "no packets: the chain did not start", claim="xmv.chain")
        c.error(not movie.problem, "CHAIN", movie.problem or "chain walks",
                claim="xmv.chain")
        c.warn(not movie.truncated, "TRUNCATED",
               "the file ends inside a packet, so no export from it is "
               "byte-exact", claim="xmv.chain")
        c.warn(movie.consumed == movie.size, "NOT_TILED",
               "the packet chain accounts for %d of %d bytes"
               % (movie.consumed, movie.size), claim="xmv.chain")
        c.warn(movie.version == 4, "VERSION",
               "container version %d; every corpus file is 4, so this is a "
               "shape nothing here has measured" % movie.version,
               claim="xmv.chain")
        # The size identity, run per file rather than quoted. It is **not**
        # what caught the four-byte defect and must not be advertised as
        # though it were: for a single declared track the old reading moved
        # the video window four bytes earlier *and* made it four bytes
        # longer, so the identity balanced exactly. Measured 2026-08-19 by
        # parsing the true fixture bytes with the old reading — zero slack
        # and zero errors on every one-track fixture, and all 52 audio-
        # bearing corpus files declare exactly one track. What discriminates
        # the two readings is the frame walk below, which tiles from
        # +12+4*tracks on 5,642 of 5,642 packets and from +12 on 68. The
        # identity does catch two or more tracks, which no corpus file has.
        bad = [p for p in movie.packets if p.slack]
        c.error(not bad, "PACKET_IDENTITY",
                "%s %d bytes unaccounted; the header length "
                "or the video extent is wrong for this file"
                % (counted(len(bad), "packet leaves", "packets leave"),
                   bad[0].slack if bad else 0),
                claim="xmv.packet_identity")
        if movie.frames_declaring:
            c.warn(movie.frames_tiled == movie.frames_declaring, "FRAMES",
                   "%d of %d packets do not walk to their declared frame "
                   "count; the video region's substructure is not confirmed "
                   "here, which does not affect the export"
                   % (movie.frames_declaring - movie.frames_tiled,
                      movie.frames_declaring), claim="xmv.frames")
        for track in movie.tracks:
            c.warn(track.is_pcm, "AUDIO_TAG",
                   "audio track %d declares WAVE format tag %d; every corpus "
                   "file declares 1 (PCM), so this is a shape nothing here "
                   "has measured. Its extent is exact regardless."
                   % (track.index, track.compression), claim="xmv.audio_pcm")
        if movie.audio_rule_total:
            c.warn(movie.audio_rule_ok == movie.audio_rule_total,
                   "AUDIO_RULE",
                   "%d of %d per-packet audio sizes are not the cumulative-"
                   "millisecond rule; the extraction is unaffected, but a "
                   "writer could not reproduce this file from a timeline "
                   "alone" % (movie.audio_rule_total - movie.audio_rule_ok,
                              movie.audio_rule_total),
                   claim="xmv.audio_pcm")
        c.unmodelled(movie.video_bytes,
                     "compressed video region -- this codec demultiplexes "
                     "the container and decodes nothing")
        rep = c.done()
        rep.stats["bytes_total"] = movie.size
        rep.stats["packets"] = len(movie.packets)
        rep.stats["video_bytes"] = movie.video_bytes
        rep.stats["audio_bytes"] = movie.audio_bytes
        rep.stats["audio_tracks"] = len(movie.tracks)
        return rep

    # -- spans ---------------------------------------------------------------
    def spans(self, movie, blob, ctx=None):
        from ..core import spans as spans_mod
        led = spans_mod.SpanLedger(len(blob), self.name)
        head = FILE_HEADER + TRACK_DESCRIPTOR * len(movie.tracks)
        if len(blob) >= head:
            led.own(0, head, "xmv/header", grade=provenance.OBS,
                    claim="xmv.chain")
        header = packet_header_length(len(movie.tracks))
        for packet in movie.packets:
            led.own(packet.header_offset, header, "xmv/packet header",
                    grade=provenance.OBS, claim="xmv.packet_identity")
            if packet.video_size:
                led.own(packet.video_offset, packet.video_size, "xmv/video.0",
                        grade=provenance.OBS, claim="xmv.packet_identity")
            for i, (offset, size) in enumerate(packet.audio):
                if size:
                    led.own(offset, size, "xmv/audio.%d" % i,
                            grade=provenance.OBS, claim="xmv.audio_pcm")
        return led.seal(owner="xmv/(unclaimed)")

    # -- presentation --------------------------------------------------------
    def _columns(self, movie):
        rows = [
            ("container", "Xbox XMV version %d" % movie.version),
            ("dimensions", "%d x %d" % (movie.width, movie.height)),
            ("duration", preview.format_duration(
                movie.packet_duration_ms / 1000.0)),
            ("packets", "%d" % len(movie.packets)),
            ("declared frames", "%d" % movie.declared_frames),
            ("frame rate", "%.3f fps (derived from the two fields above)"
             % movie.frame_rate),
            ("video payload", "%d bytes" % movie.video_bytes),
            ("audio tracks", "%d" % len(movie.tracks)),
        ]
        if movie.tracks:
            rows.append(("audio payload", "%d bytes" % movie.audio_bytes))
        return rows

    def previews(self, movie, ctx=None):
        source = (ctx.source if ctx else "") or ""
        label = source.replace("\\", "/").rsplit("/", 1)[-1] or "video"
        from ..core import movie as movie_mod
        sounds = movie_mod.sound_rows(self, movie, ctx) if movie.tracks else ()
        out = {preview.AUDIO: sounds} if sounds else {}
        out[preview.VIDEO] = [preview.VideoTrack(
            label=label, codec="Xbox XMV region (codec not declared)",
            width=movie.width, height=movie.height,
            frame_rate=movie.frame_rate, frames=movie.declared_frames,
            duration=movie.packet_duration_ms / 1000.0,
            note="the container declares dimensions and a duration and no "
                 "codec; the SDK exports the region and decodes nothing",
            columns=self._columns(movie),
            structure=[("packet %d at +%d" % (i, p.offset),
                        "%d bytes of video, %s%s"
                        % (p.video_size, counted(p.frames, "declared frame"),
                           ", %d of audio" % p.audio_bytes if p.audio
                           else ""))
                       for i, p in enumerate(movie.packets[:200])],
            obj=movie)]
        return out

    def outline(self, movie, ctx=None):
        root = OutlineNode(self.title, kind=outline_mod.CONTAINER,
                           size=movie.size, offset=0, grade=provenance.OBS,
                           detail="%d packets, %d bytes of video"
                                  % (len(movie.packets), movie.video_bytes))
        for name, value in self._columns(movie):
            root.add(OutlineNode(name, kind=outline_mod.LEAF, size=0, offset=0,
                                 grade=provenance.OBS, detail=str(value)))
        if movie.tracks:
            audio = OutlineNode("audio tracks", kind=outline_mod.CONTAINER,
                                size=0, offset=0, grade=provenance.OBS,
                                detail="%d declared, %d bytes exported"
                                       % (len(movie.tracks),
                                          movie.audio_bytes))
            for track in movie.tracks:
                audio.add(OutlineNode("track %d" % track.index,
                                      kind=outline_mod.AUDIO, size=0, offset=0,
                                      grade=provenance.OBS,
                                      detail=track.describe()))
            root.add(audio)
        return root
