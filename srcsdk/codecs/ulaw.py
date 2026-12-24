"""srcsdk.codecs.ulaw — headerless 8-bit mu-law audio (`.ulw`).

96 corpus files, all Burnout 1 GameCube (`audio/music/`, 32 per build, three
builds): the music, in four families the names spell out — `DolbyN` and
`MonoN` per race track, and `D…`, `M…`, `S…` for the front end (`DMenu`,
`MMenu`, `SMenux`, `MCredits`, …).

**Standard format, no header.** ITU-T G.711 mu-law, one byte per sample, sign
and bits inverted, so 0xFF and 0x7F are the two zeros. `formatregistry`
records that 21 of 32 files open with a run of 0xFF and that the body is
dominated by 0x7F/0xFF [observed]; `.ulw` is the published extension for
headerless mu-law [external]. Decoding is the standard expansion, done here
through two byte-translation tables so a 12 MB file decodes in milliseconds.

What the files do not say, and how it was settled
-------------------------------------------------
**Channels — measured per file.** Nothing declares them. `layout()` reads a
64 KiB middle window as one channel and as two byte-interleaved channels and
compares the mean absolute step: on the stereo files the two de-interleaved
channels are several times smoother than the mono reading (Dolby1 674/740
against 5,725; SItroavi 1,629/1,769 against 3,603), on the mono ones rougher
(Mono1 2,088 against 1,326; MMenu 868 against 645) [decoded]. Interleave units
of 2 B to 32 KiB never beat 1 B on the stereo files. The corpus sweep in
`tests/test_ulaw` checks the measurement against the names (`Dolby`, `D`,
`S` → 2; `Mono`, `M` → 1), an independent witness.

**Sample rate — correlated with twins.** None is declared. Frames per channel
over the duration of the Xbox WAV twin, which declares 48,000 Hz: `DMenu`
32,005 Hz, `MMenu` 32,000 Hz, the race tracks 30,949-32,806 Hz (their
masterings end at different points). The decoded envelope of `MMenu` at
32,000 Hz correlates with the Xbox `menu.wav` at r = 0.47 at lag 0; at 44,100
or 24,000 Hz the best is r = 0.16-0.23 at a 0.7-2.0 s lag [correlated]. So
the codec plays at 32,000 Hz, the GameCube DSP's native rate; for a file with
no twin the rate is **unmeasured**.

Read-only: no `build()`.

Stdlib-only.
"""
import array
import sys

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..model.audio import Waveform
from ..validate.framework import Checker
from ..core.counts import counted

RATE = 32000
#: Mean (two-channel step / one-channel step) below this reads as stereo.
STEREO_RATIO = 0.8
LAYOUT_WINDOW = 1 << 16


def _expand(code):
    """G.711 mu-law byte -> signed 16-bit linear (the standard expansion)."""
    u = ~code & 0xFF
    mag = ((((u & 0x0F) << 3) + 0x84) << ((u >> 4) & 0x07)) - 0x84
    return -mag if u & 0x80 else mag


#: The 256 expansions, and the same split into little-endian byte planes so
#: `decode()` is two `bytes.translate` calls and a slice assignment.
TABLE = tuple(_expand(i) for i in range(256))
_LO = bytes((v & 0xFFFF) & 0xFF for v in TABLE)
_HI = bytes(((v & 0xFFFF) >> 8) & 0xFF for v in TABLE)


def decode(data):
    """mu-law bytes -> `array('h')` of linear samples."""
    lo = data.translate(_LO)
    hi = data.translate(_HI)
    raw = bytearray(2 * len(data))
    raw[0::2] = lo
    raw[1::2] = hi
    out = array.array("h")
    out.frombytes(bytes(raw))
    if sys.byteorder == "big":                          # pragma: no cover
        out.byteswap()
    return out


CLAIMS = (
    provenance.Claim(
        "ulaw.g711",
        "A .ulw is headerless ITU-T G.711 mu-law, one byte per sample.",
        provenance.SUP, ("Burnout 1 GameCube",),
        "0xFF/0x7F (mu-law's two zeros) dominate the corpus files and open "
        "21 of 32 per build; .ulw is the published extension for headerless "
        "mu-law; decoded at the measured rate the envelope tracks the Xbox "
        "WAV twin (r = 0.47, lag 0).",
        "python -m unittest srcsdk.tests.test_ulaw",
        witnesses=(provenance.BURNOUT, provenance.OFFICIAL)),
    provenance.Claim(
        "ulaw.channels",
        "A .ulw is mono or stereo interleaved one byte per channel; which "
        "one is measured per file.",
        provenance.SUP, ("Burnout 1 GameCube",),
        "Byte-interleaved channels are several times smoother than the mono "
        "reading on Dolby/S files and rougher on Mono/M files; the file name "
        "family is the independent witness checked by the corpus test.",
        "python -m unittest srcsdk.tests.test_ulaw",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "ulaw.rate",
        "A Burnout 1 .ulw plays at 32,000 Hz.",
        provenance.INF, ("Burnout 1 GameCube",),
        "Not declared. Frames / Xbox WAV twin duration: DMenu 32,005, MMenu "
        "32,000, race tracks 30,949-32,806 Hz; envelope r = 0.47 at 32 kHz "
        "versus <= 0.23 at 44.1 or 24 kHz.",
        "scratch twin measurement, recorded in this module's header",
        witnesses=(provenance.BURNOUT, provenance.INFERENCE)),
)


def _mean_step(samples):
    n = len(samples)
    if n < 2:
        return 0.0
    return sum(abs(samples[i] - samples[i - 1]) for i in range(1, n)) / (n - 1)


def layout(data, window=LAYOUT_WINDOW):
    """`(channels, ratio)`, measured on a middle window (module header)."""
    if len(data) < 4096:
        return 1, None
    start = max(0, len(data) // 2 - window // 2) & ~1
    w = data[start:start + window]
    w = w[:len(w) & ~1]
    mono = _mean_step(decode(w))
    if mono <= 0:
        return 1, None
    pair = (_mean_step(decode(w[0::2])) + _mean_step(decode(w[1::2]))) / 2.0
    ratio = pair / mono
    return (2 if ratio < STEREO_RATIO else 1), ratio


class UlawStream(object):
    __slots__ = ("data", "channels", "ratio", "sample_rate", "trailing",
                 "silent")

    def __init__(self, data, channels, ratio, sample_rate, trailing, silent):
        self.data = data
        self.channels = channels
        self.ratio = ratio
        self.sample_rate = sample_rate
        self.trailing = trailing
        self.silent = silent

    @property
    def frames(self):
        return len(self.data) // self.channels

    @property
    def duration(self):
        return self.frames / float(self.sample_rate)

    def channel(self, index, label=""):
        if not 0 <= index < self.channels:
            raise IndexError("channel %d of %d" % (index, self.channels))
        part = self.data[index::self.channels] if self.channels > 1 \
            else self.data
        return Waveform(label or "channel %d" % index, decode(part),
                        self.sample_rate, 1)


@register
class UlawCodec(Codec):
    name = "ulaw"
    ext = (".ulw",)
    platform = "gc"
    title = "8-bit mu-law audio"
    claims = CLAIMS
    needs_whole_file = True

    def sniff(self, blob):
        """Never. Every byte string is valid mu-law, so content cannot say."""
        return False

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        if not blob:
            raise ValueError("this .ulw is empty: there are no samples")
        channels, ratio = layout(blob)
        whole = len(blob) // channels * channels
        data = blob[:whole]
        silent = data.count(b"\xff") + data.count(b"\x7f") == len(data)
        return UlawStream(data, channels, ratio, RATE, len(blob) - whole,
                          silent)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.note("RATE_NOT_DECLARED",
               "a .ulw declares no sample rate; it plays at %d Hz, the rate "
               "its Xbox twins measure [correlated]" % RATE,
               claim="ulaw.rate")
        if obj.ratio is None:
            c.note("LAYOUT_UNMEASURED",
                   "too short to measure the channel layout; read as mono",
                   claim="ulaw.channels")
        c.warn(not obj.silent, "SILENT",
               "every byte is a mu-law zero (0xFF or 0x7F)",
               claim="ulaw.g711")
        c.warn(obj.trailing == 0, "TRAILING",
               "%s after the last whole frame" % counted(obj.trailing, "byte"),
               claim="ulaw.channels")
        rep = c.done()
        rep.stats.update(channels=obj.channels, frames=obj.frames,
                         bytes_total=len(obj.data) + obj.trailing)
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        if obj.data:
            led.carry(0, len(obj.data), "ulaw/samples",
                      reason=spans_mod.NOT_MODELLED, grade=provenance.SUP,
                      claim="ulaw.g711")
        return led.seal(reason=spans_mod.PADDING, owner="ulaw/(trailing)")

    def outline(self, obj, ctx=None):
        fields = [
            ("codec", "ITU-T G.711 mu-law, 8 bits per sample, no header"),
            ("channels", "%d (measured: step ratio %s, stereo below %.2f)"
             % (obj.channels, "n/a" if obj.ratio is None
                else "%.3f" % obj.ratio, STEREO_RATIO)),
            ("interleave", "one byte per channel in turn"
             if obj.channels > 1 else "none"),
            ("sample rate", "%d Hz (not declared; from the Xbox twins "
             "[correlated], unmeasured for a file with no twin)" % RATE),
            ("frames", "%d per channel" % obj.frames),
            ("duration", preview.format_duration(obj.duration)),
        ]
        root = OutlineNode(
            "mu-law audio", kind=outline_mod.CONTAINER, offset=0,
            size=len(obj.data) + obj.trailing, grade=provenance.SUP,
            claim="ulaw.g711",
            detail="%d ch, %d Hz, %s" % (obj.channels, RATE,
                                         preview.format_duration(obj.duration)),
            fields=fields, obj=obj)
        root.add(OutlineNode("sample data", kind=outline_mod.AUDIO, offset=0,
                             size=len(obj.data), grade=provenance.INF,
                             claim="ulaw.rate",
                             detail="%d bytes" % len(obj.data), obj=obj))
        return root

    def previews(self, obj, ctx=None):
        source = ((ctx.source if ctx else "") or "")
        stem = str(source).replace("\\", "/").rsplit("/", 1)[-1] or "stream"
        names = ("left", "right") if obj.channels == 2 else ("mono",)
        note = ("No rate is declared: played at 32,000 Hz, measured against "
                "the Xbox twins of the music [correlated]. Channel layout "
                "measured from the samples [decoded].")
        if obj.channels == 2:
            note += (" Left/right is the interleave order; which is the left "
                     "speaker is unmeasured.")
        out = []
        for i, side in enumerate(names):
            label = "%s — %s" % (stem, side)
            out.append(preview.AudioTrack(
                label, waveform=(lambda idx=i, lab=label: obj.channel(idx, lab)),
                decodable=bool(obj.data), note=note,
                columns=("mu-law", "%d Hz" % RATE, 1, preview.format_duration(obj.duration),
                         "%d" % obj.frames, ""),
                size=obj.frames, obj=obj))
        if len(out) == 2:
            out.insert(0, preview.together("%s — stereo" % stem, out))
        return {preview.AUDIO: out}
