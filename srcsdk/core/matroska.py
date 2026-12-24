"""srcsdk.core.matroska — put coded pictures and sound in a `.mkv`, unchanged.

    writer = Writer(fh, [VideoTrack(...), SoundTrack(...)], title="Intro")
    writer.write(video_packets, sound_packets)      # iterables of Packet
    writer.close()

    for track, packets in read(path): ...           # the same bytes back

**Why this SDK writes a container itself.** The movies on the discs sit in
seven wrappers, five of which no ordinary player opens: a bare MPEG-2 stream
with no clock, a Sony program stream with SS ADPCM sound, a PSP `PSMF`, an
Xbox `XMV`, and a Nintendo DS 4XM movie. In every one the codec inside is one
that players decode. What is missing is the box, and a box is arithmetic: a
track description, then each coded picture with the time it is shown. The
small FFmpeg a release carries cannot read four of the five, and the numbers a
box needs (which byte ranges are a picture, and when it appears) are what the
codecs here already read out of the source.

**Why Matroska.** It is the one common container that takes all five video
codecs as they are: MPEG-2, H.264, WMV2, WMV3, and 4XM (the last three under
`V_MS/VFW/FOURCC`, Matroska's own way to carry a Windows codec). MP4 has no
registered entry for the last three. Sound is linear PCM, which Matroska takes
as it is and MP4 does not, or the source's own coded sound where a player
knows it.

**Never an encoder.** A `Packet` holds bytes the caller read from the source,
and `Writer` copies them. `read()` hands them back, so an export can be
compared with its source rather than trusted.

The subset written: one Segment with a known size, a SeekHead, Info, Tracks,
Clusters of SimpleBlocks (no lacing), and Cues on every key picture, so a
player can seek. RFC 9559 (Matroska) and RFC 8794 (EBML) define all of it.
Times are whole milliseconds, the timestamp scale nearly every Matroska file
uses. Stdlib-only.
"""
import struct

EBML = 0x1A45DFA3
SEGMENT = 0x18538067
SEEK_HEAD, SEEK, SEEK_ID, SEEK_POSITION = 0x114D9B74, 0x4DBB, 0x53AB, 0x53AC
INFO, TIMESTAMP_SCALE, DURATION = 0x1549A966, 0x2AD7B1, 0x4489
MUXING_APP, WRITING_APP, TITLE = 0x4D80, 0x5741, 0x7BA9
TRACKS, TRACK_ENTRY = 0x1654AE6B, 0xAE
TRACK_NUMBER, TRACK_UID, TRACK_TYPE = 0xD7, 0x73C5, 0x83
FLAG_DEFAULT, FLAG_LACING, DEFAULT_DURATION = 0x88, 0x9C, 0x23E383
NAME, LANGUAGE, CODEC_ID, CODEC_PRIVATE = 0x536E, 0x22B59C, 0x86, 0x63A2
VIDEO, PIXEL_WIDTH, PIXEL_HEIGHT = 0xE0, 0xB0, 0xBA
DISPLAY_WIDTH, DISPLAY_HEIGHT = 0x54B0, 0x54BA
AUDIO, SAMPLING_FREQUENCY, CHANNELS, BIT_DEPTH = 0xE1, 0xB5, 0x9F, 0x6264
CLUSTER, TIMESTAMP, SIMPLE_BLOCK = 0x1F43B675, 0xE7, 0xA3
CUES, CUE_POINT, CUE_TIME, CUE_TRACK_POSITIONS = (0x1C53BB6B, 0xBB, 0xB3, 0xB7)
CUE_TRACK, CUE_CLUSTER_POSITION = 0xF7, 0xF1
VOID = 0xEC

TYPE_VIDEO, TYPE_AUDIO = 1, 2

#: A cluster ends at the first key picture after this much time, and in any
#: case after `CLUSTER_MOST` or `CLUSTER_BYTES`. A block's time is a signed
#: 16-bit offset from its cluster's, so a cluster may never reach 32.767 s.
CLUSTER_LEAST_MS, CLUSTER_MOST_MS, CLUSTER_BYTES = 1000, 5000, 8 << 20

APP = "SRC Explorer"


class MatroskaError(ValueError):
    """The tracks or packets cannot be written, or a file cannot be read."""


class Packet(object):
    """One coded picture or run of sound: when it is shown, and its bytes."""

    __slots__ = ("time_ms", "data", "key", "order_ms")

    def __init__(self, time_ms, data, key=True, order_ms=None):
        self.time_ms = time_ms
        self.data = data
        self.key = key
        #: Where it belongs in the file. A picture shown later than pictures
        #: that follow it in the stream (a reference for B pictures) must
        #: still be written before them.
        self.order_ms = time_ms if order_ms is None else order_ms


class VideoTrack(object):
    kind = TYPE_VIDEO

    def __init__(self, codec_id, width, height, private=b"", frame_rate=0.0,
                 display=None, name=""):
        self.codec_id = codec_id
        self.width, self.height = int(width), int(height)
        self.private = bytes(private)
        self.frame_rate = frame_rate
        #: `(width, height)` the picture is meant to be shown at, when its
        #: pixels are not square.
        self.display = display
        self.name = name


class SoundTrack(object):
    kind = TYPE_AUDIO

    def __init__(self, codec_id, sample_rate, channels, bits=0, private=b"",
                 name="", language="und"):
        self.codec_id = codec_id
        self.sample_rate, self.channels = int(sample_rate), int(channels)
        self.bits = bits
        self.private = bytes(private)
        self.name = name
        #: ISO 639-2, `und` when the source does not say.
        self.language = language or "und"


def bitmap_info(fourcc, width, height, extra=b""):
    """The `BITMAPINFOHEADER` that is the private data of `V_MS/VFW/FOURCC`."""
    return struct.pack("<IiiHH4sIiiII", 40 + len(extra), width, height, 1, 24,
                       fourcc, width * height * 3, 0, 0, 0, 0) + bytes(extra)


# ------------------------------------------------------------- writing ----
def _id(number):
    return number.to_bytes((number.bit_length() + 7) // 8, "big")


def _size(n, width=0):
    if not width:
        width = 1
        while n >= (1 << (7 * width)) - 1:
            width += 1
    return ((1 << (7 * width)) | n).to_bytes(width, "big")


def _el(number, payload):
    return _id(number) + _size(len(payload)) + payload


def _uint(number, value):
    value = int(value)
    return _el(number, value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big"))


def _float(number, value):
    return _el(number, struct.pack(">d", value))


def _text(number, value):
    return _el(number, str(value).encode("utf-8"))


def _track_entry(number, track, default):
    out = [_uint(TRACK_NUMBER, number), _uint(TRACK_UID, number),
           _uint(TRACK_TYPE, track.kind), _uint(FLAG_LACING, 0),
           _uint(FLAG_DEFAULT, 1 if default else 0),
           _text(CODEC_ID, track.codec_id)]
    if track.name:
        out.append(_text(NAME, track.name))
    if track.private:
        out.append(_el(CODEC_PRIVATE, track.private))
    if track.kind == TYPE_VIDEO:
        out.append(_text(LANGUAGE, "und"))
        if track.frame_rate > 0:
            out.append(_uint(DEFAULT_DURATION, round(1e9 / track.frame_rate)))
        shown = track.display or (track.width, track.height)
        out.append(_el(VIDEO, _uint(PIXEL_WIDTH, track.width)
                       + _uint(PIXEL_HEIGHT, track.height)
                       + _uint(DISPLAY_WIDTH, shown[0])
                       + _uint(DISPLAY_HEIGHT, shown[1])))
    else:
        out.append(_text(LANGUAGE, track.language))
        sound = _float(SAMPLING_FREQUENCY, float(track.sample_rate)) \
            + _uint(CHANNELS, track.channels)
        if track.bits:
            sound += _uint(BIT_DEPTH, track.bits)
        out.append(_el(AUDIO, sound))
    return _el(TRACK_ENTRY, b"".join(out))


class Writer(object):
    """Writes one Matroska file to a seekable binary `fh`."""

    SEEK_ROOM = 128

    def __init__(self, fh, tracks, title=""):
        self.fh = fh
        self.tracks = list(tracks)
        if not self.tracks:
            raise MatroskaError("a movie needs at least one track")
        for track in self.tracks:
            if track.kind == TYPE_VIDEO and not (track.width and track.height):
                raise MatroskaError("the picture has no size")
        self._cues = []
        self._cluster = []
        self._bytes = 0
        self._start = None
        self._end_ms = 0
        #: Packets and payload bytes written, per track.
        self.counts = [[0, 0] for _ in self.tracks]
        head = (_uint(0x4286, 1) + _uint(0x42F7, 1) + _uint(0x42F2, 4)
                + _uint(0x42F3, 8) + _text(0x4282, "matroska")
                + _uint(0x4287, 4) + _uint(0x4285, 2))
        fh.write(_el(EBML, head) + _id(SEGMENT))
        self._size_at = fh.tell()
        fh.write(_size(0, 8))
        self._origin = fh.tell()
        fh.write(b"\0" * self.SEEK_ROOM)
        self._info_at = fh.tell()
        info = _uint(TIMESTAMP_SCALE, 1000000) + _text(MUXING_APP, APP) \
            + _text(WRITING_APP, APP)
        if title:
            info += _text(TITLE, title)
        fh.write(_el(INFO, info + _float(DURATION, 0.0)))
        self._duration_at = fh.tell() - 8
        self._tracks_at = fh.tell()
        first = {}
        for i, track in enumerate(self.tracks):
            first.setdefault(track.kind, i)
        fh.write(_el(TRACKS, b"".join(
            _track_entry(i + 1, t, first[t.kind] == i)
            for i, t in enumerate(self.tracks))))

    def write(self, *streams):
        """Interleave one iterable of `Packet` per track, in track order."""
        import heapq

        def keyed(i, packets):
            order = -1
            for n, packet in enumerate(packets):
                order = max(order, packet.order_ms)
                yield (order, i, n, packet)

        if len(streams) != len(self.tracks):
            raise MatroskaError("%d tracks and %d streams of packets"
                                % (len(self.tracks), len(streams)))
        for _order, i, _n, packet in heapq.merge(
                *(keyed(i, s) for i, s in enumerate(streams)),
                key=lambda item: item[:3]):
            self.add(i, packet)

    def add(self, index, packet):
        at = int(round(packet.time_ms))
        if at < 0:
            raise MatroskaError("a packet before the start of the movie")
        video = self.tracks[index].kind == TYPE_VIDEO
        if self._start is not None:
            span = at - self._start
            if (video and packet.key and span >= CLUSTER_LEAST_MS) \
                    or abs(span) >= CLUSTER_MOST_MS \
                    or self._bytes >= CLUSTER_BYTES:
                self._flush()
        if self._start is None:
            self._start = at
        if video and packet.key:
            self._cues.append((at, index + 1, self.fh.tell() - self._origin))
        body = _size(index + 1) + struct.pack(
            ">hB", at - self._start, 0x80 if packet.key else 0) \
            + bytes(packet.data)
        self._cluster.append(_el(SIMPLE_BLOCK, body))
        self._bytes += len(packet.data)
        self.counts[index][0] += 1
        self.counts[index][1] += len(packet.data)
        self._end_ms = max(self._end_ms, packet.time_ms)

    def _flush(self):
        if self._start is None:
            return
        body = _uint(TIMESTAMP, self._start) + b"".join(self._cluster)
        self.fh.write(_id(CLUSTER) + _size(len(body)) + body)
        self._cluster, self._bytes, self._start = [], 0, None

    def close(self, duration_ms=0.0):
        """Write the index and the sizes. `fh` stays open."""
        self._flush()
        fh = self.fh
        cues_at = 0
        if self._cues:
            cues_at = fh.tell()
            fh.write(_el(CUES, b"".join(
                _el(CUE_POINT, _uint(CUE_TIME, at) + _el(
                    CUE_TRACK_POSITIONS, _uint(CUE_TRACK, number)
                    + _uint(CUE_CLUSTER_POSITION, where)))
                for at, number, where in self._cues)))
        end = fh.tell()
        fh.seek(self._size_at)
        fh.write(_size(end - self._origin, 8))
        fh.seek(self._duration_at)
        fh.write(struct.pack(">d", float(max(duration_ms, self._end_ms))))
        seeks = [(INFO, self._info_at), (TRACKS, self._tracks_at)]
        if cues_at:
            seeks.append((CUES, cues_at))
        head = _el(SEEK_HEAD, b"".join(
            _el(SEEK, _el(SEEK_ID, _id(number))
                + _uint(SEEK_POSITION, at - self._origin))
            for number, at in seeks))
        room = self.SEEK_ROOM - len(head)
        fh.seek(self._origin)
        fh.write(head + _id(VOID) + _size(room - 9, 8) + b"\0" * (room - 9))
        fh.seek(end)


# ------------------------------------------------------------- reading ----
class ReadTrack(object):
    """One track of a file as `read()` found it."""

    def __init__(self):
        self.number = 0
        self.kind = 0
        self.codec_id = ""
        self.private = b""
        self.name = ""
        self.language = "eng"
        self.width = self.height = 0
        self.sample_rate = 0.0
        self.channels = 0

    def __repr__(self):
        return "ReadTrack(%d, %s)" % (self.number, self.codec_id)


class Reader(object):
    """The tracks and packets of a Matroska file, read in file order.

    Enough of the format to check what `Writer` wrote, from the bytes on disk
    and not from anything `Writer` remembers.
    """

    def __init__(self, fh):
        self.fh = fh
        self.tracks = {}
        self.duration_ms = 0.0
        self.cues = 0
        fh.seek(0)
        number, size, at = self._head()
        if number != EBML:
            raise MatroskaError("not a Matroska file")
        fh.seek(at + size)
        number, size, at = self._head()
        if number != SEGMENT:
            raise MatroskaError("no Segment after the header")
        self.origin, self.end = at, at + size
        fh.seek(0, 2)
        if fh.tell() != self.end:
            raise MatroskaError("the Segment states %d bytes and the file holds %d"
                                % (size, fh.tell() - at))
        self._clusters = []
        at = self.origin
        while at < self.end:
            fh.seek(at)
            number, size, body = self._head()
            if number == INFO:
                for n, payload in self._children(body, size):
                    if n == DURATION:
                        self.duration_ms = struct.unpack(
                            ">d" if len(payload) == 8 else ">f", payload)[0]
            elif number == TRACKS:
                for n, payload in self._children(body, size):
                    if n == TRACK_ENTRY:
                        self._entry(payload)
            elif number == CLUSTER:
                self._clusters.append((body, size))
            elif number == CUES:
                self.cues = sum(1 for _ in self._children(body, size))
            at = body + size
        if at != self.end:
            raise MatroskaError("the elements do not fill the Segment")

    def _head(self):
        first = self.fh.read(1)
        if not first:
            raise MatroskaError("the file ends inside an element")
        width = 9 - first[0].bit_length()
        number = int.from_bytes(first + self.fh.read(width - 1), "big")
        first = self.fh.read(1)[0]
        width = 9 - first.bit_length()
        size = int.from_bytes(bytes([first & ((1 << (8 - width)) - 1)])
                              + self.fh.read(width - 1), "big")
        return number, size, self.fh.tell()

    def _children(self, at, size):
        end = at + size
        while at < end:
            self.fh.seek(at)
            number, n, body = self._head()
            yield number, self.fh.read(n)
            at = body + n

    def _entry(self, blob):
        import io
        sub = Reader.__new__(Reader)
        sub.fh = io.BytesIO(blob)
        t = ReadTrack()
        for n, payload in sub._children(0, len(blob)):
            value = int.from_bytes(payload, "big")
            if n == TRACK_NUMBER:
                t.number = value
            elif n == TRACK_TYPE:
                t.kind = value
            elif n == CODEC_ID:
                t.codec_id = payload.decode("ascii")
            elif n == CODEC_PRIVATE:
                t.private = payload
            elif n == NAME:
                t.name = payload.decode("utf-8")
            elif n == LANGUAGE:
                t.language = payload.decode("ascii")
            elif n in (VIDEO, AUDIO):
                inner = Reader.__new__(Reader)
                inner.fh = io.BytesIO(payload)
                for m, p in inner._children(0, len(payload)):
                    v = int.from_bytes(p, "big")
                    if m == PIXEL_WIDTH:
                        t.width = v
                    elif m == PIXEL_HEIGHT:
                        t.height = v
                    elif m == CHANNELS:
                        t.channels = v
                    elif m == SAMPLING_FREQUENCY:
                        t.sample_rate = struct.unpack(">d", p)[0]
        self.tracks[t.number] = t

    def packets(self):
        """`(track number, Packet)` for every block, in file order."""
        for at, size in self._clusters:
            base = 0
            for number, payload in self._children(at, size):
                if number == TIMESTAMP:
                    base = int.from_bytes(payload, "big")
                elif number == SIMPLE_BLOCK:
                    track = payload[0] & 0x7F
                    offset, flags = struct.unpack_from(">hB", payload, 1)
                    yield track, Packet(base + offset, payload[4:],
                                        bool(flags & 0x80))
