"""
srcsdk.core.decoders — the one owner of *which* external decoder runs.

    got = decoders.decode(data, "wmav2", input_format="asf_o", stream="a:0",
                          rate=44100, channels=2, required_bytes=end)
    got.decoder          # "Windows Media Foundation" or "FFmpeg wmav2"

Two external decoders exist and each has one owner of its own:
`core.ffmpeg` (a program, run over pipes) and `core.mediafoundation`
(Windows' decoder, in process). This module chooses between them, so the
choice is made in one place and every codec asks the same question by
naming the FFmpeg decoder its payload needs.

The rule (decision of 2026-10-23):

* **WMA** (`wmav1`, `wmav2`, `wmapro`, `wmalossless`: the `asf` audio
  streams and the original-Xbox XACT WMA waves in `xwb`) decodes through
  **Media Foundation when it is available** — on Windows — because FFmpeg's
  `wmav2` drops 6-7 frames after each bitstream error on the Burnout 2 Xbox
  `.wma` that Windows' decoder plays (measured; `codecs.asf`).
* If Media Foundation is unavailable, or **refuses** — it cannot open the
  data, has no decoder for the stream, stops before reading the whole
  input, or returns a rate or channel count other than the container
  declares — the decode falls back to **FFmpeg**, and the fallback is
  recorded in the result (`fallback`).
* Every other codec decodes through FFmpeg only.

The whole-input check holds on both routes: FFmpeg's decode is refused when
FFmpeg stops reading stdin early, and Media Foundation's when its read
position has not reached `required_bytes`.

`refusal(decoder)` is `""` when some route can decode `decoder` here and
otherwise one sentence naming both; `can_decode` is its negation.
`describe(decoder)` is the phrase a track's note uses.

**Release note.** The FFmpeg fallback for WMA still needs FFmpeg's `wmav2`
(and `wmapro`, `wmav1`, `wmalossless`) decoders; a reduced FFmpeg build must
keep them (`core.ffmpeg.REQUIRED`).

Drills (2026-10-23): see `srcsdk.tests.test_decoders`.

Stdlib-only.
"""
import re

from . import ffmpeg, mediafoundation

#: FFmpeg decoder names whose payload Media Foundation decodes first.
WMA = frozenset(("wmav1", "wmav2", "wmapro", "wmalossless"))

#: Set to False (tests, or a user who wants FFmpeg everywhere) to keep Media
#: Foundation out of the choice.
USE_MEDIA_FOUNDATION = True


def media_foundation_for(decoder):
    """Would `decoder`'s payload go to Media Foundation first here?"""
    return (USE_MEDIA_FOUNDATION and decoder in WMA
            and mediafoundation.available())


def refusal(decoder=None):
    if media_foundation_for(decoder):
        return ""
    why = ffmpeg.refusal(decoder)
    if why and decoder in WMA and USE_MEDIA_FOUNDATION:
        mf = mediafoundation.refusal()
        if mf:
            why = "%s Windows Media Foundation is not usable either: %s." % (
                why.rstrip("."), mf)
            why = why.replace("..", ".")
    return why


def can_decode(decoder):
    return refusal(decoder) == ""


def describe(decoder):
    """How a track built for `decoder` will be decoded, in one phrase."""
    if media_foundation_for(decoder):
        fallback = (" (FFmpeg's '%s' if it refuses)" % decoder
                    if ffmpeg.can_decode(decoder) else "")
        return "Windows Media Foundation%s" % fallback
    return "FFmpeg's '%s' decoder" % decoder


def in_plain_words(exc):
    """Why a sound did not decode, in sentences for a person.

    A decoder's own message is quoted, without the address FFmpeg puts before
    it. Anything else SRC met in the data speaks of offsets and indexes, so
    it is not quoted: it goes to the log.
    """
    if isinstance(exc, (ffmpeg.FFmpegUnavailable,
                        mediafoundation.MediaFoundationUnavailable)):
        return str(exc)
    if isinstance(exc, MemoryError):
        return "There is not enough memory to decode it."
    if isinstance(exc, OSError):
        return "Its file could not be read."
    words = "Its data is damaged or cut short."
    if isinstance(exc, (ffmpeg.FFmpegError,
                        mediafoundation.MediaFoundationError)):
        said = re.sub(r"^(\[[^]]*\] *|pipe:\d+: *)+", "",
                      str(exc).strip().splitlines()[-1]).rstrip(". ") \
            if str(exc).strip() else ""
        if said:
            words += ' The decoder said: "%s."' % said
    return words


class Decoded(ffmpeg.Decoded):
    """`core.ffmpeg.Decoded` plus which route produced it and, when FFmpeg
    stood in for Media Foundation, why."""

    __slots__ = ("decoder", "fallback", "incomplete")


def _named(got, decoder, fallback):
    out = Decoded(got.pcm, got.channels, got.sample_rate, got.log,
                  got.command)
    out.decoder = decoder
    out.fallback = fallback
    #: Why this is not all of the sound, or `""`.
    out.incomplete = ""
    return out


def _stream_index(stream):
    """`"a:2"` -> 2 (the audio-stream ordinal both routes understand)."""
    try:
        return int(str(stream).split(":")[-1])
    except ValueError:
        return 0


def decode(data, decoder, input_format=None, stream="a:0", size_hint=None,
           rate=None, channels=None, required_bytes=None, partial=False):
    """Decode `data` with the route the rule picks. Returns
    `core.ffmpeg.Decoded` with three extra attributes: `decoder` (which route
    produced it), `fallback` (why Media Foundation was not used, or `""`),
    and `incomplete`.

    A decode that stops early is refused, because it looks like a whole short
    sound. With `partial`, and when neither route gives all of it, the longer
    of what they gave is returned and `incomplete` says why it is not all.
    """
    fallback, heard = "", []
    if media_foundation_for(decoder):
        try:
            raw = data if isinstance(data, (bytes, bytearray, memoryview)) \
                else b"".join(data)
            got = mediafoundation.decode(raw, stream=_stream_index(stream),
                                         required_bytes=required_bytes)
            if rate is not None and got.sample_rate != rate:
                raise mediafoundation.MediaFoundationError(
                    "Media Foundation decoded %d Hz where the container "
                    "declares %d" % (got.sample_rate, rate))
            if channels is not None and got.channels != channels:
                raise mediafoundation.MediaFoundationError(
                    "Media Foundation decoded %d channels where the "
                    "container declares %d" % (got.channels, channels))
            return _named(got, mediafoundation.NAME, "")
        except (mediafoundation.MediaFoundationError,
                mediafoundation.MediaFoundationUnavailable, OSError) as exc:
            fallback = str(exc)
            heard.append((getattr(exc, "partial", None), mediafoundation.NAME))
            data = raw
    try:
        got = ffmpeg.decode(data, decoder=decoder, input_format=input_format,
                            size_hint=size_hint, stream=stream)
    except (ffmpeg.FFmpegError, ffmpeg.FFmpegUnavailable) as exc:
        heard.append((getattr(exc, "partial", None), "FFmpeg %s" % decoder))
        heard = [(got, name) for got, name in heard
                 if got is not None and got.frames
                 and rate in (None, got.sample_rate)
                 and channels in (None, got.channels)] if partial else ()
        if not heard:
            raise
        got, name = max(heard, key=lambda one: one[0].frames)
        out = _named(got, name, fallback)
        out.incomplete = str(exc)
        return out
    return _named(got, "FFmpeg %s" % decoder, fallback)
