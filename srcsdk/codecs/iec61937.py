"""
srcsdk.codecs.iec61937 — Dolby AC-3 carried in IEC 61937 bursts (`.ac3`).

Burnout 1 on PS2 ships its soundtrack as `AUDIO/AC3/TRACK<n>.AC3`: twelve
files per build, three builds, 36 files, 945 MB. They are not AC-3
elementary streams. They are the S/PDIF pass-through form (IEC 61937), the
bytes a PS2 sends out of its optical port for a receiver to decode, so a
player handed one as `.ac3` finds nothing it recognises at offset 0
(`core.formats._BY_PATH` records the preamble and stride that were measured
on 2026-08-06).

The layout, read off the files (IEC 61937-1/-3, little-endian 16-bit words):

    every 6,144 bytes, one burst:
        +0  u16  Pa = 0xF872      sync word 1
        +2  u16  Pb = 0x4E1F      sync word 2
        +4  u16  Pc               burst info; bits 0-4 data type (1 = AC-3)
        +6  u16  Pd               payload length in **bits**
        +8  Pd/8 bytes of payload, as 16-bit words: each byte pair swapped
            relative to the AC-3 byte order (so the AC-3 sync `0B 77` reads
            `77 0B`)
        then zero stuffing to the next burst
    6,144 bytes = 1,536 stereo 16-bit PCM frames at 48 kHz: the time one
    AC-3 frame (1,536 samples) lasts, which is why the period is constant.

**Unwrapping is lossless and the codec proves it.** `elementary()` takes each
burst's payload and swaps its byte pairs back, giving the AC-3 elementary
stream a player or FFmpeg's `ac3` decoder accepts. `rewrap()` goes the other
way, and on every corpus file rewrapping the unwrapped stream gives the file
back **byte for byte** — preambles, payload words and stuffing — so nothing
was dropped or invented. A second, independent witness: FFmpeg's own
`spdif` demuxer, copying the AC-3 frames out of the same file, gives the
identical elementary stream (`srcsdk.tests.test_iec61937`).

Self-checks a wrong reading cannot pass, on every burst: the preamble, data
type 1, the burst on its 6,144-byte grid, zero stuffing, and the payload
length equal to the frame size the AC-3 frame's own `frmsizecod` declares.
The AC-3 header also states the sample rate (`fscod`) and the channel layout
(`acmod`, `lfeon`), which are checked against what FFmpeg decodes.

Population (census 2026-10-23, 36 files under `AUDIO/AC3` of the three
Burnout 1 PS2 builds), measured with this module and FFmpeg 2021-12-23: 36
of 36 parse, validate and rewrap byte for byte; 36 play (six channels,
48 kHz, exactly 1,536 decoded samples per burst on every file); 0 refused,
0 fail (`srcsdk.tests.test_iec61937`).

Decoding is FFmpeg's (`core.ffmpeg`, decoder `ac3`). Without FFmpeg each file
is still listed, structured, and its elementary stream exportable (member
`ac3`), with the refusal sentence on the track.

Drill (2026-10-23, `tools/drill.py`, restored and hash-checked):
`elementary()` copying payload words without the byte swap turned the
round-trip tests red (*no AC-3 frame at 0 of the elementary stream*), and the
FFmpeg cross-check too; green as written.

Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from . import ffaudio
from ..core import locator as locator_mod
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted

PREAMBLE = b"\x72\xf8\x1f\x4e"          # Pa, Pb as little-endian words
PERIOD = 6144
HEADER = 8
TYPE_AC3 = 1
SAMPLES_PER_FRAME = 1536

#: AC-3 `fscod` -> sample rate (A/52 table 5.6).
FSCOD_RATE = {0: 48000, 1: 44100, 2: 32000}
#: AC-3 `frmsizecod >> 1` -> nominal bit rate, kbps (A/52 table 5.18).
BITRATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320,
            384, 448, 512, 576, 640)
#: `acmod` -> full-bandwidth channels (A/52 table 5.8; acmod 0 is 1+1).
ACMOD_CHANNELS = (2, 1, 2, 3, 3, 4, 4, 5)
ACMOD_NAMES = ("1+1", "1/0", "2/0", "3/0", "2/1", "3/1", "2/2", "3/2")

CLAIMS = (
    provenance.Claim(
        "iec61937.burst",
        "Every 6,144 bytes holds one IEC 61937 burst: Pa 0xF872, Pb 0x4E1F, "
        "Pc data type 1 (AC-3), Pd payload length in bits, the payload as "
        "byte-swapped 16-bit words, then zero stuffing.",
        provenance.OBS, ("Burnout 1 PS2",),
        "Every burst of the 36 corpus files passes the preamble, data type, "
        "grid, stuffing and frame-size checks, and rewrapping the unwrapped "
        "stream gives each file back byte for byte.",
        "python -m unittest srcsdk.tests.test_iec61937",
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT)),
    provenance.Claim(
        "iec61937.ac3",
        "The unwrapped payload is a Dolby AC-3 elementary stream, one frame "
        "per burst, 1,536 samples per frame.",
        provenance.OBS, ("Burnout 1 PS2",),
        "Each payload opens with the AC-3 sync word 0x0B77 and its length "
        "is the frame size its own frmsizecod declares; FFmpeg's spdif "
        "demuxer extracts the identical stream.",
        "python -m unittest srcsdk.tests.test_iec61937",
        witnesses=(provenance.OFFICIAL, provenance.REVERSED)),
)


def ac3_frame_bytes(fscod, frmsizecod):
    """Bytes in one AC-3 syncframe (A/52 table 5.18), or None if invalid."""
    idx = frmsizecod >> 1
    if idx >= len(BITRATES) or fscod not in FSCOD_RATE:
        return None
    rate = BITRATES[idx]
    if fscod == 0:
        words = rate * 2
    elif fscod == 2:
        words = rate * 3
    else:
        words = rate * 1000 * 1536 // 44100 // 16 + (frmsizecod & 1)
    return words * 2


class Ac3Header(object):
    """What one AC-3 frame's syncinfo and first bsi fields declare."""

    __slots__ = ("fscod", "frmsizecod", "bsid", "bsmod", "acmod", "lfeon")

    @property
    def sample_rate(self):
        return FSCOD_RATE.get(self.fscod)

    @property
    def frame_bytes(self):
        return ac3_frame_bytes(self.fscod, self.frmsizecod)

    @property
    def bitrate(self):
        idx = self.frmsizecod >> 1
        return BITRATES[idx] if idx < len(BITRATES) else None

    @property
    def channels(self):
        return ACMOD_CHANNELS[self.acmod] + self.lfeon

    @property
    def layout(self):
        return ACMOD_NAMES[self.acmod] + (" + LFE" if self.lfeon else "")


def read_ac3_header(frame):
    """`Ac3Header` from the first bytes of an AC-3 frame (AC-3 byte order),
    or None when there is no sync word."""
    if len(frame) < 8 or frame[:2] != b"\x0b\x77":
        return None
    h = Ac3Header()
    b4 = frame[4]
    h.fscod, h.frmsizecod = b4 >> 6, b4 & 0x3F
    bits = int.from_bytes(frame[5:8], "big")      # 24 bits after syncinfo
    h.bsid = bits >> 19
    h.bsmod = (bits >> 16) & 7
    h.acmod = (bits >> 13) & 7
    pos = 13                                        # bits left below acmod
    if (h.acmod & 1) and h.acmod != 1:
        pos -= 2                                    # cmixlev
    if h.acmod & 4:
        pos -= 2                                    # surmixlev
    if h.acmod == 2:
        pos -= 2                                    # dsurmod
    h.lfeon = (bits >> (pos - 1)) & 1
    return h


def swap16(data):
    """Swap each byte pair; an odd last byte stays where a word would put it."""
    out = bytearray(len(data) + (len(data) & 1))
    out[0:len(data)] = data
    out[0::2], out[1::2] = out[1::2], out[0::2]
    return bytes(out)


class Burst(object):
    __slots__ = ("offset", "pc", "pd", "stuffing_ok")

    def __init__(self, offset, pc, pd, stuffing_ok):
        self.offset = offset
        self.pc = pc
        self.pd = pd
        self.stuffing_ok = stuffing_ok

    @property
    def data_type(self):
        return self.pc & 0x1F

    @property
    def payload_offset(self):
        return self.offset + HEADER

    @property
    def payload_bytes(self):
        return self.pd // 8

    @property
    def word_bytes(self):
        """Payload bytes as carried: whole 16-bit words."""
        return (self.payload_bytes + 1) & ~1


class BurstStream(object):
    def __init__(self, blob, bursts, header, problems, tail_ok):
        self.blob = blob
        self.bursts = bursts
        self.header = header            # Ac3Header of the first frame
        self.problems = problems        # [(burst index, sentence)]
        self.tail_ok = tail_ok

    @property
    def frames(self):
        return len(self.bursts) * SAMPLES_PER_FRAME

    @property
    def sample_rate(self):
        return self.header.sample_rate if self.header else None

    @property
    def duration(self):
        return self.frames / float(self.sample_rate or 48000)

    @property
    def container_duration(self):
        """What the file itself states as a 48 kHz stereo PCM carrier."""
        return len(self.blob) / 4.0 / 48000

    def payload(self, burst):
        return self.blob[burst.payload_offset:
                         burst.payload_offset + burst.payload_bytes
                         + (burst.payload_bytes & 1)]

    def elementary(self):
        """The AC-3 elementary stream: every payload, byte pairs swapped back."""
        parts = []
        for b in self.bursts:
            raw = self.blob[b.payload_offset:b.payload_offset + b.word_bytes]
            parts.append(swap16(raw)[:b.payload_bytes])
        return b"".join(parts)


def rewrap(stream, bursts_pc, total_size):
    """IEC 61937 bytes from an AC-3 elementary stream (the inverse of
    `BurstStream.elementary`). `bursts_pc`: one Pc per frame. Frames are cut
    at the sizes their own headers declare. For the round-trip proof."""
    out = bytearray()
    pos = 0
    for pc in bursts_pc:
        h = read_ac3_header(stream[pos:pos + 8])
        if h is None or not h.frame_bytes:
            raise ValueError("no AC-3 frame at %d of the elementary stream"
                             % pos)
        frame = stream[pos:pos + h.frame_bytes]
        pos += h.frame_bytes
        burst = bytearray(PREAMBLE + struct.pack("<HH", pc, len(frame) * 8))
        burst += swap16(frame)
        burst += b"\0" * (PERIOD - len(burst))
        out += burst
    out += b"\0" * (total_size - len(out))
    return bytes(out)


def parse_iec61937(blob):
    blob = bytes(blob)
    if not blob.startswith(PREAMBLE):
        raise ValueError("not IEC 61937: the file begins %s, not the Pa/Pb "
                         "preamble 72 F8 1F 4E" % blob[:4].hex(" "))
    bursts, problems = [], []
    n = len(blob)
    pos = 0
    while pos + HEADER <= n and blob[pos:pos + 4] == PREAMBLE:
        pc, pd = struct.unpack_from("<HH", blob, pos + 4)
        nbytes = (pd // 8 + 1) & ~1
        end = pos + HEADER + nbytes
        if end > n:
            raise ValueError("burst %d at %d declares %d payload bytes and "
                             "the file ends %d bytes in" % (
                                 len(bursts), pos, pd // 8, n - pos - HEADER))
        nxt = min(pos + PERIOD, n)
        stuffing = blob[end:nxt]
        ok = not stuffing.strip(b"\0")
        bursts.append(Burst(pos, pc, pd, ok))
        pos += PERIOD
    if not bursts:
        raise ValueError("no IEC 61937 burst could be read")
    tail_ok = not blob[min(pos, n):].strip(b"\0")
    stream = BurstStream(blob, bursts, None, problems, tail_ok)
    first = swap16(blob[HEADER:HEADER + 8])
    stream.header = read_ac3_header(first)
    if stream.header is None:
        raise ValueError("the first burst's payload does not open with the "
                         "AC-3 sync word 0x0B77 (it reads %s after the byte "
                         "swap)" % first[:2].hex(" "))
    for i, b in enumerate(bursts):
        if b.data_type != TYPE_AC3:
            problems.append((i, "data type %d, not 1 (AC-3)" % b.data_type))
            continue
        head = read_ac3_header(swap16(blob[b.payload_offset:
                                           b.payload_offset + 8]))
        if head is None:
            problems.append((i, "payload does not open with 0x0B77"))
        elif head.frame_bytes != b.payload_bytes:
            problems.append((i, "Pd says %d bytes, the frame's frmsizecod %s"
                             % (b.payload_bytes, head.frame_bytes)))
        if not b.stuffing_ok:
            problems.append((i, "non-zero bytes in the stuffing"))
    return stream


@register
class Iec61937Codec(Codec):
    name = "iec61937"
    title = "Dolby AC-3 in IEC 61937 bursts"
    ext = ()                 # `.ac3` is shared with Gen 0 car models
    magic = PREAMBLE
    platform = "ps2"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_iec61937(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(not obj.problems, "BURST",
                "%s a check; first: %s"
                % (counted(len(obj.problems), "burst fails", "bursts fail"),
                   obj.problems[:1]), "iec61937.burst")
        c.error(obj.tail_ok, "TAIL",
                "non-zero bytes after the last burst", "iec61937.burst")
        c.count("bursts", len(obj.bursts))
        c.count("ac3_bytes", sum(b.payload_bytes for b in obj.bursts))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for i, b in enumerate(obj.bursts):
            led.own(b.offset, HEADER, "iec61937/preamble/%d" % i,
                    claim="iec61937.burst")
            if b.word_bytes:
                led.carry(b.payload_offset, b.word_bytes,
                          "iec61937/ac3/%d" % i, reason=spans_mod.NOT_MODELLED,
                          detail="AC-3 frame, byte-swapped words")
        return led.seal(reason=spans_mod.PADDING, owner="iec61937/(stuffing)")

    def _fields(self, obj):
        h = obj.header
        return [("bursts", len(obj.bursts)), ("burst period", PERIOD),
                ("data type", "AC-3 (1)"),
                ("AC-3 sample rate", "%s Hz" % h.sample_rate),
                ("AC-3 bit rate", "%s kbps" % h.bitrate),
                ("AC-3 frame", "%s bytes" % h.frame_bytes),
                ("channels", "%d (%s)" % (h.channels, h.layout)),
                ("bsid", h.bsid), ("bsmod", h.bsmod),
                ("samples", obj.frames),
                ("duration", preview.format_duration(obj.duration)),
                ("carrier duration (48 kHz stereo PCM)",
                 preview.format_duration(obj.container_duration))]

    def outline(self, obj, ctx=None):
        h = obj.header
        root = OutlineNode(
            "IEC 61937 stream (AC-3)", kind=outline_mod.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.OBS, claim="iec61937.burst",
            detail="%d bursts, AC-3 %d kbps %s, %s" % (
                len(obj.bursts), h.bitrate or 0, h.layout,
                preview.format_duration(obj.duration)),
            fields=self._fields(obj), obj=obj)
        es = sum(b.payload_bytes for b in obj.bursts)
        root.add(OutlineNode(
            "AC-3 elementary stream", kind=outline_mod.AUDIO,
            offset=HEADER, size=es, grade=provenance.OBS, claim="iec61937.ac3",
            detail="%d frames, %d bytes once unwrapped (member 'ac3')"
                   % (len(obj.bursts), es), obj=obj))
        for i, b in enumerate(obj.bursts[:8]):
            root.add(OutlineNode(
                "burst %d" % i, kind=outline_mod.LEAF, offset=b.offset,
                size=PERIOD, grade=provenance.OBS, claim="iec61937.burst",
                detail="Pc 0x%04X, Pd %d bits" % (b.pc, b.pd)))
        return root

    def members(self, obj, ctx=None):
        if obj is None:
            return []
        es = sum(b.payload_bytes for b in obj.bursts)
        return [locator_mod.Member(
            "ac3", label="AC-3 elementary stream (unwrapped)",
            kind=outline_mod.AUDIO, opens=True, size=es, extent=None,
            obj=obj)]

    def member_source(self, obj, source, member, ctx=None):
        if member is None or member.key != "ac3":
            return None
        return locator_mod.BytesSource(obj.elementary(), derived_from=source)

    def previews(self, obj, ctx=None):
        source = ((ctx.source if ctx else "") or "").replace("\\", "/")
        stem = source.rsplit("/", 1)[-1] or "stream"
        h = obj.header
        es = sum(b.payload_bytes for b in obj.bursts)
        return {preview.AUDIO: [ffaudio.track(
            "%s — AC-3 %s" % (stem, h.layout), obj.elementary, "ac3",
            "AC-3 %d kbps" % (h.bitrate or 0), input_format="ac3",
            rate=h.sample_rate, channels=h.channels, frames=obj.frames,
            size=es, offset=HEADER, obj=obj,
            note="Dolby AC-3 (%s) unwrapped losslessly from %d IEC 61937 "
                 "bursts" % (h.layout, len(obj.bursts)))]}
