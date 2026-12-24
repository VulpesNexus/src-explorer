"""
srcsdk.codecs.asf — ASF containers: WMV movies and WMA music (`.xmv`, `.wma`).

962 corpus files open with the ASF Header Object GUID: Burnout Revenge on
Xbox 360 ships its movies as `ovid/*.xmv` (615 files — ASF/WMV despite the
extension, which `codecs.xmv` reads only when it carries the original-Xbox
`xobX` tag) and its EA Trax music as `eatrax/*.wma` (287), and Burnout 2 on
Xbox ships Burnout 1's soundtrack as `music0/` and `music1/` (retail) and `data/` (the 2003-03-28 prototype) `*.wma` (60). The census key is
`content:asf`.

What this codec reads (the public ASF specification, revision 01.20.05):

* the **header**: File Properties (play duration, preroll, packet size,
  packet count), each Stream Properties object (audio: `WAVEFORMATEX`;
  video: the `BITMAPINFOHEADER` with its FourCC and size), the Header
  Extension's Extended Stream Properties (average time per frame, and a
  stream properties object nested in it, which is where some files declare
  a stream), and the Data object;
* the **data packets**, fixed-size, each with its error-correction data,
  payload parsing information and one or more payloads (single, multiple,
  and compressed payloads, every length-type width the spec allows). Every
  payload is located to the byte, so each stream is a byte-range list in
  send order.

**Self-checks a wrong reading cannot pass:** every packet is exactly the file
properties' packet size, its payloads, headers and padding add up to it, the
packet count equals the header's, and every media object reassembled from
its fragments has the size its replicated data declares.

What the Explorer gets from it:

* an `AudioTrack` per audio stream, decoded through FFmpeg (`core.ffmpeg`:
  `wmav1`, `wmav2`, `wmapro`, `wmalossless`, by the stream's own format tag;
  demuxer `asf_o`, the one that reads ASF from a pipe — the newer `asf`
  demuxer stops early on a pipe on the Revenge files, observed 2026-10-23);
  *Export sound as WAV…* writes it;
* a `VideoTrack` per video stream from what the header declares (FourCC,
  size, frame rate) and the packet walk counts (coded frames, key frames);
* `video_streams()`: each stream's payloads, byte for byte, for *Export
  streams as they are…* — the ASF packet and payload headers removed, which
  is a declared structural transform, never a decode. A WMV3 or WMA payload
  stream is not a file a player opens on its own (its decoder setup lives in
  the ASF header), so it is exported under the neutral extension; the whole
  `.xmv`/`.wma` is already the playable file.

Population, one sweep of all 962 (2026-10-23, FFmpeg 2021-12-23): **962 of
962 parse and validate** (packet accounting, packet count, media-object
sizes) and **play**; 0 refused, 0 fail. The 615 movies are all WMV3
1,280 x 720 with one audio stream (453 WMA Pro six-channel 48 kHz, 154 WMA
v2 stereo 44.1 kHz, 8 stereo 48 kHz), and FFmpeg decodes a frame of the
declared size from each. Decoded audio against the header's duration: the 287 Revenge
`.wma` from -12 to +1,686 frames; 40 movies end their audio up to 50.7 ms
before the video; the 60 Burnout 2 Xbox `.wma` come out 0.6 % to 2.0 %
short, 50 of them with FFmpeg reporting bitstream errors in a few packets.

**Those 60 are an FFmpeg defect, not odd files** (2026-10-23). Windows' own
WMA decoder (Media Foundation) decodes them in full: on `01.wma` its 43,008
extra frames are exactly the stretches FFmpeg skips after its errors
(12,288 frames at 26.7 s, 14,336 at 29.6 s, 14,336 at 35.6 s, one frame at
0.3 s), played as music at the level around them, while FFmpeg emits a
visibly rougher concealed frame at each error; 97 % of the frames both play
agree within 1 [observed: two decoders; `srcsdk.tests.test_decoders`]. The
files are ordinary WMA v2 (160 kbps, 44.1 kHz stereo, one 3,716-byte block
per 3,747-byte packet, no other stream, no padding or truncation: the packet
count is the header's), the same layout as the Revenge `.wma`, on which the
two decoders agree within 1 on every sample. The music is at the right
rate: its pitch equals the Burnout 1 Xbox WAV of the same track
(`srcsdk.tests.test_musicrate`). What the "sounded off" memory heard on
these files is the skips.

**So WMA decodes through Media Foundation on Windows** (decision of
2026-10-23; `core.decoders` chooses, `core.mediafoundation` decodes, FFmpeg
falls back): the 12 NTSC-U files went from 5,419,008-6,248,448 frames to
5,513,216-6,332,416 (`srcsdk.tests.test_decoders.BEFORE_AFTER`). A decode
still ends one packet short of the header's duration: the header's play
duration is one packet longer than the 738 packets it holds [observed].

Drill (2026-10-23, `tools/drill.py`, restored and hash-checked): the payload
walk was made to ignore the padding length. The packet-accounting check went
red on the first corpus file and is green as written.

Read-only. Stdlib-only (FFmpeg is an external program).
"""
import struct
import uuid

from .base import Codec, register
from . import ffaudio
from ..bin.binio import BinaryError
from ..core import decoders, ffmpeg
from ..core import outline as outline_mod
from ..core import preview, provenance, videostream
from ..core.outline import OutlineNode
from ..core import spans as spans_mod
from ..validate.framework import Checker
from ..core.counts import counted, plural


def _g(text):
    return uuid.UUID(text).bytes_le


HEADER = _g("75b22630-668e-11cf-a6d9-00aa0062ce6c")
DATA = _g("75b22636-668e-11cf-a6d9-00aa0062ce6c")
FILE_PROPERTIES = _g("8cabdca1-a947-11cf-8ee4-00c00c205365")
STREAM_PROPERTIES = _g("b7dc0791-a9b7-11cf-8ee6-00c00c205365")
HEADER_EXTENSION = _g("5fbf03b5-a92e-11cf-8ee3-00c00c205365")
EXT_STREAM_PROPERTIES = _g("14e6a5cb-c672-4332-8399-a96952065b5a")
SIMPLE_INDEX = _g("33000890-e5b1-11cf-89f4-00a0c90349cb")
AUDIO_MEDIA = _g("f8699e40-5b4d-11cf-a8fd-00805f5c442b")
VIDEO_MEDIA = _g("bc19efc0-5b4d-11cf-a8fd-00805f5c442b")
AUDIO_SPREAD = _g("bfc3cd50-618f-11cf-8bb2-00aa00b4e220")

MAGIC = HEADER
WMA_TAGS = {0x0160: ("WMA v1", "wmav1"), 0x0161: ("WMA v2", "wmav2"),
            0x0162: ("WMA Pro", "wmapro"), 0x0163: ("WMA Lossless",
                                                   "wmalossless")}
PIPE_DEMUXER = "asf_o"
#: The data object's own fields before its first packet.
DATA_HEADER = 50

CLAIMS = (
    provenance.Claim(
        "asf.header",
        "The file is a standard ASF: a Header Object holding File Properties, "
        "Stream Properties (WAVEFORMATEX / BITMAPINFOHEADER) and a Header "
        "Extension, then a Data Object of fixed-size packets.",
        provenance.OBS, ("Burnout 2 Xbox", "Revenge Xbox 360"),
        "Read off every corpus file by this codec against the public ASF "
        "specification.",
        "python -m unittest srcsdk.tests.test_asf",
        witnesses=(provenance.OFFICIAL, provenance.REVERSED)),
    provenance.Claim(
        "asf.packets",
        "Every data packet parses into payloads that, with their headers "
        "and padding, fill the declared packet size, and every media object "
        "reassembles to the size its replicated data declares.",
        provenance.OBS, ("Burnout 2 Xbox", "Revenge Xbox 360"),
        "The packet walk's accounting, checked on every packet of every "
        "corpus file.",
        "python -m unittest srcsdk.tests.test_asf",
        witnesses=(provenance.OFFICIAL, provenance.REVERSED)),
)

_LEN = {0: 0, 1: 1, 2: 2, 3: 4}


def _read_var(blob, pos, kind):
    width = _LEN[kind]
    if width == 0:
        return 0, pos
    if width == 1:
        return blob[pos], pos + 1
    if width == 2:
        return struct.unpack_from("<H", blob, pos)[0], pos + 2
    return struct.unpack_from("<I", blob, pos)[0], pos + 4


class AsfStream(object):
    """One stream: what the header declares and what the packets carry."""

    def __init__(self, number, kind):
        self.number = number
        self.kind = kind                # "audio" | "video" | "other"
        self.format_tag = None
        self.channels = None
        self.sample_rate = None
        self.byte_rate = None
        self.block_align = None
        self.bits = None
        self.fourcc = ""
        self.width = self.height = None
        self.avg_time_per_frame = None  # 100 ns units
        self.ranges = []                # payload (offset, length), send order
        self.objects = 0
        self.key_objects = 0
        self.header_bytes = 0
        self.bad_objects = 0
        self.encrypted = False
        #: `(first range, presentation time in ms, key)` per media object.
        self.marks = []
        self.setup = b""                # WAVEFORMATEX or BITMAPINFOHEADER
        self.span = 1                   # audio packets interleaved together

    @property
    def codec_name(self):
        if self.kind == "audio":
            return WMA_TAGS.get(self.format_tag,
                                ("format 0x%04X" % (self.format_tag or 0),
                                 ""))[0]
        return self.fourcc or self.kind

    @property
    def decoder(self):
        if self.kind == "audio":
            return WMA_TAGS.get(self.format_tag, ("", ""))[1]
        return ""

    @property
    def payload_bytes(self):
        return sum(n for _o, n in self.ranges)

    @property
    def frame_rate(self):
        if self.avg_time_per_frame:
            return 1e7 / self.avg_time_per_frame
        return None


class AsfFile(object):
    def __init__(self, blob):
        self.blob = blob
        self.header_size = 0
        self.objects = []               # [(guid bytes, offset, size)]
        self.play_duration = None       # 100 ns
        self.preroll = 0                # ms
        self.flags = 0
        self.packet_size = None
        self.declared_packets = None
        self.max_bitrate = None
        self.streams = {}               # number -> AsfStream
        self.data_offset = None
        self.data_size = None
        self.packets = 0
        self.packet_problems = []       # [(packet index, sentence)]
        self.index_present = False

    @property
    def duration(self):
        if self.play_duration is None:
            return None
        return max(0.0, self.play_duration / 1e7 - self.preroll / 1000.0)

    @property
    def cut_short(self):
        """`(bytes the header counts, bytes held)` of a cut file, or None."""
        stated = (self.data_offset or 0) + (self.data_size or 0)
        return (stated, len(self.blob)) if stated > len(self.blob) else None

    def ordered(self, kind=None):
        return [self.streams[k] for k in sorted(self.streams)
                if kind is None or self.streams[k].kind == kind]


def _stream_properties(asf, blob, body, end):
    stype = blob[body:body + 16]
    tlen, _elen, flags = struct.unpack_from("<IIH", blob, body + 40)
    number = flags & 0x7F
    kind = ("audio" if stype == AUDIO_MEDIA else
            "video" if stype == VIDEO_MEDIA else "other")
    st = asf.streams.get(number) or AsfStream(number, kind)
    st.kind = kind
    st.encrypted = bool(flags & 0x8000)
    ts = body + 54
    if kind == "audio" and ts + 16 <= end:
        (st.format_tag, st.channels, st.sample_rate, st.byte_rate,
         st.block_align, st.bits) = struct.unpack_from("<HHIIHH", blob, ts)
        st.setup = bytes(blob[ts:ts + tlen])
        if blob[body + 16:body + 32] == AUDIO_SPREAD and _elen:
            st.span = blob[ts + tlen]
    elif kind == "video" and ts + 11 + 20 <= end:
        st.width, st.height = struct.unpack_from("<II", blob, ts)
        bmi = ts + 11
        st.fourcc = blob[bmi + 16:bmi + 20].decode("latin-1", "replace")
        st.setup = bytes(blob[bmi:bmi + struct.unpack_from("<I", blob, bmi)[0]])
    asf.streams[number] = st


def _header_extension(asf, blob, body, end):
    size = struct.unpack_from("<I", blob, body + 18)[0]
    pos, stop = body + 22, min(end, body + 22 + size)
    while pos + 24 <= stop:
        guid = blob[pos:pos + 16]
        osize = struct.unpack_from("<Q", blob, pos + 16)[0]
        if osize < 24:
            break
        if guid == EXT_STREAM_PROPERTIES:
            b = pos + 24
            number = struct.unpack_from("<H", blob, b + 48)[0]
            atpf = struct.unpack_from("<Q", blob, b + 52)[0]
            names, systems = struct.unpack_from("<HH", blob, b + 60)
            q = b + 64
            for _ in range(names):
                q += 4 + struct.unpack_from("<H", blob, q + 2)[0]
            for _ in range(systems):
                q += 22 + struct.unpack_from("<I", blob, q + 18)[0]
            if q + 24 <= pos + osize and blob[q:q + 16] == STREAM_PROPERTIES:
                _stream_properties(asf, blob, q + 24,
                                   q + struct.unpack_from("<Q", blob,
                                                          q + 16)[0])
            st = asf.streams.get(number) or AsfStream(number, "other")
            st.avg_time_per_frame = atpf or None
            asf.streams[number] = st
        pos += osize


def parse_asf(blob, walk=True):
    blob = bytes(blob)
    if len(blob) < 30 or blob[:16] != HEADER:
        raise ValueError("not an ASF file: no Header Object GUID at offset 0 "
                         "(it begins %s)" % blob[:8].hex(" "))
    asf = AsfFile(blob)
    hsize, count = struct.unpack_from("<QI", blob, 16)
    if hsize > len(blob):
        raise ValueError("the ASF header declares %d bytes and the file is %d"
                         % (hsize, len(blob)))
    asf.header_size = hsize
    pos = 30
    for _ in range(count):
        if pos + 24 > hsize:
            raise ValueError("the header declares %d objects and ends after "
                             "%d" % (count, len(asf.objects)))
        guid = blob[pos:pos + 16]
        osize = struct.unpack_from("<Q", blob, pos + 16)[0]
        if osize < 24 or pos + osize > hsize:
            raise ValueError("header object %d at %d declares %d bytes"
                             % (len(asf.objects), pos, osize))
        asf.objects.append((guid, pos, osize))
        body, end = pos + 24, pos + osize
        if guid == FILE_PROPERTIES and osize >= 104:
            (asf.declared_packets, asf.play_duration, _send, asf.preroll,
             asf.flags, minp, maxp, asf.max_bitrate) = struct.unpack_from(
                 "<QQQQIIII", blob, body + 32)
            asf.packet_size = maxp if minp == maxp else None
        elif guid == STREAM_PROPERTIES:
            _stream_properties(asf, blob, body, end)
        elif guid == HEADER_EXTENSION:
            _header_extension(asf, blob, body, end)
        pos += osize
    if blob[hsize:hsize + 16] != DATA:
        raise ValueError("no Data Object after the %d-byte header" % hsize)
    asf.data_size = struct.unpack_from("<Q", blob, hsize + 16)[0]
    asf.data_offset = hsize
    tail = hsize + asf.data_size
    if blob[tail:tail + 16] == SIMPLE_INDEX:
        asf.index_present = True
    if walk:
        _walk_packets(asf)
    return asf


def _walk_packets(asf):
    blob = asf.blob
    size = asf.packet_size
    if not size:
        asf.packet_problems.append((0, "the file properties do not state one "
                                       "fixed packet size"))
        return
    start = asf.data_offset + DATA_HEADER
    end = min(len(blob), asf.data_offset + asf.data_size)
    open_objects = {}                   # stream -> [object number, need, got]
    index = 0
    pkt = start
    while pkt + size <= end:
        try:
            _one_packet(asf, blob, pkt, size, open_objects)
        except (struct.error, IndexError, ValueError) as exc:
            asf.packet_problems.append((index, str(exc)))
        index += 1
        pkt += size
    asf.packets = index
    for number, (_obj, need, got) in open_objects.items():
        if need is not None and got != need:
            asf.streams[number].bad_objects += 1


def _one_packet(asf, blob, pkt, size, open_objects):
    stop = pkt + size
    p = pkt
    flags = blob[p]
    if flags & 0x80:                    # error correction data present
        p += 1 + (flags & 0x0F)
        flags = blob[p]
    p += 1
    prop = blob[p]
    p += 1
    multiple = flags & 1
    plen, p = _read_var(blob, p, (flags >> 5) & 3)
    _seq, p = _read_var(blob, p, (flags >> 1) & 3)
    padding, p = _read_var(blob, p, (flags >> 3) & 3)
    p += 6                              # send time, duration
    rep_t, off_t, obj_t = prop & 3, (prop >> 2) & 3, (prop >> 4) & 3
    if plen and plen != size:
        # A packet shorter than the fixed size is padded to it.
        padding += size - plen
    if multiple:
        pf = blob[p]
        p += 1
        count, len_t = pf & 0x3F, (pf >> 6) & 3
    else:
        count, len_t = 1, None
    for _ in range(count):
        cursor_before = p
        snum = blob[p]
        p += 1
        number, key = snum & 0x7F, bool(snum & 0x80)
        objnum, p = _read_var(blob, p, obj_t)
        offset, p = _read_var(blob, p, off_t)
        replen, p = _read_var(blob, p, rep_t)
        rep_at = p
        p += replen
        if len_t is not None:
            dlen, p = _read_var(blob, p, len_t)
        else:
            dlen = stop - padding - p
        if dlen < 0 or p + dlen > stop - padding:
            raise ValueError("a payload of %d bytes at %d runs past its "
                             "packet" % (dlen, p))
        st = asf.streams.get(number)
        if st is None:
            st = asf.streams[number] = AsfStream(number, "other")
        st.header_bytes += p - cursor_before
        if replen == 1:                 # compressed payload: sub-payloads
            q, qend = p, p + dlen
            when, step = offset, blob[rep_at]
            while q < qend:
                n = blob[q]
                st.header_bytes += 1
                q += 1
                if n:
                    st.marks.append((len(st.ranges), when, key))
                    when += step
                    st.ranges.append((q, n))
                    st.objects += 1
                    st.key_objects += int(key)
                q += n
            if q != qend:
                raise ValueError("sub-payloads overrun their payload by %d"
                                 % (q - qend))
        else:
            need = (struct.unpack_from("<I", blob, rep_at)[0]
                    if replen >= 8 else None)
            cur = open_objects.get(number)
            if offset == 0 or cur is None or cur[0] != objnum:
                if cur is not None and cur[1] is not None and cur[2] != cur[1]:
                    st.bad_objects += 1
                open_objects[number] = cur = [objnum, need, 0]
                st.marks.append((
                    len(st.ranges), struct.unpack_from("<I", blob, rep_at + 4)[0]
                    if replen >= 8 else None, key))
                st.objects += 1
                st.key_objects += int(key)
            elif offset != cur[2]:
                st.bad_objects += 1
            cur[2] += dlen
            if dlen:
                st.ranges.append((p, dlen))
        p += dlen
    if p + padding != stop:
        raise ValueError("payloads and padding fill %d of the %d-byte packet"
                         % (p + padding - pkt, size))


def sound_packets(asf, stream):
    """The indexes of the packets that hold a sound stream, or None when the
    decoder should have the file as it is.

    A decoder is handed the bytes and copies them. The sound of a 246 MB
    movie is in one packet of thirty-three, and with only those the samples
    come out the same (every distinct Xbox 360 movie of the corpus,
    2026-12-23). A file with no picture, or one that is cut or damaged, goes
    in whole.
    """
    if not asf.packet_size or asf.packet_problems \
            or not any(s.kind == "video" for s in asf.streams.values()) \
            or asf.cut_short:
        return None
    start = asf.data_offset + DATA_HEADER
    return sorted({(at - start) // asf.packet_size
                   for at, _size in stream.ranges}) or None


def sound_alone(asf, packets):
    """The file with only `packets`, and their count wherever it is stated."""
    start, size = asf.data_offset + DATA_HEADER, asf.packet_size
    head = bytearray(asf.blob[:start])
    struct.pack_into("<Q", head, asf.data_offset + 16,
                     DATA_HEADER + len(packets) * size)
    struct.pack_into("<Q", head, asf.data_offset + 40, len(packets))
    properties = head.find(FILE_PROPERTIES)
    if properties >= 0:
        struct.pack_into("<Q", head, properties + 56, len(packets))
    return b"".join([bytes(head)] + [
        asf.blob[start + n * size:start + (n + 1) * size] for n in packets])


@register
class AsfCodec(Codec):
    name = "asf"
    title = "ASF (WMV video / WMA audio)"
    ext = (".wma", ".wmv", ".asf")
    magic = MAGIC
    platform = "any"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_asf(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.packet_size is not None, "PACKET_SIZE",
                "minimum and maximum packet size differ", "asf.header")
        c.error(not obj.packet_problems, "PACKETS",
                "%s for %s bytes; first: %s"
                % (counted(len(obj.packet_problems), "packet does not account",
                           "packets do not account"),
                   plural(len(obj.packet_problems), "its", "their"),
                   obj.packet_problems[:1]),
                "asf.packets")
        c.error(obj.declared_packets in (None, obj.packets), "PACKET_COUNT",
                "the header declares %s packets and %d were walked"
                % (obj.declared_packets, obj.packets), "asf.packets")
        bad = sum(s.bad_objects for s in obj.streams.values())
        c.error(not bad, "OBJECTS",
                counted(bad, "media object does not reassemble to its "
                             "declared size",
                        "media objects do not reassemble to their declared "
                        "size"), "asf.packets")
        c.warn(all(s.decoder for s in obj.ordered("audio")), "AUDIO_CODEC",
               "audio streams with a format tag no FFmpeg WMA decoder takes",
               "asf.header")
        c.count("streams", len(obj.streams))
        c.count("packets", obj.packets)
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, obj.header_size, "asf/header", claim="asf.header")
        led.own(obj.data_offset, 50, "asf/data/header", claim="asf.header")
        for st in obj.ordered():
            for i, (o, n) in enumerate(st.ranges):
                led.carry(o, n, "asf/stream/%d/%d" % (st.number, i),
                          reason=spans_mod.NOT_MODELLED,
                          detail="%s payload" % st.codec_name)
        return led.seal(reason=spans_mod.PADDING,
                        owner="asf/(packet headers, padding, index)")

    # -- presentation --------------------------------------------------------
    def _stream_fields(self, st):
        f = [("stream number", st.number), ("kind", st.kind),
             ("codec", st.codec_name), ("payload bytes", st.payload_bytes),
             ("media objects", st.objects), ("key objects", st.key_objects)]
        if st.kind == "audio":
            f += [("format tag", "0x%04X" % (st.format_tag or 0)),
                  ("channels", st.channels), ("sample rate", st.sample_rate),
                  ("bits", st.bits), ("block align", st.block_align),
                  ("byte rate", st.byte_rate)]
        elif st.kind == "video":
            f += [("size", "%sx%s" % (st.width, st.height)),
                  ("FourCC", st.fourcc),
                  ("frame rate", "%.3f fps" % st.frame_rate
                   if st.frame_rate else "not stated")]
        return f

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "ASF", kind=outline_mod.CONTAINER, offset=0, size=len(obj.blob),
            grade=provenance.OBS, claim="asf.header",
            detail="%s; %s" % (", ".join(s.codec_name for s in obj.ordered()),
                               preview.format_duration(obj.duration or 0)),
            fields=[("duration", preview.format_duration(obj.duration or 0)),
                    ("preroll (ms)", obj.preroll),
                    ("packet size", obj.packet_size),
                    ("packets", "%d (header: %s)" % (obj.packets,
                                                     obj.declared_packets)),
                    ("max bit rate", obj.max_bitrate),
                    ("simple index", "present" if obj.index_present
                     else "absent")],
            obj=obj)
        root.add(OutlineNode("header", kind=outline_mod.CONTAINER, offset=0,
                             size=obj.header_size, grade=provenance.OBS,
                             claim="asf.header",
                             detail="%d objects" % len(obj.objects)))
        for st in obj.ordered():
            root.add(OutlineNode(
                "stream %d (%s)" % (st.number, st.codec_name),
                kind=(outline_mod.AUDIO if st.kind == "audio"
                      else outline_mod.LEAF),
                offset=st.ranges[0][0] if st.ranges else obj.data_offset,
                size=st.payload_bytes, grade=provenance.OBS,
                claim="asf.packets",
                detail="%d objects, %d bytes" % (st.objects, st.payload_bytes),
                fields=self._stream_fields(st), obj=st))
        return root

    def previews(self, obj, ctx=None):
        source = ((ctx.source if ctx else "") or "").replace("\\", "/")
        stem = source.rsplit("/", 1)[-1] or "asf"
        out = {}
        audio = []
        for k, st in enumerate(obj.ordered("audio")):
            label = "%s — %s" % (stem, st.codec_name) if k == 0 else \
                "%s — %s (stream %d)" % (stem, st.codec_name, st.number)
            # A cut file plays as far as it goes. Media Foundation gives the
            # same samples as from the whole file up to there; it was asked
            # for all the bytes the header counts, and one missing byte cost
            # the song.
            whole, held = obj.duration, obj.duration
            cut = obj.cut_short is not None
            if cut and whole and obj.declared_packets:
                held = whole * min(1.0, obj.packets / obj.declared_packets)
            frames = (int(round(held * st.sample_rate))
                      if held and st.sample_rate else None)
            if not st.decoder:
                audio.append(preview.AudioTrack(
                    label, waveform=None, decodable=False,
                    note="Listed, not decoded: audio format tag 0x%04X is "
                         "not a WMA codec FFmpeg is asked to decode."
                         % (st.format_tag or 0),
                    columns=(st.codec_name, "-", "-", "-",
                             "%d" % st.payload_bytes, ""), obj=st))
                continue
            packets = sound_packets(obj, st)
            audio.append(ffaudio.track(
                label, (lambda: obj.blob) if packets is None else
                (lambda packets=packets: sound_alone(obj, packets)),
                st.decoder, st.codec_name,
                input_format=PIPE_DEMUXER, rate=st.sample_rate,
                channels=st.channels, frames=frames,
                duration=held, size=st.payload_bytes,
                offset=st.ranges[0][0] if st.ranges else None, obj=st,
                stream="a:%d" % k, partial=True,
                required_bytes=0 if cut else obj.data_offset + (
                    obj.data_size if packets is None else
                    DATA_HEADER + len(packets) * obj.packet_size),
                cut=preview.cut_short(held, whole) if cut and whole else "",
                note="%s, %d-bit source, from ASF stream %d"
                % (st.codec_name, st.bits or 16, st.number)))
        if audio:
            out[preview.AUDIO] = audio
        videos = []
        for st in obj.ordered("video"):
            fps = st.frame_rate or (st.objects / obj.duration
                                    if obj.duration else 0.0)
            videos.append(preview.VideoTrack(
                "%s — %s video" % (stem, st.fourcc or "ASF"),
                codec=st.fourcc, width=st.width or 0, height=st.height or 0,
                frame_rate=fps or 0.0, frames=st.objects,
                duration=obj.duration or 0.0,
                note="%d coded frames, %d key frames, counted from the "
                     "packets; the size and FourCC are the header's."
                     % (st.objects, st.key_objects),
                columns=tuple(self._stream_fields(st)),
                structure=(("key frames", str(st.key_objects)),
                           ("payload bytes", str(st.payload_bytes))),
                obj=st))
        if videos:
            out[preview.VIDEO] = videos
        return out

    # -- video contract ------------------------------------------------------
    def video_streams(self, obj, ctx=None):
        out = []
        for st in obj.ordered():
            if not st.ranges:
                continue
            kind = (videostream.VIDEO if st.kind == "video" else
                    videostream.AUDIO if st.kind == "audio" else
                    videostream.OTHER)
            out.append(videostream.Stream(
                "stream%d" % st.number, kind, st.ranges,
                codec=st.fourcc if st.kind == "video" else st.codec_name,
                label="ASF stream %d (%s)" % (st.number, st.codec_name),
                extension=videostream.NEUTRAL_EXT, standard=False,
                playable=False, header_bytes_removed=st.header_bytes,
                transform="ASF packet headers, payload headers and padding "
                          "removed; the stream's payloads in send order",
                note="%d media objects in %d payloads. The decoder setup "
                     "lives in the ASF header, so this payload run is not a "
                     "file a player opens on its own; the whole file is."
                     % (st.objects, len(st.ranges)),
                container=self.title,
                columns=tuple(self._stream_fields(st))))
        return tuple(out)

    def movie(self, obj, read, ctx=None):
        """The WMV pictures and WMA sound, each media object one packet."""
        from ..core import matroska, movie as movie_mod
        videos = obj.ordered("video")
        if not videos:
            raise movie_mod.MovieError("this file holds sound and no picture")
        st = videos[0]
        zero = min((t for _r, t, _k in st.marks if t is not None),
                   default=obj.preroll)

        def packets(stream, clock=None):
            for n, (first, when, key) in enumerate(stream.marks):
                stop = (stream.marks[n + 1][0] if n + 1 < len(stream.marks)
                        else len(stream.ranges))
                if when is None:
                    raise BinaryError("a media object with no time",
                                      offset=stream.ranges[first][0]
                                      if first < len(stream.ranges) else 0,
                                      path="asf/packets")
                data = b"".join(read(o, k) for o, k in stream.ranges[first:stop])
                yield matroska.Packet(max(0, when - zero), data, key)
            if clock is not None:
                clock["duration_ms"] = (obj.duration or 0.0) * 1000.0

        sounds, notes = [], []
        audio = obj.ordered("audio")
        decoded = self.previews(obj, ctx).get(preview.AUDIO, ()) \
            if audio else ()

        def sound(k, a, name):
            """The sound of one stream, decoded when it can be.

            A WMA packet here is a third of a second of sound and says when
            it starts and no more. Measured 2026-12-23 with Qt Multimedia,
            which the window plays with: after a jump it drops every frame of
            a packet but the first, so the sound of an Xbox 360 movie falls
            apart. As plain samples every moment has its time. The WMA itself
            is what *Export raw streams* writes.
            """
            track = decoded[k] if k < len(decoded) else None
            wave = track.decode_waveform() if track and track.playable else None
            if wave is not None:
                if getattr(wave, "incomplete", ""):
                    made.notes.append("%s: part of it is damaged. It plays up "
                                      "to there." % name)
                first = a.marks[0][1] if a.marks else None
                return movie_mod.waveform_sound(
                    name, lambda: wave,
                    start_ms=max(0, (first or zero) - zero)).load()
            failure = getattr(track, "failure", None)
            made.notes.append("%s: copied as WMA, which some players lose "
                              "after a jump, because it did not decode. %s"
                              % (name, decoders.in_plain_words(failure)
                                 if failure else getattr(track, "note", "")))
            return (matroska.SoundTrack("A_MS/ACM", a.sample_rate, a.channels,
                                        a.bits or 0, a.setup, name),
                    packets(a))
        for k, a in enumerate(audio):
            name = "Sound" if len(audio) == 1 else "Sound %d" % (k + 1)
            if a.span > 1 or not a.setup:
                notes.append("%s: its packets are interleaved in a way this "
                             "SDK does not undo" % name)
                continue
            sounds.append(movie_mod.Sound(
                name, lambda k=k, a=a, name=name: sound(k, a, name)))
        made = movie_mod.Movie(
            matroska.VideoTrack("V_MS/VFW/FOURCC", st.width, st.height,
                                st.setup, st.frame_rate or 0.0),
            lambda clock=None: packets(st, clock), sounds, notes)
        return made

    def video_contract(self):
        return ("ASF / WMV (Xbox `.wma`, Xbox 360 `.xmv` and `.wma`)",
                (".xmv", ".wma", ".wmv", ".asf"), videostream.LOSSLESS,
                "The packet walk delimits every payload of every stream to "
                "the byte, so each stream exports verbatim as a range list; "
                "audio decodes to WAV through an external FFmpeg.",
                "Packet accounting and media-object sizes checked on every "
                "corpus file (srcsdk.tests.test_asf)")

    def video_capabilities(self):
        from ..core import videocontract as vc
        rows = {
            "read": vc.answer(
                "read", vc.MEASURED,
                "**This SDK reads ASF**: the header objects (file and stream "
                "properties, the header extension's extended stream "
                "properties) and every data packet, with the packet "
                "accounting and media-object sizes checked "
                "(`codecs.asf`)."),
            "extract": vc.answer(
                "extract", vc.MEASURED,
                "Each stream's payloads export byte for byte as a range "
                "list, with the ASF packet and payload headers removed.",
                scope="the payload run of each stream, which is not a "
                      "standalone playable file; the decoder setup stays in "
                      "the ASF header"),
            "remux": vc.answer(
                "remux", vc.MEASURED,
                "Into Matroska: `tools.moviefile` copies every coded picture, "
                "puts every sound track of the movie beside it, and reads the "
                "file back against the source. Nothing here writes an ASF."),
            "author": vc.answer(
                "author", vc.DERIVED,
                "The path is external: an encoder that emits WMV3 video and "
                "WMA or WMA Pro audio into a standard ASF (Windows Media "
                "Encoder, the Windows Media Format SDK) produces the shape "
                "these files declare. What the game's player accepts is not "
                "established."),
            "encode": vc.answer(
                "encode", vc.REFUSED,
                "By this SDK: refused, as for every format. Externally, "
                "Windows Media tools emit WMV3 and WMA/WMA Pro; FFmpeg's WMV "
                "encoders are WMV1/WMV2, not the WMV3 these files carry."),
            "reproduce": vc.answer(
                "reproduce", vc.NOT_ATTEMPTED,
                "Nothing here writes ASF, so nothing has tried to rebuild "
                "one."),
        }
        return rows, "962 (census 2026-10-23: 615 .xmv, 347 .wma)"
