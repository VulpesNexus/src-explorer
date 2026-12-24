r"""
srcsdk.codecs.xmvaudio — replacing an Xbox XMV's PCM track, and nothing else.

    need = xmvaudio.requirements(path)          # what PCM this file will take
    plan = xmvaudio.plan(path, "speech.wav")    # admissible? if not, why not?
    out  = xmvaudio.write(plan, "NEW.XMV")      # only the audio bytes moved

**This is a range overwrite, not a muxer.** The output is the source file with
the declared audio runs of one track replaced in place; every other byte --
the file header, every packet header, the `next_packet_size` chain, the video
word, the per-packet durations, the frame headers, the WMV2 extradata word,
the zero padding and the whole video payload — is copied from the source
unexamined. That is the entire design, and it is what makes the strongest
property this SDK can offer for an authored container available at all:

    the output differs from the input **only inside declared audio ranges**,

which `examine()` proves after every write, by streaming the two files against
each other and requiring every differing byte to fall inside a range the plan
named.

Why equal duration, and what "equal" means mechanically
-------------------------------------------------------
The per-packet audio size is a function of the packet *durations* alone::

    size(i) = floor(cum_ms(i)   * rate / 1000) * block
            - floor(cum_ms(i-1) * rate / 1000) * block

-- `xmv.audio_size_for`, exact on 5,681 of 5,681 corpus packets. So a
replacement that covers the same timeline needs exactly the same bytes in
exactly the same places, every packet keeps its size, and the chain of
`next_packet_size` values keeps its values. Nothing has to be re-quantized and
nothing has to move.

A replacement of a *different* duration is a different operation: the audio
byte counts change, so the packet sizes change, and **every corpus packet size
is a multiple of 4,096** — so the sizes would have to be re-quantized and the
whole size chain rewritten. That is a writer, not a splice, and it is
deliberately not here. `REFUSALS` names it.

So admissibility is arithmetic, not approximation:

  * the source parses, tiles its own file, and its frame walk tiles;
  * it declares **exactly one** audio track and that track is linear PCM;
  * the replacement's **declared** format equals the track's — tag, channels,
    sample rate, bits, and therefore block alignment;
  * the file's own per-packet sizes are the timeline's, packet by packet;
  * `len(pcm)` equals their sum **exactly**. One sample frame over or under is
    a refusal, not a pad.

The last clause is where a writer is tempted to be helpful. It must not be:
padding a short replacement up to length would put silence the author did not
write into a shipped movie, and the shipped format demonstrates no padding
semantics for the audio run — the padding an XMV *does* carry is zeros inside
the **video** region, which this module never touches.

What is carried, deliberately and by name
------------------------------------------
* **The file-header duration at `+28`.** It is UNKNOWN on audio-bearing files:
  it equals the sum of the packet durations on 579 of 579 silent files and
  matches none of eleven candidate rules on any of the 52 audio-bearing ones,
  where it reads roughly twice the three internal clocks that agree with each
  other exactly. A field nobody can compute is a field a writer carries; the
  audit asserts it came through unchanged.
* **The WMV2 extradata word.** One per file, in packet 0, on 631 of 631 — it
  is the *codec's* configuration (mspel, loop_filter, abt, j_type,
  top_left_mv, per_mb_rl, a 3-bit slice count), not the container's. Only an
  encoder could choose a new one, and there is no encoder here.
* **Every video byte.** The audit compares the output's video ranges against
  the source's, so "no re-encode" is a measurement rather than a promise.

What this module will not do
-----------------------------
No general XMV writer, no container rebuild, no WMV2 encoding, no
different-duration replacement, no multi-track interleave, and no writing over
the file it read. Each of those is a named refusal below rather than a gap.

Stdlib-only apart from the SDK. Nothing here decodes or encodes anything: an
audio sample is copied from the caller's buffer to a byte offset.
"""
import collections
import hashlib
import os

from . import xmv
from ..bin.binio import BinaryError
from ..core.counts import counted

#: The kinds of refusal, as a closed set. A caller may branch on the kind; the
#: sentence is for a person. **`NOT_EQUAL_DURATION` is not "unsupported"** --
#: it is the one operation this module deliberately excludes and it says so.
SOURCE = "source"
TRACK = "track"
REPLACEMENT = "replacement"
FORMAT = "format"
LENGTH = "length"
SCHEDULE = "schedule"
DESTINATION = "destination"
STALE = "stale"
KINDS = (SOURCE, TRACK, REPLACEMENT, FORMAT, LENGTH, SCHEDULE,
         DESTINATION, STALE)

#: What this writer refuses and why, so the boundary is readable without
#: reading the code. Each entry is `kind -> what it protects`.
REFUSALS = {
    SOURCE: "the source must parse, tile its own file, walk its frames and "
            "raise no validation error; a geometry this codec cannot confirm "
            "is a geometry a writer must not overwrite",
    TRACK: "exactly one declared PCM track, carrying bytes. Multi-track "
           "interleave is unmeasured -- no corpus file declares two -- and "
           "an empty track has nothing to replace",
    REPLACEMENT: "the replacement has to exist and be readable, and a "
                 "`.wav` has to be one the standard library reads as PCM. "
                 "This kind is about the file the caller offered, never about "
                 "the XMV",
    FORMAT: "the replacement's declared format must equal the track's. A "
            "sample rate the container does not declare would play at the "
            "wrong speed with every byte in the right place",
    LENGTH: "equal duration means the exact byte count the packet schedule "
            "requires. Different-duration replacement needs the packet sizes "
            "re-quantized to 4,096 and the whole size chain rewritten, which "
            "is a container writer and is not this",
    SCHEDULE: "the file's own per-packet audio sizes must be the ones its "
              "packet durations imply. Where they are not, 'equal duration' "
              "has no arithmetic meaning and the split points are a guess",
    DESTINATION: "the output may not be the source. This SDK does not edit a "
                 "corpus file in place, and an authored movie must be a new "
                 "file somebody can compare against the original",
    STALE: "the plan is checked against the files again at write time. A "
           "source or a replacement that changed since planning is a "
           "different operation from the one that was approved",
}

#: How much of a file is compared at a time. Only bounds memory.
CHUNK = 1 << 20

#: The block the difference scan searches in. Only affects speed.
_SCAN = 4096


class AudioReplacementRefused(BinaryError):
    """An XMV audio replacement this writer refuses, carrying the reason."""

    def __init__(self, message, kind="", offset=None, path="xmv/audio"):
        self.kind = kind
        BinaryError.__init__(self, message, offset=offset, path=path)


class PcmForm(collections.namedtuple(
        "PcmForm", "compression channels sample_rate bits")):
    """The four fields an XMV track descriptor states about its payload.

    **Declared, never sniffed.** Raw PCM carries no format, so a caller either
    hands over a `.wav` (whose own header states it, read by the standard
    library's `wave` module rather than by anything here) or says what the
    bytes are. Guessing would produce a file that is byte-correct and plays at
    the wrong speed.
    """

    __slots__ = ()

    @property
    def block_align(self):
        """Bytes per sample frame."""
        return self.channels * (self.bits // 8)

    @property
    def is_pcm(self):
        return self.compression == xmv.WAVE_FORMAT_PCM

    def describe(self):
        return "%s, %d ch, %d Hz, %d-bit (%d bytes per sample frame)" % (
            "linear PCM" if self.is_pcm
            else "WAVE format tag %d" % self.compression,
            self.channels, self.sample_rate, self.bits, self.block_align)

    @classmethod
    def of(cls, track):
        """The form an `xmv.AudioTrack` declares."""
        return cls(track.compression, track.channels, track.sample_rate,
                   track.bits_per_sample)


class Requirement(object):
    """What one XMV will accept in place of one audio track.

    Produced without a replacement in hand, which is the point: a UI can show
    a modder the format and the exact byte count before they have the audio.
    """

    __slots__ = ("source", "source_sha256", "source_bytes", "track_index",
                 "form", "packets", "ranges", "sizes", "total_bytes",
                 "total_samples", "packet_duration_ms", "header_duration_ms",
                 "extradata", "refusal", "refusal_kind", "blob", "movie")

    def __init__(self, source="", blob=None):
        self.source = source
        self.source_sha256 = ""
        self.source_bytes = 0
        self.track_index = -1
        self.form = None
        self.packets = 0
        #: `[(offset, length)]` — the audio runs this writer may overwrite,
        #: in packet order. Identical to the range list `codecs.xmv` exports
        #: the track from, which a test asserts.
        self.ranges = ()
        self.sizes = ()
        self.total_bytes = 0
        self.total_samples = 0
        self.packet_duration_ms = 0
        #: Carried verbatim. See the module docstring.
        self.header_duration_ms = 0
        self.extradata = None
        self.refusal = ""
        self.refusal_kind = ""
        #: Held only when the caller supplied bytes rather than a path; a
        #: path source is re-read at write time, which is the staleness check.
        self.blob = blob
        self.movie = None

    @property
    def ok(self):
        return not self.refusal

    @property
    def protects(self):
        """What this refusal protects, or `""` when there is none.

        Carried on the object rather than looked up by the caller, so a
        frontend can show the boundary without holding a copy of `REFUSALS`
        -- and so a caller that knows nothing about XMV can still print the
        second sentence a refusal owes a person.
        """
        return REFUSALS.get(self.refusal_kind, "")

    def _asdict(self):
        return collections.OrderedDict((
            ("source", os.path.basename(self.source) or "(in memory)"),
            ("source_bytes", self.source_bytes),
            ("track", self.track_index),
            ("format", None if self.form is None else self.form.describe()),
            ("packets", self.packets),
            ("audio_runs", len(self.ranges)),
            ("required_bytes", self.total_bytes),
            ("required_sample_frames", self.total_samples),
            ("packet_duration_ms", self.packet_duration_ms),
            ("header_duration_ms_carried", self.header_duration_ms),
            ("extradata_carried",
             None if self.extradata is None else "0x%08X" % self.extradata),
            ("refusal", self.refusal or None),
            ("refusal_kind", self.refusal_kind or None),
        ))

    def describe(self):
        if self.refusal:
            return "REFUSED (%s): %s" % (self.refusal_kind, self.refusal)
        return ("%s: %s, %s, %s -- needs exactly "
                "%d bytes (%d sample frames, %d ms)"
                % (os.path.basename(self.source) or "(in memory)",
                   counted(self.packets, "packet"),
                   counted(len(self.ranges), "audio run"), self.form.describe(),
                   self.total_bytes, self.total_samples,
                   self.packet_duration_ms))

    # -- the operation, bound to the file it describes ----------------------
    #
    # **A frontend must not have to know which module wrote this object.**
    # `tools.videoedit` reaches this writer through `plan_for` here and
    # `write_to` on the `Plan` it returns, plus the fields above, and it
    # imports nothing from `codecs`. So a second container that can take an
    # equal-length audio replacement joins the Explorer by returning an
    # object of this shape from its codec, not by being named in a panel --
    # the same rule `video_contract()` already applies to the read side.
    #
    # Both bodies are one call. The module functions stay the implementation;
    # these are the protocol, and a delegation that grew a second statement
    # would be logic living in two places.

    def plan_for(self, replacement, form=None):
        """`Plan` — may this replacement stand in for the track?

        Re-reads the source, which is deliberate: a requirement shown in a
        window may be minutes old, and planning against the file as it is now
        is what makes the `STALE` check at write time a second line rather
        than the only one.
        """
        if not self.ok:
            return Plan(self, b"", "")
        return plan(self.source or self.blob, replacement, form=form,
                    track=self.track_index)


class Plan(object):
    """A requirement, a replacement, and a verdict on the pair.

    `write()` takes one of these and nothing else, and re-derives it from the
    files before it writes a byte.
    """

    __slots__ = ("need", "pcm", "replacement", "replacement_sha256",
                 "changed_bytes", "refusal", "refusal_kind")

    def __init__(self, need, pcm=b"", replacement=""):
        self.need = need
        #: The bytes that will be written. Held so `write()` cannot be handed
        #: a different buffer than the one that was judged admissible.
        self.pcm = pcm
        self.replacement = replacement
        self.replacement_sha256 = ""
        #: How many bytes of the output will actually differ from the source.
        #: Zero for an identity replacement, which is the positive control.
        self.changed_bytes = -1
        self.refusal = need.refusal
        self.refusal_kind = need.refusal_kind

    # -- delegation, so a caller reads one object ----------------------------
    @property
    def admissible(self):
        return not self.refusal

    @property
    def protects(self):
        """What this refusal protects, or `""`. See `Requirement.protects`."""
        return REFUSALS.get(self.refusal_kind, "")

    @property
    def source(self):
        return self.need.source

    @property
    def form(self):
        return self.need.form

    @property
    def ranges(self):
        return self.need.ranges

    @property
    def sizes(self):
        return self.need.sizes

    @property
    def total_bytes(self):
        return self.need.total_bytes

    @property
    def packets(self):
        return self.need.packets

    def refuse(self, kind, message):
        self.refusal_kind = kind
        self.refusal = message
        return self

    def _asdict(self):
        doc = self.need._asdict()
        doc["replacement"] = (os.path.basename(self.replacement)
                              or "(in memory)")
        doc["replacement_bytes"] = len(self.pcm)
        doc["replacement_sha256"] = self.replacement_sha256
        doc["admissible"] = self.admissible
        doc["refusal"] = self.refusal or None
        doc["refusal_kind"] = self.refusal_kind or None
        doc["expected_changed_bytes"] = (None if self.changed_bytes < 0
                                         else self.changed_bytes)
        doc["bytes_the_writer_may_touch"] = self.need.total_bytes
        return doc

    def describe(self):
        head = self.need.describe()
        if self.refusal:
            return "%s\nREFUSED (%s): %s" % (head, self.refusal_kind,
                                             self.refusal)
        return ("%s\nADMISSIBLE: %d bytes of replacement, %d of them differ "
                "from the source's own audio; %d bytes outside the audio runs "
                "are copied unchanged"
                % (head, len(self.pcm), self.changed_bytes,
                   self.need.source_bytes - self.need.total_bytes))

    def write_to(self, out_path, force=False):
        """`Replacement` — write this plan. The other half of the protocol.

        Raises `AudioReplacementRefused` on an inadmissible plan, exactly as
        `write()` does, because that is where acting on a refusal would do
        damage.
        """
        return write(self, out_path, force=force)


class Audit(object):
    """What an output file was measured to be, after it was written.

    Every field here is a measurement of bytes on disk, not a restatement of
    what the writer intended.
    """

    __slots__ = ("path", "bytes_written", "sha256", "differences",
                 "changed_bytes", "changed_runs", "contained",
                 "video_identical", "audio_matches", "carried_fields",
                 "reparsed", "problems")

    def __init__(self, path):
        self.path = path
        self.bytes_written = 0
        self.sha256 = ""
        #: `[(start, end)]` — exactly where the output differs from the
        #: source, computed by comparing the two files, not by trusting a plan.
        self.differences = ()
        self.changed_bytes = 0
        self.changed_runs = 0
        #: Every differing byte lies inside a range the plan named.
        self.contained = False
        self.video_identical = False
        self.audio_matches = False
        #: The header duration, the extradata word and the packet durations
        #: came through unchanged.
        self.carried_fields = False
        self.reparsed = False
        self.problems = []

    @property
    def ok(self):
        return not self.problems

    def _asdict(self):
        return collections.OrderedDict((
            ("path", os.path.basename(self.path)),
            ("bytes_written", self.bytes_written),
            ("sha256", self.sha256),
            ("differing_runs", self.changed_runs),
            ("differing_bytes", self.changed_bytes),
            ("every_difference_inside_an_audio_range", self.contained),
            ("video_byte_identical", self.video_identical),
            ("extracted_audio_equals_replacement", self.audio_matches),
            ("carried_fields_unchanged", self.carried_fields),
            ("reparses_clean", self.reparsed),
            ("problems", list(self.problems)),
        ))


class Replacement(object):
    """The result of a write: where it went and what it was measured to be."""

    __slots__ = ("plan", "path", "audit")

    def __init__(self, plan, path, audit):
        self.plan = plan
        self.path = path
        self.audit = audit

    def __repr__(self):
        return "Replacement(%s, %d bytes, %d changed)" % (
            os.path.basename(self.path), self.audit.bytes_written,
            self.audit.changed_bytes)


# ---- reading what a file requires ------------------------------------------

def requirements(source, track=0):
    """`Requirement` — what `source` will accept for audio track `track`.

    Never raises for a file it cannot serve: an unreadable, unparseable or
    unsuitable source comes back as a refusal with a kind, because "why not?"
    is the answer a caller needs and an exception at this stage would make
    planning and refusing two different call shapes.
    """
    if isinstance(source, (bytes, bytearray, memoryview)):
        blob = bytes(source)
        need = Requirement("", blob)
    else:
        need = Requirement(source)
        try:
            with open(source, "rb") as fh:
                blob = fh.read()
        except OSError as exc:
            return _refuse(need, SOURCE, "the source cannot be read: %s" % exc)
        need.blob = None
    need.source_bytes = len(blob)
    need.source_sha256 = hashlib.sha256(blob).hexdigest()

    codec = xmv.XmvCodec()
    try:
        movie = codec.parse(blob)
    except BinaryError as exc:
        return _refuse(need, SOURCE, "the source is not an Xbox XMV: %s" % exc)
    need.movie = movie
    report = codec.validate(movie)
    if not report.ok:
        return _refuse(need, SOURCE,
                       "the source does not validate: %s"
                       % "; ".join(i.message for i in report.errors()))
    if movie.truncated:
        return _refuse(need, SOURCE,
                       "the source ends inside a packet, so its geometry is "
                       "not established and nothing in it may be overwritten")
    if movie.consumed != len(blob):
        return _refuse(need, SOURCE,
                       "the packet chain accounts for %d of %d bytes; a file "
                       "the chain does not tile is one this writer cannot "
                       "place an audio run in" % (movie.consumed, len(blob)))
    if movie.frames_declaring and movie.frames_tiled != movie.frames_declaring:
        return _refuse(need, SOURCE,
                       "%d of %d packets do not walk to their declared frame "
                       "count. The frame walk is the oracle that settles this "
                       "container's packet layout, and a writer may not "
                       "overwrite a layout it could not confirm"
                       % (movie.frames_declaring - movie.frames_tiled,
                          movie.frames_declaring))
    need.packets = len(movie.packets)
    need.packet_duration_ms = movie.packet_duration_ms
    need.header_duration_ms = movie.duration_ms
    need.extradata = movie.extradata

    if len(movie.tracks) != 1:
        return _refuse(need, TRACK,
                       "this file declares %d audio tracks and this writer "
                       "serves exactly one. %s"
                       % (len(movie.tracks), REFUSALS[TRACK]))
    if track != 0:
        return _refuse(need, TRACK,
                       "track %d was asked for and the file declares one "
                       "track, index 0" % track)
    descriptor = movie.tracks[0]
    need.track_index = 0
    need.form = PcmForm.of(descriptor)
    if not descriptor.is_pcm:
        return _refuse(need, TRACK,
                       "the track declares WAVE format tag %d, not linear "
                       "PCM (1). Nothing here has measured that payload's "
                       "framing, so its bytes are exported and not authored"
                       % descriptor.compression)
    if not descriptor.block_align:
        return _refuse(need, TRACK,
                       "the track declares %s at %d bits, so a "
                       "sample frame is zero bytes and no split point exists"
                       % (counted(descriptor.channels, "channel"),
                          descriptor.bits_per_sample))

    # **Every packet is kept in `declared`, including the ones declaring
    # nothing.** `ranges` and `sizes` skip an empty run because there is no
    # run to write; the schedule check below compares `declared`, because a
    # packet declaring zero where the timeline says 17,640 is a schedule this
    # writer must not accept — and walking the runs would not see it.
    ranges, sizes, declared = [], [], []
    for packet in movie.packets:
        offset, size = packet.audio[0]
        declared.append(size)
        if size:
            ranges.append((offset, size))
            sizes.append(size)
    need.ranges = tuple(ranges)
    need.sizes = tuple(sizes)
    need.total_bytes = sum(sizes)
    if not need.total_bytes:
        return _refuse(need, TRACK,
                       "the track is declared and empty: every per-packet "
                       "audio size in this file is zero, so there is no run "
                       "to replace")

    # The schedule, checked rather than assumed. Exact on 5,681 of 5,681
    # corpus packets — and where it is not exact, "equal duration" has no
    # arithmetic meaning, because the split points would not follow from the
    # timeline.
    wanted, cumulative = [], 0
    for packet in movie.packets:
        previous, cumulative = cumulative, cumulative + packet.duration_ms
        wanted.append(xmv.audio_size_for(cumulative, previous,
                                         descriptor.sample_rate,
                                         descriptor.block_align))
    if wanted != declared:
        first = next(i for i, (a, b) in enumerate(zip(wanted, declared))
                     if a != b)
        return _refuse(need, SCHEDULE,
                       "this file's per-packet audio sizes are not the ones "
                       "its packet durations imply: packet %d declares %d "
                       "bytes and the timeline gives %d. %s"
                       % (first, declared[first], wanted[first],
                          REFUSALS[SCHEDULE]))
    if need.total_bytes % descriptor.block_align:
        return _refuse(need, SCHEDULE,
                       "the declared audio totals %d bytes, which is not a "
                       "whole number of %d-byte sample frames"
                       % (need.total_bytes, descriptor.block_align))
    need.total_samples = need.total_bytes // descriptor.block_align
    return need


def _refuse(need, kind, message):
    need.refusal_kind = kind
    need.refusal = message
    return need


# ---- reading a replacement -------------------------------------------------

def pcm_from_wav(path):
    """`(bytes, PcmForm)` from a RIFF WAVE file, read by the standard library.

    **Deliberately `wave`, not a reader written here.** The format the caller
    is asserting has to come from somewhere other than this SDK, or the
    format check is this module agreeing with itself. `wave` also refuses a
    compressed WAV, which is exactly the refusal wanted: an XMV track is
    linear PCM and nothing else is admissible.
    """
    import wave
    handle = wave.open(path, "rb")
    try:
        form = PcmForm(xmv.WAVE_FORMAT_PCM, handle.getnchannels(),
                       handle.getframerate(), handle.getsampwidth() * 8)
        return handle.readframes(handle.getnframes()), form
    finally:
        handle.close()


def _looks_like_wav(path):
    try:
        with open(path, "rb") as fh:
            head = fh.read(12)
    except OSError:
        return False
    return head[:4] == b"RIFF" and head[8:12] == b"WAVE"


def _read_replacement(replacement, form):
    """`(bytes, form, name, kind, problem)` for whatever the caller passed.

    Two faults live here and they are different kinds: a file that cannot be
    read at all is `REPLACEMENT`, and a file whose declared format disagrees
    with something is `FORMAT`. Collapsing them would make *"you gave me a
    path that is not there"* read like a property of the audio.
    """
    if isinstance(replacement, (bytes, bytearray, memoryview)):
        return bytes(replacement), form, "", "", ""
    if not os.path.isfile(replacement):
        return b"", form, replacement, REPLACEMENT, (
            "the replacement %s does not exist" % replacement)
    if _looks_like_wav(replacement):
        try:
            pcm, declared = pcm_from_wav(replacement)
        except Exception as exc:                             # noqa: BLE001
            return b"", form, replacement, REPLACEMENT, (
                "the replacement is a RIFF WAVE the standard library will "
                "not read as PCM: %s" % exc)
        if form is not None and form != declared:
            return b"", declared, replacement, FORMAT, (
                "the caller declared %s and the file's own header states %s"
                % (form.describe(), declared.describe()))
        return pcm, declared, replacement, "", ""
    try:
        with open(replacement, "rb") as fh:
            return fh.read(), form, replacement, "", ""
    except OSError as exc:
        return b"", form, replacement, REPLACEMENT, (
            "the replacement cannot be read: %s" % exc)


# ---- planning --------------------------------------------------------------

def plan(source, replacement, form=None, track=0):
    """`Plan` — may this PCM replace this file's audio, and what would change?

    `source` is a path or bytes; `replacement` is a path (a `.wav` states its
    own format, anything else is raw PCM) or bytes. `form` declares the format
    of raw PCM and is checked against a `.wav`'s header when both are given.

    Refuses by returning an inadmissible plan, never by raising. `write()` is
    where a refusal becomes an exception, because that is where acting on one
    would do damage.
    """
    need = requirements(source, track)
    pcm, declared, name, kind, problem = _read_replacement(replacement, form)
    made = Plan(need, pcm, name)
    made.replacement_sha256 = hashlib.sha256(pcm).hexdigest()
    if need.refusal:
        return made
    if problem:
        return made.refuse(kind, problem)
    if declared is None:
        return made.refuse(
            FORMAT,
            "raw PCM declares no format, so this replacement's sample rate, "
            "channel count and sample width are unknown. Pass a `.wav`, or "
            "state the format: the file needs %s" % need.form.describe())
    if declared != need.form:
        return made.refuse(
            FORMAT,
            "the replacement is %s and the track is %s. %s"
            % (declared.describe(), need.form.describe(), REFUSALS[FORMAT]))
    if len(pcm) != need.total_bytes:
        delta = len(pcm) - need.total_bytes
        frames = float(delta) / need.form.block_align
        return made.refuse(
            LENGTH,
            "the replacement is %d bytes and this file's packet schedule "
            "requires exactly %d -- %s%d bytes (%+.2f sample frames, %+.1f "
            "ms). %s" % (len(pcm), need.total_bytes,
                         "+" if delta > 0 else "", delta, frames,
                         delta * 1000.0 / (need.form.sample_rate
                                           * need.form.block_align),
                         REFUSALS[LENGTH]))
    made.changed_bytes = _changed_bytes(_source_audio(need), pcm)
    return made


def _source_audio(need):
    """The track's own PCM, concatenated — the identity control's input."""
    blob = need.blob
    if blob is None:
        with open(need.source, "rb") as fh:
            blob = fh.read()
    return b"".join(blob[o:o + n] for o, n in need.ranges)


# ---- writing ---------------------------------------------------------------

def write(made, out_path, force=False):
    """Write the planned replacement to `out_path`. Returns a `Replacement`.

    Order of operations, and each step is there because skipping it would let
    a wrong file exist:

    1. **the plan is re-derived from the files** — a source or a replacement
       that changed since planning is refused, not written;
    2. the destination is checked: never the source, never an existing file
       without `force`;
    3. the bytes go to `<out_path>.partial`;
    4. **the partial is audited against the source** — differences computed,
       containment required, the container re-parsed, the video compared and
       the extracted audio compared with the supplied PCM;
    5. only then is it renamed into place. A failed audit deletes the partial,
       so a refusal leaves the filesystem as it was.
    """
    if made.refusal:
        raise AudioReplacementRefused(
            "this plan is not admissible: %s" % made.refusal,
            kind=made.refusal_kind)
    blob, pcm = _revalidate(made)
    _check_destination(made, out_path, force)
    tmp = out_path + ".partial"
    try:
        with open(tmp, "wb") as fh:
            _emit(blob, made.need.ranges, pcm, fh)
        audit = examine(made, tmp, blob, pcm)
        if audit.problems:
            raise AudioReplacementRefused(
                "the written file did not survive its own audit: %s"
                % "; ".join(audit.problems), kind=SOURCE, path=tmp)
        os.replace(tmp, out_path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    audit.path = out_path
    return Replacement(made, out_path, audit)


def _revalidate(made):
    """`(blob, pcm)` — the files as they are *now*, or a refusal.

    A plan is a judgment about bytes that were read minutes ago. Anything
    that could have changed under it is read again and compared, and the
    comparison is against the digest the plan recorded rather than against a
    length or a timestamp.
    """
    need = made.need
    if need.blob is not None:
        blob = need.blob
    else:
        with open(need.source, "rb") as fh:
            blob = fh.read()
    if hashlib.sha256(blob).hexdigest() != need.source_sha256:
        raise AudioReplacementRefused(
            "the source changed after the plan was made (%d bytes now, %d "
            "then). %s" % (len(blob), need.source_bytes, REFUSALS[STALE]),
            kind=STALE, path=need.source)
    pcm = made.pcm
    if made.replacement and os.path.isfile(made.replacement):
        if _looks_like_wav(made.replacement):
            again, _form = pcm_from_wav(made.replacement)
        else:
            with open(made.replacement, "rb") as fh:
                again = fh.read()
        if hashlib.sha256(again).hexdigest() != made.replacement_sha256:
            raise AudioReplacementRefused(
                "the replacement changed after the plan was made. %s"
                % REFUSALS[STALE], kind=STALE, path=made.replacement)
        pcm = again
    # And the geometry the plan named must still be the geometry the file has.
    fresh = requirements(blob if need.blob is not None else need.source)
    if fresh.refusal:
        raise AudioReplacementRefused(
            "the source no longer plans cleanly: %s" % fresh.refusal,
            kind=fresh.refusal_kind, path=need.source)
    if (fresh.ranges != need.ranges or fresh.sizes != need.sizes
            or fresh.form != need.form
            or fresh.header_duration_ms != need.header_duration_ms
            or fresh.extradata != need.extradata):
        raise AudioReplacementRefused(
            "re-reading the source gave a different audio geometry than the "
            "plan recorded. %s" % REFUSALS[STALE], kind=STALE,
            path=need.source)
    if len(pcm) != need.total_bytes:
        raise AudioReplacementRefused(
            "the replacement is %d bytes and the schedule needs %d"
            % (len(pcm), need.total_bytes), kind=LENGTH)
    return blob, pcm


def _check_destination(made, out_path, force):
    source = made.need.source
    if source and _same_file(source, out_path):
        raise AudioReplacementRefused(
            "the output is the source. %s" % REFUSALS[DESTINATION],
            kind=DESTINATION, path=out_path)
    if os.path.exists(out_path) and not force:
        raise AudioReplacementRefused(
            "%s already exists; pass force=True to replace it" % out_path,
            kind=DESTINATION, path=out_path)


def _same_file(a, b):
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.normcase(os.path.abspath(a)) == \
        os.path.normcase(os.path.abspath(b))


def _emit(blob, ranges, pcm, out):
    """Copy `blob`, substituting `pcm` into `ranges` in order.

    Streaming through a `memoryview`, so a 45 MB movie is not copied a second
    time to be written. The source blob is resident because parsing it
    requires the whole file; nothing else here is.
    """
    view = memoryview(blob)
    at, taken = 0, 0
    for offset, length in ranges:
        out.write(view[at:offset])
        out.write(memoryview(pcm)[taken:taken + length])
        taken += length
        at = offset + length
    out.write(view[at:])
    return taken


# ---- the audit -------------------------------------------------------------

def examine(made, path, blob=None, pcm=None):
    """Measure a written file against the source and the plan. `Audit`.

    Nothing here consults the writer's intentions: it reads the file that
    exists, compares it with the source byte for byte, re-parses it with
    `codecs.xmv` and compares the streams that come out.
    """
    need = made.need
    if blob is None:
        blob = need.blob
        if blob is None:
            with open(need.source, "rb") as fh:
                blob = fh.read()
    if pcm is None:
        pcm = made.pcm
    audit = Audit(path)
    with open(path, "rb") as fh:
        out = fh.read()
    audit.bytes_written = len(out)
    audit.sha256 = hashlib.sha256(out).hexdigest()
    if len(out) != len(blob):
        audit.problems.append(
            "the output is %d bytes and the source is %d; an equal-duration "
            "replacement changes no length" % (len(out), len(blob)))
        return audit

    audit.differences = tuple(_diff_runs(blob, out))
    audit.changed_runs = len(audit.differences)
    audit.changed_bytes = sum(b - a for a, b in audit.differences)
    audit.contained = _contained(audit.differences, need.ranges)
    if not audit.contained:
        stray = [d for d in audit.differences
                 if not _inside(d, need.ranges)][:3]
        audit.problems.append(
            "%d differing run(s) lie outside the audio ranges this plan "
            "named; the first are %s" % (len(stray), stray))

    codec = xmv.XmvCodec()
    try:
        again = codec.parse(out)
    except BinaryError as exc:
        audit.problems.append("the output does not re-parse: %s" % exc)
        return audit
    report = codec.validate(again)
    audit.reparsed = (report.ok and not again.truncated
                      and again.consumed == len(out)
                      and again.frames_tiled == again.frames_declaring)
    if not audit.reparsed:
        audit.problems.append(
            "the output does not re-parse cleanly: %s"
            % ("; ".join(i.message for i in report.errors())
               or "chain consumed %d of %d, frames tiled %d of %d"
               % (again.consumed, len(out), again.frames_tiled,
                  again.frames_declaring)))

    # The video, compared as bytes rather than as a count of bytes.
    video_ranges = tuple((p.video_offset, p.video_size)
                         for p in again.packets if p.video_size)
    source_video = tuple((p.video_offset, p.video_size)
                         for p in need.movie.packets if p.video_size)
    audit.video_identical = (
        video_ranges == source_video
        and all(out[o:o + n] == blob[o:o + n] for o, n in video_ranges))
    if not audit.video_identical:
        audit.problems.append(
            "the output's video ranges are not the source's, byte for byte")

    # The audio, compared against what the caller supplied.
    audio_ranges = tuple((o, n) for p in again.packets
                         for (o, n) in p.audio if n)
    got = b"".join(out[o:o + n] for o, n in audio_ranges)
    audit.audio_matches = (audio_ranges == need.ranges and got == pcm)
    if not audit.audio_matches:
        audit.problems.append(
            "the audio read back out of the output is not the PCM that was "
            "supplied (%d bytes read, %d supplied)" % (len(got), len(pcm)))

    # The fields that are carried because nobody can compute them.
    carried = []
    if again.duration_ms != need.header_duration_ms:
        carried.append("the file-header duration at +28 changed (%d -> %d)"
                       % (need.header_duration_ms, again.duration_ms))
    if again.extradata != need.extradata:
        carried.append("the WMV2 extradata word changed (%r -> %r)"
                       % (need.extradata, again.extradata))
    if [p.duration_ms for p in again.packets] != \
            [p.duration_ms for p in need.movie.packets]:
        carried.append("a packet duration changed")
    if [p.size for p in again.packets] != \
            [p.size for p in need.movie.packets]:
        carried.append("a packet size changed")
    audit.carried_fields = not carried
    audit.problems.extend(carried)
    return audit


def _diff_runs(a, b):
    """`[(start, end)]` — exactly where two equal-length buffers differ.

    **Exact, and it never walks a byte at a time in Python.** The XOR of two
    chunks is zero exactly where they agree, so `lstrip(b"\\x00")` finds the
    start of a differing run and `index(0)` finds its end, both at C speed.
    A 45 MB movie with a 15 MB audio track is a handful of C calls.
    """
    runs = []
    for base in range(0, len(a), CHUNK):
        left = a[base:base + CHUNK]
        right = b[base:base + CHUNK]
        if left == right:
            continue
        delta = (int.from_bytes(left, "little")
                 ^ int.from_bytes(right, "little")).to_bytes(len(left),
                                                             "little")
        at = 0
        n = len(delta)
        while at < n:
            block = delta[at:at + _SCAN]
            if block.count(0) == len(block):        # all zero: skip the block
                at += len(block)
                continue
            start = at + len(block) - len(block.lstrip(b"\x00"))
            end = start
            while end < n:
                run = delta[end:end + _SCAN]
                try:
                    end += run.index(0)
                    break
                except ValueError:
                    end += len(run)
            runs.append((base + start, base + end))
            at = end
    return _merge(runs)


def _merge(runs):
    out = []
    for start, end in runs:
        if out and out[-1][1] == start:
            out[-1] = (out[-1][0], end)
        else:
            out.append((start, end))
    return out


def _changed_bytes(a, b):
    """How many bytes of two equal-length buffers differ. Same XOR trick."""
    if len(a) != len(b):
        return -1
    total = 0
    for base in range(0, len(a), CHUNK):
        left = a[base:base + CHUNK]
        right = b[base:base + CHUNK]
        if left == right:
            continue
        delta = (int.from_bytes(left, "little")
                 ^ int.from_bytes(right, "little")).to_bytes(len(left),
                                                             "little")
        total += len(delta) - delta.count(0)
    return total


def _inside(run, ranges):
    start, end = run
    for offset, length in ranges:
        if start >= offset and end <= offset + length:
            return True
    return False


def _contained(runs, ranges):
    return all(_inside(run, ranges) for run in runs)


# ---- what the container states, for a caller that wants the numbers --------

def schedule(movie, track=0):
    """`[(offset, length)]` for a parsed movie — the runs a writer may touch.

    Exposed because `tools.xmvaudio` and the tests both want it and neither
    should re-derive it. It is the same list `codecs.xmv` exports the track
    from; `tests.test_xmvaudio` asserts that.
    """
    return tuple((o, n) for p in movie.packets
                 for i, (o, n) in enumerate(p.audio) if i == track and n)
