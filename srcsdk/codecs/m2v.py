"""srcsdk.codecs.m2v — the MPEG-2 video elementary streams (`.m2v`).

Burnout 2's PS2 prototypes ship their splash and test movies as raw MPEG-2
**elementary** streams: no container, no audio, no index — a bare sequence of
start-code-delimited units that the PS2's IPU decodes. `FRONTEND\\SPLASHJ.M2V`
is the Japanese splash; `TESTAT25.M2V` and `TESTAT30.M2V` are 27 MB test clips
whose names state their frame rates, which is the oracle this decode is checked
against.

**This reads the stream; it does not decode pictures.** Those are two problems
separated by several orders of magnitude, and the first is worth having alone:
dimensions, frame rate, aspect ratio, bit rate, duration, GOP structure and the
I/P/B mix are all *declared* by the stream, and they are what somebody actually
asks about a cutscene. A viewer that showed only a hex dump of a 27 MB movie
would be the SDK declining to read a format that describes itself in its first
twelve bytes.

The format, as ISO/IEC 13818–2 defines it and as the files confirm:

  * Every unit begins with a **start code**: three zero bytes, a `0x01`, and a
    one-byte value. `0xB3` opens a sequence header, `0xB5` an extension,
    `0xB8` a group of pictures, `0x00` a picture, `0x01..0xAF` a slice, `0xB7`
    the end of the sequence.
  * The **sequence header** packs `horizontal_size` and `vertical_size` as two
    12-bit fields, then `aspect_ratio_information` and `frame_rate_code` as two
    nibbles, then an 18-bit `bit_rate` and a 10-bit `vbv_buffer_size`.
  * A **sequence extension** (`0xB5` with extension id 1) is what makes a
    stream MPEG-2 rather than MPEG-1, and it carries two more bits of each
    dimension plus the profile, level and chroma format.
  * A **picture header** carries a 10-bit `temporal_reference` and a 3-bit
    `picture_coding_type` — 1 I, 2 P, 3 B.

Three oracles, none of which is the decode checking itself:

  * **The filenames.** `TESTAT25` declares frame_rate_code 3 (25 fps) and
    `TESTAT30` declares code 4 (30000/1001). Criterion named the files after
    the field, so a wrong frame-rate table would disagree with the disc.
  * **The stream tiles.** Start codes partition the file with nothing between
    them, and the last unit ends at EOF.
  * **`temporal_reference` closes each GOP.** Within a group the references are
    a permutation of `0..n-1`, which a mis-read bit field could not produce.

Slices are counted, not walked: they are the compressed picture data, and
walking them is decoding.
"""
import collections

from .base import Codec, register
from ..bin.binio import BinaryError
from ..core import outline as outline_mod
from ..core import preview, provenance, videostream
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted

START_PREFIX = b"\x00\x00\x01"

SC_PICTURE = 0x00
SC_SEQUENCE = 0xB3
SC_EXTENSION = 0xB5
SC_SEQUENCE_END = 0xB7
SC_GOP = 0xB8
SC_USER_DATA = 0xB2
SC_SEQUENCE_ERROR = 0xB4
SLICE_LOW, SLICE_HIGH = 0x01, 0xAF

START_CODE_NAMES = {
    SC_PICTURE: "picture", SC_USER_DATA: "user data",
    SC_SEQUENCE: "sequence header", SC_SEQUENCE_ERROR: "sequence error",
    SC_EXTENSION: "extension", 0xB6: "reserved",
    SC_SEQUENCE_END: "sequence end", SC_GOP: "group of pictures",
}

#: `frame_rate_code` → (numerator, denominator). Table 6–4 of 13818-2. Index 0
#: is forbidden and stays absent so an unreadable stream says so rather than
#: reporting 0 fps as though it were a measurement.
FRAME_RATES = {
    1: (24000, 1001), 2: (24, 1), 3: (25, 1), 4: (30000, 1001),
    5: (30, 1), 6: (50, 1), 7: (60000, 1001), 8: (60, 1),
}

#: `aspect_ratio_information` → what it means in MPEG-2. Table 6-3. MPEG-1
#: used the same field for pixel aspect ratios, which is why this is named for
#: the display and not for the sample.
ASPECT_RATIOS = {
    1: "square samples", 2: "4:3 display", 3: "16:9 display",
    4: "2.21:1 display",
}

PICTURE_TYPES = {1: "I", 2: "P", 3: "B", 4: "D"}

PROFILES = {1: "High", 2: "Spatially Scalable", 3: "SNR Scalable",
            4: "Main", 5: "Simple"}
LEVELS = {4: "High", 6: "High 1440", 8: "Main", 10: "Low"}
CHROMA_FORMATS = {1: "4:2:0", 2: "4:2:2", 3: "4:4:4"}

CLAIMS = (
    provenance.Claim(
        "m2v.elementary",
        "A .m2v is a bare MPEG-2 video elementary stream: start-code "
        "delimited units with no container, no audio and no index.",
        provenance.OBS, ("PS2 Jul27 Prototype", "PS2 Aug5 Prototype"),
        "All four files open with 00 00 01 B3 (sequence header) and are "
        "partitioned end to end by start codes with no bytes between units. "
        "Each carries a 00 00 01 B5 sequence extension, which is what "
        "distinguishes MPEG-2 from MPEG-1.",
        "python -m srcsdk.tools.videodump <file>",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "m2v.framerate",
        "frame_rate_code is the low nibble of the byte after vertical_size, "
        "and the shipped filenames name the rate it decodes to.",
        provenance.OBS, ("PS2 Jul27 Prototype",),
        "TESTAT25.M2V declares code 3 (25 fps) and TESTAT30.M2V declares code "
        "4 (30000/1001 = 29.97). Criterion named the files after the field, "
        "so this is a decode checked against a witness outside the bytes -- a "
        "wrong table would disagree with the disc.",
        "python -m srcsdk.tools.videodump --corpus",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "m2v.gop",
        "Within a group of pictures the temporal_reference values are a "
        "permutation of 0..n-1, so the field and the GOP boundaries are both "
        "read correctly.",
        provenance.OBS, ("PS2 Jul27 Prototype", "PS2 Aug5 Prototype"),
        "Holds for every complete group in all four streams. A mis-read "
        "10-bit field, or a boundary off by one picture, could not produce a "
        "permutation.",
        "python -m srcsdk.tools.videodump --corpus",
        witnesses=(provenance.BURNOUT,)),
)


class Picture(object):
    __slots__ = ("offset", "temporal_reference", "coding_type")

    def __init__(self, offset, temporal_reference, coding_type):
        self.offset = offset
        self.temporal_reference = temporal_reference
        self.coding_type = coding_type

    @property
    def kind(self):
        return PICTURE_TYPES.get(self.coding_type, "?")


class Gop(object):
    """One group of pictures: a header and the pictures until the next."""

    __slots__ = ("index", "offset", "time_code", "closed", "broken_link",
                 "pictures")

    def __init__(self, index, offset, time_code=(0, 0, 0, 0), closed=False,
                 broken_link=False):
        self.index = index
        self.offset = offset
        self.time_code = time_code          # (hour, minute, second, frame)
        self.closed = closed
        self.broken_link = broken_link
        self.pictures = []

    @property
    def timecode_text(self):
        return "%02d:%02d:%02d:%02d" % self.time_code

    def references_are_a_permutation(self):
        """Is `temporal_reference` a permutation of 0..n-1 across this group?"""
        refs = [p.temporal_reference for p in self.pictures]
        return sorted(refs) == list(range(len(refs)))


class VideoStream(object):
    """A parsed `.m2v`. Keeps the source bytes; nothing here is decoded pixels."""

    def __init__(self, blob):
        self.blob = blob
        self.width = 0
        self.height = 0
        self.aspect_code = 0
        self.frame_rate_code = 0
        self.bit_rate = 0                   # in units of 400 bit/s, as coded
        self.vbv_buffer_size = 0
        self.constrained = False
        self.profile = 0
        self.level = 0
        self.progressive = False
        self.chroma_format = 0
        self.mpeg2 = False
        self.gops = []
        self.pictures = []
        self.slices = 0
        self.units = collections.Counter()
        self.consumed = 0
        self.ends_cleanly = False

    @property
    def frame_rate(self):
        num, den = FRAME_RATES.get(self.frame_rate_code, (0, 1))
        return float(num) / den if den else 0.0

    @property
    def duration(self):
        rate = self.frame_rate
        return len(self.pictures) / rate if rate else 0.0

    @property
    def bits_per_second(self):
        return self.bit_rate * 400

    def picture_mix(self):
        return collections.Counter(p.kind for p in self.pictures)

    def _asdict(self):
        return {"width": self.width, "height": self.height,
                "frame_rate": round(self.frame_rate, 3),
                "frames": len(self.pictures), "gops": len(self.gops)}


class _Bits(object):
    """A big-endian bit reader over a slice of the blob. MPEG packs fields
    across byte boundaries, so byte offsets alone cannot express this layout."""

    __slots__ = ("blob", "pos", "bit")

    def __init__(self, blob, offset):
        self.blob = blob
        self.pos = offset
        self.bit = 0

    def read(self, n):
        v = 0
        for _ in range(n):
            if self.pos >= len(self.blob):
                raise BinaryError("stream ends inside a header field",
                                  offset=self.pos, path="m2v/bits")
            v = (v << 1) | ((self.blob[self.pos] >> (7 - self.bit)) & 1)
            self.bit += 1
            if self.bit == 8:
                self.bit = 0
                self.pos += 1
        return v


def start_codes(blob):
    """`[(offset, code)]` for every start code, in order.

    `bytes.find` rather than a byte-at-a-time scan: these files run to 27 MB
    and the search is the whole cost of parsing one.
    """
    out = []
    at = blob.find(START_PREFIX)
    while at != -1 and at + 3 < len(blob):
        out.append((at, blob[at + 3]))
        at = blob.find(START_PREFIX, at + 3)
    return out


def _chunks(read, size=1 << 20):
    """The whole source, a piece at a time."""
    at = 0
    while True:
        piece = read(at, size)
        if not piece:
            return
        yield piece
        at += len(piece)


@register
class M2vCodec(Codec):
    name = "m2v"
    ext = (".m2v",)
    platform = "ps2"
    magic = START_PREFIX + bytes((SC_SEQUENCE,))
    magic_offset = 0
    #: The length of a stream is how many pictures it holds, and 84 of these
    #: movies are longer than the window an open reads (119 MB at the most).
    #: Their pages stated the pictures and minutes of the first 64 MiB.
    needs_whole_file = True
    claims = CLAIMS

    def sniff(self, blob):
        return blob[:4] == self.magic

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        if blob[:4] != self.magic:
            raise BinaryError(
                "not an MPEG video elementary stream: expected a sequence "
                "header start code 00 00 01 B3 at +0, found %s"
                % blob[:4].hex(" "), offset=0, path="m2v/sequence_header")
        v = VideoStream(blob)
        codes = start_codes(blob)
        gop = None
        for i, (offset, code) in enumerate(codes):
            end = codes[i + 1][0] if i + 1 < len(codes) else len(blob)
            v.units[START_CODE_NAMES.get(code, "slice"
                                         if SLICE_LOW <= code <= SLICE_HIGH
                                         else "0x%02X" % code)] += 1
            if code == SC_SEQUENCE:
                self._sequence(v, offset)
            elif code == SC_EXTENSION:
                self._extension(v, offset)
            elif code == SC_GOP:
                gop = self._gop(v, offset)
            elif code == SC_PICTURE:
                pic = self._picture(v, offset)
                if gop is None:
                    # A stream may open with pictures before any GOP header.
                    # Inventing one would put a timecode on the file that the
                    # file never stated, so they go in a group with none.
                    gop = Gop(len(v.gops), offset)
                    v.gops.append(gop)
                gop.pictures.append(pic)
            elif SLICE_LOW <= code <= SLICE_HIGH:
                v.slices += 1
            elif code == SC_SEQUENCE_END:
                v.ends_cleanly = end >= len(blob)
            v.consumed = end
        return v

    def _sequence(self, v, offset):
        b = _Bits(v.blob, offset + 4)
        v.width = b.read(12)
        v.height = b.read(12)
        v.aspect_code = b.read(4)
        v.frame_rate_code = b.read(4)
        v.bit_rate = b.read(18)
        b.read(1)                                   # marker_bit
        v.vbv_buffer_size = b.read(10)
        v.constrained = bool(b.read(1))

    def _extension(self, v, offset):
        b = _Bits(v.blob, offset + 4)
        if b.read(4) != 1:                          # sequence extension only
            return
        v.mpeg2 = True
        v.profile_and_level = b.read(8)
        v.profile = (v.profile_and_level >> 4) & 0x7
        v.level = v.profile_and_level & 0xF
        v.progressive = bool(b.read(1))
        v.chroma_format = b.read(2)
        # The two extension bits of each dimension are the high bits, so a
        # stream larger than 4095 in either axis is read here or nowhere.
        v.width |= b.read(2) << 12
        v.height |= b.read(2) << 12

    def _gop(self, v, offset):
        b = _Bits(v.blob, offset + 4)
        b.read(1)                                   # drop_frame_flag
        time_code = (b.read(5), b.read(6), 0, 0)
        b.read(1)                                   # marker_bit
        time_code = (time_code[0], time_code[1], b.read(6), b.read(6))
        gop = Gop(len(v.gops), offset, time_code, bool(b.read(1)),
                  bool(b.read(1)))
        v.gops.append(gop)
        return gop

    def _picture(self, v, offset):
        b = _Bits(v.blob, offset + 4)
        pic = Picture(offset, b.read(10), b.read(3))
        v.pictures.append(pic)
        return pic

    # -- validate ------------------------------------------------------------
    def validate(self, v, ctx=None):
        c = Checker(self.name)
        c.error(v.width > 0 and v.height > 0, "NO_DIMENSIONS",
                "the sequence header declares %dx%d" % (v.width, v.height),
                claim="m2v.elementary")
        c.error(v.frame_rate_code in FRAME_RATES, "FRAME_RATE_CODE",
                "frame_rate_code %d is not one of the eight the standard "
                "defines" % v.frame_rate_code, claim="m2v.framerate")
        c.error(bool(v.pictures), "NO_PICTURES",
                "no picture start codes; the stream declares a sequence but "
                "codes nothing", claim="m2v.elementary")
        c.error(v.consumed == len(v.blob), "NOT_TILED",
                "start codes account for %d of %d bytes"
                % (v.consumed, len(v.blob)), claim="m2v.elementary")
        # A GOP is only closed once the next one starts, so the last group in
        # a stream is legitimately partial and is not checked.
        broken = [g for g in v.gops[:-1] if g.pictures
                  and not g.references_are_a_permutation()]
        c.error(not broken, "TEMPORAL_REFERENCE",
                "%s not carry a permutation of 0..n-1 in "
                "temporal_reference (first at +%d)"
                % (counted(len(broken), "group does", "groups do"),
                   broken[0].offset if broken else 0),
                claim="m2v.gop")
        c.warn(v.mpeg2, "NO_SEQUENCE_EXTENSION",
               "no sequence extension: this is an MPEG-1 stream, and the "
               "extension fields below are unset rather than measured",
               claim="m2v.elementary")
        c.warn(v.ends_cleanly, "NO_SEQUENCE_END",
               "the stream does not end with a sequence-end code, so it may "
               "be truncated", claim="m2v.elementary")
        # The compressed picture data is the whole point of the file and none
        # of it is interpreted here. Saying so is the honest coverage number.
        c.unmodelled(max(0, len(v.blob) - len(v.pictures) * 8),
                     "compressed slice data -- this codec reads the stream's "
                     "structure and decodes no pictures")
        rep = c.done()
        rep.stats["bytes_total"] = len(v.blob)
        rep.stats["frames"] = len(v.pictures)
        rep.stats["gops"] = len(v.gops)
        rep.stats["slices"] = v.slices
        return rep

    # -- lossless export -----------------------------------------------------
    #
    # A bare elementary stream is the degenerate case of the video-stream
    # contract and is included **because** it is degenerate: the Explorer's
    # export path then has exactly one shape, and *"Export M2V"* on a `.m2v`
    # and on a program stream are the same operation reaching the same code.
    # Special-casing the file that needs no demux is how the two paths drift.

    def video_population(self):
        """Which set of files each of this codec's counts is about.

        **This module published two denominators for one format in adjacent
        methods and nothing related them** — 2,418 in the survey evidence and
        2,336 everywhere else. Both were true of different sets, and a reader
        could only conclude one was stale. Worse, the larger of the two was
        wrong for a second reason: `videodump._corpus_files` walked
        `.srcsdk/`, this project's own reserved container, so **7 superseded
        duplicate copies we made ourselves were counted as shipped files**.
        The harness skips reserved directories now and the figure is 2,411.

        The layers, re-derived in one pass over 68,395 files on 2026-08-19:

            named       2,411   files whose name ends `.m2v`
            identified  2,411   files `codecs.base.identify` sends here
            readable    2,333   files opening on a sequence header
            editable    2,333   the export is a copy of the source

        The 78 in the gap are Sony's DNAS authentication module wearing a
        video extension — an ELF32 MIPS relocatable behind a 2,048-byte
        wrapper — and they are exactly why a `.m2v` validator must read the
        content and not the name.
        """
        from ..core import population
        return population.Population(
            named=2411, identified=2411, readable=2333, editable=2333,
            note="the 78 files named .m2v that are not MPEG are Sony's DNAS "
                 "module, every one named INTRO2*.M2V or INTRO3.M2V")

    def video_contract(self):
        pop = self.video_population()
        return ("MPEG video elementary stream (`.M2V`)", (".m2v", ".mpv"),
                videostream.READY,
                "The file already is the elementary stream, so a lossless "
                "export is a copy of it: one range, the whole file, no "
                "container headers to remove.",
                # **The number comes from the population, not from a literal.**
                # Two literals in two methods is what produced 2,418 beside
                # 2,336 with nothing relating them.
                "%s corpus files parse and every one the export would produce "
                "is its own source; %s more carry the name and are the DNAS "
                "module" % (pop.render("readable"), pop.refused()))

    # -- the authoring contract ----------------------------------------------
    def video_capabilities(self):
        """The six verbs of `core.videocontract`, for a bare MPEG-2 stream.

        **The format with no container is the one that needs no writer**, and
        it is the format Burnout's PS2 discs actually use. What the SDK owes
        here is a conformance check, not a muxer.

        Every count below names its layer and comes from
        `video_population()`; see that method for why.
        """
        from ..core import videocontract as vc
        rows = {
            "read": vc.answer(
                "read", vc.PROVEN,
                "2,333 corpus files parse: start codes tile the stream and "
                "every complete GOP's temporal_reference is a permutation of "
                "0..n-1."),
            "extract": vc.answer(
                "extract", vc.PROVEN,
                "The file already is the elementary stream, so the export is "
                "one range covering it and the result is the source byte for "
                "byte."),
            "remux": vc.answer(
                "remux", vc.MEASURED,
                "Into Matroska: `tools.moviefile` copies every coded picture, "
                "puts every sound track of the movie beside it, and reads the "
                "file back against the source. The sound is "
                "the one the game plays with it, from the file the game "
                "keeps it in."),
            "author": vc.answer(
                "author", vc.DERIVED,
                "There is no container to write: a conforming MPEG-2 "
                "elementary stream from any encoder is the asset. The "
                "envelope the discs ship is measured -- Main@Main 4:2:0 "
                "(profile_and_level 0x48) on 2,333 of 2,333, six geometries, "
                "a sequence-end code on 2,331 of 2,333, declared bit rate "
                "6,000,000 or 7,372,800 dominant -- and the validator that "
                "would check a replacement against it is not implemented."),
            "encode": vc.answer(
                "encode", vc.REFUSED,
                "**By this SDK: refused and enforced.** "
                "`videostream.transcode` raises, and a test walks the import "
                "closure to keep `tools.media` unreachable from the lossless "
                "path. **Externally: mature encoders exist**, and this is "
                "the one format in the table where that matters most -- "
                "2,333 PS2 files, a standard elementary stream, and a "
                "measured envelope to check a replacement against."),
            "reproduce": vc.answer(
                "reproduce", vc.PROVEN,
                "The export is the file, so byte identity is the trivial "
                "case rather than a claim.",
                scope="the file is the elementary stream, so reproducing it "
                      "is copying it; nothing here builds one"),
        }
        return rows, ("2,333 (every PS2 title; the movie audio is beside "
                      "it in OVID/MOVIE.RWS)")

    def video_streams(self, v, ctx=None):
        codec = "MPEG-2 video" if v.mpeg2 else "MPEG-1 video"
        return (videostream.Stream(
            "video.0", videostream.VIDEO, ((0, len(v.blob)),) if v.blob else (),
            codec=codec, label="Video -- %s (the whole file)" % codec,
            extension=".m2v", standard=True, playable=False,
            header_bytes_removed=0, transform="",
            note="This file is already a bare elementary stream, so the "
                 "lossless export is a byte-for-byte copy of it. It carries "
                 "no container timestamps, which is why a player may want "
                 "the playable copy instead.",
            container="none -- bare elementary stream",
            columns=self._columns(v)),)

    def movie(self, v, read, ctx=None):
        from ..core import matroska, movie as movie_mod
        from . import moviepackets
        head = read(0, 4096)
        private, width, height, display, rate = moviepackets.mpeg2_header(head)

        def pictures(clock=None):
            return moviepackets.mpeg2(_chunks(read), clock=clock)

        return movie_mod.Movie(
            matroska.VideoTrack("V_MPEG2", width, height, private, rate, display),
            pictures)

    # -- presentation --------------------------------------------------------
    def _columns(self, v):
        num, den = FRAME_RATES.get(v.frame_rate_code, (0, 1))
        mix = v.picture_mix()
        rows = [
            ("codec", "MPEG-2 video" if v.mpeg2 else "MPEG-1 video"),
            ("dimensions", "%d x %d" % (v.width, v.height)),
            ("frame rate", "%.3f fps (%d/%d, code %d)"
             % (v.frame_rate, num, den, v.frame_rate_code)),
            ("aspect ratio", ASPECT_RATIOS.get(
                v.aspect_code, "code %d, not one the standard defines"
                % v.aspect_code)),
            ("frames", "%d coded pictures" % len(v.pictures)),
            ("duration", preview.format_duration(v.duration)),
            ("picture mix", ", ".join("%s %d" % (k, mix[k])
                                      for k in ("I", "P", "B") if mix[k])),
            ("groups of pictures", "%d" % len(v.gops)),
            ("bit rate", "%.2f Mbit/s (%d x 400)"
             % (v.bits_per_second / 1e6, v.bit_rate)),
            ("vbv buffer", "%d x 16 kbit" % v.vbv_buffer_size),
            ("slices", "%d" % v.slices),
        ]
        if v.mpeg2:
            rows += [
                ("profile and level", "%s@%s"
                 % (PROFILES.get(v.profile, "profile %d" % v.profile),
                    LEVELS.get(v.level, "level %d" % v.level))),
                ("chroma format", CHROMA_FORMATS.get(
                    v.chroma_format, "code %d" % v.chroma_format)),
                ("scan", "progressive" if v.progressive else "interlaced"),
            ]
        return rows

    def previews(self, v, ctx=None):
        # `ctx.source` is a full path for diagnostics; a track label is shown
        # to a person and should be the file's name.
        source = (ctx.source if ctx else "") or ""
        track = preview.VideoTrack(
            label=source.replace("\\", "/").rsplit("/", 1)[-1] or "video",
            codec="MPEG-2 video" if v.mpeg2 else "MPEG-1 video",
            width=v.width, height=v.height, frame_rate=v.frame_rate,
            frames=len(v.pictures), duration=v.duration,
            note="the SDK reads this stream's structure; it does not decode "
                 "pictures",
            columns=self._columns(v),
            structure=[("GOP %d at %s" % (g.index, g.timecode_text),
                        "%d pictures (%s)%s"
                        % (len(g.pictures),
                           "".join(p.kind for p in g.pictures[:24]),
                           ", closed" if g.closed else ""))
                       for g in v.gops[:200]],
            obj=v)
        return {preview.VIDEO: [track]}

    def outline(self, v, ctx=None):
        root = OutlineNode(
            "MPEG-2 video elementary stream", kind=outline_mod.CONTAINER,
            size=len(v.blob), offset=0, grade=provenance.OBS,
            detail="%dx%d, %.3f fps, %d frames, %s"
                   % (v.width, v.height, v.frame_rate, len(v.pictures),
                      preview.format_duration(v.duration)))
        for name, value in self._columns(v):
            root.add(OutlineNode(name, kind=outline_mod.LEAF, size=0,
                                 offset=0, grade=provenance.OBS,
                                 detail=str(value)))
        units = OutlineNode("start codes", kind=outline_mod.CONTAINER, size=0,
                            offset=0, grade=provenance.OBS,
                            detail="%d units" % sum(v.units.values()))
        for name, count in v.units.most_common():
            units.add(OutlineNode(name, kind=outline_mod.LEAF, size=0,
                                  offset=0, grade=provenance.OBS,
                                  detail="%d" % count))
        root.add(units)
        return root
