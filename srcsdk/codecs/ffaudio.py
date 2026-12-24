"""
srcsdk.codecs.ffaudio — a compressed sound becomes an `AudioTrack` like any other.

The bridge between a codec that has *delimited* a compressed payload (WMA in
an ASF, ATRAC3 in a RIFF, XMA in an XACT bank, AC-3 out of IEC 61937 bursts)
and the Explorer's generic audio paths — the wave list, *Play*, and *Export
sound as WAV…* (`srcexplorer.adapter.tasks_preview`). A codec calls
`track()`; nothing above it learns that FFmpeg exists.

What a track built here promises:

* **It is lazy.** The payload and the decode both travel as a loader, so
  opening a 100 MB music bank costs its header; the decode runs when the
  user selects, plays or exports the row (`core.preview.AudioTrack`).
* **It answers "will this play?" without decoding**: `decodable` is
  `core.decoders.can_decode(decoder)` (Media Foundation for WMA on Windows,
  else one cached FFmpeg `-decoders` listing per session); which route
  decoded a waveform is in `DecodedWaveform.decoder`. Without FFmpeg, or without that decoder, the track is listed
  with `decodable=False` and the refusal sentence as its note.
* **What FFmpeg returns is checked against what the container declared.**
  A decode whose rate or channel count differs from the container's raises,
  and the track yields no waveform rather than samples at the wrong speed.
  The frame count is compared too, and a difference is reported in the
  waveform's name-free log (`DecodedWaveform.check`), never hidden; codec
  tests pin the size of that difference per format.
* **The samples are an `array('h')`**, not a list: a six-minute 48 kHz
  stereo track is 35 M samples, about 70 MB here and more than 1 GB as Python
  ints. `model.audio.Waveform` writes the array's bytes directly for the same
  reason.

Stdlib-only (FFmpeg is an external program; see `core.ffmpeg`).
"""
import array
import sys

from ..core import decoders, preview
from ..model.audio import Waveform


class DecodedWaveform(Waveform):
    """A `Waveform` whose samples are an `array('h')` from an external decode.

    `check` is a list of `(what, declared, decoded)` comparisons the producer
    made against the container's own statements; `log` is FFmpeg's stderr.
    """

    __slots__ = ("check", "log", "decoder", "incomplete")

    def __init__(self, name, samples, sample_rate, channels=1, check=(),
                 log="", decoder=""):
        Waveform.__init__(self, name, samples, sample_rate, channels)
        self.check = list(check)
        self.log = log
        self.decoder = decoder
        #: Why this is not all of the sound, or `""`. `track(partial=True)`.
        self.incomplete = ""

    def envelope(self, columns):
        """`Waveform.envelope`'s answer — (min, max) of channel 0 per column,
        0 included — computed with slices so a long decode draws in C time."""
        n = self.frames
        if n <= 0 or columns <= 0:
            return []
        ch = self.channels
        out = []
        for i in range(columns):
            a = (i * n) // columns
            b = max(a + 1, ((i + 1) * n) // columns)
            part = self.samples[a * ch:min(b, n) * ch:ch]
            lo = min(0, min(part)) if len(part) else 0
            hi = max(0, max(part)) if len(part) else 0
            out.append((lo, hi))
        return out


def waveform_from(decoded, name, check=(), decoder=""):
    samples = array.array("h")
    samples.frombytes(decoded.pcm)
    if sys.byteorder == "big":                            # pragma: no cover
        samples.byteswap()
    return DecodedWaveform(name, samples, decoded.sample_rate,
                           decoded.channels, check, decoded.log, decoder)


class DeclaredMismatch(ValueError):
    """FFmpeg's output disagrees with the container's own format."""


def decode_checked(payload, decoder, name, input_format=None, rate=None,
                   channels=None, frames=None, size_hint=None, stream="a:0",
                   trim=None, required_bytes=None, partial=False):
    """Decode and compare. `payload` is bytes or a zero-argument callable
    returning bytes or an iterable of chunks. Returns `DecodedWaveform`.

    `rate` and `channels` must match exactly when given (`DeclaredMismatch`
    otherwise); `frames` is recorded in `check` with the decoded count.
    """
    data = payload() if callable(payload) else payload
    got = decoders.decode(data, decoder, input_format=input_format,
                          stream=stream, size_hint=size_hint, rate=rate,
                          channels=channels, required_bytes=required_bytes,
                          partial=partial)
    del data
    check = [("decoder", None, got.decoder)]
    if got.fallback:
        check.append(("Media Foundation refused", None, got.fallback))
    if trim is not None:
        # `(skip, keep)` in frames, from the container's own statement (a
        # RIFF `fact` chunk's sample count and encoder delay).
        skip, keep = trim
        check.append(("frames before trim", None, got.frames))
        unit = 2 * max(1, got.channels)
        start = min(len(got.pcm), skip * unit)
        end = len(got.pcm) if keep is None else min(len(got.pcm),
                                                    start + keep * unit)
        got.pcm = got.pcm[start:end]
    if rate is not None:
        check.append(("sample rate", rate, got.sample_rate))
        if rate != got.sample_rate:
            raise DeclaredMismatch(
                "%s declares %d Hz and %s decoded %d Hz"
                % (name, rate, got.decoder, got.sample_rate))
    if channels is not None:
        check.append(("channels", channels, got.channels))
        if channels != got.channels:
            raise DeclaredMismatch(
                "%s declares %d channels and %s decoded %d"
                % (name, channels, got.decoder, got.channels))
    if frames is not None:
        check.append(("frames", frames, got.frames))
    wave = waveform_from(got, name, check, got.decoder)
    wave.incomplete = got.incomplete
    return wave


def track(label, payload, decoder, codec_label, input_format=None, rate=None,
          channels=None, frames=None, duration=None, size=None, offset=None,
          obj=None, note="", stream="a:0", trim=None, required_bytes=None,
          loop=None, partial=False, cut=""):
    """One deferred `AudioTrack` over a compressed payload.

    `loop` is `(first frame, frame after the last or None for the end)`.
    With `partial`, a sound that is damaged further on gives what comes
    before, and its waveform's `incomplete` says so. `cut` is
    `preview.cut_short` of a sound the file ends in.

    `note` describes the payload in the codec's words; the refusal sentence
    replaces it when FFmpeg cannot decode `decoder` here.
    """
    why = decoders.refusal(decoder)
    if duration is None and frames and rate:
        duration = frames / float(rate)
    base = note.strip()
    if base and not base.endswith("."):
        base += "."
    if why:
        text = "Listed, not decoded: %s%s" % (why, (" " + base) if base
                                              else "")
    else:
        text = ((base + " ") if base else "") + (
            "Decoded by %s when played or exported [decoded, external]."
            % decoders.describe(decoder))
    columns = (codec_label, "%d Hz" % rate if rate else "-",
               channels if channels else "-",
               preview.format_duration(duration) if duration else "-",
               "%d" % size if size is not None else "-",
               "looped" if loop else "")

    def load():
        wave = decode_checked(payload, decoder, label,
                              input_format=input_format, rate=rate,
                              channels=channels, frames=frames,
                              size_hint=size, stream=stream, trim=trim,
                              required_bytes=required_bytes,
                              partial=partial)
        if loop:
            wave.loop = (loop[0], loop[1] or wave.frames)
        return wave

    return preview.AudioTrack(
        label, waveform=load,
        decodable=not why, note=text, columns=columns, offset=offset,
        size=size, obj=obj, cut=cut)
