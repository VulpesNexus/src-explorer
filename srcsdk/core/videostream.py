"""
srcsdk.core.videostream — extraction and transcoding are two different verbs.

    streams = codec.video_streams(obj)            # what this file holds
    out = videostream.write(streams[0], src, dst) # the bytes, unchanged
    videostream.transcode(...)                    # raises. Always.

**The rule this module exists to make structural.** A preservation export may
never invoke a decoder or an encoder. Not "should not" — *may not*, and the
way that is enforced here is that the lossless path has nothing to invoke: it
is `seek`, `read`, `write` over a list of source byte ranges, and `transcode()`
is a function whose entire body raises. `tools.media` (which shells out to
FFmpeg for a container change) is deliberately **not** imported from this
module, and a test asserts that it never becomes so.

Why byte ranges and not payloads
--------------------------------
A `Stream` carries `[(offset, length)]` into the source file, never a copy of
the bytes. Three things fall out of that and none of them is incidental:

  * **A 251 MB movie costs a list, not 176 MB of payload.** `DJ.PSS` on the
    Burnout 3 PAL demo disc holds 176,254,893 bytes of video across 74,000
    packets; concatenating it to describe it would have made the Explorer
    unusable on exactly the files a video panel exists for.
  * **The export is checkable.** "These 74,000 ranges, in this order" is a
    claim a test can verify against the file without trusting this module's
    own writer, and `sidecar()` publishes it.
  * **Truncation cannot hide.** A range past the end of what was read is a
    stated problem rather than a short file nobody noticed.

What "lossless" is allowed to mean
----------------------------------
Two things, and they are not the same, so `Stream` says which:

  * **Identity.** The exported bytes are a concatenation of source ranges.
    `header_bytes_removed == 0` and `transform == ""`.
  * **A declared structural transform.** A container's own per-packet headers
    are removed because the elementary stream is defined as what is left --
    MPEG program-stream PES headers are the case that matters here. The count
    is recorded, the sentence is recorded, and both are testable from the
    source: `sum(payload) + sum(headers) == sum(packet)`.

Anything that would need a picture decoded is neither, and the honest answer is
that the SDK does not do it. That is what `NEEDS_CODEC` and `UNKNOWN` are for
in the survey below: a container whose video payload cannot yet be delimited is
reported as such rather than exported approximately.

Stdlib-only.
"""
import collections
import hashlib
import json
import os

from . import atomicwrite, provenance

#: What a stream carries. `OTHER` is for a stream a container enumerates and
#: this SDK has not classified — it is a real answer, not a placeholder.
VIDEO = "video"
AUDIO = "audio"
OTHER = "other"
KINDS = (VIDEO, AUDIO, OTHER)

#: The two verbs. Only the first exists as an implementation.
EXTRACTION = "extraction"
TRANSCODE = "transcode"

#: How completely the SDK can serve a video-bearing container. Ordered
#: strongest first, and every one of them is a statement about *this codebase*,
#: not about the format.
#:
#:   READY        the file already **is** a standard container; a lossless
#:                export is a byte copy and a player opens the result
#:   LOSSLESS     the SDK can delimit the elementary stream and export it
#:                byte-exact
#:   NEEDS_CODEC  the container is recognized and its video payload cannot yet
#:                be delimited without guessing
#:   UNKNOWN      not recognized
READY = "ready"
LOSSLESS = "lossless-extraction"
NEEDS_CODEC = "needs-codec-work"
UNKNOWN = "unknown"
DISPOSITIONS = (READY, LOSSLESS, NEEDS_CODEC, UNKNOWN)

#: The extension for a payload this SDK can extract intact and cannot name.
#:
#: **Deliberately neutral.** Giving a proprietary bitstream a codec's extension
#: because the UI looks tidier with one is how a file that is not an `.m2v`
#: ends up in an archive called `.m2v`, and nothing downstream can tell. A
#: `.bin` beside a sidecar states exactly as much as is known.
NEUTRAL_EXT = ".bin"


class TranscodeRefused(Exception):
    """`transcode()` was called. It is not implemented and will not be."""


class Stream(object):
    """One elementary stream inside a container, addressed by byte range.

    Everything here is either read out of the container or left empty. In
    particular `codec` is empty when the container does not name one --
    inventing a codec id to fill a column is how a guess becomes a fact two
    modules later.
    """

    __slots__ = ("key", "kind", "codec", "label", "extension", "standard",
                 "playable", "ranges", "header_bytes_removed", "transform",
                 "note", "container", "columns", "truncated")

    def __init__(self, key, kind, ranges, codec="", label="", extension="",
                 standard=False, playable=False, header_bytes_removed=0,
                 transform="", note="", container="", columns=(),
                 truncated=False):
        if kind not in KINDS:
            raise ValueError("unknown stream kind %r" % (kind,))
        self.key = key
        self.kind = kind
        #: The stream's own codec, when the container states one. Empty is a
        #: measurement, not a gap.
        self.codec = codec
        self.label = label or key
        #: `.m2v`, `.ac3`, or `NEUTRAL_EXT` when the payload is not identified
        #: well enough to justify a name.
        self.extension = extension or NEUTRAL_EXT
        #: Is the exported file a standard elementary stream / container?
        self.standard = bool(standard)
        #: Will a conventional player open the exported file unaided?
        self.playable = bool(playable)
        #: `[(offset, length)]` into the source, **in stream order**.
        self.ranges = tuple(ranges)
        #: Container bytes dropped ahead of each payload. 0 means identity.
        self.header_bytes_removed = int(header_bytes_removed)
        #: The sentence naming the structural transform, when there is one.
        self.transform = transform
        self.note = note
        self.container = container
        #: `[(field, value)]` — what the container declares about this stream.
        self.columns = tuple(columns)
        #: The ranges describe more bytes than were read.
        self.truncated = bool(truncated)

    # -- derived -------------------------------------------------------------
    @property
    def byte_length(self):
        return sum(n for _o, n in self.ranges)

    @property
    def packet_count(self):
        return len(self.ranges)

    @property
    def contiguous(self):
        """Is the payload one unbroken run of the source?

        False for every multiplexed container, which is the point: it is the
        difference between "copy a slice" and "demux", and a caller that
        assumes the first would silently truncate the second.
        """
        at = None
        for offset, length in self.ranges:
            if at is not None and offset != at:
                return False
            at = offset + length
        return True

    @property
    def demux_required(self):
        return not self.contiguous or self.header_bytes_removed > 0

    @property
    def byte_preserving(self):
        """Are the exported bytes exactly the source bytes they came from?

        True by construction: `extract()` and `extract_to()` copy `ranges`
        verbatim and this module owns no code that alters a byte.
        `header_bytes_removed` describes bytes that are *not in a range* — it
        never describes a byte being changed.

        **What this property does not say.** It is a statement about the copy,
        not about the ranges. If a codec computes a range wrongly, the copy of
        that wrong range is still verbatim and this stays `True` — which is
        what happened to `codecs.xmv` up to 2026-08-19, when every sidecar
        written asserted it while 52 files were being exported four bytes
        early per packet. So it is a design invariant, not evidence.
        `verify()` is the evidence: it re-reads what was written and compares
        it against the source ranges again.
        """
        return True

    @property
    def span(self):
        """`(first_offset, last_end)`, or `(0, 0)` for an empty stream."""
        if not self.ranges:
            return (0, 0)
        return (self.ranges[0][0], self.ranges[-1][0] + self.ranges[-1][1])

    def summary(self):
        what = self.codec or "unidentified payload"
        return "%s, %s in %d packet%s" % (
            what, _bytes(self.byte_length), self.packet_count,
            "" if self.packet_count == 1 else "s")

    def filename(self, stem):
        """`stem` plus this stream's extension, disambiguated by key."""
        return "%s.%s%s" % (stem, self.key.replace(".", "_"), self.extension)

    def __repr__(self):
        return "Stream(%s, %s, %s)" % (self.key, self.kind, self.summary())


class Extraction(object):
    """The result of a lossless export: what was written, and what it is.

    `mode` is always `EXTRACTION`. There is no code path in this module that
    can produce an `Extraction` with any other mode, which is the point of the
    field: a caller that shows the user "extraction" is reading a value rather
    than repeating a promise.
    """

    __slots__ = ("stream", "mode", "path", "bytes_written", "sha256",
                 "source", "byte_preserving", "note", "verification")

    def __init__(self, stream, path="", bytes_written=0, sha256="", source="",
                 note=""):
        self.stream = stream
        self.mode = EXTRACTION
        self.path = path
        self.bytes_written = bytes_written
        self.sha256 = sha256
        self.source = source
        self.byte_preserving = True
        #: A `Verification` when the export was read back, else `None`. The
        #: sidecar reports which of the two it is rather than assuming one.
        self.verification = None
        self.note = note

    def __repr__(self):
        return "Extraction(%s, %d bytes)" % (self.stream.key,
                                             self.bytes_written)


# ---- the lossless path -----------------------------------------------------
#
# Three functions, no decoder, no subprocess, no import of `tools.media`.

def extract(stream, blob):
    """`bytes` — the stream's payload, concatenated in stream order.

    Raises `ValueError` rather than returning a short file if a range lies
    past the end of `blob`. A silently truncated preservation export is worse
    than a refused one: it is indistinguishable from a complete file.
    """
    out = bytearray()
    for offset, length in stream.ranges:
        end = offset + length
        if end > len(blob):
            raise ValueError(
                "%s: packet at +%d runs to +%d, past the %d bytes available. "
                "The source was read only in part, so no export from it can "
                "be called byte-exact." % (stream.key, offset, end, len(blob)))
        out += blob[offset:end]
    return bytes(out)


def extract_to(stream, fh, out, chunk=1 << 20):
    """Copy the stream from an open, seekable `fh` to an open `out`.

    Returns `(bytes_written, sha256_hex)`. Streaming rather than assembling:
    the largest stream in the corpus is 176 MB and the largest container is
    251 MB, and an export that needs both resident at once is an export that
    fails on the files it is for.
    """
    digest = hashlib.sha256()
    written = 0
    for offset, length in stream.ranges:
        fh.seek(offset)
        left = length
        while left > 0:
            data = fh.read(min(chunk, left))
            if not data:
                raise ValueError(
                    "%s: the source ended inside the packet at +%d, %d bytes "
                    "short. Nothing was written past this point."
                    % (stream.key, offset, left))
            out.write(data)
            digest.update(data)
            written += len(data)
            left -= len(data)
    return written, digest.hexdigest()


def write(stream, source, out_path, verified=True):
    """Write `stream` to `out_path`. `source` is a path or a bytes blob.

    The one entry point a UI should use. Returns an `Extraction`.

    With `verified` — the default — the file is read back off disk and
    compared against the source ranges before this returns, and a mismatch
    raises `VerificationFailed` instead of yielding a path. It costs one extra
    read of the export and one of the ranges. An export nobody read back is
    one whose "lossless" is a promise rather than a measurement, and this SDK
    has already shipped a sidecar asserting the promise while it was false.
    Pass `verified=False` only where the caller runs `verify()` itself.

    An in-memory `source` is compared in memory, which is the same check
    without the second read.
    """
    if isinstance(source, (bytes, bytearray, memoryview)):
        blob = extract(stream, source)
        with atomicwrite.staged(out_path) as out:
            out.write(blob)
        result = Extraction(stream, out_path, len(blob),
                            hashlib.sha256(blob).hexdigest(), "(in memory)")
        if verified:
            with open(out_path, "rb") as back:
                written = back.read()
            digest = hashlib.sha256(written).hexdigest()
            first = -1
            if written != blob:
                first = next((i for i, (x, y) in enumerate(zip(written, blob))
                              if x != y), min(len(written), len(blob)))
            result.verification = Verification(
                stream, out_path, "(in memory)", len(blob), digest,
                result.sha256, first)
            if not result.verification.ok:
                raise VerificationFailed(
                    "%s: the export at %s does not reproduce the ranges it "
                    "was built from; first difference at +%d."
                    % (stream.key, out_path, first))
        return result
    with open(source, "rb") as fh:
        with atomicwrite.staged(out_path) as out:
            written, digest = extract_to(stream, fh, out)
    result = Extraction(stream, out_path, written, digest, source)
    if verified:
        result.verification = verify(stream, source, out_path)
    return result


class VerificationFailed(Exception):
    """A written export did not match the source ranges it came from."""


class Verification(object):
    """The result of re-reading an export and comparing it to its source.

    Made by `verify()`. `ok` is the whole answer; the rest is what makes the
    answer checkable by somebody who was not there.
    """

    __slots__ = ("stream", "path", "source", "bytes_compared", "sha256",
                 "source_sha256", "first_difference", "ok")

    def __init__(self, stream, path, source, bytes_compared, sha256,
                 source_sha256, first_difference):
        self.stream = stream
        self.path = path
        self.source = source
        self.bytes_compared = bytes_compared
        self.sha256 = sha256
        self.source_sha256 = source_sha256
        #: Offset **within the export** of the first differing byte, or -1.
        self.first_difference = first_difference
        self.ok = (first_difference < 0 and sha256 == source_sha256)

    def __repr__(self):
        return "Verification(%s, %s)" % (self.stream.key,
                                         "ok" if self.ok else "MISMATCH")


def verify(stream, source, out_path, chunk=1 << 20, strict=True):
    """Re-read `out_path` and compare it against `stream`'s source ranges.

    Returns a `Verification`. With `strict`, a mismatch raises
    `VerificationFailed` rather than being returned quietly, because a caller
    that ignores a return value would otherwise publish a file this function
    has just found to be wrong.

    **What this measures, exactly.** That the bytes on disk are the bytes at
    `stream.ranges` in `source`. Nothing more. It is deliberately not the
    digest `write()` already computed: that one was taken from the buffer on
    its way out, so it cannot see a short write, a truncating filesystem, a
    file another process replaced, or an export written from a source other
    than the one it names.

    **What it cannot measure.** Whether the ranges are the right ranges. A
    codec that delimits a stream wrongly produces a file that verifies
    perfectly against its own mistake. That question belongs to the codec's
    own structural oracles — and in the one case where this SDK got a
    delimiter wrong, neither a readback nor the container's size identity saw
    it; the frame walk did. See `codecs.xmv`.
    """
    digest = hashlib.sha256()
    src_digest = hashlib.sha256()
    first = -1
    compared = 0
    with open(out_path, "rb") as out, open(source, "rb") as fh:
        for offset, length in stream.ranges:
            fh.seek(offset)
            left = length
            while left > 0:
                want = min(chunk, left)
                a = fh.read(want)
                if not a:
                    raise ValueError(
                        "%s: the source ended inside the range at +%d, %d "
                        "bytes short, so nothing can be verified against it."
                        % (stream.key, offset, left))
                b = out.read(len(a))
                src_digest.update(a)
                digest.update(b)
                if first < 0 and a != b:
                    where = min(len(a), len(b))
                    for i, (x, y) in enumerate(zip(a, b)):
                        if x != y:
                            where = i
                            break
                    first = compared + where
                compared += len(a)
                left -= len(a)
        tail = out.read(1)
    if tail and first < 0:
        first = compared
    result = Verification(stream, out_path, source, compared,
                          digest.hexdigest(), src_digest.hexdigest(), first)
    if strict and not result.ok:
        raise VerificationFailed(
            "%s: the export at %s does not reproduce its source ranges. "
            "First difference at +%d of %d bytes compared; export sha256 %s, "
            "source-range sha256 %s.%s"
            % (stream.key, out_path, result.first_difference, compared,
               result.sha256, result.source_sha256,
               "  The export is longer than the ranges it claims."
               if tail else ""))
    return result


def transcode(*_args, **_kw):
    """**Not implemented, and its absence is the feature.**

    The SDK holds no video encoder. If it held one, "export" would have two
    meanings and a file produced by the second would be indistinguishable from
    the asset afterward — which is the failure the whole preservation
    discipline exists to prevent. A container change with no re-encode is a
    different operation and lives in `tools.media.remux`, which names the
    FFmpeg command it ran so the claim can be checked.
    """
    raise TranscodeRefused(
        "This SDK does not transcode. Lossless extraction copies the "
        "compressed stream the disc holds; changing the container without "
        "re-encoding is tools.media.remux; and re-encoding video is not "
        "something the SDK does at all, so a menu item for it would be a "
        "promise nothing here can keep.")


# ---- side-car --------------------------------------------------------------

#: Ranges written in full below this count; above it the sidecar states the
#: count and the span and says it elided them. A 74,000-entry array in a JSON
#: file beside a movie is not documentation, it is a second copy of the index.
SIDECAR_RANGE_LIMIT = 4096


def sidecar(stream, extraction=None, source="", limit=SIDECAR_RANGE_LIMIT):
    """The metadata document for an extracted stream, as a dict.

    **Only what the parser established.** Every value here was read out of the
    container or computed from its byte ranges; nothing is inferred, and a
    field the container does not state is absent rather than guessed.
    """
    from .. import __version__
    doc = collections.OrderedDict()
    doc["sdk"] = "srcsdk %s" % __version__
    doc["operation"] = EXTRACTION
    doc["byte_preserving"] = True
    #: **The scope of the word above, in the document itself.** `True` says
    #: the payload bytes are the source bytes; it does not say the container
    #: can be rebuilt from this file. Everything a container states about a
    #: packet other than where its payload lies — durations, frame counts,
    #: codec configuration words, the chain of sizes that links packets — is
    #: outside these ranges and is not carried here. A reader who took
    #: `byte_preserving` to mean "reproduces the original" would be wrong on
    #: every multiplexed format in this SDK, so the document says so.
    doc["payload_bytes_preserved"] = True
    doc["container_reconstructable_from_this"] = False
    doc["source"] = os.path.basename(source or (extraction.source
                                                if extraction else ""))
    doc["container"] = stream.container
    doc["stream"] = stream.key
    doc["kind"] = stream.kind
    if stream.codec:
        doc["codec"] = stream.codec
    doc["elementary_stream"] = bool(stream.standard)
    doc["independently_playable"] = bool(stream.playable)
    doc["extension"] = stream.extension
    doc["byte_length"] = stream.byte_length
    doc["packet_count"] = stream.packet_count
    doc["contiguous"] = stream.contiguous
    doc["demux_required"] = stream.demux_required
    doc["container_header_bytes_removed_per_packet"] = \
        stream.header_bytes_removed
    if stream.transform:
        doc["structural_transform"] = stream.transform
    if stream.note:
        doc["note"] = stream.note
    if stream.truncated:
        doc["truncated"] = ("the source was read only in part; these ranges "
                            "describe more bytes than were available")
    declared = collections.OrderedDict()
    for name, value in stream.columns:
        declared[name] = value
    if declared:
        doc["declared"] = declared
    first, last = stream.span
    doc["source_span"] = {"first_offset": first, "last_end": last}
    if stream.packet_count <= limit:
        doc["source_ranges"] = [[o, n] for o, n in stream.ranges]
    else:
        doc["source_ranges"] = None
        doc["source_ranges_elided"] = (
            "%d ranges; over the %d-entry limit, so the span above stands in "
            "for them" % (stream.packet_count, limit))
    if extraction is not None:
        doc["bytes_written"] = extraction.bytes_written
        doc["sha256"] = extraction.sha256
        #: Measured, or admittedly not taken. The two are different claims and
        #: a sidecar that showed only the first would be asserting the second.
        checked = getattr(extraction, "verification", None)
        if checked is not None:
            doc["verified"] = collections.OrderedDict((
                ("read_back", True),
                ("ok", checked.ok),
                ("bytes_compared", checked.bytes_compared),
                ("export_sha256", checked.sha256),
                ("source_range_sha256", checked.source_sha256),
            ))
        else:
            doc["verified"] = {
                "read_back": False,
                "note": "the export was not read back; the digest above was "
                        "taken from the buffer on its way out, so it cannot "
                        "see a short or replaced write",
            }
    return doc


def write_sidecar(stream, out_path, extraction=None, source=""):
    """Write `sidecar()` beside an export as `<out_path>.json`."""
    path = out_path + ".json"
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(sidecar(stream, extraction, source), fh, indent=2)
        fh.write("\n")
    return path


# ---- the survey ------------------------------------------------------------

Surveyed = collections.namedtuple(
    "Surveyed", "container extensions disposition codec sentence evidence")

#: Video-bearing containers this SDK has **looked at** and cannot serve from a
#: codec, with the reason. The rows above these are derived from the registry;
#: these are declared, because a container with no codec has nothing to derive
#: from — and leaving it out of the survey entirely would report a blind spot
#: as an empty set.
_DECLARED = (
    # **Corrected 2026-08-19, and the superseded sentence is kept because the
    # error is easy to make again.** This row read: *"The file already is a
    # standard ASF container: video, audio and index in a box every player
    # opens. A lossless export is a byte copy under the extension the content
    # deserves, so no demux is needed and none is offered."* The first
    # sentence is a fact about the file and stands; the second described the
    # **operating system**. Copying a file preserves its bytes on every file
    # on the machine, and `codecs.base.identify()` returns None for every ASF
    # here, so the SDK offers no operation at all — which is why
    # `core.videocontract` reads NOT ATTEMPTED on both read verbs and this
    # sentence had to stop implying an export. One fact, two owners, and they
    # disagreed until somebody read them together.
    Surveyed(
        "ASF / WMV (Xbox 360 `.xmv`)", (".xmv", ".wmv", ".asf"), READY, "",
        "The file already is a standard ASF container: video, audio and index "
        "in a box every player opens, so nothing needs demuxing. **This SDK "
        "offers no ASF operation** -- no codec claims the extensions, nothing "
        "parses an ASF object, and mature external tools serve the format. "
        "The disposition here is a statement about the file; what the SDK can "
        "do with it is `core.videocontract`, which reads NOT ATTEMPTED.",
        "846 corpus files open with the ASF header GUID 75B22630-668E-11CF, "
        "540 of them named `*.xmv*`; `core.identify` names them by it and no "
        "codec reads one."),
    # **The XMV audio row is gone, and its removal is the finding.** It read
    # NEEDS_CODEC on the strength of "the per-packet size field is not a byte
    # count — 101, 132, 100 against 90,112-byte packets". Those three numbers
    # are the packet *duration* in milliseconds, one field earlier; the audio
    # size is the next slot along, and 101 ms of 44.1 kHz stereo 16-bit is the
    # 17,816 bytes it states. `codecs.xmv` exports the track.
    # **The `.mvi` row left this list on 2026-08-19, because `codecs.mvi` was
    # written.** It stood at UNKNOWN with the note *"No codec in this SDK
    # claims it, so the SDK reads nothing at run time — which is a statement
    # about this codebase and not about the format"*, which was exactly right
    # and is now false. `survey()` derives the row from the codec, so leaving
    # a declared copy here would report the format twice and at two
    # dispositions.
)


def video_codecs():
    """`[Codec]` — every registered codec that declares a video contract.

    **The one answer to "is this a video codec?"**, and it is derived: a codec
    joins by writing `video_contract()`, not by being added to a list. The
    survey and the corpus harness both ask here, which is the point — they
    disagreed before, and the disagreement was invisible because the weaker
    predicate is a superset.

    `video_streams()` is *not* the question. `codecs.base.Codec` defines it, so
    `getattr(codec, "video_streams", None)` is true of all 26 registered
    codecs; a harness filtering on it walks the whole corpus with every reader
    to find the files four of them claim. `video_contract` is declared only by
    a codec that means it.
    """
    from ..codecs import base as codec_base
    return [c for c in codec_base.registry()
            if getattr(c, "video_contract", None) is not None]


def is_video_codec(codec):
    """Does `codec` claim to serve a video-bearing container?"""
    return codec is not None and getattr(codec, "video_contract", None)         is not None


def survey():
    """`[Surveyed]` — every video-bearing container and how far the SDK gets.

    Derived from the codec registry wherever a codec exists, so a new video
    codec appears here by being written rather than by being added to a list.
    """
    rows = []
    for codec in video_codecs():
        label, exts, disposition, sentence, evidence = codec.video_contract()
        rows.append(Surveyed(label, tuple(exts), disposition, codec.name,
                             sentence, evidence))
    rows.extend(_DECLARED)
    order = {d: i for i, d in enumerate(DISPOSITIONS)}
    rows.sort(key=lambda r: (order.get(r.disposition, 9), r.container))
    return rows


def format_survey():
    lines = []
    for row in survey():
        lines.append("%-34s %-18s %-14s %s"
                     % (row.container, "/".join(row.extensions) or "(magic)",
                        row.disposition, row.codec or "-"))
    return "\n".join(lines)


# ---- helpers ---------------------------------------------------------------

def _bytes(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.1f %s" % (n, unit) if unit != "B" else "%d B" % n
        n /= 1024.0
    return "%d B" % n


def coalesce(ranges):
    """Merge adjacent `(offset, length)` pairs. Order preserving.

    Used only where a caller wants the *shape* of a stream; extraction never
    needs it, because copying 74,000 adjacent ranges and copying one merged
    range write the same bytes.
    """
    out = []
    for offset, length in ranges:
        if out and out[-1][0] + out[-1][1] == offset:
            out[-1] = (out[-1][0], out[-1][1] + length)
        else:
            out.append((offset, length))
    return tuple(out)


#: The grade every claim in this module's codecs carries: a byte range read out
#: of a container's own headers is an observation, not an inference.
GRADE = provenance.OBS
