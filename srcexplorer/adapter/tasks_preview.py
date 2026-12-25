"""EXPLORE surface. Slice D's adapter half: previews, bytes, the one-line
verdict, exports.

Why this module exists at all. The inspection slice needs four things Part 1
did not expose, and every one of them is a *backend* fact that a widget must
not re-derive (BRIEF 14, 63–64):

* **the previews' payloads** — an image track's pixels and an audio track's
  playability — where ``PreviewSummary`` carries only the counts;
* **the file's bytes**, for the hex view, in windows rather than whole;
* **the one-line verdict** a landing view prints beside its chip, which is
  ``vocab.validation`` over the report the codec produced, plus the backend's
  own sentence for a file no codec claimed;
* **the three export verbs** the current Explorer offers on an opened asset --
  OBJ (one-way), PNG per texture, and the JSON document — each of which is a
  backend module function taking values (``model.export``), so the shell asks
  for the write and never composes one;
* **the exports every codec gains** (package W4, 2026-10-23): WAV from any
  ``AudioTrack``, every elementary stream a codec delimits, the bytes behind
  any address as they are, and an executable page's own JSON — see *what
  leaves as it is* below.

It follows Part 1's rules: no Qt, no widget assumptions, plain frozen values
out, and every sentence either the backend's own or ``vocab``'s. The row types
live here rather than in ``models.py`` because they belong to one slice and
adding them to the shared module would be a shared edit for a private shape;
they are frozen dataclasses of plain values like everything else.

Playback is ``winsound`` through a scratch file, which is what
``tools.audiopanel`` does and for the reason its module docstring gives:
``PlaySound`` refuses ``SND_MEMORY | SND_ASYNC`` outright, so playing from
memory would have to be synchronous and would freeze the window for the length
of the wave. The scratch file lands in the isolated ``TEMP`` (``state/temp``),
never the user's. The two *why it is unavailable* sentences are imported from
the SDK, not written again here -- from ``tools.audioplayback`` since register
row **RC-P18**, which is a Tk-free owner, so asking whether this machine can
play a wave no longer loads Tcl/Tk into the Qt product.
"""
from __future__ import annotations

import os
import re
import errno
import tempfile
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from .. import kindnames, surface
from ..words import agree, counted
from . import bootstrap, compose, leftovers, vocab
from .worker import Cancelled

bootstrap.import_sdk()

from srcsdk.core import content as content_mod  # noqa: E402
from srcsdk.core import preview as preview_mod  # noqa: E402
from srcsdk.core import decodecontrol  # noqa: E402
from srcsdk.core import devlog  # noqa: E402
from srcsdk.model import export as export_mod  # noqa: E402
from srcsdk.tools import audiotable  # noqa: E402
from srcsdk.tools import audioplayback  # noqa: E402
from srcsdk.tools import provenance as provenance_mod  # noqa: E402

#: The player's own handle on ``winsound``, from the SDK's one guarded
#: import. Asked rather than repeated for the same reason the two sentences
#: below are: a second ``try: import winsound`` here is a second answer to
#: *does this machine have a sound API*, and the two could disagree.
winsound = audioplayback.winsound

#: The wave list's column headings, in the current Explorer's order.
#:
#: **Asked, not reproduced** (register RC-P1c). The note here used to say
#: the labels were *"a widget's local, so they are reproduced here as data
#: rather than imported"*. They stopped being a widget's local in Stage 1b:
#: `tools.audiotable` owns them, imports no `tkinter`, and exists for
#: exactly this -- its own docstring names *"the Qt adapter's copy"* as the
#: second spelling it was written to retire. The *values* under them are
#: still the codec's own ``AudioTrack.columns``.
AUDIO_COLUMNS = audiotable.column_labels(include_tree=True)

#: How many bytes the hex view asks for at a time. One window is one read out
#: of the blob the open already holds — no file is touched again.
HEX_WINDOW = 4096


# ------------------------------------------------------------------ values --
@dataclass(frozen=True)
class ImageRow:
    """One ``core.preview.ImageTrack``, without its pixels."""

    index: int
    label: str
    width: int
    height: int
    viewable: bool
    note: str = ""
    #: What the list shows, where ``label`` is the name other code joins on.
    title: str = ""
    #: ``(width, height)`` of each smaller level the file stores, in order.
    levels: tuple = ()


@dataclass(frozen=True)
class VideoRow:
    """One movie. ``source`` is a file the player opens, once prepared."""

    label: str
    codec: str
    width: int
    height: int
    duration: float
    source: str = ""
    #: The sound tracks inside ``source``, in its own order, by name.
    sounds: tuple[str, ...] = ()
    note: str = ""
    #: ``core.movie.Outcome.state``: inside, paired, silent, not established.
    outcome: str = ""


@dataclass(frozen=True)
class AudioRow:
    """One ``core.preview.AudioTrack``: what the wave list draws.

    ``playable`` is the track's own answer and does not decode (map §2.12);
    ``values`` are the codec's ``columns`` in ``AUDIO_COLUMNS`` order after
    the label. ``words`` say what the sound is, ``group`` is the kind of sound
    it is listed under, and ``index`` is its place in the codec's own list,
    not in this one (``tools.soundnames``).
    """

    index: int
    label: str
    playable: bool
    values: tuple[str, ...] = ()
    offset: int | None = None
    size: int | None = None
    note: str = ""
    words: str = ""
    group: str = ""
    #: The part of ``note`` about the name. How the sound is stored and read
    #: is for *Advanced*.
    named: str = ""


@dataclass(frozen=True)
class Verdict:
    """The one line a landing view prints beside its chip.

    ``word`` is one of the twelve (or ``""`` when nobody validated anything);
    ``sentence`` is the backend's or ``vocab``'s, never the shell's.
    """

    word: str
    sentence: str
    backend: str = ""
    counts: str = ""


@dataclass(frozen=True)
class Playback:
    """What happened when *Play* was pressed. ``ok`` false carries a sentence
    the surface prints in place — never a modal (UXRN D9)."""

    ok: bool
    sentence: str = ""
    label: str = ""
    summary: str = ""


@dataclass(frozen=True)
class Digests:
    """``tools.provenance.digests`` — an explicit action, never a side effect
    of opening anything (map §4.2)."""

    path: str
    size: int
    sha256: str
    md5: str
    crc32: str
    seconds: float = 0.0


@dataclass(frozen=True)
class ExportResult:
    """What a write produced, for the inline success line (BRIEF 83).

    ``note`` is the adapter's sentence about what the write left out (a wave
    that does not decode, a stream with no bytes), or ``""``; the page prints
    it after the count rather than composing one of its own.
    """

    kind: str
    files: tuple[str, ...] = field(default_factory=tuple)
    outdir: str = ""
    note: str = ""


@dataclass(frozen=True)
class ExportState:
    """Whether one export verb can run on this file, and why not.

    Asked of the adapter so that the page's enablement and the write agree:
    the write raises the same sentence ``reason`` carries when it is off.
    """

    ok: bool
    reason: str = ""
    #: Whether the verb **can apply** to this file at all: ``False`` when the
    #: file holds none of what the verb writes (no sound, no stream), ``True``
    #: when it does and something else stops the write (a wave the decoders
    #: cannot read, a stream the codec lists and cannot delimit). The page
    #: draws no button for a verb that cannot apply and keeps a disabled one,
    #: with its reason, for a verb that is blocked (redesign preview,
    #: 2026-10-24: "greyed out buttons should just not show up when the asset
    #: doesn't have anything exportable with those").
    applies: bool = True


# ------------------------------------------------------------- the verdict --
def verdict(asset) -> Verdict:
    """The validation verdict as one word and one sentence.

    ``vocab.validation`` owns the mapping (ERROR → invalid, WARN → warning, a
    clean report → ready); a file **no codec claimed** has no report at all,
    and its sentence is the diagnosis layer's own — ``_no_reader_text`` — so
    the landing view cannot say something the Validation surface does not.
    """
    report = getattr(asset, "report", None)
    if report is None:
        from . import tasks_inspect                            # noqa: PLC0415
        note = compose.damage(asset) if getattr(asset, "notes", None) else None
        if note is not None:
            return Verdict(vocab.diagnosis(note).user, note.what, "no report")
        sentence = tasks_inspect.no_reader_text(asset)
        return Verdict("", sentence or "", "no report")
    from .compose import is_shipped                            # noqa: PLC0415
    word = vocab.validation(report, is_shipped(asset))
    counts = " · ".join((counted(len(report.errors()), "error"),
                         counted(len(report.warnings()), "warning"),
                         counted(len(report.infos()), "note")))
    return Verdict(word.user or "", word.sentence, word.backend, counts)


def absence_text(asset, about: str) -> str:
    """*No preview — here is why*, in the backend's words.

    The same composition the current Explorer uses for an empty preview pane
    (``explorer_gui.py:4473``): the note whose subject starts with *about*,
    then the audio-lives-in-the-video-tab sentence, then the
    identified-and-no-codec-reads-it sentence. ``""`` when none applies, which
    is the ordinary case and leaves the surface's own wording alone.
    """
    from . import tasks_inspect                                # noqa: PLC0415
    return (tasks_inspect.first_note_text(asset, about)
            or tasks_inspect.audio_lives_in_the_video_tab(asset)
            or tasks_inspect.no_reader_text(asset))


# ------------------------------------------------------------------ bytes ---
def byte_size(asset) -> int:
    """How long the file is, first byte to last.

    Not how much of it the open read: ``openable.read`` stops at 64 MiB for a
    codec that does not ask for more, and until 2026-12-23 the byte view
    stopped there with it, on 334 files of the corpus."""
    return max(len(getattr(asset, "blob", b"") or b""),
               int(getattr(asset, "source_size", 0) or 0))


def read_bytes(asset, offset: int, length: int = HEX_WINDOW) -> bytes:
    """One window of the file. Clamped, never raising: a hex view asking past
    the end is an ordinary scroll, not an error. Past what the open read, the
    bytes come from the source."""
    blob = getattr(asset, "blob", b"") or b""
    total = byte_size(asset)
    start = max(0, min(int(offset), total))
    length = max(0, min(int(length), total - start))
    if start + length <= len(blob):
        return blob[start:start + length]
    return _range_of(str(getattr(asset, "path", "") or ""), start, length)


def _range_of(locator: str, offset: int, length: int) -> bytes:
    from srcsdk.core import openable                           # noqa: PLC0415
    try:
        return openable.read_range(locator, offset, length)[0]
    except (OSError, ValueError):
        return b""


@dataclass(frozen=True)
class ByteSource:
    """A file's bytes by address, for a page that holds no ``OpenAsset``: an
    executable is identified by its hash and never read whole."""

    locator: str
    size: int

    def read(self, offset: int, length: int = HEX_WINDOW) -> bytes:
        return _range_of(self.locator, offset, length)


def byte_source(locator: str) -> ByteSource:
    from srcsdk.core import openable                           # noqa: PLC0415
    try:
        return ByteSource(locator, openable.read_range(locator, 0, 0)[1])
    except (OSError, ValueError):
        return ByteSource(locator, 0)


# ---------------------------------------------------------------- previews --
def borrowed_from(asset) -> str:
    """Where a model's pictures are that its own file does not hold."""
    from ..words import listed                                 # noqa: PLC0415
    files = list(dict.fromkeys(track.note.removeprefix("In ").rstrip(".")
                               for track in getattr(asset, "borrowed", ())))
    return "The pictures this model wears. They are in %s." % listed(files) \
        if files else ""


def image_rows(asset) -> tuple[ImageRow, ...]:
    """Every ``IMAGE`` preview track, in the codec's order."""
    tracks = compose.pictures(asset)
    return tuple(ImageRow(i, t.label, int(t.width or 0), int(t.height or 0),
                          bool(t.viewable), t.note or "",
                          compose.picture_name(t),
                          tuple((int(level.width), int(level.height))
                                for level in getattr(t, "levels", ()) or ()))
                 for i, t in enumerate(tracks))


#: What a codec adds to the name of a movie: its number in the file, or the
#: compression, which the caption has beside it.
_BESIDE = re.compile(r" \(video\.\w+\)$| — \S+ video$")


def _codec_said(codec: str) -> str:
    """*Xbox XMV region (codec not declared)* is a movie of the Xbox."""
    return "Xbox movie (XMV)" if codec.startswith("Xbox XMV region") \
        else codec.removesuffix(" (Annex B)")


def video_rows(asset) -> tuple[VideoRow, ...]:
    """What the file says about its movie. Preparing one belongs on the worker."""
    tracks = (getattr(asset, "previews", {}) or {}).get(preview_mod.VIDEO) or []
    return tuple(VideoRow(_BESIDE.sub("", t.label),
                          _codec_said(t.codec), int(t.width), int(t.height),
                          float(t.duration),
                          note="Preparing this movie…") for t in tracks)


#: Prepared movies kept for this session: going back to one, or exporting it,
#: does not decode its soundtrack again. The oldest goes first.
MOVIES_KEPT = 4
_MOVIES: dict[tuple, tuple] = {}
_MOVIE_FILES: set[str] = set()
_MOVIE_LOCK = threading.Lock()


def _clear_video_cache(keep: tuple[str, ...] = ()) -> None:
    for path in tuple(_MOVIE_FILES):
        if path in keep:
            continue
        try:
            os.unlink(path)
        except OSError:
            pass  # The player can still hold it; it goes at the next chance,
        else:     # with the run's own folder at the latest (``leftovers``).
            _MOVIE_FILES.discard(path)


def _movie_key(asset) -> tuple:
    """The file, its content, and the FFmpeg its sound may need."""
    from srcsdk.core import ffmpeg, locator                    # noqa: PLC0415
    loc = locator.parse(str(asset.path))
    stat = os.stat(loc.host)
    return loc.identity_key(), stat.st_size, stat.st_mtime_ns, ffmpeg.locate().path


def _stamps(sources) -> tuple:
    """What would change if a movie's sound file were replaced."""
    from srcsdk.core import locator                            # noqa: PLC0415
    out = []
    for source in sources:
        try:
            stat = os.stat(locator.parse(source).host)
        except (OSError, ValueError):
            out.append(None)
        else:
            out.append((stat.st_size, stat.st_mtime_ns))
    return tuple(out)


def _wanted(surface) -> Callable[[], bool]:
    """Whether anybody still waits for the task behind ``surface``."""
    return lambda: not getattr(surface, "cancelled", False)


def _prepared_movie(asset, surface=None):
    """``(path, Written)`` of the movie in this session's own folder.

    One movie at a time. Both the wait for the one before and the decoding
    stop when the task is cancelled, so a page that was closed never holds
    up the next.
    """
    wanted = _wanted(surface)
    while not _MOVIE_LOCK.acquire(timeout=0.1):
        if not wanted():
            surface.raise_if_cancelled()
    try:
        with decodecontrol.cancellable(wanted):
            return _write_movie(asset, surface)
    except decodecontrol.DecodeCancelled:
        surface.raise_if_cancelled()
        raise
    finally:
        _MOVIE_LOCK.release()


def _write_movie(asset, surface):
    from srcsdk.tools import moviefile                         # noqa: PLC0415
    key = _movie_key(asset)
    kept = _MOVIES.get(key)
    if kept and os.path.isfile(kept[0]) \
            and kept[2] == _stamps(kept[1].sources):
        return kept[:2]

    def report(fraction):
        if surface is not None:
            surface.raise_if_cancelled()
            surface.report("Preparing the movie", fraction)

    report(0.0)
    with tempfile.NamedTemporaryFile(prefix="src-video-",
                                     dir=leftovers.room(),
                                     suffix=moviefile.EXTENSION,
                                     delete=False) as out:
        path = out.name
    _MOVIE_FILES.add(path)
    read, close = moviefile.reader(asset)
    try:
        made = moviefile.write(
            moviefile.movie_of(asset, read), path,
            title=as_is_name(str(asset.path)), report=report,
            size=byte_size(asset))
    except BaseException:
        _clear_video_cache(tuple(kept[0] for kept in _MOVIES.values()))
        raise
    finally:
        close()
    _MOVIES.pop(key, None)
    _MOVIES[key] = (path, made, _stamps(made.sources))
    while len(_MOVIES) > MOVIES_KEPT:
        del _MOVIES[next(iter(_MOVIES))]
    _clear_video_cache(tuple(kept[0] for kept in _MOVIES.values()))
    return path, made


def prepare_video_rows(asset, surface=None) -> tuple[VideoRow, ...]:
    """The rows of ``video_rows`` with a file to play. Run on a worker.

    The file is the one *Export movie as MKV…* writes: the pictures as the
    disc has them, timed, with every sound track of the movie inside. No
    movie on these discs is handed to the player as it is. Measured
    2026-12-23 with Qt Multimedia: a PS2 or PSP movie plays without its
    sound, an Xbox movie stops for good at the first seek, and a DS movie
    does not open.
    """
    from dataclasses import replace                            # noqa: PLC0415
    rows = video_rows(asset)
    if not rows:
        return rows
    try:
        path, made = _prepared_movie(asset, surface)
    except Cancelled:
        raise
    except Exception as exc:                                   # noqa: BLE001
        why = movie_fault(asset, exc)
        return tuple(replace(row, note="This movie cannot be played: %s" % why)
                     for row in rows)
    return tuple(replace(row, source=path, note="\n".join(
        _told(made.notes) + _short_of(row.duration, made.last_picture)),
                         outcome=made.outcome.state if made.outcome else "",
                         sounds=tuple(name for name, _l, _c in made.sounds))
                 for row in rows)


def _short_of(stated: float, last: float) -> list[str]:
    """A cut file says how long it was, and its pictures say how long it is."""
    if not stated or stated - last <= max(1.0, stated * 0.05):
        return []
    return ["The file says it lasts %.1f s, and its last picture comes at "
            "%.1f s." % (stated, last)]


def movie_fault(asset, exc) -> str:
    """Why a movie cannot be played or exported, for a person.

    The one door between what a reader met in a file and the window. A
    ``MovieError`` was written for a person. Anything else speaks of indexes
    and offsets, so it goes to the log and the file is called what it is.
    """
    from srcsdk.core import movie as movie_mod                 # noqa: PLC0415
    devlog.exception(exc, "preparing the movie %s" % as_is_name(
        str(getattr(asset, "path", ""))))
    if isinstance(exc, movie_mod.MovieError):
        return _sentence(exc)
    if isinstance(exc, MemoryError):
        return "there is not enough memory for it."
    if isinstance(exc, OSError):
        return ("there is no room left on the disk."
                if exc.errno == errno.ENOSPC else
                "a file it needs could not be read.")
    return _sentence(movie_mod.DamagedMovie())


def sound_fault(track) -> str:
    """Why a track gave no sound: what its decoder met, in plain words.

    The ``note`` of a row that cannot be played says why. The note of one that
    can says how it is decoded, which is no reason (until 2026-12-23 it was
    given as one). The error itself is in the log (``core.preview``).
    """
    from srcsdk.core import decoders                           # noqa: PLC0415
    if not track.playable and track.note:
        return kindnames.remark(track.note)
    exc = getattr(track, "failure", None)
    if exc is None:
        return vocab.sentence("asset", "NOT_DECODED")
    return decoders.in_plain_words(exc)


def _sentence(exc) -> str:
    text = str(exc).strip() or type(exc).__name__
    return text if text.endswith((".", "?", "!")) else text + "."


def image_pixels(asset, index: int, level: int = 0) -> tuple[int, int, bytes]:
    """``(width, height, rgba)`` for one image track — RGBA8888, row-major.
    ``level`` 1 and up are the smaller ones the file stores.

    Handed out as plain bytes so the shell can build a ``QImage`` without the
    adapter knowing what a QImage is.
    """
    tracks = compose.pictures(asset)
    if not 0 <= index < len(tracks):
        return (0, 0, b"")
    track = tracks[index]
    if not track.viewable:
        return (0, 0, b"")
    if level:
        track = track.levels[level - 1]
    # A picture is decoded here, on first use, and a damaged one fails here.
    rgba = track.rgba
    return (int(track.width), int(track.height), bytes(rgba)) if rgba \
        else (0, 0, b"")


def _sound_names(asset):
    """``tools.soundnames.Listing`` of the open file, made once: the page, the
    export, and the line above the list ask for the same one."""
    from srcsdk.tools import soundnames                        # noqa: PLC0415
    kept = getattr(asset, "_sound_listing", None)
    if kept is None:
        kept = soundnames.listing(asset)
        try:
            asset._sound_listing = kept
        except AttributeError:
            pass                    # a test's stand-in with fixed slots
    return kept


#: *as CRaceCarSound::UpdateSurface*: where a program's own symbol names it.
_CODE_NAME = re.compile(r" (?:as )?\(?\w+::\w+\)?")
#: *The Burnout 1 PS2 prototype of 2001-09-12 has it as sfxOvertake.* Which
#: early build a name was read from is for *Advanced*.
_WITNESS = re.compile(r" ?The Burnout [^.]*? prototype of [\d-]+ has it[^.]*\.")


#: *The game's own list has it: Globalus.bin, song 0, by default.xbe.*
_LISTED_IN = re.compile(
    r"The game's own list has it: ([^,]+\.\w+), [^:]*?\.(?= |$)")


def _told(notes) -> list[str]:
    """A movie's notes for a person who watches it. How the picture's bytes
    are packed is for the surface that writes them."""
    return [kindnames.remark(note) for note in notes if surface.authoring()
            or not note.startswith("Picture data:")]


def audio_rows(asset) -> tuple[AudioRow, ...]:
    """Every ``AUDIO`` preview track, by its name and in the order a person
    looks for it. Nothing is decoded here: ``playable`` is the track's own
    answer, which is why a 176 MB music bank still lists instantly (map
    §2.12)."""
    from srcsdk.tools import soundnames                        # noqa: PLC0415
    tracks = getattr(asset, "audio", ()) or ()
    out = []
    for row in _sound_names(asset).rows:
        t = tracks[row.index]
        values = tuple(str(c) for c in t.columns)
        if not surface.authoring():
            # *7808 free* is the room a replacement has, which is a question
            # of the surface that replaces.
            values = tuple("" if v.endswith(" free") else v for v in values)
        named = _LISTED_IN.sub(
            r"The title is from the game's own list, in \1.",
            _CODE_NAME.sub("", _WITNESS.sub(
                "", soundnames.about_the_name(row, t)))).strip()
        out.append(AudioRow(row.index, row.label, bool(t.playable), values,
                            t.offset, t.size, row.note, row.words, row.group,
                            named))
    return tuple(out)


def audio_about(asset) -> str:
    """What this sound file is, in plain words, or ``""``."""
    return _sound_names(asset).about


def scene_of(asset):
    """The untextured ``model.mesh.Scene`` phase 1 produced, or ``None``.

    Handed straight through: the scene view is duck-typed on ``meshes`` and
    never imports ``srcsdk`` (BRIEF 63), and copying 6,677 vertices into a
    parallel shape would cost more than it explains.
    """
    return getattr(asset, "scene", None)


# ------------------------------------------------------------ facet order ---
#
# **The door for what to show first** (register RC-C18b). ``core.content``
# holds the answer to *which of the things in this file does a person want
# first* -- ``DEFAULT_ORDER``, and ``default_tab`` over it -- and two
# documents were asking it by importing ``srcsdk.core.content`` inside
# ``app/`` (`27ec098`, RC-C18). Rule 3 says ``app/`` reaches the SDK through
# the adapter and nothing else; ``app/__init__.py:13`` said it already did,
# and nothing tested it. The two questions they ask are here, so the answer
# still has exactly one owner and the layer has one crossing.


def facet_order() -> tuple[str, ...]:
    """The facets ``core.content.DEFAULT_ORDER`` ranks, in its order.

    The table's own argument is *never default to a component when the whole
    thing is available*, which is why a car leads with its model and a wave
    bank with its waves. A shell with no tabs stacks its blocks by the same
    ranking rather than by one of its own.
    """
    return tuple(facet for facet, _tab in content_mod.DEFAULT_ORDER)


def leading_facet(content) -> str:
    """The facet the backend would open this content on, or ``""``.

    ``content.default_tab`` is asked and its answer mapped back onto the facet
    that produced it, because a one-page shell acts on facets where the Tk
    Explorer acts on tabs. Asked, never re-derived: a second ranking in the
    shell would be a second answer to *what is this file, mostly?*
    """
    if content is None:
        return ""
    tab = content_mod.default_tab(content)
    for facet, named in content_mod.DEFAULT_ORDER:
        if named == tab and content.has(facet):
            return facet
    return ""


# --------------------------------------------------------------- playback ---
def decode_audio(asset, index, should_play=None):
    """Prepare a seekable WAV on a worker; never opens an audio device.

    Cancellation reaches the decoder's existing bounded polling points and
    is checked again by the GUI controller before native playback starts.
    """
    if should_play is not None and not should_play():
        return None
    track = asset.audio[index]
    try:
        with decodecontrol.cancellable(should_play):
            decode = getattr(track, "decode_waveform", None)
            wave = decode(cache=False) if callable(decode) else track.waveform
            if wave is None:
                raise ValueError(sound_fault(track))
            wav = wave.to_wav()
    except decodecontrol.DecodeCancelled:
        return None
    summary = wave.summary()
    if getattr(wave, "incomplete", ""):
        summary += "; the rest is damaged"
    elif getattr(track, "cut", ""):
        summary += "; the end is missing"
    return wav, track.label, summary, float(wave.duration)


_SCRATCH: list[str] = []
_PLAYBACK_LOCK = threading.RLock()


def playback_available() -> bool:
    """Whether built-in playback works on this machine — the SDK's answer.

    **Register RC-P18 placed this.** Both names were declared only in
    ``tools.audiopanel``, which imports ``tkinter``, so these two functions
    imported the panel at call time under a ``RC-P1b: Stage 9`` mark: the
    import cost nothing and the *call* loaded Tcl/Tk — which
    ``app/documents/assetpreview.py:414`` makes the first time it draws a
    waveform. ``tools.audioplayback`` is the Tk-free owner now, imported at
    module level like every other SDK door this module uses.
    """
    return bool(audioplayback.playback_available())


def playback_limitation() -> str:
    """Why built-in playback is unavailable, in a sentence, or ``""``.
    ``tools.audioplayback``'s own words — a first-class value there, and
    imported rather than paraphrased (UXRN D22)."""
    return audioplayback.playback_limitation()


def play(asset, index: int, loop: bool = False, *,
         should_play: Callable[[], bool] | None = None) -> Playback:
    """Play one wave, asynchronously, through a scratch file.

    Pressing *Play* **is** the user asking for the samples, so a deferred
    track decodes here however long it takes — the same reasoning
    ``AudioPanel.play`` states. A track that cannot decode returns its own
    note instead; a system with no ``winsound`` returns the limitation
    sentence. Nothing raises at the caller.
    """
    tracks = getattr(asset, "audio", ()) or ()
    if not 0 <= index < len(tracks):
        return Playback(False, "That wave is not in this file any more.")
    track = tracks[index]
    if not playback_available():
        return Playback(False, playback_limitation(), track.label)
    if should_play is not None and not should_play():
        return Playback(False, "Playback canceled.", track.label)
    try:
        with decodecontrol.cancellable(should_play):
            wave = track.waveform
            encoded = wave.to_wav() if wave is not None else b""
    except decodecontrol.DecodeCancelled:
        return Playback(False, "Playback canceled.", track.label)
    if wave is None:
        return Playback(False, sound_fault(track), track.label)
    if should_play is not None and not should_play():
        return Playback(False, "Playback canceled.", track.label)
    try:
        fd, path = tempfile.mkstemp(prefix="src-sound-", suffix=".wav",
                                    dir=leftovers.room())
        with os.fdopen(fd, "wb") as fh:
            fh.write(encoded)
    except OSError as exc:                                     # pragma: no cover
        return Playback(False, "This wave decoded, but a scratch file could "
                               "not be written to play it from (%s). Export "
                               "WAV still works." % exc, track.label)
    flags = winsound.SND_FILENAME | winsound.SND_ASYNC
    if loop:
        flags |= winsound.SND_LOOP
    # Decode and WAV encoding stay outside this short critical section.
    # Stop invalidates its request before taking the same lock, so a decode
    # that finishes late can never restart sound after Stop returned.
    with _PLAYBACK_LOCK:
        if should_play is not None and not should_play():
            try:
                os.unlink(path)
            except OSError:
                pass
            return Playback(False, "Playback canceled.", track.label)
        stop()
        _SCRATCH.append(path)
        try:
            winsound.PlaySound(path, flags)
        except Exception as exc:                               # noqa: BLE001
            stop()
            return Playback(False, "The system sound device would not play this "
                                   "wave (%s). The decode itself is fine." % exc,
                            track.label)
    return Playback(True, "", track.label, wave.summary())


def stop() -> None:
    """Stop whatever is playing and discard the scratch file."""
    with _PLAYBACK_LOCK:
        _stop_locked()


def _stop_locked() -> None:
    """Purge and scratch cleanup while dispatch is excluded."""
    if winsound is not None and playback_available():
        try:
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:                                      # noqa: BLE001
            pass
    while _SCRATCH:
        path = _SCRATCH.pop()
        try:
            os.unlink(path)
        except OSError:
            # Windows can hold the handle for a moment after PURGE; one file
            # left in the isolated TEMP is better than raising at a Stop.
            pass


# ---------------------------------------------------------------- exports ---
NOTHING_SHOWN = ("Everything in this view is switched off or hidden, so there "
                 "is nothing to export. Show something, and try again.")


def export_mesh(asset, outdir: str, paint: str | None = None,
                called: str = "", left=None, sidecars: bool = False,
                content=None, surface=None) -> ExportResult:
    """*Export mesh (one-way)…* — ``model.export.write_bundle``.

    OBJ plus the ``.mtl`` the materials name and a ``.png`` per texture. The
    pictures are the view's (:func:`tasks_scene.appearance_for`), so a car
    keeps the glass and the underside that the game stores for all cars in
    one shared file. One-way by construction: this file cannot be read back
    into the game, which is why the label says so.

    ``paint`` names one of :func:`tasks_scene.paints`, the default when None,
    and the model is written wearing it. A surface the file draws in a color
    of its own (glass, a lamp lens, a painted panel) gets a material that
    says so (:func:`drawn_scene`). It holds what the ``.glb`` of the same view
    shows (:class:`tasks_inview.InView`, which reads ``left``): ``sidecars``
    is the whole track, and a layer that is switched off is not in the file.
    """
    from . import tasks_gltf, tasks_inview, tasks_scene        # noqa: PLC0415
    ready = tasks_gltf.state(asset, sidecars)
    if not ready.ok:
        raise ValueError(ready.reason)
    held = tasks_inview.read(asset, content, sidecars, surface, paint)
    scene, choice = held.scene, held.paint
    if not tasks_gltf._drawable(scene):
        raise ValueError(tasks_gltf.NO_WORLD_GEOMETRY if sidecars
                         else tasks_gltf.NO_OWN_GEOMETRY)
    view = tasks_inview.InView(held.data, left)
    if not view.shown:
        raise ValueError(NOTHING_SHOWN)
    ground, below = tasks_inview.sky_ground(
        scene, view, {row.name: row for row in held.materials}, held.rasters)
    scene, laid = tasks_inview.laid_out(scene, view)
    if export_mod.material_names(scene):
        scene, textures = worn_pictures(scene, held.materials, held.rasters,
                                        ground, below)
    else:
        textures = {track.material or track.label: track for track in reversed(
            tasks_scene.embedded_tracks(asset)) if track.viewable}
    scene, textures, colours = drawn_scene(
        scene, textures, choice.tint if choice is not None else None,
        view.shown, ground)
    stem, ext = os.path.splitext(as_is_name(asset.path))
    if called:
        stem = called
    elif choice is not None and not choice.default:
        stem = "%s (%s)" % (stem, choice.name)
    files = export_mod.write_bundle(
        scene, outdir, stem + ext, textures, colours,
        {name for name, track in textures.items()
         if track is not None and min(track.rgba[3::4], default=255) < 255},
        tasks_gltf._step(surface))
    return ExportResult("mesh", tuple(files), outdir,
                        " ".join(view.said(hides=False)
                                 + tasks_inview.stilled(ground, laid)))


def worn_pictures(scene, rows, rasters: dict, ground=frozenset(),
                  below=None) -> tuple:
    """``(scene, {material: ImageTrack})`` as the view draws them.

    A vehicle's own sheet is drawn at twice the color it stores, and its alpha
    is its gloss (``MaterialRow.doubled`` and ``alpha_is_coverage``). A reader
    of an OBJ knows neither rule, so both are worked into the picture: what
    the view draws solid is written solid, and only a picture with holes keeps
    its alpha. One sheet can be both, on a panel and on a grille; the meshes
    with holes then wear a material of their own. So do those whose picture
    adds light or takes it away, such as a glow and a stain on the road.
    ``ground`` and ``below`` are :func:`tasks_inview.sky_ground`'s: a wet road
    or a sea is solid, over the color of the sky behind it.
    """
    from collections import Counter                            # noqa: PLC0415
    from copy import copy                                      # noqa: PLC0415
    from . import tasks_gltf, tasks_scene                      # noqa: PLC0415
    rows = {row.name: row for row in rows if row.name in rasters}
    undeclared = {name: tasks_gltf._undeclared(Counter(rasters[name][2][3::4]))
                  for name in rows}

    def holed(mesh, name) -> bool:
        row = rows[name]
        # A pane that is half clear all over is cut out by its test as well.
        mode, cutoff = tasks_scene.draw_alpha(mesh, row)
        return (row.alpha_is_coverage and undeclared[name] != "OPAQUE" and (
            cutoff is not None or
            (mode or undeclared[name]) in ("MASK", "BLEND")))
    solid = {name for mesh in scene.meshes for name in mesh.materials or ()
             if name in rows and not holed(mesh, name)}
    out, meshes = {}, []
    for mesh in scene.meshes:
        names = []
        for name in mesh.materials or ():
            row, holes = rows.get(name), False
            state = getattr(mesh, "draw_state", None)
            equation = getattr(state, "equation", "")
            if row is not None and equation in ("add", "subtract"):
                new = "%s %s" % (name, "glow" if equation == "add" else "shade")
                if new not in out:
                    width, height, rgba = rasters[name]
                    out[new] = preview_mod.ImageTrack(
                        new, width, height, tasks_gltf.glowing(
                            rgba, equation, state.reads_texture_alpha))
                name = new
            elif row is not None:
                holes = holed(mesh, name) and name not in ground
                new = name + " cut out" if holes and name in solid else name
                if name in ground and new not in out:
                    width, height, rgba = rasters[name]
                    out[new] = preview_mod.ImageTrack(
                        new, width, height, _over(rgba, below))
                if new not in out:
                    track = _multiplied(
                        preview_mod.ImageTrack(name, *rasters[name]), new,
                        (2.0 if row.doubled else 1.0,) * 3)
                    if not holes:
                        pixels = bytearray(track.rgba)
                        pixels[3::4] = b"\xff" * len(pixels[3::4])
                        track = preview_mod.ImageTrack(
                            new, track.width, track.height, bytes(pixels))
                    out[new] = track
                name = new
            names.append(name)
        if names != list(mesh.materials or ()):
            mesh = copy(mesh)
            mesh.materials = names
        meshes.append(mesh)
    scene = copy(scene)
    scene.meshes = meshes
    return scene, out


def _over(rgba, below) -> bytes:
    """The texels solid, over one color of 0 to 1."""
    out = bytearray(b"\xff" * len(rgba))
    for i in range(0, len(rgba), 4):
        share = rgba[i + 3] / 255.0
        for k in range(3):
            out[i + k] = int(rgba[i + k] * share
                             + below[k] * 255.0 * (1.0 - share) + 0.5)
    return bytes(out)


def drawn_scene(scene, textures: dict, tint=None, shown=None,
                ground=frozenset()):
    """``(scene, textures, colours)`` with a material of its own for every
    surface the file draws differently from its texture.

    An OBJ states a surface by its material alone, and a Burnout car says the
    rest per placement: its glass names the body's texture and is drawn
    without it, or wears a picture at 40 % of its strength, and its painted
    panels take a color the chassis beside them does not. The reading is the
    view's (``tasks_scene.PartRow``). ``colours`` is ``{material: (r, g, b,
    a)}`` for the ones with no texture or not opaque; a texture that is
    multiplied by a color is written multiplied, and one that was not found
    is ``None``. With ``shown`` only those placements are in it. What wears
    nothing but ``ground`` is solid: the sky behind it is in its picture.
    """
    from copy import copy                                      # noqa: PLC0415
    from . import tasks_scene                                  # noqa: PLC0415
    from srcsdk.model import mesh as mesh_mod                  # noqa: PLC0415
    out = mesh_mod.Scene(scene.name)
    out.material_alpha = dict(getattr(scene, "material_alpha", None) or {})
    for name in ("material_wrap", "environment", "lineup"):
        if hasattr(scene, name):
            setattr(out, name, getattr(scene, name))
    out.meshes = list(scene.meshes)
    textures, colours, made = dict(textures), {}, {}
    for at, (index, transform, label) in enumerate(scene.placements()):
        if shown is not None and at not in shown:
            continue
        state = scene.mesh_extras_for(at) or {}
        stated, textured, opacity = tasks_scene._render_state(state)
        opacity *= tasks_scene._stated_opacity(scene.meshes[index])
        if ground and ground.issuperset(scene.meshes[index].materials or (0,)):
            opacity = 1.0
        if tint is not None and state.get(mesh_mod.PAINTED):
            stated = tuple(tint)
        elif stated is None and not textured:
            stated = tasks_scene.MaterialRow("").rgb       # the view's neutral
        rgba = tuple(max(0.0, min(1.0, c)) for c in stated or (1.0,) * 3)
        rgba += (opacity,)
        if textured and all(c >= 0.999 for c in rgba):
            out.place(index, transform, label, scene.extras_for(at), state)
            continue
        key = (index, textured, rgba)
        if key not in made:
            mesh = copy(scene.meshes[index])
            names = []
            word = ("painted" if state.get(mesh_mod.PAINTED) else
                    "glass" if rgba[3] < 0.999 else "plain")
            for name in mesh.materials or [""]:
                new = name if name == word else "%s %s" % (name or "surface",
                                                           word)
                while colours.get(new, rgba) != rgba:
                    new += " 2"
                colours[new] = rgba
                track = textures.get(name) if textured else None
                if textured and name and new not in textures:
                    textures[new] = track and _multiplied(track, new, rgba)
                names.append(new)
            if not mesh.materials:
                mesh.triangles = [t._replace(material=0)
                                  for t in mesh.triangles]
            mesh.materials = names
            made[key] = out.add_mesh(mesh)
        out.place(made[key], transform, label, scene.extras_for(at), state)
    kept = sorted({index for index, _m, _label in out.instances})
    new = {old: at for at, old in enumerate(kept)}
    out.meshes = [out.meshes[k] for k in kept]
    out.instances = [(new[k], m, label) for k, m, label in out.instances]
    live = set(export_mod.material_names(out))
    colours = {name: ((1.0, 1.0, 1.0) + rgba[3:] if textures.get(name)
                      else rgba)
               for name, rgba in colours.items() if name in live}
    return (out, {n: t for n, t in textures.items() if n in live}
            if live else textures, colours)


def _multiplied(track, label: str, rgba):
    """``track`` with a color worked into its texels; the opacity stays out."""
    pixels = bytearray(track.rgba)
    for k in range(3):
        if abs(rgba[k] - 1.0) > 0.001:
            pixels[k::4] = bytes(pixels[k::4]).translate(bytes(
                min(255, int(i * rgba[k] + 0.5)) for i in range(256)))
    return preview_mod.ImageTrack(label, track.width, track.height,
                                  bytes(pixels))


def export_textures(asset, outdir: str, levels: bool = True,
                    tracks=None) -> ExportResult:
    """*Export textures…* — a PNG of every viewable image track, and with
    ``levels`` of every smaller copy the file stores with it
    (``model.export.write_png``, the SDK's own encoder). ``tracks`` in the
    place of the file's own are a whole track's (``tasks_track_scene
    .pictures``).

    The copies go in a ``mipmaps`` folder. Two rasters under one name are two
    files, the second one numbered, so neither replaces the other.
    """
    if tracks is None:
        tracks = compose.pictures(asset)
    written, taken = [], set()
    failed = []
    for track in tracks:
        # Decoded on first use, so asking for the pixels is what tells.
        if not getattr(track, "viewable", False) or not track.rgba:
            failed.append("%s: %s" % (track.label, track.note or "no pixels"))
            continue
        name = base = export_mod.safe_name(
            compose.picture_name(track) or "image")
        number = 1
        while name.casefold() in taken:
            number += 1
            name = "%s (%d)" % (base, number)
        taken.add(name.casefold())
        written.append(export_mod.write_png(track, outdir, name))
        for level in (getattr(track, "levels", ()) or ()) if levels else ():
            if not level.rgba:
                continue
            size = "%s %dx%d" % (name, level.width, level.height)
            written.append(export_mod.write_png(
                preview_mod.ImageTrack(size, level.width, level.height,
                                       level.rgba),
                os.path.join(outdir, "mipmaps"), size))
    if not written:
        raise ValueError(failed[0] if failed else
                         "this file holds no viewable image to export")
    return ExportResult("textures", tuple(written), outdir,
                        "Left out: %s%s" % ("; ".join(failed[:3]),
                                            "; and %d more" % (len(failed) - 3)
                                            if failed[3:] else "")
                        if failed else "")


def _not_the_source(locator: str, path: str) -> None:
    """Refuse a file name that is the opened file, or the game or container
    it is in: what is exported goes beside the game and never into it."""
    from srcsdk.core import atomicwrite                        # noqa: PLC0415
    host = str(locator or "").partition("!")[0]
    if host and atomicwrite.destination_refusal(host, path):
        raise ValueError("%s is the file that is open. Nothing was saved: "
                         "choose another name or another folder."
                         % os.path.basename(path))


def export_json(asset, path: str) -> ExportResult:
    """*Export JSON…* — the Explorer's own document
    (``tasks_inspect.export_json``), so the two cannot drift."""
    from . import tasks_inspect                                # noqa: PLC0415
    _not_the_source(getattr(asset, "path", ""), path)
    return ExportResult("json", (tasks_inspect.export_json(asset, path),),
                        os.path.dirname(path))


def export_executable_json(session, locator: str, path: str) -> ExportResult:
    """*Export JSON…* on an executable page — the page's own facts as a file.

    The executable route holds no ``OpenAsset`` (phase 1 identifies by hash
    and parses nothing), so ``export_json`` had nothing to read and the
    button raised ``AttributeError`` on all 1,842 ELF, XBE, XEX and DOL files
    of the census. The document is ``tasks_inspect.executable_export_dict``:
    the same rows the page's *Fields* section and Research draw. When phase 2
    has not landed yet, the executable is read here, on the worker that runs
    the write, exactly as phase 2 would read it.
    """
    from . import tasks_inspect                                # noqa: PLC0415
    _not_the_source(locator, path)
    x = session.executable(locator) if session is not None else None
    if x is None:
        from srcsdk.core import session as core_session        # noqa: PLC0415
        x = core_session.OpenExecutable(locator)
    return ExportResult("json", (tasks_inspect.export_json(x, path),),
                        os.path.dirname(path))


# ------------------------------------------------- what leaves as it is ----
#
# **Four exports every codec gains without being edited** (format census
# 2026-10-23, package W4). The census found no audio export, no video export
# and no way to take one member out of a container, over about 5,000 audio
# files, 3,900 movies and every ``.TXD`` and ``STATIC.DAT`` member. Each verb
# below is written over a value the SDK already hands every codec's output
# through -- ``core.preview.AudioTrack``, ``core.videostream.Stream``, and a
# ``core.locator`` address -- so a codec another package adds is exportable
# the day it produces one of those, and nothing here names a format.

#: How much a byte copy moves per read. A member of a 4 GB image is a range
#: of it, and a 258 MB movie is the largest file in the corpus; neither is
#: ever resident whole.
COPY_CHUNK = 1 << 20

#: The extension a member with no name of its own is saved under. Neutral by
#: the rule ``core.videostream.NEUTRAL_EXT`` states: a payload the SDK can
#: delimit and cannot name gets ``.bin`` beside its address, never a
#: codec's extension borrowed for tidiness.
NEUTRAL_EXT = ".bin"


def safe_name(text: str) -> str:
    """A file name from a label: path separators and Windows' reserved
    characters become ``_``, and nothing is ever empty."""
    out = "".join("_" if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch
                  for ch in str(text or "")).strip(" .")
    return out or "untitled"


def as_is_name(locator: str) -> str:
    """The file name *Save … as it is* proposes for an address.

    A plain file or a disc member keeps its own name. A codec member
    (``FRONTEND.TXD!txd:12``) has a key and no name, so it is saved as the
    container's stem, the resolver and the key, with :data:`NEUTRAL_EXT`:
    ``FRONTEND_txd_12.bin`` says where the bytes came from and claims nothing
    about what they are.
    """
    from srcsdk.core import locator as locator_mod             # noqa: PLC0415
    text = str(locator or "")
    try:
        loc = locator_mod.parse(text)
    except locator_mod.LocatorError:
        return safe_name(os.path.basename(text)) or "untitled"
    if not loc.segments:
        return safe_name(os.path.basename(loc.host)) or "untitled"
    last = loc.segments[-1]
    leaf = last.key.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    if last.resolver == locator_mod.DISC or os.path.splitext(leaf)[1]:
        return safe_name(leaf)
    parent = (loc.segments[-2].key if len(loc.segments) > 1 else loc.host)
    stem = os.path.splitext(os.path.basename(
        parent.replace("\\", "/").rstrip("/")))[0]
    return "%s_%s_%s%s" % (safe_name(stem), safe_name(last.resolver),
                           safe_name(last.key), NEUTRAL_EXT)


def save_as_is(locator: str, path: str) -> ExportResult:
    """*Save … as it is* — the bytes behind an address, unchanged.

    Any address the SDK resolves: a loose file, a file inside a disc image,
    or a member a codec lists (``core.locator.Member.extent`` is a byte range
    of its parent, so the copy is that range). Streamed through the
    innermost ``core.locator.Source`` in :data:`COPY_CHUNK` pieces and
    committed through ``core.atomicwrite``, so a refused or short read leaves
    no partial file behind. Never a decode: this is the export for every file
    SRC can show, including the ones nothing in the SDK reads yet.
    """
    from srcsdk.core import atomicwrite as atomic_mod          # noqa: PLC0415
    from srcsdk.core import locator as locator_mod, openable   # noqa: PLC0415
    loc = locator_mod.parse(str(locator))
    _not_the_source(loc.host, path)
    openable.load_resolvers(loc)
    resolved = locator_mod.resolve(loc)
    try:
        if not resolved.ok:
            raise ValueError(resolved.problem)
        src = resolved.source
        if src is None:
            raise ValueError(vocab.sentence("asset", "NO_BYTES"))
        # What is there is saved: it may be the only copy. That it is a part
        # is said, for nothing in the file itself says so.
        missing = getattr(src, "missing", 0)
        note = ("The disc image or file it is in ends too early: only %s of "
                "its %s bytes are there, and those were saved."
                % (f"{src.size:,}", f"{src.size + missing:,}")) \
            if missing else ""
        with atomic_mod.staged(path) as out:
            offset = 0
            while offset < src.size:
                atomic_mod.go_on()
                chunk = src.read(offset, min(COPY_CHUNK, src.size - offset))
                if not chunk:
                    raise ValueError(
                        "The source ended at byte %s of %s, so nothing was "
                        "saved." % (f"{offset:,}", f"{src.size:,}"))
                out.write(chunk)
                offset += len(chunk)
    finally:
        resolved.close()
    return ExportResult("as-is", (path,), os.path.dirname(path), note)


def audio_state(asset) -> ExportState:
    """Can *Export sound as WAV…* write anything for this file?

    Answered from ``AudioTrack.playable``, which never decodes: a 176 MB
    music bank answers instantly, and the samples are decoded only when the
    write asks for them.
    """
    tracks = getattr(asset, "audio", ()) or ()
    if not tracks:
        return ExportState(False, vocab.sentence("asset", "NO_AUDIO"),
                           applies=False)
    if not any(getattr(t, "playable", False) for t in tracks):
        return ExportState(False, vocab.sentence("asset", "NO_AUDIO_DECODED"))
    return ExportState(True)


#: Sounds decoded at once by FFmpeg while a bank is exported.
AT_ONCE = 4


def _decoded(tracks):
    """The wave of each track in order, one held at a time.

    FFmpeg is started once per sound, and nearly all of that is waiting: a
    bank of 102 Xbox 360 sounds took 36 s for 2 s of work. So once a sound
    turns out to be FFmpeg's, the ones after it are decoded ``AT_ONCE`` at a
    time, and at most that many waves are held.
    """
    from collections import deque                              # noqa: PLC0415
    from concurrent.futures import ThreadPoolExecutor          # noqa: PLC0415

    def decode(track):
        lazy = getattr(track, "decode_waveform", None)
        # Batch export must release each lazy PCM buffer before the next row.
        return lazy(cache=False) if callable(lazy) else track.waveform

    tracks = iter(tracks)
    for track in tracks:
        wave = decode(track)
        # A wave another program decoded names it.
        outside = bool(getattr(wave, "decoder", ""))
        yield wave
        del wave
        if outside:
            break
    with ThreadPoolExecutor(AT_ONCE) as pool:
        running = deque()
        for track in tracks:
            running.append(pool.submit(decode, track))
            if len(running) == AT_ONCE:
                yield running.popleft().result()
        while running:
            yield running.popleft().result()


def export_audio(asset, outdir: str) -> ExportResult:
    """*Export sound as WAV…* — one ``.wav`` per wave that decodes.

    Every ``core.preview.AudioTrack`` the codec produced, whichever codec it
    was: a PS2 wave bank's waves, a stream's one long wave, a movie's track.
    ``Waveform.to_wav`` is the SDK's own encoder, the same bytes *Play*
    hands the sound device, so what is heard and what is saved cannot
    differ. Decoded here, on the worker, and **never truncated**: an export
    is the one place a partial wave would leave the building looking whole.

    A wave that does not decode is not written and is counted in ``note``;
    a write that produced nothing raises with the reason, so a bank whose
    every wave is undecodable is a refusal and never *Wrote 0 files*.

    The files have the names of the list and are numbered in its order, so a
    folder shows them as the page does.
    """
    state = audio_state(asset)
    if not state.ok:
        raise ValueError(state.reason)
    os.makedirs(outdir, exist_ok=True)
    from srcsdk.core import atomicwrite as atomic_mod          # noqa: PLC0415
    written: list[str] = []
    undecoded: list[str] = []
    damaged = missing = 0
    #: What the list says of a sound the file ends in: the sounds it is said of.
    cut: dict[str, list[str]] = {}
    taken: set[str] = set()
    tracks = getattr(asset, "audio", ()) or ()
    rows = audio_rows(asset)
    width = max(2, len(str(len(rows))))
    for row in rows:
        if not tracks[row.index].playable:
            if getattr(tracks[row.index], "cut", ""):
                missing += 1
            else:
                undecoded.append(row.label)
    listed = [(number, row) for number, row in enumerate(rows, 1)
              if tracks[row.index].playable]
    waves = _decoded(tracks[row.index] for _number, row in listed)
    for number, row in listed:
        wave = next(waves)      # `zip` would hold the sound before this one
        if wave is None:
            undecoded.append(row.label)
            continue
        # A song is its artist and title; its words say which album.
        called = row.label if row.group == "Songs" else row.words or row.label
        stem = safe_name("%0*d %s" % (width, number, called)
                         if len(rows) > 1 else called)
        name, n = stem, 1
        while name.lower() in taken:
            n += 1
            name = "%s (%d)" % (stem, n)
        taken.add(name.lower())
        target = os.path.join(outdir, name + ".wav")
        with atomic_mod.staged(target) as fh:
            wave.write_wav(fh)
        written.append(target)
        if getattr(wave, "incomplete", ""):
            damaged += 1
        elif getattr(tracks[row.index], "cut", ""):
            cut.setdefault(tracks[row.index].cut, []).append(row.label)
        del wave
    if not written:
        raise ValueError(vocab.sentence("asset", "NO_AUDIO_DECODED"))
    said = ["%s: %s" % (", ".join(labels), sentence) if len(rows) > 1
            else sentence for sentence, labels in cut.items()]
    said += [agree(vocab.sentence("asset", key) % n) for key, n in (
        ("AUDIO_MISSING", missing), ("AUDIO_SKIPPED", len(undecoded)),
        ("AUDIO_DAMAGED", damaged)) if n]
    note = " ".join(said)
    return ExportResult("audio", tuple(written), outdir, note)


def movie_state(asset) -> ExportState:
    """Can *Export movie as MKV…* write this file?

    Answered from what the codec listed, so it costs nothing; a movie that
    then cannot be written says why.
    """
    if not (getattr(asset, "previews", {}) or {}).get(preview_mod.VIDEO):
        return ExportState(False, vocab.sentence("asset", "NO_MOVIE"),
                           applies=False)
    return ExportState(True)


def export_movie(asset, outdir: str, surface=None,
                 stem: str = "") -> ExportResult:
    """*Export movie as MKV…* — one file with the picture and its sound.

    ``tools.moviefile`` wrote it and read it back. The pictures are copied,
    never encoded again, and every sound track is inside under its name.

    Two discs name their movies alike, so a folder that already holds another
    movie of this name keeps it, and this one is ``NAME (2).mkv``.
    """
    import filecmp                                             # noqa: PLC0415
    import shutil                                              # noqa: PLC0415
    from srcsdk.core import atomicwrite as atomic_mod          # noqa: PLC0415
    from srcsdk.tools import moviefile                         # noqa: PLC0415
    state = movie_state(asset)
    if not state.ok:
        raise ValueError(state.reason)
    try:
        path, made = _prepared_movie(asset, surface)
    except Cancelled:
        raise
    except Exception as exc:                                   # noqa: BLE001
        raise ValueError("This movie cannot be exported: %s"
                         % movie_fault(asset, exc)) from exc
    os.makedirs(outdir, exist_ok=True)
    stem = stem or os.path.splitext(as_is_name(str(asset.path)))[0]
    target, n = os.path.join(outdir, stem + moviefile.EXTENSION), 1
    while os.path.exists(target) and not filecmp.cmp(path, target, False):
        n += 1
        target = os.path.join(outdir, "%s (%d)%s"
                              % (stem, n, moviefile.EXTENSION))
    with atomic_mod.staged(target) as out, open(path, "rb") as fh:
        while chunk := fh.read(COPY_CHUNK):
            atomic_mod.go_on()
            out.write(chunk)
    return ExportResult("movie", (target,), outdir,
                        "\n".join(_told(made.notes)))


def stream_state(asset) -> ExportState:
    """Can *Export streams as they are…* write anything for this file?

    ``OpenAsset.video_streams`` is every elementary stream the codec could
    delimit (``Codec.video_streams``); one with no byte ranges is listed by
    the codec and has nothing to give.
    """
    streams = getattr(asset, "video_streams", ()) or ()
    if not any(getattr(s, "ranges", None) for s in streams):
        return ExportState(False, vocab.sentence("asset", "NO_STREAM"),
                           applies=bool(streams))
    return ExportState(True)


def export_streams(asset, outdir: str, stem: str = "") -> ExportResult:
    """*Export streams as they are…* — every elementary stream, byte for byte.

    ``core.videostream.write`` is the whole of it: seek, read and write over
    the stream's own source ranges, then read the export back and compare
    (``verified=True``), so *lossless* is a measurement and not a promise.
    A program stream's MPEG-2 video and its audio, a PSP movie's AVC, an XMV
    track: one button, because the codec named the streams and this names
    no format. Extraction, never a decode; frames are not grabbed because no
    preview in the SDK decodes a picture (``core.preview.VideoTrack`` has
    nowhere to hold one).

    The source is the file on disk when there is one, so a 251 MB movie is
    copied without being resident; an address inside a container is read
    whole through ``core.openable`` first, because a range list is offsets
    into the whole thing and a 64 MiB window would cut the last packets off.
    """
    state = stream_state(asset)
    if not state.ok:
        raise ValueError(state.reason)
    from srcsdk.core import openable, videostream              # noqa: PLC0415
    locator = str(getattr(asset, "path", "") or "")
    if "!" not in locator and os.path.isfile(locator):
        source: Any = locator
    else:
        got = openable.read(locator, limit=openable.WHOLE_FILE)
        if got.problem:
            raise ValueError(got.problem)
        source = got.blob
    os.makedirs(outdir, exist_ok=True)
    stem = stem or os.path.splitext(as_is_name(locator))[0]
    written: list[str] = []
    empty = 0
    taken: set[str] = set()
    for stream in getattr(asset, "video_streams", ()) or ():
        if not stream.ranges:
            empty += 1
            continue
        name = stream.filename(stem)
        base, ext = os.path.splitext(name)
        n = 1
        while name.lower() in taken:
            n += 1
            name = "%s (%d)%s" % (base, n, ext)
        taken.add(name.lower())
        target = os.path.join(outdir, safe_name(name))
        videostream.write(stream, source, target)
        written.append(target)
    note = (agree(vocab.sentence("asset", "STREAMS_SKIPPED") % empty)
            if empty else "")
    return ExportResult("streams", tuple(written), outdir, note)


# ---------------------------------------------------------------- digests ---
def digests(path: str, surface: Any = None) -> Digests:
    """SHA-256, MD5, and CRC-32 of a file — **only when asked**.

    Never on the path of opening anything: identity is decided by dispatch and
    an image is never hashed as a side effect (map §4.2). This is the explicit
    *Compute digests…* action, and it is slow in proportion to the file, so it
    belongs on a worker. ``tools.provenance.digests`` reads the file itself and
    reports no fraction, so the surface is given a stage and no denominator --
    an indeterminate stage is honest and an invented percentage is not
    (UXRN D10).
    """
    import time                                                # noqa: PLC0415
    t0 = time.perf_counter()
    size = os.path.getsize(path) if os.path.exists(path) else 0
    if surface is not None and hasattr(surface, "report"):
        surface.report("hashing %s (%s bytes)"
                       % (os.path.basename(path), f"{size:,}"))
    sha256, md5, crc = provenance_mod.digests(path)
    return Digests(path, size, sha256, md5, crc, time.perf_counter() - t0)


def digests_warning(path: str, threshold: int = 256 * 1024 * 1024) -> str:
    """A sentence for a file big enough that the wait is worth stating, or
    ``""``. Hashing a 4 GB disc image is minutes (map §2.26), and a person
    should read that before pressing, not after."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return ""
    if size < threshold:
        return ""
    return ("This reads all %s bytes of %s. On a mechanical disk that is "
            "minutes, and nothing else about the file changes." %
            (f"{size:,}", os.path.basename(path)))


#: Handed to a document as the one place it may reach a backend object: the
#: ``Session`` holds the ``OpenAsset``, and every function above takes it.
Opened = Callable[[], Any]
