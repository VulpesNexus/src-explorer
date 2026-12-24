"""srcsdk.codecs.moviepackets — where one coded picture ends, and when it shows.

A container keeps pictures apart and gives each a time. Three of the movies on
these discs hold a bare run of coded pictures instead, so before one can go
into a file a player opens, the run has to be cut into pictures and each one
timed **from what the stream itself declares**. Nothing here decodes a picture
or changes a byte of one:

* `mpeg2` — ISO/IEC 13818-2: cut at sequence, group, and picture start codes;
  two field pictures are one frame; a frame lasts two fields, three with
  `repeat_first_field`; a reference picture is shown after the B pictures that
  follow it in the stream.
* `avc` — ITU-T H.264 Annex B: cut at access units; the shown order is the
  picture order count each slice header carries, restarted at every IDR.
* `ac3` — ATSC A/52 frames, 1,536 samples each, sized by their own header.
* `atrac3plus` — the frames of a PSP movie's private stream, each behind an
  `0F D0` header that states its size.

Every cutter takes the elementary stream as an iterable of byte chunks and
yields `core.matroska.Packet`, so a 176 MB stream is never held whole.
Stdlib-only.
"""
import itertools
import re
import struct

from ..core.matroska import Packet

FRAME_RATES = {1: (24000, 1001), 2: (24, 1), 3: (25, 1), 4: (30000, 1001),
               5: (30, 1), 6: (50, 1), 7: (60000, 1001), 8: (60, 1)}


class PacketError(ValueError):
    """The stream cannot be cut into pictures. Carries the reason."""


# -------------------------------------------------------------- MPEG-2 ----
#: Start codes that begin a picture's bytes, plus the extension and end codes.
_MPEG = re.compile(b"\x00\x00\x01([\x00\xb3\xb5\xb7\xb8])", re.S)


class _Mpeg2Picture(object):
    __slots__ = ("data", "type", "structure", "fields", "opens")

    def __init__(self):
        self.data = b""
        self.type = 0
        self.structure = 3
        self.fields = 2
        #: Whether a sequence header or a group of pictures opens with this
        #: one. A whole picture there is a place a player can start from: the
        #: sequence header itself is also in the track's own setup. Burnout
        #: 1's credits state it once for 331 groups, and a jump used to read
        #: the movie from its first picture on.
        self.opens = False


def _mpeg2_pictures(chunks, state):
    """One `_Mpeg2Picture` per coded picture: a frame, or one field of one."""
    buf, scan, started, current = bytearray(), 0, False, _Mpeg2Picture()
    for chunk in itertools.chain(chunks, (None,)):
        last = chunk is None
        if not last:
            buf += chunk
        while True:
            m = _MPEG.search(buf, scan)
            if m is None:
                scan = max(0, len(buf) - 3)
                break
            at = m.start()
            if at + 9 > len(buf):       # its fields are in the next chunk
                scan = len(buf) if last else at
                break
            code = buf[at + 3]
            if started and code in (0x00, 0xB3, 0xB8):
                current.data = bytes(buf[:at])
                yield current
                del buf[:at]
                scan, started, current = 0, False, _Mpeg2Picture()
                continue
            if code == 0xB3:
                rate = FRAME_RATES.get(buf[at + 7] & 0x0F)
                if rate is None:
                    raise PacketError("the stream states no frame rate")
                state["period"] = 1000.0 * rate[1] / rate[0]
                current.opens = True
                size = bytes(buf[at + 4:at + 7])
                if state.setdefault("size", size) != size:
                    raise PacketError("the pictures change size")
            elif code == 0xB8:
                current.opens = True
            elif code == 0x00:
                started = True
                current.type = buf[at + 5] >> 3 & 7
            elif code == 0xB5 and buf[at + 4] >> 4 == 1:
                state["progressive"] = bool(buf[at + 5] & 0x08)
                if buf[at + 5] & 0x01 or buf[at + 6] & 0xE0:
                    # The upper bits of a size over 4,095.
                    raise PacketError("a picture larger than any on a disc")
            elif code == 0xB5 and buf[at + 4] >> 4 == 8 and started:
                current.structure = buf[at + 6] & 3
                if buf[at + 7] & 0x02:  # repeat_first_field
                    if not state["progressive"]:
                        current.fields = 3
                    else:
                        current.fields = 6 if buf[at + 7] & 0x80 else 4
            scan = at + 4
    if started:
        current.data = bytes(buf)
        yield current


def _mpeg2_frames(chunks, state):
    """As above, with the two fields of a frame put together."""
    lone = None
    for p in _mpeg2_pictures(chunks, state):
        if lone is not None:
            if p.structure in (1, 2) and p.structure != lone.structure:
                lone.data += p.data
                yield lone
                lone = None
                continue
            yield lone
            lone = None
        if p.structure in (1, 2):
            lone = p
        else:
            yield p
    if lone is not None:
        yield lone


def mpeg2(chunks, start_ms=0.0, clock=None):
    """`Packet` per coded frame, shown from `start_ms` on."""
    state = {"period": 0.0, "progressive": False}
    frames = _mpeg2_frames(chunks, state)
    shown = decoded = 0                 # fields
    held = []                           # a reference and the B's after it
    first = True

    def half():
        return state["period"] / 2.0

    for f in frames:
        anchor = f.type != 3
        packet = Packet(0.0, f.data, f.type == 1 and (f.opens or first),
                        start_ms + decoded * half())
        first = False
        decoded += f.fields
        if anchor:
            if held:
                held[0][0].time_ms = start_ms + shown * half()
                shown += held[0][1]
                for p, _n in held:
                    yield p
            held = [(packet, f.fields)]
        else:
            packet.time_ms = start_ms + shown * half()
            shown += f.fields
            held.append((packet, f.fields))
    if held:
        held[0][0].time_ms = start_ms + shown * half()
        shown += held[0][1]
        for p, _n in held:
            yield p
    if clock is not None:
        clock["duration_ms"] = start_ms + shown * half()


def mpeg2_header(head):
    """`(private, width, height, display, rate)` from the opening bytes."""
    at = head.find(b"\x00\x00\x01\xb3")
    if at < 0 or at + 12 > len(head):
        raise PacketError("no MPEG-2 sequence header at the start of the video")
    width = head[at + 4] << 4 | head[at + 5] >> 4
    height = (head[at + 5] & 15) << 8 | head[at + 6]
    aspect, rate = head[at + 7] >> 4, FRAME_RATES.get(head[at + 7] & 15, (0, 1))
    end = at + 4
    while True:                         # the sequence header and its extensions
        end = head.find(b"\x00\x00\x01", end)
        if end < 0:
            end = len(head)
            break
        if head[end + 3:end + 4] not in (b"\xb5", b"\xb2"):
            break
        end += 4
    shape = {2: (4, 3), 3: (16, 9), 4: (221, 100)}.get(aspect)
    display = None
    if shape:
        display = (round(height * shape[0] / shape[1]), height)
        if display[0] < width:          # never state fewer columns than there are
            display = (width, round(width * shape[1] / shape[0]))
    return bytes(head[at:end]), width, height, display, rate[0] / rate[1]


# --------------------------------------------------------------- H.264 ----
class _Bits(object):
    def __init__(self, nal):
        # An emulation prevention byte is not part of the syntax.
        self.v = int.from_bytes(nal.replace(b"\x00\x00\x03", b"\x00\x00"), "big")
        self.n = len(nal.replace(b"\x00\x00\x03", b"\x00\x00")) * 8
        self.at = 0

    def u(self, n):
        self.at += n
        if self.at > self.n:
            raise PacketError("an H.264 header ends early")
        return self.v >> (self.n - self.at) & ((1 << n) - 1)

    def ue(self):
        zeros = 0
        while not self.u(1):
            zeros += 1
        return (1 << zeros) - 1 + (self.u(zeros) if zeros else 0)

    def se(self):
        k = self.ue()
        return (k + 1) // 2 if k & 1 else -(k // 2)


class Sps(object):
    """The fields of a sequence parameter set that size and time a picture."""

    def __init__(self, nal):
        b = _Bits(nal[1:])
        self.profile, self.compat, self.level = b.u(8), b.u(8), b.u(8)
        b.ue()
        self.separate = 0
        if self.profile in (100, 110, 122, 244, 44, 83, 86, 118, 128):
            chroma = b.ue()
            if chroma == 3:
                self.separate = b.u(1)
            b.ue(), b.ue(), b.u(1)
            if b.u(1):
                raise PacketError("an H.264 scaling matrix this SDK does not read")
        self.frame_num_bits = b.ue() + 4
        self.poc_type = b.ue()
        self.poc_bits = 0
        if self.poc_type == 0:
            self.poc_bits = b.ue() + 4
        elif self.poc_type == 1:
            raise PacketError("an H.264 picture order this SDK does not read")
        b.ue(), b.u(1)
        self.width, h = (b.ue() + 1) * 16, b.ue() + 1
        self.frames_only = b.u(1)
        self.height = h * 16 * (2 - self.frames_only)
        if not self.frames_only:
            b.u(1)
        b.u(1)
        if b.u(1):
            left, right, top, bottom = b.ue(), b.ue(), b.ue(), b.ue()
            self.width -= 2 * (left + right)
            self.height -= 2 * (top + bottom) * (2 - self.frames_only)
        self.rate = 0.0
        if b.u(1):                      # VUI
            if b.u(1) and b.u(8) == 255:
                b.u(32)
            if b.u(1):
                b.u(1)
            if b.u(1):
                b.u(4)
                if b.u(1):
                    b.u(24)
            if b.u(1):
                b.ue(), b.ue()
            if b.u(1):
                units, scale = b.u(32), b.u(32)
                self.rate = scale / (2.0 * units) if units else 0.0


_NAL = re.compile(b"\x00\x00\x01", re.S)


def _nals(chunks):
    """Each NAL unit, without its start code or the zeros around it."""
    buf = bytearray()
    begin = None
    for chunk in chunks:
        scan = max(0, len(buf) - 2)
        buf += chunk
        cut = 0
        for m in _NAL.finditer(buf, scan):
            if begin is not None:
                yield bytes(buf[begin:m.start()]).rstrip(b"\x00")
            begin = cut = m.end()
        if cut:
            del buf[:cut]
            begin = 0
    if begin is not None and len(buf) > begin:
        yield bytes(buf[begin:]).rstrip(b"\x00")


def avc_units(chunks):
    """The NAL units of each access unit, as a list."""
    unit, coded = [], False
    for nal in _nals(chunks):
        if not nal:
            continue
        kind = nal[0] & 31
        first_slice = kind in (1, 5) and nal[1] & 0x80
        if coded and (kind in (6, 7, 8, 9) or first_slice):
            yield unit
            unit, coded = [], False
        unit.append(nal)
        coded = coded or kind in (1, 5)
    if coded:
        yield unit


def avc_header(units_head):
    """`(private, sps)`: the `avcC` record from a stream's first unit."""
    sps = pps = None
    for nal in units_head:
        if nal[0] & 31 == 7 and sps is None:
            sps = nal
        elif nal[0] & 31 == 8 and pps is None:
            pps = nal
    if sps is None or pps is None:
        raise PacketError("the H.264 stream does not open with its parameters")
    private = (b"\x01" + sps[1:4] + b"\xff\xe1" + struct.pack(">H", len(sps))
               + sps + b"\x01" + struct.pack(">H", len(pps)) + pps)
    return private, Sps(sps)


def _order_count(unit, sps, state):
    """The picture order count of an access unit (ITU-T H.264, 8.2.1)."""
    nal = next(n for n in unit if n[0] & 31 in (1, 5))
    idr = nal[0] & 31 == 5
    if sps.poc_type != 0:
        return idr, None
    b = _Bits(nal[1:40])
    b.ue(), b.ue(), b.ue()
    if sps.separate:
        b.u(2)
    b.u(sps.frame_num_bits)
    if not sps.frames_only and b.u(1):
        raise PacketError("H.264 field pictures, which no movie here holds")
    if idr:
        b.ue()
    lsb, most = b.u(sps.poc_bits), 1 << sps.poc_bits
    if idr:
        state["msb"] = state["lsb"] = 0
    msb = state["msb"]
    if lsb < state["lsb"] and state["lsb"] - lsb >= most // 2:
        msb += most
    elif lsb > state["lsb"] and lsb - state["lsb"] > most // 2:
        msb -= most
    if nal[0] >> 5 & 3:                 # a reference picture
        state["msb"], state["lsb"] = msb, lsb
    return idr, msb + lsb


def avc(chunks, period_ms, start_ms=0.0, clock=None):
    """`Packet` per access unit, with lengths where the start codes were.

    An IDR picture is a place a player can start from only if it has the
    parameters it was coded with. These movies change their picture parameter
    set between scenes and do not repeat it at every IDR, and a player that
    jumped to one of those drew noise. So a picture is marked as a starting
    point when its own unit carries the parameters, or when those in force
    are the ones in the track's header.
    """
    sps, state = None, {"msb": 0, "lsb": 0}
    header, force = None, {}
    group, shown, decoded = [], 0, 0

    def flush():
        order = sorted(range(len(group)), key=lambda i: group[i][0])
        for rank, i in enumerate(order):
            group[i][1].time_ms = start_ms + (shown + rank) * period_ms
        return [p for _poc, p in group]

    for unit in avc_units(chunks):
        own = {nal[0] & 31 for nal in unit}
        for nal in unit:
            if nal[0] & 31 in (7, 8):
                force[nal[0] & 31] = nal
            if nal[0] & 31 == 7:
                size = sps and (sps.width, sps.height)
                sps = Sps(nal)
                if size and size != (sps.width, sps.height):
                    raise PacketError("the pictures change size")
        header = header or dict(force)
        if sps is None:
            raise PacketError("the H.264 stream does not open with its parameters")
        idr, poc = _order_count(unit, sps, state)
        if idr and group:
            for p in flush():
                yield p
            shown += len(group)
            group = []
        packet = Packet(0.0, b"".join(struct.pack(">I", len(n)) + n for n in unit),
                        idr and ({7, 8} <= own or force == header),
                        start_ms + decoded * period_ms)
        decoded += 1
        group.append((len(group) if poc is None else poc, packet))
    for p in flush():
        yield p
    shown += len(group)
    if clock is not None:
        clock["duration_ms"] = start_ms + shown * period_ms


# --------------------------------------------------------------- sound ----
_AC3_KBPS = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384,
             448, 512, 576, 640)
_AC3_RATE = (48000, 44100, 32000)


def ac3_frame(head):
    """`(bytes, rate, channels)` of the AC-3 frame whose header this is."""
    if len(head) < 8 or head[0] != 0x0B or head[1] != 0x77:
        raise PacketError("no AC-3 frame where one should start")
    rate, size = head[4] >> 6, head[4] & 63
    if rate == 3 or size >> 1 >= len(_AC3_KBPS):
        raise PacketError("an AC-3 frame header with no size")
    kbps = _AC3_KBPS[size >> 1]
    words = {0: 2 * kbps, 1: 320 * kbps // 147 + (size & 1), 2: 3 * kbps}[rate]
    mode = head[6] >> 5
    bit = 3 + (2 if mode & 1 and mode != 1 else 0) + (2 if mode & 4 else 0) \
        + (2 if mode == 2 else 0)
    lfe = (head[6] << 8 | head[7]) >> (15 - bit) & 1
    return words * 2, _AC3_RATE[rate], (2, 1, 2, 3, 3, 4, 4, 5)[mode] + lfe


def ac3(data, start_ms=0.0):
    at = n = 0
    while at + 8 <= len(data):
        size, rate, _channels = ac3_frame(data[at:at + 8])
        if at + size > len(data):
            break                       # the source ends inside this frame
        yield Packet(start_ms + n * 1536000.0 / rate, data[at:at + size])
        at += size
        n += 1


#: Sound goes in as runs of this length, so a seek never lands far from it.
PCM_RUN_MS = 50


def pcm(data, rate, channels, start_ms=0.0):
    """Interleaved 16-bit little-endian samples, in short runs."""
    unit = 2 * channels
    run = max(1, rate * PCM_RUN_MS // 1000)
    total = len(data) // unit
    for first in range(0, total, run):
        yield Packet(start_ms + first * 1000.0 / rate,
                     data[first * unit:min(total, first + run) * unit])


def atrac3plus_frames(payload):
    """`(frame bytes, channels, rate, [frame])` from a PSP movie's sound.

    Each frame is an 8-byte header, `0F D0`, then a parameter word whose bits
    are those of Sony's own `.at3` files: three of sample rate, three of
    channel layout, ten of frame size (eight-byte units, less one).
    """
    at, frames, first = 0, [], None
    while at + 8 <= len(payload) and payload[at:at + 2] == b"\x0f\xd0":
        word = payload[at + 2] << 8 | payload[at + 3]
        size = ((word & 0x3FF) + 1) * 8
        if first is None:
            first = word
        if word != first:
            raise PacketError("the sound changes format inside the movie")
        frame = payload[at + 8:at + 8 + size]
        if len(frame) < size:
            break
        frames.append(bytes(frame))
        at += 8 + size
    if not frames:
        raise PacketError("no ATRAC3plus frame where the sound should start")
    rate = {0: 32000, 1: 44100, 2: 48000}.get(first >> 13)
    channels = {1: 1, 2: 2}.get(first >> 10 & 7)
    if not rate or not channels:
        raise PacketError("a sound layout this SDK does not read")
    return len(frames[0]), channels, rate, frames, first
