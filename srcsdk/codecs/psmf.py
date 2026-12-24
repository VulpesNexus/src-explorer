"""srcsdk.codecs.psmf — the PlayStation Portable movie (`.PMF`).

**A program stream with a 2,048-byte lid on it.** Burnout Legends and Burnout
Dominator ship 712 of these — `OVID/ETN.PMF`, `OVID/STN.PMF`, the per-title
`ICON1.PMF` on every UMD — and once the lid is off, the body is exactly what
`codecs.mpegps` already reads. This module is therefore small on purpose: it
establishes where the payload begins, hands the range to the demuxer, and adds
nothing to it.

The header, read field for field and no further
-----------------------------------------------
    +0   char[4]   "PSMF"
    +4   char[4]   a version in ASCII digits -- "0014" on 722 files,
                   "0012" on 10 (Burnout Legends' demo UMD)
    +8   u32be     payload offset. **2,048 on 712 of 712**, and the four bytes
                   there are `00 00 01 BA` on 712 of 712
    +12  u32be     payload size. `offset + size == file size` on 712 of 712

Everything else in those 2,048 bytes is a stream table this module does not
claim to read. There is a temptation to guess at it — the bytes near +0x50
look like timestamps and the pair at +0x5E looks like a stream count and an
entry stride — and the reason it is refused is that the demuxer below already
answers the question the table would: how many streams there are and what they
carry. A guessed table that agreed would add nothing, and a guessed table that
disagreed would have to be believed over a measurement. `spans()` reports the
header as carried, so its size is visible rather than quietly absorbed.

What the payload holds, measured over all 712
---------------------------------------------
  * **Video is H.264, and the stream says so rather than the container.** Every
    one of the 712 video streams begins `00 00 00 01 09 10` — an Annex B start
    code, then a NAL header whose low five bits are 9, an access unit
    delimiter — and the next unit is a sequence parameter set (`27 4D 40 15`:
    Main profile, level 2.1). `codecs.mpegps._identify_payload` recognizes that
    shape structurally, so the extracted stream gets `.264` because of what it
    contains and not because of the disc it came from.
  * **709 files are video-only**; 23 carry a private stream 1 as well.
  * **Those 23 are exactly why the private-header strip is tested and not
    assumed.** On PS2 program streams the first four bytes of a private payload
    are a constant header hiding an `SShd` or AC-3 magic. Here they read
    `00000000`, `00000129`, `00000096`, `000000c9` — a value that changes
    packet to packet with no magic behind it. So nothing is removed, the
    payload is exported verbatim under a neutral extension, and the codec says
    the substream framing is not established rather than inventing one.

`build()` is refused for the same reason `mpegps` refuses it, plus one of its
own: the header this module reads four fields of would have to be written
whole.
"""
import struct

from .base import Codec, register
from . import mpegps
from ..bin.binio import BinaryError
from ..core import outline as outline_mod
from ..core import preview, provenance, videostream
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"PSMF"
HEADER_FIELDS = 16          # what this module reads; the header is far longer
#: And two times of six bytes each, on the 90 kHz clock: the first picture's,
#: and the end of the last one. On 111 of 111 distinct movies written out and
#: read back, the range is the pictures' length exactly. The pack clock is
#: not: the bytes start up to 0.7 s before the first picture is due.
TIMES = 0x54
TIMES_SIZE = 12

CLAIMS = (
    provenance.Claim(
        "psmf.wrapper",
        "A `.PMF` is a 2,048-byte header followed by an MPEG program stream, "
        "and the header states where that stream starts and how long it is.",
        provenance.OBS, ("PSP ULES-00703 Retail", "PSP ULUS-10236 Retail",
                         "PSP ULJM-05242 Retail"),
        "712 of 712 corpus files: the u32be at +8 reads 2,048, the four bytes "
        "there are 00 00 01 BA, and offset + the u32be at +12 equals the file "
        "size exactly.",
        "python -m srcsdk.tools.videodump --corpus",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "psmf.h264",
        "PSMF video is H.264 Annex B, established by the stream's own NAL "
        "headers rather than by the container.",
        provenance.OBS, ("PSP ULES-00703 Retail", "PSP ULES-00750 Retail"),
        "The demuxed video stream of 712 of 712 files begins 00 00 00 01 09 "
        "10 -- start code, then NAL type 9, an access unit delimiter -- and "
        "continues into a sequence parameter set (NAL type 7) declaring Main "
        "profile at level 2.1.",
        "python -m srcsdk.tools.videodump --corpus --verify",
        witnesses=(provenance.BURNOUT,)),
)


class PsmfMovie(object):
    """The header's four measured fields, and the program stream beneath it."""

    __slots__ = ("size", "version", "payload_offset", "payload_size",
                 "program", "problem", "seconds")

    def __init__(self, size, version, payload_offset, payload_size,
                 program=None, problem="", seconds=0.0):
        self.size = size
        #: How long the movie lasts, by the header, or 0 when it does not say.
        self.seconds = seconds
        self.version = version
        self.payload_offset = payload_offset
        self.payload_size = payload_size
        #: A `mpegps.ProgramStream` whose offsets are **file** offsets, so an
        #: export seeks in the `.PMF` rather than in a copy of its payload.
        self.program = program
        self.problem = problem

    @property
    def declared_total(self):
        return self.payload_offset + self.payload_size

    @property
    def cut_short(self):
        """`(bytes the header counts, bytes held)` of a cut file, or None."""
        return (self.declared_total, self.size) \
            if self.declared_total > self.size else None

    def _asdict(self):
        return {"version": self.version, "payload_offset": self.payload_offset,
                "payload_size": self.payload_size}


@register
class PsmfCodec(Codec):
    name = "psmf"
    title = "PlayStation Portable movie (PSMF)"
    ext = (".pmf",)
    magic = MAGIC
    magic_offset = 0
    platform = "psp"
    #: The demux walks to the last pack of an 18 MB movie.
    needs_whole_file = True
    claims = CLAIMS

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        if blob[:4] != MAGIC:
            raise BinaryError(
                "not a PSMF: expected 'PSMF' at +0, found %s"
                % blob[:4].hex(" "), offset=0, path="psmf/magic")
        if len(blob) < HEADER_FIELDS:
            raise BinaryError("the file is %d bytes; the header alone is %d"
                              % (len(blob), HEADER_FIELDS), offset=0,
                              path="psmf/header")
        version = blob[4:8].decode("ascii", "replace")
        offset, size = struct.unpack(">2I", blob[8:16])
        first = int.from_bytes(blob[TIMES:TIMES + 6], "big")
        last = int.from_bytes(blob[TIMES + 6:TIMES + TIMES_SIZE], "big")
        seconds = (last - first) / 90000.0 \
            if len(blob) >= TIMES + TIMES_SIZE and last > first else 0.0
        movie = PsmfMovie(len(blob), version, offset, size, seconds=seconds)
        if offset + 4 > len(blob):
            movie.problem = ("the header says the movie starts at +%d and the "
                             "file is %d bytes" % (offset, len(blob)))
            return movie
        try:
            movie.program = mpegps.demux(blob, offset)
        except BinaryError as exc:
            movie.problem = str(exc)
            return movie
        mpegps.MpegPsCodec().read_video_headers(movie.program, blob)
        return movie

    # -- the video contract --------------------------------------------------
    def video_contract(self):
        return ("PlayStation Portable movie (`.PMF`)", (".pmf",),
                videostream.LOSSLESS,
                "The 2,048-byte header is stepped over and the program stream "
                "beneath it is demuxed by `codecs.mpegps`; the H.264 video "
                "comes out as an Annex B elementary stream, byte for byte.",
                "712 of 712 corpus files; every demuxed video stream opens on "
                "an H.264 access unit delimiter")

    def video_population(self):
        """Which set of files each of this codec's counts is about.

        Re-derived in one pass over 68,395 files on 2026-08-19, with the
        reserved `.srcsdk/` containers excluded:

            named       713   files whose name ends `.pmf`
            identified  713   files `codecs.base.identify` sends here
            readable    712   files opening on the `PSMF` magic
            editable    712   the demuxed video exports byte for byte

        The one in the gap is `B4Extern.pmf`, which is not a PSMF.
        """
        from ..core import population
        return population.Population(
            named=713, identified=713, readable=712, editable=712,
            note="B4Extern.pmf on the Burnout Revenge Xbox 360 prototype "
                 "wears the name and is not a PSMF")

    # -- the authoring contract ----------------------------------------------
    def video_capabilities(self):
        """The six verbs of `core.videocontract`, for a PSP `.PMF`.

        **Burnout-relevant, unlike the program stream it is built on**: 712
        of 712 corpus PSMF sit in Burnout Legends and Burnout Dominator build
        directories, 456 and 256. (476 and 256 before the reserved-directory
        correction: all 20 superseded copies were in one Burnout Legends demo
        build, so the whole adjustment lands on that title.)
        """
        from ..core import videocontract as vc
        rows = {
            "read": vc.answer(
                "read", vc.PROVEN,
                "**713 corpus files carry the `.pmf` name and 712 are "
                "PSMF.** The 713th is `B4Extern.pmf` on the Burnout Revenge "
                "Xbox 360 prototype (6,738,344 bytes, opening `00 00 00 01 "
                "00 00 63 B4`, the ASCII `Static` at +16): it is not a PSMF, "
                "nothing in the SDK parses it -- `gen2streamed` sniffs it "
                "and then refuses, *\"no streaming unit tiles the head of "
                "this file\"* -- and the extension rule hands it to this "
                "codec, which declines it by magic before reading a field. "
                "That is the documented behavior for a file wearing a name, "
                "not a claim about it. Of the 712: the declared total equals "
                "the file size and the payload at 0x800 is a program stream. "
                "**Corrected 2026-08-19; the superseded figures were 733 and "
                "732.** They were not stale and they were not names: "
                "`videodump._corpus_files` walked `.srcsdk/`, so **20 "
                "superseded duplicate copies this project made itself** were "
                "counted as shipped files. The harness skips reserved "
                "directories now. See `video_population()`."),
            "extract": vc.answer(
                "extract", vc.PROVEN,
                "Every demuxed video stream opens on an H.264 access unit "
                "delimiter and is exported as Annex B, byte for byte. The "
                "audio run is exported byte for byte too, with its framing "
                "declared unstated -- it is ATRAC3+ behind a four-byte "
                "header, measured but not yet named by the codec."),
            "remux": vc.answer(
                "remux", vc.MEASURED,
                "Into Matroska: `tools.moviefile` copies every coded picture, "
                "puts every sound track of the movie beside it, and reads the "
                "file back against the source. Nothing here writes a PSMF."),
            "author": vc.answer(
                "author", vc.NOT_ATTEMPTED,
                "Three structures a writer must emit are read and not "
                "modeled as writable: the 16-byte stream descriptors at "
                "0x80, the two 6-byte 90 kHz timestamps at 0x54 and 0x5A, "
                "and the entry-point map carried in a private-stream-2 "
                "packet. The last of those is the one nobody has measured "
                "well enough to regenerate, so this is *not attempted* "
                "rather than derived. External PSP encoders exist and would "
                "supply the elementary streams; what the SDK would owe is "
                "the header and the index."),
            "encode": vc.answer(
                "encode", vc.REFUSED,
                "**By this SDK: refused and enforced**, by the same rule as "
                "every other format. **Externally: split.** H.264 encoders "
                "are everywhere; ATRAC3plus has no public encoder, so the "
                "audio half is blocked outside this SDK as well as inside "
                "it."),
            "reproduce": vc.answer(
                "reproduce", vc.NOT_ATTEMPTED,
                "The entry-point map and the pack scheduling underneath it "
                "have not been measured for reproducibility, so nothing here "
                "can say whether byte identity is reachable."),
        }
        return rows, "712 (Burnout Legends and Burnout Dominator, PSP)"

    def video_streams(self, movie, ctx=None):
        if movie.program is None:
            return ()
        streams = mpegps.MpegPsCodec().video_streams(movie.program, ctx)
        # Same ranges, same bytes — only the container's name changes, and it
        # must, because a sidecar that said "MPEG program stream" for a file
        # the user opened as a `.PMF` would be describing the wrong artifact.
        for stream in streams:
            stream.container = self.title
        return streams

    def movie(self, movie, read, ctx=None):
        if movie.program is None:
            return None
        return mpegps.MpegPsCodec().movie(movie.program, read, ctx)

    # -- validate ------------------------------------------------------------
    def validate(self, movie, ctx=None):
        c = Checker(self.name)
        c.error(not movie.problem, "HEADER", movie.problem or "header read",
                claim="psmf.wrapper")
        c.error(movie.program is not None, "NO_PROGRAM_STREAM",
                "no MPEG program stream was found at the declared offset",
                claim="psmf.wrapper")
        c.error(movie.declared_total == movie.size, "SIZE",
                "the header declares %d + %d = %d bytes and the file is %d"
                % (movie.payload_offset, movie.payload_size,
                   movie.declared_total, movie.size),
                claim="psmf.wrapper")
        c.note("VERSION", "PSMF version %r" % movie.version,
               claim="psmf.wrapper")
        if movie.program is not None:
            inner = mpegps.MpegPsCodec().validate(movie.program, ctx)
            # The inner report's issues are this file's issues: a desync in
            # the program stream is a problem with the `.PMF`, and a caller
            # that only reads the outer report must see it.
            for issue in inner.issues:
                c.report.issues.append(issue)
            for key, value in inner.stats.items():
                c.report.stats[key] = c.report.stats.get(key, 0) + value
            for track in movie.program.video_tracks:
                first = track.first_payload
                c.warn(mpegps._h264_first_nal(first) is not None, "NOT_H264",
                       "the video stream opens %s, which is not an H.264 "
                       "access unit; it still exports byte-exact"
                       % (first[:6].hex(" ") or "(empty)"),
                       claim="psmf.h264")
        c.unmodelled(min(movie.payload_offset, movie.size),
                     "the PSMF header past its first sixteen bytes and its "
                     "two times -- a stream table this codec does not claim "
                     "to read")
        rep = c.done()
        rep.stats["bytes_total"] = movie.size
        rep.stats["header_bytes"] = movie.payload_offset
        if movie.program is not None:
            rep.stats["streams"] = len(movie.program.tracks)
            rep.stats["video_streams"] = len(movie.program.video_tracks)
        return rep

    # -- spans ---------------------------------------------------------------
    def spans(self, movie, blob, ctx=None):
        from ..core import spans as spans_mod
        led = spans_mod.SpanLedger(len(blob), self.name)
        if movie.size >= HEADER_FIELDS:
            led.own(0, HEADER_FIELDS, "psmf/header", grade=provenance.OBS,
                    claim="psmf.wrapper")
        if movie.seconds:
            led.own(TIMES, TIMES_SIZE, "psmf/header", grade=provenance.OBS,
                    claim="psmf.wrapper")
        if movie.program is not None:
            for track in movie.program.tracks.values():
                owner = "psmf/%s" % track.key
                for offset, length in track.ranges:
                    led.own(offset, length, owner, grade=provenance.OBS,
                            claim="psmf.wrapper")
        return led.seal(owner="psmf/(stream table, PES headers and padding)")

    # -- presentation --------------------------------------------------------
    def previews(self, movie, ctx=None):
        if movie.program is None:
            return {}
        out = mpegps.MpegPsCodec().previews(movie.program, ctx)
        for track in out.get(preview.VIDEO, ()):
            track.duration = movie.seconds or track.duration
        return out

    def outline(self, movie, ctx=None):
        root = OutlineNode(
            self.title, kind=outline_mod.CONTAINER, size=movie.size, offset=0,
            grade=provenance.OBS,
            detail="version %s, %d-byte header" % (movie.version,
                                                   movie.payload_offset))
        for name, value in (("magic", "PSMF"),
                            ("version", movie.version),
                            ("payload offset", "%d" % movie.payload_offset),
                            ("payload size", "%d" % movie.payload_size)):
            root.add(OutlineNode(name, kind=outline_mod.LEAF, size=0, offset=0,
                                 grade=provenance.OBS, detail=str(value)))
        if movie.program is not None:
            inner = mpegps.MpegPsCodec().outline(movie.program, ctx)
            root.add(inner)
        return root
