"""srcsdk.codecs.mpegps — the MPEG program stream, which `.PSS` also names.

**`.pss` is two formats and the corpus proves it.** 663 files carry the
extension. 591 are `PSSStaticWorld` memory images — `codecs.pss`, the half of
a Burnout track that does not stream — and **72 are Sony program streams**:
`00 00 01 BA` at +0, MPEG-2 video and PS2 audio multiplexed into **16,384-byte
packs** — measured, not assumed: the gap between consecutive pack headers is
16,384 bytes on 32,713 of the 32,720 gaps in the 72 files, and the commonest
gap is 16,384 in 72 of 72. (This docstring said 2,048 until 2026-08-19, which
is the sector size, not the pack size, and eight of them fit in a pack.) They sit on the multi-title demo discs Burnout 2 and Burnout 3 shipped
on, under `VIDEOS\\`, `MOVIES\\` and `TRAILERS\\`.

Until this codec existed `codecs.base.identify()` returned **None** for every
one of them: `codecs.pss` claimed the extension, the content refused it, and
`core.identify`'s probe named the format correctly to a panel that had no
reader to hand it to. A format nobody can open is not identified, whatever the
label says.

What a program stream is, as ISO/IEC 13818–1 defines it and the corpus confirms
------------------------------------------------------------------------------
A flat sequence of **start-code-prefixed** units, each `00 00 01` plus a
one-byte stream id:

  * `BA` **pack header.** 14 bytes plus 0–7 of stuffing, whose count is the low
    three bits of the fourteenth. Carries the system clock reference and the
    mux rate; carries no payload.
  * `BB` **system header.** Declares the streams and their buffer sizes. 78 of
    them across the 72 program streams — most files have one, some several.
  * `B9` **end of stream.** Four bytes, no length field.
  * `BE` **padding**, `BF` **private stream 2.** 771,101 bytes of padding
    across the corpus, which is why *"the video is everything that is not a
    pack header"* is wrong and a demux is required.
  * `C0..DF` audio, `E0..EF` **video**, `BD` private stream 1. Each is a **PES
    packet**: a 16-bit length, then a header whose own length is declared, then
    the payload. The payload is a *fragment*; the elementary stream is the
    concatenation of the fragments of one id, in file order.

The elementary stream is checked by something that is not this codec
--------------------------------------------------------------------
Demuxing is exactly the operation where an off-by-one is invisible: a reader
that dropped or added a byte per packet still produces a plausible-looking
file. So the video stream this codec extracts is handed to `codecs.m2v`, which
was written for bare `.m2v` files, knows nothing about program streams, and
enforces two properties a mis-demux cannot satisfy:

  * **start codes tile the result end to end** — `consumed == len(blob)`;
  * **within every complete GOP, `temporal_reference` is a permutation of
    `0..n-1`**.

Both hold on **72 of 72** files, and all 72 end with a sequence-end code. That
is an oracle outside this file's own arithmetic, which is the only kind worth
having.

What the corpus says, measured rather than assumed
--------------------------------------------------
  * **One video stream each.** 72 of 72 carry exactly `0xE0` and nothing else
    in `E0..EF`. The reader supports several because the format does; the
    corpus happens to hold one apiece.
  * **Audio is private stream 1**, `0xBD`, 209,453 packets, every one beginning
    `FF`. Strip four bytes and the stream that appears begins `SShd` — Sony's
    SS ADPCM — or `0B 77`, a Dolby Digital sync word.

**And the strip is not a constant of the format.** The same four bytes on
PlayStation Portable `PSMF` streams vary packet to packet and hide no magic, so
removing them there would corrupt the head of an audio stream this SDK cannot
name anyway. `_resolve_private` therefore *tests* the header per file and
applies it only where the payload's own magic confirms it — and where it does
not, nothing is removed and the codec says the substream framing is not
established. A structural transform this SDK cannot demonstrate is one it does
not perform.

The private header is the whole four bytes, and two files prove it
------------------------------------------------------------------
`MVS0015.PSS` interleaves `FF A1 00 00` (SS ADPCM) with `FF 90 00 00` (AC-3) --
two codecs — and `ST17_00.PSS` interleaves `FF A0 00 00` with `FF A0 00 01`,
each of which opens with its own `SShd`. Two files, two different
discriminating bytes. Keying on one of them would merge an AC-3 track with an
ADPCM one, so substreams are keyed on the whole header and each one's own magic
is left to say what it is. Naming the fields would be inventing a layout the
data does not settle.

Read-only, and not because a writer is pending: a program stream's mux is a
scheduling decision — SCRs, buffer occupancy, pack alignment — that nothing
here models, and `build()` refuses rather than emitting something that happens
to play on one decoder.
"""
import collections
import struct

from .base import Codec, register
from ..bin.binio import BinaryError
from ..core import outline as outline_mod
from ..core import preview, provenance, videostream
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted

PACK_START = b"\x00\x00\x01\xba"
START_PREFIX = b"\x00\x00\x01"

SC_PACK = 0xBA
SC_SYSTEM = 0xBB
SC_END = 0xB9
SC_PADDING = 0xBE
SC_PRIVATE_2 = 0xBF
SC_PRIVATE_1 = 0xBD
SC_PROGRAM_MAP = 0xBC
VIDEO_LOW, VIDEO_HIGH = 0xE0, 0xEF
AUDIO_LOW, AUDIO_HIGH = 0xC0, 0xDF

#: Ids that carry no elementary-stream payload and are skipped whole.
NON_PAYLOAD = frozenset((SC_SYSTEM, SC_PADDING, SC_PRIVATE_2, SC_PROGRAM_MAP))

#: What a payload turns out to be, by its own first bytes. Nothing here is a
#: guess: each entry is a magic number the payload carries.
PAYLOAD_MAGIC = (
    (b"SShd", "Sony SS ADPCM (SShd/SSbd)", ".ss2", False),
    (b"\x0b\x77", "Dolby Digital (AC-3)", ".ac3", True),
)

#: Candidate length of the private-stream-1 header. **A candidate, tested per
#: file, never applied on faith** — see `_resolve_private`.
PRIVATE_HEADER = 4

#: The Annex B start codes an H.264 elementary stream opens with, and the NAL
#: types that may legally be first: 9 (access unit delimiter), 7 (sequence
#: parameter set), 6 (SEI). Read out of the byte after the start code, which is
#: how the stream identifies itself; nothing here infers a codec from a
#: container's reputation.
H264_NAL_FIRST = frozenset((9, 7, 6))

CLAIMS = (
    provenance.Claim(
        "mpegps.container",
        "A `.PSS` whose first four bytes are 00 00 01 BA is a Sony/MPEG "
        "program stream, not a PSSStaticWorld: the extension names two "
        "formats and only the content separates them.",
        provenance.OBS,
        ("PS2 SCUS-97190 Demo", "PS2 SCED-50748 Demo", "PS2 SCUS-97418 Demo",
         "PS2 SCED-52785 Demo", "PS2 SCUS-97492 Demo"),
        "72 of 663 corpus `.pss` files open with the pack start code; the "
        "other 591 open with a PSSStaticWorld version word (0xB230 / 0xF00D). "
        "No file carries both.",
        "python -m srcsdk.tools.videodump --corpus",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "mpegps.demux",
        "Concatenating the PES payloads of one stream id in file order yields "
        "that elementary stream exactly, with no byte added or dropped.",
        provenance.OBS, ("PS2 SCUS-97190 Demo", "PS2 SCED-52785 Demo"),
        "The video result is parsed by `codecs.m2v`, which knows nothing of "
        "program streams. On 72 of 72 files its start codes tile the output "
        "end to end (consumed == length), every complete GOP carries a "
        "permutation of 0..n-1 in temporal_reference, and the stream ends "
        "with a sequence-end code. A demux off by one byte per packet "
        "satisfies none of those.",
        "python -m srcsdk.tools.videodump --corpus --verify",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "mpegps.private",
        "Private stream 1 carries a four-byte header on PS2 program streams "
        "and does not on PSP PSMF streams, so the strip is tested per file "
        "rather than assumed.",
        provenance.OBS, ("PS2 SCUS-97492 Demo", "PSP ULES-00703 Retail"),
        "209,453 PS2 private packets all begin FF, and at +4 sit SShd or an "
        "AC-3 sync word -- a wrong strip length lands on neither. The 23 "
        "audio-bearing PSMF files show a first word that differs packet to "
        "packet (00000000, 00000129, 00000096, ...) and no magic at +4, so "
        "the same four bytes there are not a header and are not removed.",
        "python -m srcsdk.tools.videodump --corpus --private",
        witnesses=(provenance.BURNOUT,)),
)


class Packet(object):
    """One PES packet: where its payload is, and what its header said."""

    __slots__ = ("offset", "total", "payload_offset", "payload_length",
                 "stream_id", "pts", "dts", "prefix")

    def __init__(self, offset, total, payload_offset, payload_length,
                 stream_id, pts=None, dts=None, prefix=b""):
        self.offset = offset                # +0 of the start code
        self.total = total                  # whole packet, start code included
        self.payload_offset = payload_offset
        self.payload_length = payload_length
        self.stream_id = stream_id
        self.pts = pts
        self.dts = dts
        #: The first bytes of the payload, kept for private streams so the
        #: header question can be answered after the walk instead of during it.
        self.prefix = prefix


class ElementaryTrack(object):
    """Every packet of one elementary stream, in file order."""

    __slots__ = ("key", "stream_id", "substream", "packets", "first_payload",
                 "header_bytes")

    def __init__(self, key, stream_id, substream=b"", header_bytes=0):
        self.key = key
        self.stream_id = stream_id
        #: The private header this track is keyed on, empty for every other id.
        self.substream = substream
        #: Container bytes removed ahead of each payload. 0 for identity.
        self.header_bytes = header_bytes
        self.packets = []
        #: The first 16 bytes of the first payload — enough for a magic and
        #: never enough to be a copy of the stream.
        self.first_payload = b""

    @property
    def kind(self):
        if VIDEO_LOW <= self.stream_id <= VIDEO_HIGH:
            return videostream.VIDEO
        if AUDIO_LOW <= self.stream_id <= AUDIO_HIGH:
            return videostream.AUDIO
        if self.stream_id == SC_PRIVATE_1:
            return videostream.AUDIO
        return videostream.OTHER

    @property
    def bytes(self):
        return sum(p.payload_length for p in self.packets)

    @property
    def ranges(self):
        return tuple((p.payload_offset, p.payload_length)
                     for p in self.packets if p.payload_length)

    @property
    def first_offset(self):
        return self.packets[0].offset if self.packets else 0

    def pts_range(self):
        seen = [p.pts for p in self.packets if p.pts is not None]
        return (min(seen), max(seen)) if seen else (None, None)


class ProgramStream(object):
    """A parsed program stream: its packs, its tracks, and nothing copied."""

    def __init__(self, size, start=0):
        self.size = size
        #: Where the program stream begins inside the file. Non-zero when a
        #: wrapper — `codecs.psmf` — puts a header in front of it, and the
        #: reason every offset recorded here is a **file** offset: an export
        #: seeks in the file the user opened, not in a slice of it.
        self.start = start
        self.packs = 0
        self.system_headers = 0
        self.padding_bytes = 0
        self.padding_packets = 0
        self.private2_bytes = 0
        self.private2_packets = 0
        self.end_codes = 0
        self.mux_rate = 0                   # in 50 byte/s units, as coded
        self.first_scr = None
        self.last_scr = None
        self.mpeg2 = False
        #: `key -> ElementaryTrack`, ordered by where each stream first appears.
        self.tracks = collections.OrderedDict()
        self.consumed = start
        self.truncated = False
        self.problem = ""
        #: Did the private-stream header test pass, and what it decided.
        self.private_header = 0
        self.private_note = ""
        #: `key -> codecs.m2v.VideoStream` for the video tracks this SDK reads.
        self.video_headers = {}
        #: `key -> codecs.moviepackets.Sps` for the H.264 ones, the PSP's.
        self.avc_headers = {}

    @property
    def video_tracks(self):
        return [t for t in self.tracks.values() if t.kind == videostream.VIDEO]

    @property
    def audio_tracks(self):
        return [t for t in self.tracks.values() if t.kind == videostream.AUDIO]

    def track(self, key):
        return self.tracks.get(key)

    def _asdict(self):
        return {"packs": self.packs, "tracks": list(self.tracks),
                "size": self.size}


def _pes_payload(blob, at, length):
    """`(payload_offset, payload_length, pts, dts)` for the PES packet at `at`.

    Handles both header forms. MPEG-2 declares its own header length in one
    byte, which is what every corpus file uses; the MPEG-1 form is stuffing
    `FF`s followed by a marked field whose top nibble says how long it is.
    Supporting both costs eight lines and is the difference between a demuxer
    and a demuxer for our five discs.
    """
    body = at + 6
    end = at + 6 + length
    if body >= len(blob):
        return end, 0, None, None
    first = blob[body]
    if (first & 0xC0) == 0x80:                      # MPEG-2 PES
        flags = blob[body + 1]
        header_len = blob[body + 2]
        start = body + 3 + header_len
        pts = dts = None
        if flags & 0x80:                            # PTS present
            pts = _timestamp(blob, body + 3)
            if flags & 0x40:                        # DTS present too
                dts = _timestamp(blob, body + 8)
        return min(start, end), max(0, end - start), pts, dts
    # MPEG-1 PES
    j = body
    while j < end and blob[j] == 0xFF:
        j += 1
    if j < end and (blob[j] & 0xC0) == 0x40:        # STD buffer scale/size
        j += 2
    pts = dts = None
    if j < end:
        marker = blob[j] & 0xF0
        if marker == 0x20:
            pts = _timestamp(blob, j)
            j += 5
        elif marker == 0x30:
            pts = _timestamp(blob, j)
            dts = _timestamp(blob, j + 5)
            j += 10
        else:
            j += 1                                  # 0x0F, no timestamps
    return min(j, end), max(0, end - j), pts, dts


def _timestamp(blob, at):
    """A 33-bit PTS/DTS out of the five bytes at `at`, or None."""
    if at + 5 > len(blob):
        return None
    b = blob[at:at + 5]
    return (((b[0] >> 1) & 0x07) << 30 | b[1] << 22 | ((b[2] >> 1) & 0x7F) << 15
            | b[3] << 7 | ((b[4] >> 1) & 0x7F))


def _scr(blob, at):
    """The 33-bit system clock reference in an MPEG-2 pack header at `at`."""
    if at + 10 > len(blob):
        return None
    b = blob[at + 4:at + 10]
    return (((b[0] >> 3) & 0x07) << 30 | ((b[0] & 0x03) << 28)
            | (b[1] << 20) | ((b[2] >> 3) & 0x1F) << 15
            | ((b[2] & 0x03) << 13) | (b[3] << 5) | ((b[4] >> 3) & 0x1F))


def demux(blob, start=0):
    """Walk `blob` from `start` as a program stream. Returns a `ProgramStream`.

    Every offset it records is an offset **into `blob`**, so a wrapper format
    passes its payload offset here and gets ranges an export can seek to in the
    original file.

    Never raises on malformed input past the first pack: a stream that desyncs
    records where and stops, because *"the file is damaged from +N"* is a usable
    answer and an exception is not.
    """
    n = len(blob)
    ps = ProgramStream(n, start)
    if blob[start:start + 4] != PACK_START:
        raise BinaryError(
            "not a program stream: expected a pack start code 00 00 01 BA at "
            "+%d, found %s" % (start, blob[start:start + 4].hex(" ")),
            offset=start, path="mpegps/pack")
    at = start
    private = []
    while at + 4 <= n:
        if blob[at:at + 3] != START_PREFIX:
            ps.problem = ("lost sync at +%d: expected a start code, found %s"
                          % (at, blob[at:at + 4].hex(" ")))
            break
        sid = blob[at + 3]
        if sid == SC_PACK:
            ps.packs += 1
            if (blob[at + 4] & 0xC0) == 0x40:       # MPEG-2 pack header
                ps.mpeg2 = True
                if at + 14 > n:
                    ps.truncated = True
                    break
                scr = _scr(blob, at)
                if ps.first_scr is None:
                    ps.first_scr = scr
                ps.last_scr = scr
                ps.mux_rate = (struct.unpack(">I", b"\x00"
                                             + blob[at + 10:at + 13])[0] >> 2)
                at += 14 + (blob[at + 13] & 0x07)
            else:                                   # MPEG-1 pack header
                at += 12
            continue
        if sid == SC_END:
            ps.end_codes += 1
            at += 4
            continue
        if at + 6 > n:
            ps.truncated = True
            break
        length = struct.unpack(">H", blob[at + 4:at + 6])[0]
        total = 6 + length
        if at + total > n:
            ps.truncated = True
            ps.problem = ("the packet at +%d declares %d bytes and only %d "
                          "remain" % (at, total, n - at))
            break
        if sid in NON_PAYLOAD:
            if sid == SC_SYSTEM:
                ps.system_headers += 1
            elif sid == SC_PRIVATE_2:
                ps.private2_packets += 1
                ps.private2_bytes += length
            else:
                ps.padding_packets += 1
                ps.padding_bytes += length
            at += total
            continue
        offset, size, pts, dts = _pes_payload(blob, at, length)
        packet = Packet(at, total, offset, size, sid, pts, dts,
                        bytes(blob[offset:offset + PRIVATE_HEADER]))
        if sid == SC_PRIVATE_1:
            # Deferred: whether these four bytes are a header is a property of
            # the whole file, and one packet cannot answer it.
            private.append(packet)
        else:
            _place(ps, blob, _key(sid), sid, packet)
        at += total
    ps.consumed = at
    _resolve_private(ps, blob, private)
    ps.tracks = collections.OrderedDict(
        sorted(ps.tracks.items(), key=lambda kv: kv[1].first_offset))
    return ps


def _place(ps, blob, key, stream_id, packet, substream=b"", header_bytes=0):
    track = ps.tracks.get(key)
    if track is None:
        track = ElementaryTrack(key, stream_id, substream, header_bytes)
        ps.tracks[key] = track
    if packet.payload_length and not track.first_payload:
        track.first_payload = bytes(
            blob[packet.payload_offset:packet.payload_offset + 16])
    track.packets.append(packet)


def _resolve_private(ps, blob, packets):
    """Decide whether private stream 1 carries a header here, then build tracks.

    **The test is the payload's own magic**, applied to the first packet of
    every group the candidate header would produce. If stripping four bytes
    puts a format this SDK recognizes at the front of every group, the four
    bytes were a header; if it does not, they were payload and nothing is
    removed. There is no third outcome and no default, which is the point: the
    alternative — strip always, because PS2 does — silently corrupts the head
    of every PSP audio stream, and the alternative to *that* — never strip --
    silently reports a Dolby Digital track as unidentified bytes.
    """
    if not packets:
        return
    groups = collections.OrderedDict()
    for packet in packets:
        groups.setdefault(packet.prefix, []).append(packet)
    # Only groups long enough to show a magic can testify. **At least one must**
    # -- `all()` over an empty sequence is True, so a file of payloads too
    # short to check would otherwise have its first four bytes removed on no
    # evidence at all, which is the exact opposite of what this test is for.
    testable = [g for g in groups.values()
                if g[0].payload_length >= PRIVATE_HEADER + 2]
    strip = bool(testable) and all(
        _identify_payload(blob[g[0].payload_offset + PRIVATE_HEADER:
                               g[0].payload_offset + PRIVATE_HEADER + 8])[0]
        for g in testable)
    if strip:
        ps.private_header = PRIVATE_HEADER
        ps.private_note = (
            "%s, keyed on the four-byte header each "
            "payload begins with; stripping it lands on a magic this SDK "
            "recognizes in every one"
            % counted(len(groups), "private substream"))
        for prefix, group in groups.items():
            key = "private.%s" % prefix.hex()
            for packet in group:
                packet.payload_offset += PRIVATE_HEADER
                packet.payload_length = max(0, packet.payload_length
                                            - PRIVATE_HEADER)
                # Every packet through `_place`, so a group whose first packet
                # is empty still gets its magic read from the next one that
                # carries bytes.
                _place(ps, blob, key, SC_PRIVATE_1, packet, prefix,
                       PRIVATE_HEADER)
        return
    ps.private_header = 0
    ps.private_note = (
        "the first four bytes of a private payload are not a header here: "
        "they differ between packets and hide no magic, so nothing is removed "
        "and the substream framing is left unstated")
    # Fall back to the conventional one-byte substream id, which is at least
    # what the standard reserves the position for — and say no more than that.
    for packet in packets:
        sub = packet.prefix[:1]
        _place(ps, blob, "private.%s" % sub.hex(), SC_PRIVATE_1, packet, sub, 0)


def _key(stream_id):
    if VIDEO_LOW <= stream_id <= VIDEO_HIGH:
        return "video.%02X" % stream_id
    if AUDIO_LOW <= stream_id <= AUDIO_HIGH:
        return "audio.%02X" % stream_id
    return "stream.%02X" % stream_id


def _identify_payload(first_payload):
    """`(codec, extension, playable)` from a payload's own magic. Never a guess.

    Fixed magic numbers only. `_identify_video_payload` adds a structural test
    that this one deliberately does not carry — see there for why.
    """
    for magic, name, ext, playable in PAYLOAD_MAGIC:
        if first_payload.startswith(magic):
            return name, ext, playable
    return "", videostream.NEUTRAL_EXT, False


def _identify_video_payload(first_payload):
    """As `_identify_payload`, plus the structural test for H.264 Annex B.

    Annex B has no constant preamble: what it has is a start code followed by
    a NAL header whose low five bits name the unit type, and a conforming
    stream opens on an access unit delimiter, a parameter set or an SEI. That
    is the stream describing itself, which is the standard the `SShd` and AC-3
    rows already meet.

    **It is asked only where a video payload is expected, and a test found out
    why.** A PSP `PSMF` private-stream payload begins `00 00 01 29` — a
    per-packet field, and by coincidence a start code followed by NAL type 9.
    Offering that test to an audio payload would name an ATRAC3 track as
    H.264 on the strength of four bytes that mean something else entirely.
    A structural sniff is admissible where the container has already said what
    kind of stream this is, and nowhere else.
    """
    name, ext, playable = _identify_payload(first_payload)
    if name:
        return name, ext, playable
    if _h264_first_nal(first_payload) is not None:
        return "H.264 / AVC video (Annex B)", ".264", False
    return "", videostream.NEUTRAL_EXT, False


def _h264_first_nal(blob):
    """The first Annex B NAL type, if these bytes open like H.264."""
    if blob[:4] == b"\x00\x00\x00\x01":
        at = 4
    elif blob[:3] == b"\x00\x00\x01":
        at = 3
    else:
        return None
    if at >= len(blob):
        return None
    header = blob[at]
    if header & 0x80:                       # forbidden_zero_bit must be 0
        return None
    nal = header & 0x1F
    return nal if nal in H264_NAL_FIRST else None


def _head(chunks, size=8192):
    out = bytearray()
    for chunk in chunks:
        out += chunk
        if len(out) >= size:
            break
    return bytes(out)


def _from(late_ms, rate, channels, data):
    """Drop what sounds before the first picture is shown."""
    skip = round(-late_ms * rate / 1000.0) if late_ms < 0 else 0
    return rate, channels, data[skip * 2 * channels:]


#: The fields of Sony's `SShd` header, and its two sample formats.
SS_PCM, SS_ADPCM = 0x01, 0x10


def ss_pcm(blob):
    """`(rate, channels, s16le)` from a Sony SS stream (`SShd` + `SSbd`).

    `SShd` states the format, rate, channel count, and interleave: a run of
    that many bytes per channel, in turn. Format 1 is 16-bit little-endian
    PCM and format 0x10 is SPU2 ADPCM.
    """
    from ..core import movie as movie_mod
    if blob[:4] != b"SShd" or len(blob) < 40:
        raise movie_mod.MovieError("the sound does not open with its header")
    size, kind, rate, channels, run = struct.unpack_from("<5I", blob, 4)
    at = 8 + size
    # Counts from the file: a damaged one must not ask for a billion lists.
    if blob[at:at + 4] != b"SSbd" or not 1 <= channels <= 8 \
            or run < 2 or run & 1:
        raise movie_mod.MovieError("the sound's header does not lead to its data")
    declared = struct.unpack_from("<I", blob, at + 4)[0]
    data = blob[at + 8:at + 8 + declared]
    lanes = [bytearray() for _ in range(channels)]
    # The last round can be short: every channel gets an equal share of it.
    whole = len(data) - len(data) % (run * channels)
    for i, lane in enumerate(lanes):
        for pos in range(i * run, whole, run * channels):
            lane += data[pos:pos + run]
    if kind == SS_PCM:
        pcm = [bytes(lane) for lane in lanes]
    elif kind == SS_ADPCM:
        from . import rwaudio
        pcm = []
        for lane in lanes:
            wave = rwaudio.decode_vag(bytes(lane), sample_rate=rate)
            pcm.append(struct.pack("<%dh" % len(wave.samples), *wave.samples))
    else:
        raise movie_mod.MovieError("a Sony sound format this SDK does not read "
                                   "(0x%X)" % kind)
    if channels == 1:
        return rate, 1, pcm[0]
    out = bytearray(len(pcm[0]) * channels)
    for i, lane in enumerate(pcm):
        out[2 * i::2 * channels] = lane[0::2]
        out[2 * i + 1::2 * channels] = lane[1::2]
    return rate, channels, bytes(out)


#: A PSP movie's private packet opens with its channel number, a zero, and the
#: big-endian offset of the first frame that starts in it.
PSP_SOUND_HEADER = 4


def psp_pcm(track, read):
    """`(rate, channels, s16le)` from a PSP movie's ATRAC3plus track."""
    from ..core import decoders, ffmpeg, movie as movie_mod
    from . import moviepackets
    payload = b"".join(read(o, n)[PSP_SOUND_HEADER:] for o, n in track.ranges)
    size, channels, rate, frames, word = moviepackets.atrac3plus_frames(payload)
    # The same frames in the box Sony's own .at3 files use, which is what the
    # decoder's reader opens.
    fmt = struct.pack("<HHIIHHHHI", 0xFFFE, channels, rate,
                      rate * size // 2048, size, 0, 34, 2048,
                      3 if channels == 2 else 4)
    fmt += bytes.fromhex("bfaa23e958cb7144a119fffa01e4ce62")
    fmt += struct.pack("<HH", 1, (word & 0xFF) << 8 | word >> 8) + bytes(6)
    data = b"".join(frames)
    body = (b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt + b"data"
            + struct.pack("<I", len(data)) + data)
    try:
        got = decoders.decode(b"RIFF" + struct.pack("<I", len(body)) + body,
                              "atrac3plus", input_format="wav", rate=rate,
                              channels=channels)
    except (ffmpeg.FFmpegError, ffmpeg.FFmpegUnavailable) as exc:
        raise movie_mod.MovieError(decoders.in_plain_words(exc))
    return got.sample_rate, got.channels, bytes(got.pcm)


@register
class MpegPsCodec(Codec):
    name = "mpeg-ps"
    title = "MPEG program stream"
    #: **No extension is claimed.** `.pss` belongs to `codecs.pss` in the
    #: catalog and to this codec only when the bytes say so, which the magic
    #: settles at MAGIC strength — above the DECLARED match an extension can
    #: make. Claiming `.pss` here as well would put this reader in front of a
    #: *truncated* static world, whose precise refusal is worth more than a
    #: second codec's guess.
    ext = ()
    magic = PACK_START
    magic_offset = 0
    platform = "any"
    #: A demux walks to the last pack, so a 64 MiB window is not the file.
    needs_whole_file = True
    claims = CLAIMS

    #: How much of a demuxed video stream to hand `codecs.m2v` for its headers.
    #: A sequence header lives in the first hundred bytes; a megabyte is a
    #: generous margin that still costs nothing next to a 176 MB stream.
    HEADER_WINDOW = 1 << 20

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        ps = demux(blob)
        self.read_video_headers(ps, blob)
        return ps

    def read_video_headers(self, ps, blob):
        """Read each video track's own declarations, by demuxing its head.

        **The reader is `codecs.m2v` and that is deliberate.** It was written
        for bare elementary streams and has no idea a program stream exists, so
        when it reports 640x448 at 29.97 from bytes this module assembled, two
        modules agree about something neither could fake alone.
        """
        from . import m2v as m2v_mod
        for track in ps.video_tracks:
            head = bytearray()
            for offset, length in track.ranges:
                head += blob[offset:offset + length]
                if len(head) >= self.HEADER_WINDOW:
                    break
            if not head:
                continue
            if _h264_first_nal(track.first_payload):
                from . import moviepackets
                try:
                    unit = next(moviepackets.avc_units([bytes(head)]), ())
                    ps.avc_headers[track.key] = moviepackets.avc_header(unit)[1]
                except (ValueError, IndexError):
                    pass                # the picture's size stays unstated
                continue
            try:
                ps.video_headers[track.key] = m2v_mod.M2vCodec().parse(
                    bytes(head))
            except Exception:                                # noqa: BLE001
                # A stream this SDK cannot read is still a stream it can
                # export. Saying nothing about its dimensions is correct;
                # refusing to extract it would not be.
                pass

    # -- the video contract --------------------------------------------------
    def video_contract(self):
        return ("MPEG program stream (Sony `.PSS`, `.MPG`, `.VOB`)",
                (".pss", ".mpg", ".mpeg", ".vob"), videostream.LOSSLESS,
                "Video is demuxed to its exact elementary stream and audio to "
                "its own payload; both are byte-for-byte the container's, "
                "with only PES headers left behind.",
                "72 of 72 corpus program streams; the demuxed video passes "
                "codecs.m2v's tiling and temporal_reference oracles")

    # -- the authoring contract ----------------------------------------------
    def video_population(self):
        """Which set of files each of this codec's counts is about.

        **The widest name-to-content gap after XMV, and in the same
        direction.** This codec declares no extension and claims on the pack
        header, so dispatch follows content; `.pss` is claimed by `codecs.pss`,
        which reads Burnout's static worlds. 649 files carry a name this
        format's contract lists and **72 of them are program streams** — the
        other 577 are static worlds sharing the extension, which is the second
        format `.pss` names and the reason neither codec may claim it by name.

            named        649   `.pss` 649, `.mpg`/`.mpeg`/`.vob` 0 each
            identified    72   files opening on a pack header
            readable      72   every one of them demuxes
            editable      72   the demuxed video exports byte for byte

        **None of the 72 belongs to a Burnout title.** They are guests on
        multi-title demo discs, which is why this format has the best-understood
        container in the matrix and no Burnout consumer at all.
        """
        from ..core import population
        return population.Population(
            named=649, identified=72, readable=72, editable=72,
            note="577 of the 649 named .pss are Burnout static worlds read by "
                 "codecs.pss, not program streams -- one extension, two "
                 "formats")

    def video_capabilities(self):
        """The six verbs of `core.videocontract`, for an MPEG program stream.

        **The best-understood container in this SDK has no Burnout
        consumer**, which is the reason the writer is deferred rather than
        scheduled. Every one of the 72 corpus program streams is a guest on a
        multi-game demo disc — SOCOM, Ratchet & Clank, Hitman 2, Star Wars
        Battlefront, Genji, ATV, A Dog's Life, Ribbit King, and the magazine
        discs' own trailer reels. **The build directory names a carrier, not a
        consumer.**
        """
        from ..core import videocontract as vc
        rows = {
            "read": vc.answer(
                "read", vc.PROVEN,
                "72 of 72 corpus program streams: the pack chain tiles the "
                "file and every one ends on 00 00 01 B9."),
            "extract": vc.answer(
                "extract", vc.PROVEN,
                "2,791,343,184 video bytes matched an independently written "
                "reference demuxer exactly, and the demuxed video satisfies "
                "codecs.m2v's tiling and temporal_reference laws on 72 of 72."),
            "remux": vc.answer(
                "remux", vc.MEASURED,
                "Into Matroska: `tools.moviefile` copies every coded picture, "
                "puts every sound track of the movie beside it, and reads the "
                "file back against the source. **An equal-length "
                "single-stream replacement needs no muxer at all** and is "
                "the cheapest real capability this format offers -- see "
                "`author`."),
            "author": vc.answer(
                "author", vc.DERIVED,
                "A deterministic muxer is feasible and the geometry is "
                "rigid: 223,712 of 223,713 packs are 16,384 bytes, stuffing "
                "is zero on all of them, and the sector alignment is uniform "
                "per file. **It also need not be written here.** FFmpeg "
                "ships five program-stream muxers -- `mpeg` "
                "(ff_mpeg1system_muxer), `vcd`, `vob`, `svcd`, `dvd` -- and "
                "its pack size, defaulting to 2,048, is validated over "
                "[20, 8388618] and settable, so 16,384 is inside its range. "
                "What FFmpeg will not produce is this corpus's Sony "
                "private-stream-1 audio framing, so *generic program-stream "
                "validity* and *compatibility with the shipped envelope* are "
                "two different claims and only the first is externally "
                "solved. Separately and more cheaply: **an equal-length "
                "replacement of the video elementary stream touches no "
                "container byte at all** -- every pack header, SCR, mux "
                "rate, system header, PES header and padding byte keeps its "
                "offset, because the operation overwrites only the PES "
                "payload ranges. Its whole cost is producing a stream of "
                "exactly the right length, and these files carry no MPEG-2 "
                "zero-stuffing to pad with. Not implemented, and deliberately "
                "not scheduled -- no Burnout title consumes the format."),
            "encode": vc.answer(
                "encode", vc.REFUSED,
                "**By this SDK: refused and enforced**, by the same import-"
                "closure rule as every other format. **Externally: mature "
                "encoders exist** for MPEG-2 video and AC-3; SS ADPCM is the "
                "one with no obvious external encoder, and no Burnout title "
                "consumes this container anyway."),
            "reproduce": vc.answer(
                "reproduce", vc.REFUSED,
                "The SCR a pack carries tracks presentation rather than "
                "arrival, and no rule derived from the streams reproduces "
                "the shipped values. A structurally valid program stream can "
                "be written; the original file's bytes cannot be recovered "
                "from its own streams, so byte identity is refuted rather "
                "than unattempted."),
        }
        return rows, "0 -- 72 in the corpus, every one a guest on a demo disc"

    def video_streams(self, obj, ctx=None):
        out = [self._stream(obj, t) for t in obj.tracks.values()]
        # Video first: it is what a person opening a movie came for.
        order = {videostream.VIDEO: 0, videostream.AUDIO: 1,
                 videostream.OTHER: 2}
        out.sort(key=lambda s: (order.get(s.kind, 3), s.key))
        return tuple(out)

    #: The sentence every stream out of this container carries. Stated once so
    #: the UI, the sidecar and the tests read the same words.
    TRANSFORM = ("the PES header of each packet stays in the container; the "
                 "elementary stream is defined as what follows it")

    def _stream(self, ps, track):
        columns = [("stream id", "0x%02X" % track.stream_id),
                   ("packets", "%d" % len(track.packets)),
                   ("payload bytes", "%d" % track.bytes)]
        first, last = track.pts_range()
        if first is not None:
            columns.append(("PTS range", "%d .. %d (90 kHz)" % (first, last)))
        transform = self.TRANSFORM
        if track.header_bytes:
            transform += ("; and this container's own %d-byte private header "
                          "is removed with it" % track.header_bytes)
        if track.kind == videostream.VIDEO:
            return self._video_stream(ps, track, columns, transform)
        codec, ext, playable = _identify_payload(track.first_payload)
        if track.stream_id == SC_PRIVATE_1:
            columns.insert(1, ("private header", track.substream.hex(" ")))
            columns.append(("payload magic",
                            track.first_payload[:4].hex(" ") or "(empty)"))
            label = "Audio (private %s)%s" % (
                track.substream.hex(" ") or "0xBD",
                " -- " + codec if codec else " -- unidentified payload")
            note = ps.private_note
        else:
            codec = codec or "MPEG audio"
            ext = ext if codec != "MPEG audio" else ".mp2"
            label = "Audio 0x%02X -- %s" % (track.stream_id, codec)
            note = "Extracted exactly as the container holds it."
        return videostream.Stream(
            track.key, track.kind, track.ranges, codec=codec, label=label,
            extension=ext, standard=bool(codec), playable=playable,
            header_bytes_removed=track.header_bytes, transform=transform,
            note=note, container=self.title, columns=columns,
            truncated=ps.truncated)

    def _video_stream(self, ps, track, columns, transform):
        v = ps.video_headers.get(track.key)
        codec, ext, playable = "", videostream.NEUTRAL_EXT, False
        standard = False
        if v is not None:
            codec = "MPEG-2 video" if v.mpeg2 else "MPEG-1 video"
            ext, standard = ".m2v", True
            columns += [("dimensions", "%d x %d" % (v.width, v.height)),
                        ("frame rate", "%.3f fps" % v.frame_rate),
                        ("coded pictures", "%d in the first %s read"
                         % (len(v.pictures),
                            videostream._bytes(self.HEADER_WINDOW)))]
            note = ("Extraction, not conversion: these are the compressed "
                    "frames the disc holds. A bare elementary stream carries "
                    "no container timestamps, so a player may need the "
                    "playable copy to show it at the right rate.")
        else:
            codec, ext, playable = _identify_video_payload(track.first_payload)
            standard = bool(codec)
            note = ("The video payload is exported exactly as the container "
                    "holds it.")
            if not codec:
                note += (" This SDK could not read its headers, so it is not "
                         "named and takes a neutral extension rather than a "
                         "borrowed one.")
            columns.append(("payload magic",
                            track.first_payload[:4].hex(" ") or "(empty)"))
        return videostream.Stream(
            track.key, videostream.VIDEO, track.ranges, codec=codec,
            label="Video 0x%02X%s" % (track.stream_id,
                                      " -- " + codec if codec else ""),
            extension=ext, standard=standard, playable=playable,
            header_bytes_removed=track.header_bytes, transform=transform,
            note=note, container=self.title, columns=columns,
            truncated=ps.truncated)

    # -- the movie -----------------------------------------------------------
    def movie(self, ps, read, ctx=None):
        """The picture and every sound track, on the container's own clock.

        The clock's zero is when the first picture is shown. The first
        picture in the file is not always that one: 13 of the 81 distinct
        movies that hold sound, all advertisements on the demo discs
        SCUS-97190, SCED-50748, and SCUS-97418, open with a picture shown
        third, and the file's first time stamp is that picture's. Taken as
        the zero, it put their sound 67 or 80 ms ahead. A PSP sound track
        starts before the zero by its encoder's delay, 2,416 samples, and
        what lies before the first picture is left out, which is what the
        time stamps ask of a player.
        """
        from ..core import matroska, movie as movie_mod
        from . import moviepackets
        if not ps.video_tracks:
            raise movie_mod.MovieError("this file holds sound and no picture")
        track = ps.video_tracks[0]
        stamp = next((p.pts for p in track.packets if p.pts is not None), 0)

        def chunks():
            for offset, length in track.ranges:
                yield read(offset, length)

        same = ""
        if track.key in ps.video_headers or not _h264_first_nal(
                track.first_payload):
            private, w, h, shown, rate = moviepackets.mpeg2_header(
                _head(chunks()))
            video = matroska.VideoTrack("V_MPEG2", w, h, private, rate, shown)

            def pictures(clock=None):
                return moviepackets.mpeg2(chunks(), clock=clock)
        else:
            unit = next(moviepackets.avc_units(chunks()), ())
            private, sps = moviepackets.avc_header(unit)
            rate = sps.rate or 30000 / 1001.0
            video = matroska.VideoTrack("V_MPEG4/ISO/AVC", sps.width, sps.height,
                                        private, rate)
            same = ("each start code became the length the new container asks "
                    "for; the coded pictures are unchanged")

            def pictures(clock=None):
                return moviepackets.avc(chunks(), 1000.0 / rate, clock=clock)
        opening = next(iter(pictures()), None)
        zero = stamp - 90.0 * (opening.time_ms if opening else 0.0)
        sounds, notes = [], []
        for number, audio in enumerate(ps.audio_tracks, 1):
            name = "Sound" if len(ps.audio_tracks) == 1 else "Sound %d" % number
            try:
                sounds.append(self.sound(ps, audio, read, name, zero))
            except movie_mod.MovieError as exc:
                notes.append("%s: %s" % (name, exc))
        return movie_mod.Movie(video, pictures, sounds, notes, same)

    def sound(self, ps, track, read, name, zero=None):
        """One track as a `core.movie.Sound`. Raises `MovieError` if unread."""
        from ..core import matroska, movie as movie_mod
        from . import moviepackets
        first = next((p.pts for p in track.packets if p.pts is not None), None)
        late = 0.0 if zero is None or first is None else (first - zero) / 90.0

        def payload():
            return b"".join(read(o, n) for o, n in track.ranges)

        head = track.first_payload
        if head.startswith(b"SShd"):
            def make():
                return _from(late, *ss_pcm(payload()))
            offset, length = track.ranges[0]
            kind, rate, channels = struct.unpack_from(
                "<3I", read(offset, min(length, 24)), 8)
            return movie_mod.pcm_sound(
                name, make, start_ms=max(0.0, late),
                about=("Sony PCM" if kind == SS_PCM else "SPU2 ADPCM", rate,
                       channels, track.bytes))
        if head.startswith(b"\x0b\x77"):
            _size, rate, channels = moviepackets.ac3_frame(head)

            def load():
                return (matroska.SoundTrack("A_AC3", rate, channels, name=name),
                        moviepackets.ac3(payload(), max(0.0, late)))
            return movie_mod.Sound(name, load, about=(
                "AC-3", rate, channels, track.bytes))
        if head[4:6] == b"\x0f\xd0":
            def make():
                return _from(late, *psp_pcm(track, read))
            return movie_mod.pcm_sound(name, make, start_ms=max(0.0, late),
                                       about=("Sony ATRAC3plus", 0, 0,
                                              track.bytes))
        raise movie_mod.MovieError("a sound format this SDK does not read (%s)"
                                   % (head[:8].hex(" ") or "empty"))

    # -- validate ------------------------------------------------------------
    def validate(self, ps, ctx=None):
        c = Checker(self.name)
        c.error(ps.packs > 0, "NO_PACKS",
                "no pack headers: this is not a program stream",
                claim="mpegps.container")
        c.error(not ps.problem, "DESYNC", ps.problem or "in sync",
                claim="mpegps.demux")
        c.error(bool(ps.tracks), "NO_STREAMS",
                "the container holds no elementary stream",
                claim="mpegps.container")
        c.warn(not ps.truncated, "TRUNCATED",
               "the file ends inside a packet, so the last stream fragment is "
               "incomplete and no export from it is byte-exact",
               claim="mpegps.container")
        c.warn(ps.consumed == ps.size, "NOT_TILED",
               "start codes account for %d of %d bytes"
               % (ps.consumed - ps.start, ps.size - ps.start),
               claim="mpegps.demux")
        c.warn(len(ps.video_tracks) <= 1, "MANY_VIDEO",
               "%d video streams; the corpus holds one per file, so this is a "
               "shape nothing here has seen" % len(ps.video_tracks),
               claim="mpegps.container")
        for track in ps.video_tracks:
            # **Unread and unidentified are different.** A PSP movie's H.264
            # stream is not an MPEG-2 elementary stream and never will be, so
            # warning that `codecs.m2v` declined it would report a correct
            # reading as a shortfall. The warning is for a payload nothing here
            # can name at all.
            known = (track.key in ps.video_headers
                     or _identify_video_payload(track.first_payload)[0])
            c.warn(bool(known), "VIDEO_UNIDENTIFIED",
                   "stream %s carries a payload no reader here names (%s); it "
                   "still exports byte-exact"
                   % (track.key, track.first_payload[:6].hex(" ") or "empty"),
                   claim="mpegps.demux")
        if ps.private_note:
            c.note("PRIVATE_FRAMING", ps.private_note, claim="mpegps.private")
        # The compressed payload is the file, and none of it is interpreted.
        # Saying so is the honest coverage number, exactly as `m2v` does.
        payload = sum(t.bytes for t in ps.tracks.values())
        c.unmodelled(payload,
                     "compressed elementary-stream payload -- this codec "
                     "demultiplexes the container and decodes nothing")
        rep = c.done()
        rep.stats["bytes_total"] = ps.size
        rep.stats["packs"] = ps.packs
        rep.stats["streams"] = len(ps.tracks)
        rep.stats["video_streams"] = len(ps.video_tracks)
        rep.stats["padding_bytes"] = ps.padding_bytes
        rep.stats["payload_bytes"] = payload
        return rep

    # -- spans ---------------------------------------------------------------
    def spans(self, ps, blob, ctx=None):
        """Every payload interpreted, every header carried.

        The ledger is what makes *"no packet is silently dropped"* checkable
        rather than asserted: `seal()` turns anything this walk did not name
        into a carried span, so a demux that skipped a packet shows up as a
        carried region exactly that packet's size.
        """
        from ..core import spans as spans_mod
        led = spans_mod.SpanLedger(len(blob), self.name)
        for track in ps.tracks.values():
            owner = "mpeg-ps/%s" % track.key
            for offset, length in track.ranges:
                led.own(offset, length, owner, grade=provenance.OBS,
                        claim="mpegps.demux")
        return led.seal(owner="mpeg-ps/(container headers and padding)")

    # -- presentation --------------------------------------------------------
    def _columns(self, ps):
        rows = [
            ("container", "MPEG-2 program stream" if ps.mpeg2
             else "MPEG-1 system stream"),
            ("packs", "%d" % ps.packs),
            ("system headers", "%d" % ps.system_headers),
            ("elementary streams", "%d" % len(ps.tracks)),
            ("video streams", "%d" % len(ps.video_tracks)),
            ("audio streams", "%d" % len(ps.audio_tracks)),
            ("padding", "%d bytes in %d packets"
             % (ps.padding_bytes, ps.padding_packets)),
            ("private stream 2", "%d bytes in %d packets"
             % (ps.private2_bytes, ps.private2_packets)),
            ("end codes", "%d" % ps.end_codes),
        ]
        if ps.mux_rate:
            rows.append(("mux rate", "%.2f Mbit/s (%d x 50 byte/s)"
                         % (ps.mux_rate * 50 * 8 / 1e6, ps.mux_rate)))
        if ps.first_scr is not None and ps.last_scr is not None:
            rows.append(("duration from SCR", preview.format_duration(
                self.duration(ps))))
        return rows

    def duration(self, ps):
        """Seconds, from the SCR span — the container's own clock.

        Not from the frame count: `read_video_headers` reads only the first
        megabyte, so a picture count taken from it is a count of the opening
        seconds and would report a two-minute trailer as four.
        """
        if ps.first_scr is not None and ps.last_scr is not None:
            return max(0.0, (ps.last_scr - ps.first_scr) / 90000.0)
        return 0.0

    def previews(self, ps, ctx=None):
        source = (ctx.source if ctx else "") or ""
        stem = source.replace("\\", "/").rsplit("/", 1)[-1] or "video"
        tracks = []
        for stream in self.video_streams(ps):
            if stream.kind != videostream.VIDEO:
                continue
            v = ps.video_headers.get(stream.key)
            shown = v or ps.avc_headers.get(stream.key)
            tracks.append(preview.VideoTrack(
                label="%s (%s)" % (stem, stream.key),
                codec=stream.codec or "unidentified video payload",
                width=shown.width if shown else 0,
                height=shown.height if shown else 0,
                frame_rate=v.frame_rate if v else shown.rate if shown else 0.0,
                frames=len(v.pictures) if v else 0,
                duration=self.duration(ps),
                note="demultiplexed from a program stream; the SDK reads "
                     "structure and decodes no pictures",
                columns=self._columns(ps) + list(stream.columns),
                structure=[("GOP %d at %s" % (g.index, g.timecode_text),
                            "%d pictures (%s)"
                            % (len(g.pictures),
                               "".join(p.kind for p in g.pictures[:24])))
                           for g in (v.gops[:200] if v else [])],
                obj=stream))
        out = {preview.VIDEO: tracks} if tracks else {}
        from ..core import movie as movie_mod
        sounds = movie_mod.sound_rows(self, ps, ctx) if ps.audio_tracks else ()
        if sounds:
            out[preview.AUDIO] = sounds
        return out

    def outline(self, ps, ctx=None):
        root = OutlineNode(
            self.title, kind=outline_mod.CONTAINER, size=ps.size, offset=0,
            grade=provenance.OBS,
            detail="%d packs, %d elementary streams"
                   % (ps.packs, len(ps.tracks)))
        for name, value in self._columns(ps):
            root.add(OutlineNode(name, kind=outline_mod.LEAF, size=0, offset=0,
                                 grade=provenance.OBS, detail=str(value)))
        streams = OutlineNode("elementary streams", kind=outline_mod.CONTAINER,
                              size=0, offset=0, grade=provenance.OBS,
                              detail="%d" % len(ps.tracks))
        for stream in self.video_streams(ps):
            node = OutlineNode(
                stream.label,
                kind=outline_mod.AUDIO if stream.kind == videostream.AUDIO
                else outline_mod.CONTAINER,
                size=stream.byte_length, offset=stream.span[0],
                grade=provenance.OBS, detail=stream.summary())
            for name, value in stream.columns:
                node.add(OutlineNode(name, kind=outline_mod.LEAF, size=0,
                                     offset=0, grade=provenance.OBS,
                                     detail=str(value)))
            streams.add(node)
        root.add(streams)
        return root
