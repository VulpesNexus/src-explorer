"""srcsdk.core.movie — a movie as a person means it: a picture and its sound.

A codec answers `Codec.movie(obj, read, ctx)` with a `Movie`: the track that
describes its picture, the coded pictures with their times, and every sound
track it carries. `tools.moviefile` adds the soundtrack a game keeps in
another file, and writes the whole thing as one `.mkv`.

Nothing is read or decoded until it is asked for. `Movie.pictures()` and
`Sound.load()` are callables, so describing a 250 MB movie costs its header.
Stdlib-only.
"""


class MovieError(ValueError):
    """There is no movie to make here. Carries one sentence saying why."""


class DamagedMovie(MovieError):
    """The file is the right kind and its contents do not hold together.

    `__cause__` is what the reader met, for the log. Its text is never shown:
    it speaks of indexes and offsets.
    """

    def __init__(self):
        super().__init__("the file is damaged or was cut short")


#: What is true of a movie's sound. Every movie is exactly one of these.
INSIDE = "inside"           # the movie file holds it
PAIRED = "paired"           # the game keeps it in another file, found
SILENT = "silent"           # the game plays this movie without any
UNKNOWN = "not established"


class Outcome(object):
    """Which of the four, how it is known in one sentence, and the sound."""

    __slots__ = ("state", "why", "sounds")

    def __init__(self, state, why="", sounds=()):
        self.state, self.why, self.sounds = state, why, list(sounds)

    def line(self):
        """What the window says about it."""
        if self.state == INSIDE:
            return "Sound: inside the movie." + (
                " " + self.why if self.why else "")
        if self.state == PAIRED:
            return "Sound: the game keeps it in another file." + (
                " " + self.why if self.why else "")
        if self.state == SILENT:
            return "Sound: " + self.why
        return "Sound: not known. " + self.why


class Sound(object):
    """One sound track. `load()` gives `(SoundTrack, iterable of Packet)`."""

    __slots__ = ("name", "language", "load", "origin", "about", "source")

    def __init__(self, name, load, language="und", origin="", about=()):
        #: The address of the other file that holds it, or `""`.
        self.source = ""
        #: `(codec, rate, channels, bytes)` as the file states them, for a row
        #: in the list of sounds; empty when the producer does not say.
        self.about = tuple(about)
        self.name = name
        self.language = language
        self.load = load
        #: Where it came from, for the note a person reads: `""` when the
        #: movie file itself holds it.
        self.origin = origin


class Movie(object):
    """`video` is a `core.matroska.VideoTrack`; `pictures(clock)` yields its
    packets and leaves the length in `clock["duration_ms"]`."""

    __slots__ = ("video", "pictures", "sounds", "notes", "same", "outcome")

    def __init__(self, video, pictures, sounds=(), notes=(), same=""):
        self.video = video
        self.pictures = pictures
        self.sounds = list(sounds)
        self.notes = list(notes)
        #: How the copied pictures relate to the bytes in the source, in
        #: words: `""` when they are those bytes, in that order.
        self.same = same
        #: The `Outcome` for its sound, once somebody has asked.
        self.outcome = None


def pcm_sound(name, make, language="und", start_ms=0.0, origin="", about=()):
    """A `Sound` from `make()`, which returns `(rate, channels, s16le bytes)`."""
    def load():
        from . import matroska
        from ..codecs import moviepackets
        rate, channels, data = make()
        return (matroska.SoundTrack("A_PCM/INT/LIT", rate, channels, 16,
                                    name=name, language=language),
                moviepackets.pcm(data, rate, channels, start_ms))
    return Sound(name, load, language, origin, about)


def waveform_of(sound):
    """The whole of a `Sound` as a `model.audio.Waveform`."""
    import array
    import sys
    from ..model.audio import Waveform
    track, packets = sound.load()
    data = b"".join(p.data for p in packets)
    if track.codec_id == "A_AC3":
        from . import ffmpeg
        try:
            got = ffmpeg.decode(data, "ac3", input_format="ac3")
        except (ffmpeg.FFmpegError, ffmpeg.FFmpegUnavailable) as exc:
            raise MovieError(str(exc))
        track.sample_rate, track.channels, data = (got.sample_rate,
                                                   got.channels, got.pcm)
    elif track.codec_id != "A_PCM/INT/LIT":
        raise MovieError("%s is not decoded here" % track.codec_id)
    samples = array.array("h", bytes(data))
    if sys.byteorder == "big":                              # pragma: no cover
        samples.byteswap()
    return Waveform(sound.name, samples, track.sample_rate, track.channels)


def sound_rows(codec, obj, ctx):
    """`preview.AudioTrack` rows for the sound a movie file holds itself.

    A movie's sound plays and saves as a WAV like any other sound. The bytes
    are read again from the file when a row is asked for, so a listed track
    costs its description. `[]` when the model did not come from a file.
    """
    from . import openable, preview
    source = getattr(ctx, "source", "") or ""

    def sounds(read):
        made = codec.movie(obj, read, ctx)
        return made.sounds if made is not None else []

    def loader(index):
        def load():
            opened = openable.open_source(source)
            try:
                return waveform_of(sounds(opened.read)[index])
            finally:
                opened.close()
        return load

    try:
        opened = openable.open_source(source)
    except (OSError, ValueError):
        return []
    try:
        listed = sounds(opened.read)
    except (ValueError, IndexError):
        return []
    finally:
        opened.close()
    stem = source.replace("\\", "/").rsplit("/", 1)[-1]
    out = []
    for i, sound in enumerate(listed):
        name, rate, channels, size = sound.about or ("", 0, 0, 0)
        out.append(preview.AudioTrack(
            "%s — %s" % (stem, sound.name), waveform=loader(i), decodable=True,
            note="The sound inside this movie.",
            columns=(name, "%d Hz" % rate if rate else "-", channels or "-",
                     "-", "%d" % size if size else "-", ""),
            size=size or None))
    return out


def waveform_sound(name, make, language="und", start_ms=0.0, origin=""):
    """A `Sound` from `make()`, which returns a `model.audio.Waveform`."""
    def pcm():
        wave = make()
        if wave is None:
            raise MovieError("the sound did not decode")
        import array
        import sys
        samples = wave.samples
        if not isinstance(samples, array.array) or samples.typecode != "h":
            samples = array.array("h", samples)
        if sys.byteorder == "big":                          # pragma: no cover
            samples = array.array("h", samples)
            samples.byteswap()
        return wave.sample_rate, wave.channels, samples.tobytes()
    return pcm_sound(name, pcm, language, start_ms, origin)
