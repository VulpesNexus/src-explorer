"""
srcsdk.model.audio — the SDK's format-agnostic audio model (L2).

The same role `model.mesh` plays for geometry: a decoded sound leaves its
container format behind and becomes a `Waveform`. Everything downstream --
the Explorer's waveform strip, WAV export, a future player, a future converter
-- is written once against this type, so the next audio container to be decoded
costs one decoder and no new viewers.

A Waveform holds signed 16-bit samples because that is the common denominator
of everything Burnout 2 ships: the PS2 banks carry 4-bit SPU2 ADPCM that decodes
to 16-bit, and the Xbox and GameCube banks carry 16-bit PCM outright. Nothing is
normalized, resampled or scaled on the way in — the numbers are the game's.

Stdlib-only.
"""
import array
import struct
import sys

from ..core import decodecontrol


#: What a sound can be. The rates on the discs go from 2,000 Hz to 61,106 Hz,
#: no sound on them has more than six channels, and the longest takes nine
#: minutes. The bounds leave room for what a person makes; what lies beyond
#: them is a damaged header, and some of it does not even fit in a WAV.
SLOWEST, FASTEST = 100, 192000
MOST_CHANNELS = 8
LONGEST = 24 * 3600


def impossible(rate=None, channels=None, seconds=None):
    """Why no sound can be what a header says, as a sentence, or `""`."""
    if rate is not None and not SLOWEST <= rate <= FASTEST:
        said = "a rate of %s Hz" % format(int(rate), ",")
    elif channels is not None and not 1 <= channels <= MOST_CHANNELS:
        said = "%s channels" % format(int(channels), ",")
    elif seconds is not None and not 0 <= seconds <= LONGEST:
        said = "a length of %s hours" % format(int(seconds // 3600), ",")
    else:
        return ""
    return "The file gives this sound %s, which no sound has. It is damaged " \
        "there, so the sound cannot be played." % said


class ImpossibleSound(ValueError):
    """A header that `impossible` refuses, in its words."""


def interleaved(frames, lanes):
    """`array('h')` of `frames` frames, from one iterator of `array('h')`
    pieces per channel.

    Each piece goes straight to its place, so a sound costs its own two bytes
    a sample and one piece more. The Python lists used until 2026-12-23 cost
    46 bytes a sample with the finished WAV (measured on songs of two and a
    half minutes), about 1.5 GB for the longest song. What a channel has
    beyond `frames` is read and left out.
    """
    out, step = array.array("h", [0]) * (frames * len(lanes)), len(lanes)
    for lane, pieces in enumerate(lanes):
        at = 0
        for piece in pieces:
            take = min(len(piece), frames - at)
            if take > 0:
                out[at * step + lane:(at + take) * step:step] = \
                    piece if take == len(piece) else piece[:take]
                at += take
    return out


class Waveform(object):
    """Decoded interleaved PCM. `samples` is a flat `array('h')` of signed
    16-bit values; a plain list of them works too.

    `loop` is `(first frame, frame after the last)` when the source says the
    sound repeats and where, and None when it does not. It goes into the WAV
    as a `smpl` chunk, which is where samplers and editors look for it.
    """

    __slots__ = ("name", "samples", "sample_rate", "channels", "channel_mask",
                 "loop")

    def __init__(self, name, samples, sample_rate, channels=1, *, channel_mask=None):
        self.name = name
        self.samples = samples
        self.sample_rate, self.channels = int(sample_rate), int(channels)
        refused = impossible(self.sample_rate, self.channels)
        if refused:
            raise ImpossibleSound(refused)
        if channel_mask is not None:
            if (type(channel_mask) is not int or not 0 < channel_mask <= 0x3FFFF
                    or channel_mask.bit_count() != self.channels):
                raise ValueError("speaker mask must name exactly one position per channel")
        self.channel_mask = channel_mask
        self.loop = None

    @property
    def frames(self):
        return len(self.samples) // self.channels

    @property
    def duration(self):
        """Seconds."""
        return self.frames / float(self.sample_rate)

    def peak(self):
        return max((abs(s) for s in self.samples), default=0)

    def envelope(self, columns):
        """(min, max) per horizontal pixel column — what a waveform strip draws.

        Computed here rather than in the widget so a CLI, a web view and the Tk
        canvas all get the identical picture from the identical code.
        """
        n = self.frames
        if n <= 0 or columns <= 0:
            return []
        out = []
        ch = self.channels
        for i in range(columns):
            a = (i * n) // columns
            b = max(a + 1, ((i + 1) * n) // columns)
            lo = hi = 0
            for f in range(a, min(b, n)):
                v = self.samples[f * ch]        # channel 0 drives the picture
                if v < lo:
                    lo = v
                if v > hi:
                    hi = v
            out.append((lo, hi))
        return out

    def wav_pieces(self):
        """`to_wav`'s file a piece at a time, for writing it somewhere without
        holding it: the header, the samples by the megabyte, the loop."""
        size = 2 * len(self.samples)
        byte_rate = self.sample_rate * self.channels * 2
        fmt = struct.pack("<HHIIHH", 1, self.channels, self.sample_rate,
                          byte_rate, self.channels * 2, 16)
        if self.channel_mask is not None:
            # WAVE_FORMAT_EXTENSIBLE: PCM subtype and ascending mask-bit order.
            fmt = struct.pack("<HHIIHHHHI", 0xFFFE, self.channels,
                              self.sample_rate, byte_rate, self.channels * 2,
                              16, 22, 16, self.channel_mask)
            fmt += bytes.fromhex("0100000000001000800000aa00389b71")
        loop = self.loop_chunk()
        yield (b"RIFF" + struct.pack("<I", 20 + len(fmt) + size + len(loop))
               + b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
               + b"data" + struct.pack("<I", size))
        ready = (isinstance(self.samples, array.array)
                 and self.samples.typecode == "h" and sys.byteorder == "little")
        view = memoryview(self.samples).cast("B") if ready and size else None
        for start in range(0, len(self.samples), 1 << 20):
            decodecontrol.poll()
            if view is not None:
                yield view[2 * start:2 * (start + (1 << 20))]
                continue
            block = array.array("h", self.samples[start:start + (1 << 20)])
            if sys.byteorder == "big":                      # pragma: no cover
                block.byteswap()
            yield block.tobytes()
        yield loop

    def to_wav(self):
        """A canonical 16-bit PCM RIFF/WAVE file. Bytes, not a path: the caller
        decides whether that is a file, a clipboard or a socket. `write_wav`
        writes the same file without a second copy of the sound."""
        return b"".join(self.wav_pieces())

    def write_wav(self, fh):
        """Write `to_wav`'s bytes to an open binary file, in pieces."""
        for piece in self.wav_pieces():
            fh.write(piece)

    def loop_chunk(self):
        """The RIFF `smpl` chunk for `loop`, or nothing. One endless forward
        loop; the chunk names the last frame played, not the one after it."""
        if self.loop is None:
            return b""
        first, end = self.loop
        end = min(end, self.frames)
        if not 0 <= first < end:
            return b""
        return b"smpl" + struct.pack(
            "<I9I6I", 60, 0, 0, round(1e9 / self.sample_rate), 60, 0, 0, 0, 1,
            0, 0, 0, first, end - 1, 0, 0)

    def summary(self):
        return "%d frames, %d Hz, %d ch, %.2f s" % (
            self.frames, self.sample_rate, self.channels, self.duration)

    def __repr__(self):
        return "Waveform(%s, %s)" % (self.name, self.summary())
