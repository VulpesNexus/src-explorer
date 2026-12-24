"""srcsdk.codecs.mvi — Burnout Legends DS video (4X Technologies 4XM).

**The DS port's twelve movies, and the format is named by the game's own
executable.** `arm9.bin` carries three inline constant pools holding the chunk
ids — `LIST HEAD std_ strk vtrk MOVI`, `LIST cfrm snd_ ifrm pfrm FRAM`, and
`cfrm snd_ ifrm pfrm` — beside a filename table naming `game_data\\menus\\
INTRO.mvi` and the five `LOGO_*.mvi`. That is format ownership read from the
consumer, which is stronger than the signature match that first suggested it.

This module reads and refuses to write, and the refusal is the deliverable
rather than a gap: **no public 4XM encoder exists anywhere**, 4X Technologies'
tools were never released, and FFmpeg carries a 4xm demuxer and decoder with no
muxer and no encoder. So the container could be written and there would be
nothing to put in it. `build()` is therefore not defined, and `encode` is
REFUSED with that measurement behind it rather than with a shrug.

The chunk tree, measured over all 12 files
------------------------------------------
    RIFF <filesize - 4> MVI_
      LIST HEAD
        LIST HNFO
          name <0>            always empty in this corpus
          info <0>            always empty in this corpus
          std_ <8>            u32le bytes per second, then **float32**
                              frames per second — 24.0 and 30.0 here
        LIST TRK_
          LIST VTRK
            name <0>
            vtrk <68>         width at +36, height at +40
      LIST MOVI
        LIST FRAM             one per frame
          ifrm | pfrm         the coded frame

**Sizes are internally inconsistent, in a stable pattern, and a byte-identical
writer would have to reproduce the inconsistency.** Measured per container over
all 12 files and 1,690 containers:

    RIFF   declares `filesize - 4`, where the standard is `filesize - 8`
    HEAD   standard — the size counts the 4-byte form tag        12 of 12
    HNFO   standard                                               12 of 12
    TRK_   the form tag is NOT counted                            12 of 12
    VTRK   the form tag is NOT counted                            12 of 12
    MOVI   the form tag is NOT counted                            12 of 12
    FRAM   the form tag is NOT counted                        1,642 of 1,642

**A file is malformed only where nobody looks.** Neither consumer reads those
sizes: the DS player holds neither `RIFF` nor `MVI_` in its constant pools and
scans for chunk ids, and FFmpeg's `libavformat/4xm.c` reads only `HEAD`'s --
one of the two that are correct. Whether this is a 4XM convention or this
exporter's own defect cannot be settled from twelve files by one author; it
needs a non-Criterion 4XM file, which this corpus does not hold.

So this reader is **leaf-driven**: it walks chunk ids and derives every extent
from the leaves, exactly as the shipped player does, and treats a container's
declared size as a *claim to be checked* rather than as the structure. Under
that walk all 12 files are consumed to the final byte with nothing left over.

What the corpus holds
---------------------
`INTRO.mvi` is 256x144 at 24 fps over 352 frames; the five `LOGO_*` are
256x192 — the DS screen exactly — at 30 fps, 94 frames each. NTSC-U and PAL
are byte-identical. Every file is **one `ifrm` followed by N `pfrm`**: one key
frame and a run of deltas, so no frame after the first can be spliced or
reordered without decoding, and this module does not decode.

**`cfrm`, `snd_` and `strk` appear in 0 of 12.** The player supports compressed
frames and audio and the shipped movies use neither; they are silent. That is a
fact about what Criterion exported, not about what the format can carry, and
the two must not be collapsed — so `validate()` reports their absence as a
note rather than treating their presence as an error.

Nothing here decodes a picture. The frame payloads are exported verbatim under
`videostream.NEUTRAL_EXT` with a sidecar, because naming a proprietary
bitstream after a codec this SDK cannot read is how a file that is not what its
name says ends up in an archive.
"""
import struct

from .base import Codec, register
from ..bin.binio import BinaryError
from ..core import outline as outline_mod
from ..core import provenance, videostream
from ..core.outline import OutlineNode
from ..validate.framework import Checker

RIFF = b"RIFF"
FORM = b"MVI_"
LIST = b"LIST"

#: The form tags that mark a container. Everything else at chunk level is a
#: leaf. Closed, so an unknown container is reported rather than descended.
CONTAINERS = (b"HEAD", b"HNFO", b"TRK_", b"VTRK", b"MOVI", b"FRAM")

#: The two coded-frame ids the shipped movies use.
KEY_FRAME = b"ifrm"
DELTA_FRAME = b"pfrm"

#: Ids the DS player's constant pools name and no corpus file contains.
#: Declared so their absence is a measurement rather than an omission.
UNUSED_IDS = (b"cfrm", b"snd_", b"strk")

#: `vtrk` field offsets, from FFmpeg's `libavformat/4xm.c` and confirmed
#: against every file's own frame dimensions.
VTRK_VERSION = 8
VTRK_WIDTH = 36
VTRK_HEIGHT = 40
VTRK_BYTES = 68

CLAIMS = (
    provenance.Claim(
        "mvi.container",
        "A Burnout Legends DS `.mvi` is 4X Technologies' 4XM: a RIFF form "
        "`MVI_` whose `MOVI` list holds one `FRAM` container per coded frame.",
        provenance.OBS, ("DS NTR-ABOE-USA Retail", "DS NTR-ABOP-EUR Retail"),
        "12 of 12 corpus files: a leaf-driven chunk walk consumes each file "
        "to its final byte, yielding 1 ifrm and N pfrm per file and no "
        "unrecognised leaf.",
        "python -m srcsdk.tools.videodump --corpus",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "mvi.consumer",
        "The DS executable names this format's chunk ids and these files, so "
        "the identification comes from the consumer and not from a signature.",
        provenance.OBS, ("DS NTR-ABOE-USA Retail",),
        "`arm9.bin` holds the inline pools `LIST HEAD std_ strk vtrk MOVI`, "
        "`LIST cfrm snd_ ifrm pfrm FRAM` and `cfrm snd_ ifrm pfrm`, beside a "
        "filename table naming game_data\\menus\\INTRO.mvi and five LOGO_*.",
        "python -m srcsdk.tools.videodump --corpus",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "mvi.sizes",
        "The declared container sizes are internally inconsistent in a stable "
        "pattern: RIFF states filesize-4, HEAD and HNFO count their form tag, "
        "and TRK_, VTRK, MOVI and every FRAM do not.",
        provenance.OBS, ("DS NTR-ABOE-USA Retail", "DS NTR-ABOP-EUR Retail"),
        "Measured per container over 12 files: HEAD 12/12 and HNFO 12/12 "
        "standard; TRK_ 12/12, VTRK 12/12, MOVI 12/12 and FRAM 1,642/1,642 "
        "counting children only.",
        "python -m srcsdk.tools.videodump --corpus",
        witnesses=(provenance.BURNOUT,)),
)


class Frame(object):
    """One coded frame: where it is, how long, and whether it is a key."""

    __slots__ = ("kind", "offset", "length")

    def __init__(self, kind, offset, length):
        #: `"ifrm"` or `"pfrm"`, as the file spells it.
        self.kind = kind
        #: Offset of the frame *payload*, past its 8-byte chunk header.
        self.offset = offset
        self.length = length

    @property
    def key(self):
        return self.kind == KEY_FRAME.decode("ascii")

    def __repr__(self):
        return "Frame(%s, %d, %d)" % (self.kind, self.offset, self.length)


class MviMovie(object):
    """What a `.mvi` states about itself, and where its frames are."""

    __slots__ = ("size", "width", "height", "fps", "bytes_per_second",
                 "frames", "consumed", "declared_riff", "chunks",
                 "unknown_leaves", "problem", "version")

    def __init__(self, size):
        self.size = size
        self.width = 0
        self.height = 0
        #: Frames per second, from `std_` — a **float32** in the file.
        #: `0.0` when the chunk is absent, which is a measurement.
        self.fps = 0.0
        self.bytes_per_second = 0
        #: The `vtrk` word at +8, whose high half is the 4XM version.
        self.version = 0
        self.frames = []
        #: Where the leaf-driven walk stopped. Equals `size` on a clean file.
        self.consumed = 0
        self.declared_riff = 0
        #: `{id: count}` over every chunk id seen, containers included.
        self.chunks = {}
        #: Leaf ids the format's published vocabulary does not contain.
        self.unknown_leaves = ()
        self.problem = ""

    @property
    def duration_ms(self):
        """`0` rather than a guess when the file states no frame rate."""
        if not self.fps:
            return 0
        return int(round(1000.0 * len(self.frames) / self.fps))

    @property
    def cut_short(self):
        """`(bytes the header counts, bytes held)` of a cut file, or None."""
        stated = self.declared_riff + 4
        return (stated, self.size) if stated > self.size else None

    @property
    def key_frames(self):
        return sum(1 for f in self.frames if f.key)

    def _asdict(self):
        return {"width": self.width, "height": self.height, "fps": self.fps,
                "frames": len(self.frames), "key_frames": self.key_frames,
                "bytes_per_second": self.bytes_per_second}


def _u32(blob, off):
    return struct.unpack_from("<I", blob, off)[0]


def _walk(blob):
    """Leaf-driven chunk walk. Returns `(chunks, frames, consumed, unknown)`.

    **The player's own algorithm, and the reason this is not a size-driven
    parse.** A container's declared size is checked by `validate()` and is not
    used to bound anything here, because four of the six container kinds
    declare a size that does not agree with their children.
    """
    chunks = {}
    frames = []
    unknown = []
    known_leaves = {b"name", b"info", b"std_", b"vtrk", KEY_FRAME,
                    DELTA_FRAME}
    o = 12
    n = len(blob)
    while o + 8 <= n:
        tag = blob[o:o + 4]
        size = _u32(blob, o + 4)
        key = tag.decode("latin1")
        chunks[key] = chunks.get(key, 0) + 1
        if tag == LIST:
            form = blob[o + 8:o + 12]
            fkey = form.decode("latin1")
            chunks[fkey] = chunks.get(fkey, 0) + 1
            if form not in CONTAINERS:
                unknown.append(fkey)
            # A container contributes its 12-byte head and nothing else; its
            # children are the next chunks in the stream.
            o += 12
            continue
        if tag in (KEY_FRAME, DELTA_FRAME):
            frames.append(Frame(key, o + 8, size))
        elif tag not in known_leaves:
            unknown.append(key)
        # RIFF pads an odd-length chunk to an even boundary.
        step = 8 + size + (size & 1)
        if step <= 0 or o + step > n:
            break
        o += step
    return chunks, frames, o, tuple(sorted(set(unknown)))


def standard_frame(chunk):
    """A DS picture chunk as every other 4XM file, and FFmpeg, has it.

    4XM on a PC stores its entropy-coded bits as little-endian 32-bit words,
    so a decoder turns every four bytes round before reading them. The DS
    files store the same bits in plain reading order. **Established from the
    streams, not from a note about them** (2026-12-23): read in plain order,
    the prefix codes of `INTRO`'s key picture give 1,853 symbols and then the
    end symbol, and the picture's own header states 1,853 at the word before
    them; `LOGO_UK`'s give 2,304, which is 192 macroblocks of six blocks of
    two symbols, and state 2,304. Turned round first, `INTRO` ends after 788.
    FFmpeg's 4XM decoder reads all twelve files without an error once this is
    done, and none of them before.

    Two streams are concerned: in `ifrm`, the prefix codes that follow the
    frequency table; in `pfrm`, the block-type bits. Everything else in a
    picture is the same on both.
    """
    import array

    def within(at, size):
        if at + size > len(chunk):
            raise BinaryError("a 4XM picture that ends inside its own tables",
                              offset=at, path="mvi/frame")

    tag = chunk[:4]
    if tag == KEY_FRAME:
        within(12, 4)
        bits = _u32(chunk, 12)
        at = 12 + bits + 12             # past the coefficients and two counts
        table = at
        within(at, 2)
        start, end = chunk[at], chunk[at + 1]
        at += 2
        while True:                     # runs of (first, last, frequencies), 0
            # Every run moves `at` on, so the picture's size ends the loop.
            if end < start:
                raise BinaryError("a 4XM frequency run that ends before it "
                                  "starts (%d to %d)" % (start, end),
                                  offset=at, path="mvi/frame")
            at += end - start + 1
            within(at, 1)
            start = chunk[at]
            at += 1
            if not start:
                break
            within(at, 1)
            end = chunk[at]
            at += 1
        at += -(at - table) & 3
        stop = len(chunk)
    elif tag == DELTA_FRAME:
        within(20, 4)
        at = 12 + 20
        stop = at + _u32(chunk, 20)
    else:
        return chunk
    if stop > len(chunk) or (stop - at) & 3:
        raise BinaryError("a 4XM picture whose bit stream is not whole words",
                          offset=at, path="mvi/frame")
    words = array.array("I", chunk[at:stop])
    words.byteswap()
    return chunk[:at] + words.tobytes() + chunk[stop:]


@register
class MviCodec(Codec):
    name = "mvi"
    title = "Nintendo DS video (4XM)"
    ext = (".mvi",)
    #: **`MVI_` at +8, never `RIFF` at +0.** `RIFF` is shared with WAV, AVI and
    #: half a dozen other things this corpus holds, and `core.identify` already
    #: lists `.mvi` beside `.wav` and `.avi` under one signature. The form type
    #: is what makes the claim specific.
    magic = FORM
    magic_offset = 8
    platform = "ds"
    #: The frame walk runs to the last chunk of a 946 KB movie.
    needs_whole_file = True
    claims = CLAIMS

    def sniff(self, blob):
        return blob[:4] == RIFF and blob[8:12] == FORM

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        if blob[:4] != RIFF:
            raise BinaryError(
                "not a RIFF file: expected 'RIFF' at +0, found %s"
                % blob[:4].hex(" "), offset=0, path="mvi/riff")
        if blob[8:12] != FORM:
            raise BinaryError(
                "not a 4XM movie: expected form type 'MVI_' at +8, found %s"
                % blob[8:12].hex(" "), offset=8, path="mvi/form")
        movie = MviMovie(len(blob))
        movie.declared_riff = _u32(blob, 4)
        chunks, frames, consumed, unknown = _walk(blob)
        movie.chunks = chunks
        movie.frames = frames
        movie.consumed = consumed
        movie.unknown_leaves = unknown
        # `std_` and `vtrk` are read where the walk found them rather than at
        # fixed offsets: the header block is constant across all 12 corpus
        # files and a reader that hardcodes 52 and 100 would be encoding this
        # exporter's layout as the format's.
        o = 12
        while o + 8 <= len(blob):
            tag = blob[o:o + 4]
            size = _u32(blob, o + 4)
            if tag == LIST:
                o += 12
                continue
            if tag == b"std_" and size >= 8:
                movie.bytes_per_second = _u32(blob, o + 8)
                # **The frame rate is a float32, not an integer.** Read as a
                # u32 it comes out 1103101952 and 1106247680, which are
                # `0x41C00000` and `0x41F00000` — 24.0 and 30.0 exactly. The
                # tell was that both values are enormous and both are round
                # floats; FFmpeg's `libavformat/4xm.c` reads the same field
                # through `av_int2float`, which is an independent witness for
                # the type rather than for the number.
                movie.fps = struct.unpack_from("<f", blob, o + 12)[0]
            elif tag == b"vtrk" and size >= VTRK_BYTES:
                movie.version = _u32(blob, o + 8 + VTRK_VERSION)
                movie.width = _u32(blob, o + 8 + VTRK_WIDTH)
                movie.height = _u32(blob, o + 8 + VTRK_HEIGHT)
            step = 8 + size + (size & 1)
            if step <= 0 or o + step > len(blob):
                break
            o += step
        if consumed != len(blob):
            movie.problem = ("the chunk walk stopped at %d of %d bytes"
                             % (consumed, len(blob)))
        return movie

    def video_population(self):
        """Which set of files each of this codec's counts is about.

        The only video format in the corpus whose four layers are equal: the
        twelve `.mvi` are all 4XM, all parse, and all export. Stating that is
        not redundant — it is the difference between *"nobody has counted the
        other three"* and *"they were counted and they agree"*, which is the
        whole reason `None` means UNMEASURED here.
        """
        from ..core import population
        return population.Population(named=12, identified=12, readable=12,
                                     editable=12)

    # -- the video contract --------------------------------------------------
    def video_contract(self):
        return ("Nintendo DS video -- 4X Technologies 4XM (`.mvi`)",
                (".mvi",), videostream.READY,
                "Every coded frame is delimited to the byte by the leaf walk, "
                "so the frame run exports verbatim. It is not a playable "
                "stream on its own and is not given a codec's extension: 4XM "
                "frames are only meaningful inside a 4XM container.",
                "12 of 12 corpus files walk to their final byte; 1 ifrm and "
                "N pfrm each, 1,642 frames in total")

    # -- the authoring contract ----------------------------------------------
    def video_capabilities(self):
        """The six verbs, for the one genuinely closed codec in the matrix.

        The container is understood well enough to write and there is nothing
        to put in it, which is why `author` and `encode` disagree.
        """
        from ..core import videocontract as vc
        rows = {
            "read": vc.answer(
                "read", vc.PROVEN,
                "**This SDK reads them.** A leaf-driven chunk walk consumes "
                "all 12 corpus files to the final byte, yielding 1 `ifrm` "
                "and N `pfrm` per file with no unrecognised leaf -- 1,642 "
                "frames over 12 files. The format is established from the "
                "consumer as well as from the bytes: the DS `arm9.bin` names "
                "the chunk ids and these filenames. `INTRO` is 256x144 at 24 "
                "fps over 352 frames; the five `LOGO_*` are 256x192 -- the DS "
                "screen exactly -- at 30 fps over 94. NTSC-U and PAL are "
                "byte-identical."),
            "extract": vc.answer(
                "extract", vc.PROVEN,
                "The frame run exports as a byte range list, verbatim, with a "
                "sidecar naming the ranges.",
                scope="the coded frames, exactly as the file holds them -- a "
                      "4XM frame stream that nothing outside a 4XM container "
                      "can play, exported under a neutral extension because "
                      "this SDK cannot name the bitstream"),
            "remux": vc.answer(
                "remux", vc.MEASURED,
                "Into Matroska: `tools.moviefile` copies every coded picture, "
                "puts every sound track of the movie beside it, and reads the "
                "file back against the source. A player "
                "built on FFmpeg opens it; few others know 4XM."),
            "author": vc.answer(
                "author", vc.DERIVED,
                "**The container is writable and the codec is the blocker.** "
                "Every structural fact a writer needs is measured: the chunk "
                "tree, `std_` as (bytes/sec, fps), the 68-byte `vtrk`, and "
                "one `FRAM` per frame. Two obstacles to a *byte-identical* "
                "writer are recorded rather than waved at. First, the "
                "declared container sizes are internally inconsistent and a "
                "faithful writer must reproduce the inconsistency -- see "
                "`mvi.sizes`, measured per container. Second, each file is "
                "one `ifrm` and N `pfrm`, so every frame after the first is a "
                "delta and no splice or reorder is possible without "
                "decoding."),
            "encode": vc.answer(
                "encode", vc.REFUSED,
                "**By this SDK and by everybody: no 4XM encoder exists.** "
                "FFmpeg carries a 4xm demuxer and decoder and no muxer and no "
                "encoder; no other public encoder exists; 4X Technologies' "
                "own tools were never released. This is the one genuinely "
                "closed codec in the video matrix, and it is the only layer "
                "of this format that is closed."),
            "reproduce": vc.answer(
                "reproduce", vc.NOT_ATTEMPTED,
                "Nothing here writes the container, so nothing has tried. "
                "The size inconsistencies are what it would have to "
                "reproduce; whether they are a 4XM convention or this "
                "exporter's own defect cannot be settled from 12 files by "
                "one author, and both known consumers -- the DS player and "
                "FFmpeg -- ignore those sizes entirely, which is why the "
                "defect never mattered."),
        }
        return rows, "12 (Burnout Legends, Nintendo DS)"

    def video_streams(self, movie, ctx=None):
        if not movie.frames:
            return ()
        ranges = [(f.offset, f.length) for f in movie.frames]
        note = ("%d coded frames -- %d key, %d delta. 4XM frame data, "
                "exported verbatim; this SDK does not decode it and no "
                "public decoder accepts it outside a 4XM container."
                % (len(movie.frames), movie.key_frames,
                   len(movie.frames) - movie.key_frames))
        columns = (("Frames", str(len(movie.frames))),
                   ("Size", "%dx%d" % (movie.width, movie.height)),
                   ("Rate", "%g fps" % movie.fps if movie.fps
                    else "unstated"))
        return (videostream.Stream(
            "video", videostream.VIDEO, ranges,
            codec="", label="4XM video",
            extension=videostream.NEUTRAL_EXT,
            standard=False, playable=False,
            note=note, container=self.title, columns=columns),)

    def movie(self, movie, read, ctx=None):
        """4XM pictures under the FourCC every 4XM reader knows, `4XMV`.

        A picture is the chunk that holds it, tag and size included, because
        the tag is how the decoder tells a whole picture from a difference.
        The four bytes of setup are the version word of the `vtrk` chunk.
        `standard_frame` says what else a decoder needs.
        """
        from ..core import matroska, movie as movie_mod
        if not movie.frames or not 0.1 <= movie.fps <= 1000.0:
            raise movie_mod.MovieError("the movie states no pictures or no "
                                       "frame rate")
        if not movie.frames[0].key:
            # Every other picture is a difference from the one before it.
            raise BinaryError("the first picture is not a whole one",
                              offset=movie.frames[0].offset, path="mvi/frame")

        def pictures(clock=None):
            for n, frame in enumerate(movie.frames):
                chunk = read(frame.offset - 8, frame.length + 8)
                if len(chunk) < frame.length + 8:
                    raise BinaryError("the file ends inside picture %d of %d"
                                      % (n + 1, len(movie.frames)),
                                      offset=frame.offset, path="mvi/frame")
                yield matroska.Packet(n * 1000.0 / movie.fps,
                                      standard_frame(chunk), frame.key)
            if clock is not None:
                clock["duration_ms"] = len(movie.frames) * 1000.0 / movie.fps

        return movie_mod.Movie(
            matroska.VideoTrack(
                "V_MS/VFW/FOURCC", movie.width, movie.height,
                matroska.bitmap_info(b"4XMV", movie.width, movie.height,
                                     struct.pack("<I", movie.version)),
                movie.fps),
            pictures,
            same="the DS keeps each picture's bit stream in reading order "
                 "where every other 4XM file keeps it in groups of four "
                 "bytes turned round; it is turned round, as a player "
                 "expects it")

    # -- validate ------------------------------------------------------------
    def validate(self, movie, ctx=None):
        c = Checker(self.name)
        c.error(not movie.problem, "WALK",
                movie.problem or "the chunk walk consumes the whole file",
                claim="mvi.container")
        c.error(bool(movie.frames), "NO_FRAMES",
                "no ifrm or pfrm chunk was found", claim="mvi.container")
        c.error(not movie.unknown_leaves, "UNKNOWN_CHUNK",
                "chunk ids outside the published 4XM vocabulary: %s"
                % ", ".join(movie.unknown_leaves or ()),
                claim="mvi.container")
        # **One key frame, first.** Every corpus file is one `ifrm` followed
        # by deltas; a second key frame would not be an error in 4XM, so this
        # is a WARN carrying the count rather than a law invented from twelve
        # files.
        c.warn(movie.key_frames == 1, "KEY_FRAMES",
               "%d key frames; every corpus file has exactly one"
               % movie.key_frames, claim="mvi.container")
        c.warn(bool(movie.frames) and movie.frames[0].key, "FIRST_NOT_KEY",
               "the first frame is not a key frame", claim="mvi.container")
        c.warn(movie.width > 0 and movie.height > 0, "NO_DIMENSIONS",
               "the vtrk chunk did not yield a frame size",
               claim="mvi.container")
        # The declared sizes are checked and reported, never relied on.
        c.warn(movie.declared_riff == movie.size - 4, "RIFF_SIZE",
               "the RIFF size field reads %d; this format writes filesize-4 "
               "(%d) where the standard is filesize-8"
               % (movie.declared_riff, movie.size - 4), claim="mvi.sizes")
        absent = [i.decode("ascii") for i in UNUSED_IDS
                  if i.decode("ascii") not in movie.chunks]
        if len(absent) == len(UNUSED_IDS):
            c.note("NO_AUDIO_OR_COMPRESSED_FRAMES",
                   "no cfrm, snd_ or strk -- the DS player supports all "
                   "three and no shipped movie uses any of them, so the "
                   "file holds no sound; the game keeps it in intro.dsxe",
                   claim="mvi.consumer")
        c.note("GEOMETRY", "%dx%d, %d frames at %s fps"
               % (movie.width, movie.height, len(movie.frames),
                  ("%g" % movie.fps) if movie.fps else "?"),
               claim="mvi.container")
        # **The frame payloads are declared unmodelled, not silently owned.**
        # This codec delimits them and decodes nothing, so claiming them as
        # understood would be the span ledger flattering itself — the same
        # distinction `codecs.xmv` draws for its compressed video region.
        c.unmodelled(sum(f.length for f in movie.frames),
                     "coded 4XM frame data -- this codec delimits the frames "
                     "and decodes none of them")
        rep = c.done()
        rep.stats["bytes_total"] = movie.size
        rep.stats["frames"] = len(movie.frames)
        rep.stats["key_frames"] = movie.key_frames
        rep.stats["frame_bytes"] = sum(f.length for f in movie.frames)
        return rep

    # -- the span ledger -----------------------------------------------------
    def spans(self, movie, blob, ctx=None):
        from ..core import spans as spans_mod
        led = spans_mod.SpanLedger(len(blob), self.name)
        for f in movie.frames:
            led.own(f.offset, f.length, "mvi/%s" % f.kind,
                    grade=provenance.OBS, claim="mvi.container")
        return led.seal(owner="mvi/(chunk headers and the header block)")

    # -- presentation --------------------------------------------------------
    def previews(self, movie, ctx=None):
        from ..core import preview
        if not movie.frames:
            return {}
        source = (ctx.source if ctx else "") or ""
        frames, keys = len(movie.frames), movie.key_frames
        return {preview.VIDEO: [preview.VideoTrack(
            label=source.replace("\\", "/").rsplit("/", 1)[-1] or "video",
            codec="4XM video", width=movie.width, height=movie.height,
            frame_rate=movie.fps, frames=frames,
            duration=frames / movie.fps if movie.fps else 0.0,
            columns=(("Frames", "%d, %d of them whole pictures"
                      % (frames, keys)),
                     ("Rate", "%g fps" % movie.fps if movie.fps
                      else "unstated")),
            obj=movie)]}

    def outline(self, movie, ctx=None):
        """The chunk tree, as the Explorer shows it.

        **Written wrong first, in the way this project has already recorded
        once.** The first version named `outline.ROOT` and `outline.GROUP`,
        neither of which exists, and passed the kind as the first positional
        argument where `OutlineNode` takes the label. It raised on every file,
        and `codecs.base.attempt` correctly reported that as an SDK defect
        rather than as a fact about the format — exactly what happened to
        `m2v.outline()`, which named a node kind that never existed and made
        every `.m2v` announce *"this codec builds no structure tree"* for
        months. **A codec's presentation methods are not covered by a parse
        test; open one file in the product.**
        """
        root = OutlineNode(
            self.title, kind=outline_mod.CONTAINER, size=movie.size, offset=0,
            grade=provenance.OBS, claim="mvi.container",
            detail="%dx%d, %d frames" % (movie.width, movie.height,
                                         len(movie.frames)))
        head = root.add(OutlineNode(
            "header", kind=outline_mod.CONTAINER, offset=0,
            grade=provenance.OBS, claim="mvi.container",
            detail="%g fps, %d bytes/sec" % (movie.fps,
                                             movie.bytes_per_second)))
        for label, value in (("width", "%d" % movie.width),
                             ("height", "%d" % movie.height),
                             ("frames per second", "%g" % movie.fps),
                             ("bytes per second",
                              "%d" % movie.bytes_per_second),
                             ("RIFF size field",
                              "%d (file size - 4)" % movie.declared_riff)):
            head.add(OutlineNode(label, kind=outline_mod.LEAF, size=0,
                                 offset=0, grade=provenance.OBS,
                                 claim="mvi.sizes" if "RIFF" in label
                                 else "mvi.container", detail=value))
        movi = root.add(OutlineNode(
            "MOVI", kind=outline_mod.CONTAINER, grade=provenance.OBS,
            claim="mvi.container",
            detail="%d key, %d delta" % (movie.key_frames,
                                         len(movie.frames)
                                         - movie.key_frames)))
        # **Every frame, not a summary row.** The tree is what a person opens
        # to check a delimitation, so a node that says "1,642 frames" and
        # shows none of them cannot be checked against a hex view.
        for i, f in enumerate(movie.frames):
            movi.add(OutlineNode(
                "%s %d" % (f.kind, i), kind=outline_mod.LEAF,
                offset=f.offset, size=f.length, grade=provenance.OBS,
                claim="mvi.container",
                detail="key frame" if f.key else "delta"))
        return root
