"""srcsdk.codecs.riff — RIFF/WAVE audio (`.wav`, `.at3`, `.mus`): listed always,
decoded when the payload is PCM.

1,069 corpus files open with `RIFF` … `WAVE` (`core.identify`'s `riff` probe
names them by content) under three extensions:

* `.wav` — 64, Burnout 1 Xbox music (16 per build, four builds): `WAVE_FORMAT_PCM`,
  6 channels, 48,000 Hz, 16-bit [observed]. **Decoded**, one track per
  channel.
* `.at3` — 583 RIFF files, Burnout Dominator and Legends PSP: 19 Sony ATRAC3
  (tag 0x0270, stereo, 44,100 Hz) and 564 `WAVE_FORMAT_EXTENSIBLE` with
  Sony's ATRAC3plus subformat GUID `E923AABF-CB58-4471-A119-FFFA01E4CE62`
  (562 stereo, 2 mono, 44,100 Hz); chunks `fmt `, `fact`, `data`, and
  `smpl` (loop points) on 37 [decoded]. Plus 6 more that are **0 bytes**
  (`tvid/ABG.at3` on every Dominator disc), which this codec refuses as empty.
* `.mus` — 422, Dominator and Legends PSP music: all ATRAC3plus, stereo,
  44,100 Hz; `smpl` on 206 [decoded].

Every one of the 1,069 has chunk sizes that add up to its RIFF size and its
file size [decoded, corpus sweep 2026-10-23].

The PSP files carry Sony ATRAC3 / ATRAC3plus payloads. This project has no
ATRAC decoder of its own and writing one is not a "standard decoder" job.
They are **parsed** — every chunk, the format tag (and for
`WAVE_FORMAT_EXTENSIBLE` the subformat GUID), rate, channels, block align,
`fact` sample count and duration — so the Explorer shows the structure.

**Since 2026-10-23 (package P1) they also play and export as WAV through an
external FFmpeg** (`core.ffmpeg`, decoders `atrac3` and `atrac3plus`, through
`codecs.ffaudio`): the whole RIFF is piped to FFmpeg's `wav` demuxer. The
`fact` chunk of every corpus ATRAC file is 8 bytes, `(sample count, encoder
delay)` — Sony's AT3 convention, read here as vgmstream reads it [inferred,
community] — and FFmpeg returns every coded frame (1,024 samples per ATRAC3
frame, 2,048 per ATRAC3plus frame) without trimming either, so the track
skips the delay, and the decoder's own (`DECODER_DELAY`), and keeps the
declared count. Measured on the files sampled
(2026-10-23): the untrimmed decode is exactly `data / block align` frames of
1,024 or 2,048 samples, and delay + count fits inside it on every one;
over the whole population (one sweep, FFmpeg 2021-12-23) 1,005 of the 1,011
`.at3`/`.mus` play (19 ATRAC3, 986 ATRAC3plus) at the declared rate and
channel count with no decoder error logged, and the 6 empty `ABG.at3` are
refused as empty (`srcsdk.tests.test_riffatrac`). Without FFmpeg each track
is listed with the refusal sentence, as before.

The layout is Microsoft's published RIFF/WAVE: `RIFF`, a little-endian size, the
form type `WAVE`, then chunks of id, little-endian size and body padded to an
even length. Nothing here is a Criterion format and nothing is guessed; what a
file states is reported, and what it does not state is said not to be stated.

This codec claims only form type `WAVE`. `RIFF` alone names eight formats here
— `codecs.mvi` reads the DS movies whose form type is `MVI_` — so the
signature this codec matches is the tag *and* the form type.

Read-only: no `build()`.

Stdlib-only.
"""
import array
import struct
import sys

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..model.audio import Waveform
from ..validate.framework import Checker
from ..core.counts import plural

RIFF = b"RIFF"
WAVE = b"WAVE"
HEADER = 12

TAG_PCM = 0x0001
TAG_EXTENSIBLE = 0xFFFE
TAG_MULAW = 0x0007
FORMAT_TAGS = {
    0x0001: "PCM", 0x0002: "Microsoft ADPCM", 0x0003: "IEEE float",
    0x0006: "A-law", 0x0007: "mu-law", 0x0011: "IMA ADPCM",
    0x0069: "Xbox ADPCM", 0x0270: "Sony ATRAC3", 0xFFFE: "extensible",
}


def guid_text(raw):
    """A 16-byte Windows GUID (first three fields little-endian) as text."""
    if len(raw) != 16:
        return ""
    d1, d2, d3 = struct.unpack_from("<IHH", raw, 0)
    tail = raw[8:].hex()
    return "%08X-%04X-%04X-%s-%s" % (d1, d2, d3, tail[:4].upper(),
                                     tail[4:].upper())


#: `KSDATAFORMAT_SUBTYPE_*` and Sony's ATRAC GUIDs, by their text form.
SUBFORMATS = {
    "00000001-0000-0010-8000-00AA00389B71": "PCM",
    "00000003-0000-0010-8000-00AA00389B71": "IEEE float",
    "00000007-0000-0010-8000-00AA00389B71": "mu-law",
    "E923AABF-CB58-4471-A119-FFFA01E4CE62": "Sony ATRAC3plus",
    "BFAA23E9-58CB-7144-A119-FFFA01E4CE62": "Sony ATRAC3plus",
}

#: `dwChannelMask` bits in WAVE's own order.
SPEAKERS = ("front left", "front right", "front center", "LFE", "back left",
            "back right", "front left of center", "front right of center",
            "back center", "side left", "side right", "top center",
            "top front left", "top front center", "top front right",
            "top back left", "top back center", "top back right")

CLAIMS = (
    provenance.Claim(
        "riff.wave",
        "These files are standard RIFF/WAVE: 'RIFF', a little-endian size, "
        "form type 'WAVE', then id/size/body chunks padded to even length.",
        provenance.OBS, ("Burnout 1 Xbox", "Burnout Dominator PSP",
                         "Burnout Legends PSP"),
        "Read off the corpus by this codec; the corpus test counts every "
        "file's chunks and reports the ones whose sizes disagree.",
        "python -m unittest srcsdk.tests.test_riff",
        witnesses=(provenance.BURNOUT, provenance.OFFICIAL)),
    provenance.Claim(
        "riff.pcm",
        "Format tag 1 (or extensible with the PCM subformat) is interleaved "
        "little-endian PCM; 16-bit samples are signed, 8-bit unsigned.",
        provenance.OBS, ("Burnout 1 Xbox",),
        "Microsoft's WAVE specification; the Burnout 1 Xbox music declares "
        "tag 1, 6 channels, 48,000 Hz, 16 bits, block align 12.",
        "python -m unittest srcsdk.tests.test_riff",
        witnesses=(provenance.BURNOUT, provenance.OFFICIAL)),
    provenance.Claim(
        "riff.speakers",
        "A tag-1 WAVE with more than two channels is in WAVE's default "
        "speaker order (front left, front right, center, LFE, back left, "
        "back right).",
        provenance.INF, ("Burnout 1 Xbox",),
        "The file states no channel mask; the order is the specification's "
        "default, not measured on these files.",
        "",
        witnesses=(provenance.OFFICIAL, provenance.INFERENCE)),
)


class Chunk(object):
    __slots__ = ("offset", "id", "size", "available", "children", "form")

    def __init__(self, offset, cid, size, available, children=(), form=b""):
        self.offset = offset            # of the 8-byte chunk header
        self.id = cid
        self.size = size                # declared body size
        self.available = available      # body bytes actually present
        self.children = list(children)  # LIST sub-chunks
        self.form = form                # LIST type

    @property
    def body_offset(self):
        return self.offset + 8

    @property
    def truncated(self):
        return self.available < self.size

    @property
    def label(self):
        return self.id.decode("latin-1", "replace")


class WaveFile(object):
    """The chunk list, the format it declares, and where its data is."""

    def __init__(self, blob, riff_size, chunks, trailing):
        self.blob = blob
        self.riff_size = riff_size
        self.chunks = chunks
        self.trailing = trailing        # bytes past the last parsed chunk
        fmt = self.chunk(b"fmt ")
        body = blob[fmt.body_offset:fmt.body_offset + fmt.available]
        (self.tag, self.channels, self.sample_rate, self.byte_rate,
         self.block_align, self.bits) = struct.unpack_from("<HHIIHH", body, 0)
        self.cb_size = (struct.unpack_from("<H", body, 16)[0]
                        if len(body) >= 18 else None)
        self.valid_bits = self.channel_mask = None
        self.subformat = ""
        if self.tag == TAG_EXTENSIBLE and len(body) >= 40:
            self.valid_bits, self.channel_mask = struct.unpack_from(
                "<HI", body, 18)
            self.subformat = guid_text(body[24:40])
        self.fmt_extra = body[18:] if len(body) > 18 else b""
        fact = self.chunk(b"fact")
        self.fact_samples = None
        if fact is not None and fact.available >= 4:
            (self.fact_samples,) = struct.unpack_from("<I", blob,
                                                      fact.body_offset)
        self.data = self.chunk(b"data")

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        stated = self.riff_size + 8
        return (stated, len(self.blob)) if stated > len(self.blob) \
            and any(c.truncated for c in self.chunks) else None

    def chunk(self, cid):
        for c in self.chunks:
            if c.id == cid:
                return c
        return None

    # -- what the format is -------------------------------------------------
    @property
    def codec_name(self):
        if self.tag == TAG_EXTENSIBLE:
            sub = SUBFORMATS.get(self.subformat, "unknown subformat")
            return "extensible: %s" % sub
        return FORMAT_TAGS.get(self.tag, "format tag 0x%04X" % self.tag)

    @property
    def is_pcm(self):
        return (self.tag == TAG_PCM or (
            self.tag == TAG_EXTENSIBLE
            and SUBFORMATS.get(self.subformat) == "PCM"))

    @property
    def decodable(self):
        """`(True, "")`, or `(False, why)` in words a user can act on."""
        if self.data is None:
            return False, "the file has no data chunk"
        if not self.data.available:
            return False, "the data chunk is empty"
        if self.channels < 1:
            return False, "the format declares %d channels" % self.channels
        if self.is_pcm and self.bits in (8, 16):
            if self.block_align != self.channels * self.bits // 8:
                return False, ("block align %d disagrees with %d channels "
                               "of %d bits" % (self.block_align,
                                               self.channels, self.bits))
            return True, ""
        if self.is_pcm:
            return False, ("%d-bit PCM; only 8- and 16-bit are decoded, and "
                           "no corpus file is otherwise" % self.bits)
        if "ATRAC" in self.codec_name:
            return False, ("%s is Sony's own way of packing sound, which "
                           "FFmpeg reads here" % self.codec_name)
        return False, ("%s is not decoded by this codec; the structure is "
                       "listed" % self.codec_name)

    @property
    def data_bytes(self):
        return self.data.available if self.data is not None else 0

    @property
    def frames(self):
        """Frames per channel: counted for PCM, `fact` otherwise, or None."""
        if self.is_pcm and self.block_align:
            return self.data_bytes // self.block_align
        return self.fact_samples

    @property
    def duration(self):
        """`(seconds, source)`, or `(None, why)`."""
        if self.is_pcm and self.block_align and self.sample_rate:
            return (self.data_bytes / float(self.block_align)
                    / self.sample_rate, "counted from the data chunk")
        if self.fact_samples is not None and self.sample_rate:
            return (self.fact_samples / float(self.sample_rate),
                    "the fact chunk's sample count")
        if self.byte_rate:
            return (self.data_bytes / float(self.byte_rate),
                    "data size / declared average byte rate")
        return None, "neither a fact chunk nor a byte rate"

    def speaker(self, index):
        if self.channel_mask:
            bits = [i for i in range(32) if self.channel_mask >> i & 1]
            if index < len(bits) and bits[index] < len(SPEAKERS):
                return "%s (channel mask)" % SPEAKERS[bits[index]]
            return ""
        if self.channels == 2:
            return ("front left", "front right")[index] + " (WAVE default)"
        if self.channels > 2 and index < len(SPEAKERS):
            return "%s (WAVE default order, inferred)" % SPEAKERS[index]
        return ""

    def channel(self, index, label=""):
        ok, why = self.decodable
        if not ok:
            raise ValueError(why)
        if not 0 <= index < self.channels:
            raise IndexError("channel %d of %d" % (index, self.channels))
        start = self.data.body_offset
        end = start + self.data_bytes // self.block_align * self.block_align
        # A view: only the wanted channel is copied out of the file.
        raw = memoryview(self.blob)[start:end]
        if self.bits == 16:
            samples = array.array("h")
            samples.frombytes(raw.cast("H")[index::self.channels].tobytes())
            if sys.byteorder == "big":                  # pragma: no cover
                samples.byteswap()
        else:
            samples = array.array("h", ((b - 128) << 8 for b in
                                        raw[index::self.channels]))
        return Waveform(label or "channel %d" % (index + 1), samples,
                        self.sample_rate, 1)


#: Payloads this codec hands to FFmpeg (package P1), by codec name.
EXTERNAL_DECODERS = {"Sony ATRAC3": "atrac3",
                     "extensible: Sony ATRAC3plus": "atrac3plus"}


def external_decoder(obj):
    """The FFmpeg decoder for this file's payload, or `""`."""
    if obj.data is None or not obj.data.available:
        return ""
    return EXTERNAL_DECODERS.get(obj.codec_name, "")


#: Samples a decoder puts before the first one of the sound, on top of the
#: delay the `fact` chunk states. ATRAC3's is written into every file held:
#: delay, count, and 69 are the coded length of all 19 to the sample.
#: ATRAC3plus's was measured on 2026-12-23 against the same movies' sound on
#: the PS2, whose ADPCM has no delay: with 2,048 skipped, the start, middle,
#: and end of `ACHDOMI4`, `ACUCLAS1`, and `AAT` are 368 samples late each.
#: The PSP's movies state the two together, 2,416 samples, in their
#: timestamps. Until then every PSP sound began 8 ms late and lost its last 8.
DECODER_DELAY = {"atrac3": 69, "atrac3plus": 368}


def fact_trim(obj):
    """`(encoder delay, sample count)` from an 8-byte `fact` chunk, or
    `(0, None)` when the file does not state both."""
    fact = obj.chunk(b"fact")
    if fact is None or fact.available < 8:
        return 0, None
    count, delay = struct.unpack_from("<II", obj.blob, fact.body_offset)
    return delay, count


def sample_loop(obj, delay=0):
    """`(first frame, frame after the last)` from the file's `smpl` chunk.

    Sony's tools count from the first coded sample, so the encoder delay a
    decode skips comes off both ends.
    """
    smpl = obj.chunk(b"smpl")
    if smpl is None or smpl.available < 60:
        return None
    if not struct.unpack_from("<I", obj.blob, smpl.body_offset + 28)[0]:
        return None
    first, last = struct.unpack_from("<II", obj.blob, smpl.body_offset + 44)
    return max(0, first - delay), last + 1 - delay


def _walk(blob, start, end, depth=0):
    """`(chunks, stop)`: chunks from `start` to `end`, and where reading
    stopped. Stops early, without raising, at bytes that are not a chunk
    header — `parse` reports them as trailing."""
    out = []
    pos = start
    while pos + 8 <= end:
        cid = blob[pos:pos + 4]
        if not all(32 <= b < 127 for b in cid):
            break
        (size,) = struct.unpack_from("<I", blob, pos + 4)
        avail = max(0, min(size, len(blob) - pos - 8))
        kids, form = (), b""
        if cid == b"LIST" and depth == 0 and avail >= 4:
            form = blob[pos + 8:pos + 12]
            kids, _stop = _walk(blob, pos + 12, pos + 8 + avail, depth + 1)
        out.append(Chunk(pos, cid, size, avail, kids, form))
        pos += 8 + size + (size & 1)
    return out, min(pos, len(blob))


@register
class RiffCodec(Codec):
    name = "riff"
    ext = (".wav", ".at3", ".mus")
    platform = "any"
    title = "RIFF/WAVE audio"
    magic = RIFF
    claims = CLAIMS
    needs_whole_file = True

    def match_magic(self, blob):
        """`RIFF` and the form type `WAVE` — both, or this is not ours."""
        return (blob is not None and len(blob) >= HEADER
                and blob[:4] == RIFF and blob[8:12] == WAVE)

    def sniff(self, blob):
        return self.match_magic(blob)

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        if not blob:
            raise ValueError("this file is empty: 0 bytes, so there is no "
                             "RIFF header to read")
        if len(blob) < HEADER or blob[:4] != RIFF:
            raise ValueError("not a RIFF file: it opens with %s, not 'RIFF'"
                             % blob[:4].hex())
        if blob[8:12] != WAVE:
            raise ValueError("a RIFF file of form type %r, not 'WAVE'; this "
                             "codec reads WAVE only"
                             % blob[8:12].decode("latin-1", "replace"))
        (riff_size,) = struct.unpack_from("<I", blob, 4)
        end = min(len(blob), 8 + riff_size)
        chunks, stop = _walk(blob, HEADER, end)
        fmt = next((c for c in chunks if c.id == b"fmt "), None)
        if fmt is None:
            raise ValueError(
                "a WAVE file needs a 'fmt ' chunk and this one has none "
                "(chunks: %s)" % (", ".join(c.label for c in chunks)
                                  or "none"))
        if fmt.available < 16:
            raise ValueError("the 'fmt ' chunk holds %d bytes; a WAVE format "
                             "is at least 16" % fmt.available)
        return WaveFile(blob, riff_size, chunks, len(blob) - stop)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.data is not None, "NO_DATA", "no data chunk",
                claim="riff.wave")
        c.warn(obj.riff_size + 8 == len(obj.blob), "RIFF_SIZE",
               "the RIFF header declares %d bytes and the file is %d"
               % (obj.riff_size + 8, len(obj.blob)), claim="riff.wave")
        cut = [ch.label for ch in obj.chunks if ch.truncated]
        c.error(not cut, "TRUNCATED_CHUNK",
                "%s more bytes than the file holds: %s"
                % (plural(len(cut), "a chunk declares", "chunks declare"),
                   ", ".join(cut)), claim="riff.wave")
        c.warn(obj.trailing == 0, "TRAILING",
               "%d bytes after the last chunk are not a chunk" % obj.trailing,
               claim="riff.wave")
        c.error(obj.channels > 0 and obj.sample_rate > 0, "FORMAT",
                "the format declares %d channels at %d Hz"
                % (obj.channels, obj.sample_rate), claim="riff.wave")
        if obj.is_pcm and obj.bits:
            c.error(obj.block_align == obj.channels * obj.bits // 8,
                    "BLOCK_ALIGN",
                    "block align %d for %d channels of %d bits"
                    % (obj.block_align, obj.channels, obj.bits),
                    claim="riff.pcm")
            c.error(obj.byte_rate == obj.sample_rate * obj.block_align,
                    "BYTE_RATE",
                    "byte rate %d is not rate x block align (%d)"
                    % (obj.byte_rate, obj.sample_rate * obj.block_align),
                    claim="riff.pcm")
        ok, why = obj.decodable
        c.warn(ok, "NOT_DECODED", why, claim="riff.wave")
        rep = c.done()
        rep.stats.update(chunks=len(obj.chunks), channels=obj.channels,
                         sample_rate=obj.sample_rate, data_bytes=obj.data_bytes)
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, HEADER, "riff/header", grade=provenance.OBS,
                claim="riff.wave")
        for ch in obj.chunks:
            body = min(ch.available, len(blob) - ch.body_offset)
            if ch.id == b"data":
                led.own(ch.offset, 8, "riff/data/header",
                        grade=provenance.OBS, claim="riff.wave")
                if body:
                    led.carry(ch.body_offset, body, "riff/data",
                              reason=spans_mod.NOT_MODELLED,
                              grade=provenance.OBS, claim="riff.wave")
            elif ch.id in (b"fmt ", b"fact"):
                led.own(ch.offset, 8 + body, "riff/%s" % ch.label.strip(),
                        grade=provenance.OBS, claim="riff.wave")
            else:
                led.own(ch.offset, 8, "riff/%s/header" % ch.label.strip(),
                        grade=provenance.OBS, claim="riff.wave")
                if body:
                    led.carry(ch.body_offset, body,
                              "riff/%s" % ch.label.strip(),
                              reason=spans_mod.NOT_MODELLED,
                              grade=provenance.OBS, claim="riff.wave")
        return led.seal(reason=spans_mod.PADDING, owner="riff/(padding)")

    def _format_fields(self, obj):
        dur, how = obj.duration
        fields = [
            ("format", "%s (tag 0x%04X)" % (obj.codec_name, obj.tag)),
            ("channels", obj.channels),
            ("sample rate", "%d Hz" % obj.sample_rate),
            ("bits per sample", obj.bits),
            ("block align", obj.block_align),
            ("average byte rate", obj.byte_rate),
        ]
        if obj.tag == TAG_EXTENSIBLE:
            fields += [("valid bits", obj.valid_bits),
                       ("channel mask", "0x%X" % (obj.channel_mask or 0)),
                       ("subformat", obj.subformat or "(absent)")]
        if obj.fmt_extra and obj.tag != TAG_EXTENSIBLE:
            fields.append(("format extra bytes", obj.fmt_extra.hex()))
        if obj.fact_samples is not None:
            fields.append(("fact sample count", obj.fact_samples))
        fields.append(("duration", "%s (%s)" % (
            preview.format_duration(dur) if dur is not None else "unknown",
            how)))
        ok, why = obj.decodable
        fields.append(("samples", "decoded" if ok else "not decoded -- %s"
                       % why))
        return fields

    def outline(self, obj, ctx=None):
        dur, _how = obj.duration
        root = OutlineNode(
            "RIFF/WAVE audio", kind=outline_mod.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.OBS, claim="riff.wave",
            detail="%s, %d ch, %d Hz, %s" % (
                obj.codec_name, obj.channels, obj.sample_rate,
                preview.format_duration(dur) if dur is not None else "?"),
            fields=[("RIFF size", "%d (+8 = %d; file %d)"
                     % (obj.riff_size, obj.riff_size + 8, len(obj.blob))),
                    ("form type", "WAVE"),
                    ("chunks", len(obj.chunks))] + self._format_fields(obj),
            obj=obj)
        for ch in obj.chunks:
            root.add(self._chunk_node(obj, ch))
        if obj.trailing:
            root.add(OutlineNode("(trailing bytes)", kind=outline_mod.RAW,
                                 offset=len(obj.blob) - obj.trailing,
                                 size=obj.trailing, grade=provenance.UNK,
                                 detail="not a chunk header"))
        return root

    def _chunk_node(self, obj, ch):
        detail = "%d bytes%s" % (ch.size, " (truncated: %d present)"
                                 % ch.available if ch.truncated else "")
        kind = outline_mod.LEAF
        fields = [("declared size", ch.size), ("present", ch.available)]
        if ch.id == b"fmt ":
            fields += self._format_fields(obj)[:-2]
        elif ch.id == b"data":
            kind = outline_mod.AUDIO
        elif ch.id == b"LIST":
            kind = outline_mod.CONTAINER
            detail = "%s, %s" % (ch.form.decode("latin-1", "replace"), detail)
        node = OutlineNode(ch.label, kind=kind, offset=ch.offset,
                           size=8 + ch.available, grade=provenance.OBS,
                           claim="riff.wave", detail=detail, fields=fields,
                           obj=obj if ch.id == b"data" else None)
        for kid in ch.children:
            text = ""
            if ch.form == b"INFO":
                raw = obj.blob[kid.body_offset:kid.body_offset + kid.available]
                text = raw.split(b"\x00", 1)[0].decode("latin-1", "replace")
            node.add(OutlineNode(kid.label, kind=outline_mod.LEAF,
                                 offset=kid.offset, size=8 + kid.available,
                                 grade=provenance.OBS, claim="riff.wave",
                                 detail=text or "%d bytes" % kid.size))
        return node

    def previews(self, obj, ctx=None):
        source = ((ctx.source if ctx else "") or "")
        stem = str(source).replace("\\", "/").rsplit("/", 1)[-1] or "wave"
        ok, why = obj.decodable
        dur, _how = obj.duration
        dur_text = "%.1f s" % dur if dur is not None else ""
        # A file that is cut short holds its share of the length it states.
        cut = ""
        if obj.cut_short and dur and obj.data.available < obj.data.size:
            share = obj.data.available / obj.data.size
            stated = not obj.is_pcm and obj.fact_samples is not None
            whole = dur if stated else dur / share
            dur = whole * share
            cut = preview.cut_short(dur, whole, about=not obj.is_pcm)
            dur_text = "%.1f s" % dur
        if not ok and external_decoder(obj):
            from . import ffaudio            # package P1: FFmpeg route
            skip, keep = fact_trim(obj)
            if cut and keep is not None:
                keep = int(dur * obj.sample_rate)
            return {preview.AUDIO: [ffaudio.track(
                "%s — %s" % (stem, obj.codec_name), (lambda: obj.blob),
                external_decoder(obj), obj.codec_name.replace(
                    "extensible: ", ""),
                input_format="wav", rate=obj.sample_rate,
                channels=obj.channels, frames=keep, duration=dur,
                size=obj.data_bytes,
                offset=obj.data.body_offset if obj.data else None, obj=obj,
                trim=((skip + DECODER_DELAY[external_decoder(obj)], keep)
                      if keep is not None else None),
                loop=sample_loop(obj, skip if keep is not None else 0),
                note="%s%s" % (
                    obj.codec_name.replace("extensible: ", ""),
                    "; what the encoder put before the sound is left out, and "
                    "the length is the one the file states"
                    if keep is not None else ""), cut=cut)]}
        if not ok:
            return {preview.AUDIO: [preview.AudioTrack(
                "%s — %s" % (stem, obj.codec_name), waveform=None,
                decodable=False,
                note="Listed, not decoded: %s." % why,
                columns=(obj.codec_name, "%d Hz" % obj.sample_rate,
                         obj.channels, dur_text, "%d" % obj.data_bytes, ""),
                offset=obj.data.body_offset if obj.data else None,
                size=obj.data_bytes, obj=obj)]}
        out = []
        per = obj.data_bytes // max(1, obj.channels)
        for i in range(obj.channels):
            side = obj.speaker(i)
            label = "%s — channel %d%s" % (stem, i + 1,
                                           " (%s)" % side if side else "")
            out.append(preview.AudioTrack(
                label, waveform=(lambda idx=i, lab=label: obj.channel(idx, lab)),
                decodable=True,
                note="%d-bit PCM at the %d Hz the file declares [decoded]."
                     % (obj.bits, obj.sample_rate),
                columns=("PCM%d" % obj.bits, "%d Hz" % obj.sample_rate, 1,
                         dur_text, "%d" % per, ""),
                offset=obj.data.body_offset, size=per, obj=obj, cut=cut))
        if len(out) > 1:
            out.insert(0, preview.together(
                "%s — %s" % (stem, "stereo" if len(out) == 2 else
                             "all %d channels" % len(out)), out))
        return {preview.AUDIO: out}
