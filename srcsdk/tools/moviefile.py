"""srcsdk.tools.moviefile — one `.mkv` per movie, picture copied, sound inside.

    movie = moviefile.movie_of(asset)            # core.movie.Movie
    made = moviefile.write(movie, "INTRO.mkv")   # Written, already read back

The one route from an opened movie to a file a person can play, used by the
window's player and by its export, so what is watched and what is saved cannot
differ. The codec gives the pictures and the sound the file holds
(`Codec.movie`); this module adds the soundtrack a game keeps beside the
movie, writes `core.matroska`, and then reads the result from disk and
compares every picture and every run of sound with what the source gave.

No encoder is involved anywhere. Sound the consoles store in their own ADPCM,
ATRAC, or raw layout is decoded to the 16-bit samples the game itself plays,
because no player reads those layouts; sound a player does read (AC-3, WMA) is
copied. `Written.lines()` says which.
"""
import hashlib
import os

from ..core import decodecontrol, devlog, matroska, movie as movie_mod, openable

EXTENSION = ".mkv"

#: The widest and tallest picture handed to a player. The largest on these
#: discs is 1280 x 720. One damaged word can state sixty million points, and
#: Qt Multimedia asks for memory for each picture until the process dies.
LARGEST = 2048


class MovieFileError(movie_mod.MovieError):
    """The movie could not be written, or did not read back as written."""


class Written(object):
    """What `write()` produced and measured."""

    def __init__(self, path):
        self.path = path
        self.duration = 0.0
        self.pictures = 0
        self.picture_bytes = 0
        #: When the last picture comes on, in seconds.
        self.last_picture = 0.0
        self.sounds = []                # [(name, language, codec id)]
        self.notes = []
        #: The movie's `core.movie.Outcome`, or None for one made by hand.
        self.outcome = None
        #: The other files its sound came from, as addresses.
        self.sources = ()

    def lines(self):
        sound = ("no sound" if not self.sounds else ", ".join(
            name for name, _lang, _codec in self.sounds))
        return ["%d pictures, %s" % (self.pictures, sound)] + self.notes


def reader(asset):
    """`(read, close)`: ranges of the source behind an opened asset.

    The bytes the open already holds when it holds them all, and the source
    itself otherwise: an open reads a window of a long file, and the window's
    end is not the movie's.
    """
    blob = asset.blob
    if len(blob) >= int(getattr(asset, "source_size", 0) or 0):
        view = memoryview(blob)
        return (lambda offset, length: bytes(view[offset:offset + length])), \
            (lambda: None)
    source = openable.open_source(asset.path)
    return source.read, source.close


def movie_of(asset, read, language=None):
    """The `core.movie.Movie` of an opened asset, companions included.

    Raises `core.movie.MovieError` with a sentence when there is none.
    """
    codec = getattr(asset, "codec", None)
    made = None
    if codec is not None and asset.model is not None:
        try:
            made = codec.movie(asset.model, read, asset.ctx)
        except _PASS:
            raise
        except Exception as exc:
            raise movie_mod.DamagedMovie() from exc
    if made is None:
        raise movie_mod.MovieError("this file holds no movie")
    from . import moviesound
    beside = moviesound.answer(asset.path)
    if made.sounds:
        made.outcome = movie_mod.Outcome(movie_mod.INSIDE)
        if beside.sounds:
            made.outcome.why = ("The game keeps another soundtrack for it in "
                                "a file of its own.")
    else:
        made.outcome = beside
    made.sounds += beside.sounds
    return made


def _under_the_picture(packets, clock, cut):
    """A companion's sound, no further than the picture goes.

    A looping title picture has minutes of music under it. The writer asks
    for each packet when its turn comes, so the picture's length is known by
    the time it matters.
    """
    for packet in packets:
        end = clock.get("duration_ms", packet.time_ms + 1)
        if packet.time_ms >= end:
            for packet in packets:
                pass
            if packet.time_ms > end + 500:
                cut.append((packet.time_ms - end) / 1000.0)
            return
        yield packet


class _Poll(object):
    """Progress and cancellation, a step per packet and a report per second."""

    def __init__(self, report, total):
        self.report, self.total, self.done = report, max(1, total), 0

    def watch(self, packets):
        for n, packet in enumerate(packets):
            if self.report is not None and not n & 63:
                self.report(min(1.0, self.done / self.total))
            self.done += len(packet.data)
            yield packet


def _digests(packets, sink):
    """Pass packets through, hashing each one's time, key flag, and bytes."""
    for packet in packets:
        sink.update(b"%d %d %d " % (round(packet.time_ms), bool(packet.key),
                                    len(packet.data)))
        sink.update(packet.data)
        yield packet


#: What is not the file's fault, or already says what it has to.
_PASS = (movie_mod.MovieError, decodecontrol.DecodeCancelled, OSError,
         MemoryError)


#: The longest wait between two pictures, or two runs of a movie's sound. On
#: the discs it is well under a second; a damaged time can state 274 hours.
LONGEST_GAP_MS = 30000.0


def _in_time(packets):
    """`packets` up to the first whose time cannot be right."""
    last = None
    for packet in packets:
        if last is not None and packet.time_ms > last + LONGEST_GAP_MS \
                or packet.time_ms < 0:
            raise ValueError("a time of %.0f ms after %.0f ms"
                             % (packet.time_ms, last or 0.0))
        last = packet.time_ms if last is None else max(last, packet.time_ms)
        yield packet


def _sound_in_time(packets):
    """A copied sound track, ended where its times stop making sense."""
    try:
        yield from _in_time(packets)
    except _PASS:
        raise
    except Exception as exc:
        devlog.exception(exc, "copying the sound of a movie")


def _up_to_the_damage(packets, clock, met):
    """The pictures before the first one that does not read.

    `met` gets what was met there. A movie whose first picture does not read
    is `DamagedMovie`.
    """
    last = step = None
    try:
        for packet in _in_time(packets):
            if last is not None and packet.time_ms > last:
                step = packet.time_ms - last if step is None else min(
                    step, packet.time_ms - last)
            last = packet.time_ms if last is None else max(last, packet.time_ms)
            clock["shown_ms"] = last + (step or 0.0)
            yield packet
    except _PASS:
        raise
    except Exception as exc:
        if last is None:
            raise movie_mod.DamagedMovie() from exc
        met.append(exc)
        clock["duration_ms"] = clock["shown_ms"]


class _Quiet(object):
    """Whether a sound track has anything in it.

    Eleven Xbox 360 movies carry two channels that were never filled. Coded
    or not, such a track is zeros: 99.8% of the bytes of the WMA packets of
    all eleven are, against 25% of the quietest track with sound in it. And
    the sound Burnout 3 gives its `STATIC` movie, the picture of a locked
    event, is 0.4 s of nothing.
    """

    def __init__(self):
        self.size = self.zeros = self.last_ms = 0

    def watch(self, packets):
        for packet in packets:
            self.size += len(packet.data)
            self.last_ms = max(self.last_ms, packet.time_ms)
            self.zeros += bytes(packet.data).count(0)
            yield packet

    def __bool__(self):
        return self.size > 0 and self.zeros >= 0.99 * self.size


def write(movie, path, title="", report=None, size=0, verify=True):
    """Write `movie` to `path`. Returns `Written`; leaves nothing on failure.

    `report(fraction)` is called as it goes and may raise to stop the write.
    """
    if not (0 < movie.video.width <= LARGEST
            and 0 < movie.video.height <= LARGEST):
        raise movie_mod.DamagedMovie() from ValueError(
            "%s x %s pictures" % (movie.video.width, movie.video.height))
    out = Written(path)
    out.notes = [movie.outcome.line()] if movie.outcome else []
    out.outcome = movie.outcome
    failed = []
    out.sources = tuple(dict.fromkeys(s.source for s in movie.sounds
                                      if s.source))
    tracks, streams, origins = [movie.video], [], []
    clock, quiet, own = {}, [], []
    for sound in movie.sounds:
        try:
            track, packets = sound.load()
        except movie_mod.MovieError as exc:
            failed.append("%s: %s" % (sound.name, exc))
            continue
        except _PASS:
            raise
        except Exception as exc:
            devlog.exception(exc, "decoding the sound of a movie")
            failed.append("%s: it does not play, because its data is damaged "
                          "or cut short." % sound.name)
            continue
        tracks.append(track)
        cut = []
        quiet.append(_Quiet())
        packets = quiet[-1].watch(_sound_in_time(packets))
        if sound.origin:
            packets = _under_the_picture(packets, clock, cut)
            origins.append((sound, cut))
        else:
            own.append(quiet[-1])
        streams.append(packets)
        out.sounds.append((sound.name, sound.language, track.codec_id))
    # A sound can have something to say once it has been read.
    out.notes += list(movie.notes) + failed
    poll = _Poll(report, size)

    def shown(packets):
        for packet in packets:
            out.last_picture = max(out.last_picture, packet.time_ms / 1000.0)
            yield packet

    made, met = [hashlib.sha256() for _ in tracks], []
    pictures = _up_to_the_damage(movie.pictures(clock), clock, met)
    try:
        with open(path, "wb") as fh:
            writer = matroska.Writer(fh, tracks, title)
            writer.write(_digests(poll.watch(shown(pictures)), made[0]),
                         *(_digests(s, made[i])
                           for i, s in enumerate(streams, 1)))
            # The header of a cut file still counts what is gone, and a
            # damaged one can count hours. Nothing is heard or seen a second
            # after the last picture and the last run of the movie's sound.
            ends = 1000.0 + max([clock.get("shown_ms", 0.0)]
                                + [q.last_ms for q in own])
            if clock.get("duration_ms", 0.0) > ends:
                clock["duration_ms"] = ends - 1000.0
            writer.close(clock.get("duration_ms", 0.0))
        out.pictures, out.picture_bytes = writer.counts[0]
        out.duration = clock.get("duration_ms", 0.0) / 1000.0
        if not out.pictures:
            raise MovieFileError("the movie holds no pictures")
        if verify:
            _read_back(path, tracks, made)
    except BaseException:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise
    if quiet and all(quiet) and out.outcome:
        out.outcome = movie_mod.Outcome(movie_mod.SILENT, (
            "The movie holds a sound track, and it is" if not origins else
            "The game gives this movie a sound of its own, and that sound is")
            + " silence from beginning to end.")
        out.notes[0] = out.outcome.line()
    for sound, cut in origins:
        out.notes.append("%s: %s%s" % (
            sound.name, sound.origin, "" if not cut else
            ". It goes on for %.0f s after the picture ends, and all of it is "
            "in that file" % cut[0]))
    if met:
        devlog.exception(met[0], "reading the pictures of a movie")
        out.notes.insert(1 if out.outcome else 0,
                         "This movie is damaged or was cut short. It plays "
                         "for %.1f s, up to there." % out.duration)
    if movie.same:
        out.notes.append("Picture data: %s." % movie.same)
    return out


def picture_seconds(path):
    """When the last picture of a file `write()` made comes on, in seconds.

    Not the file's length: a soundtrack can outlast the pictures, and a
    player that jumps past the last one has nothing new to show.
    """
    with open(path, "rb") as fh:
        got = matroska.Reader(fh)
        return max((p.time_ms for number, p in got.packets()
                    if got.tracks[number].kind == matroska.TYPE_VIDEO),
                   default=0.0) / 1000.0


def _read_back(path, tracks, made):
    """Compare the file on disk with what was handed to the writer."""
    found = [hashlib.sha256() for _ in tracks]
    with open(path, "rb") as fh:
        got = matroska.Reader(fh)
        if len(got.tracks) != len(tracks):
            raise MovieFileError("the file written holds %d tracks, not %d"
                                 % (len(got.tracks), len(tracks)))
        for number, packet in got.packets():
            for _ in _digests((packet,), found[number - 1]):
                pass
    for i, (a, b) in enumerate(zip(made, found), 1):
        if a.digest() != b.digest():
            raise MovieFileError("track %d of the file written does not read "
                                 "back as the source" % i)
