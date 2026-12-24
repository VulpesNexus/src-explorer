"""
srcsdk.codecs.xwb — original-Xbox XACT wave banks (`WBND`, version 3).

Microsoft XACT's wave bank: a segment table, a bank record, one fixed-size
entry per wave, and the wave data. Burnout 3 and Burnout Revenge on the
original Xbox ship 203 of them (`tracks/`, `ovid/movie.xwb`), every one
little-endian `WBND` at **version 3**. The Xbox 360 banks (`DNBW`, big-endian,
version 0x22 and up) are a different layout and are not read here.

Version 3, as read (the segment order and the version-1-to-3 field set are the
ones the open-source vgmstream `xwb.c` reads for XACT 1.x; Microsoft's
`xact2wb.h`/`xact3wb.h` document the later versions, whose bank and entry
records are supersets of these):

    +0x00  "WBND"
    +0x04  u32  version                                    3 on 203 of 203
    +0x08  4 x {u32 offset, u32 length} segments: bank data, entry metadata,
           entry names, wave data
    bank data (40 bytes): u32 flags, u32 entry count, char name[16],
           u32 entry size (24), u32 entry-name size, u32 alignment, u32 (unmeasured)
    entry (24 bytes): u32 flags+duration, u32 mini format, u32 play offset,
           u32 play length, u32 loop start, u32 loop length
    mini format: bits 0-1 codec tag, 2-4 channels, 5-30 sample rate,
           31 bits-per-sample flag (1 = 16-bit)

**Self-checks that a wrong reading cannot pass:** the bank data segment is 40
bytes, the entry segment is exactly `count x 24`, the wave data segment ends at
the end of the file, and every wave lies inside it in ascending order. Measured
2026-10-23 over the census population: **203 of 203 parse** and pass every
check; 0 refused, 0 fail; 5,621 waves. The mini-format bit fields have a
second witness: each wave's own ASF Stream Properties object states a sample
rate and channel count, and they equal the bank's on 5,621 of 5,621 (44,100
or 48,000 Hz, stereo). Bits 5-30 are read as one 26-bit rate, as vgmstream
does for these versions; the later 18-bit-rate-plus-block-align layout reads
the same values here because the upper bits are zero, so the corpus cannot
tell them apart [INF].

**Codec tag**, by evidence:

* tag 2 is **WMA in an ASF container** [OBS]: every one of the 5,621 corpus
  waves carries tag 2 and its first 16 bytes are the ASF Header Object GUID.
  The SDK has no WMA decoder of its own; each wave is a member that opens to
  exactly its ASF bytes, which ordinary players accept as a `.wma`. **Since
  2026-10-23 (package P1) each wave also plays and exports as WAV through an
  external FFmpeg** (`core.ffmpeg`, decoder chosen by the ASF stream's own
  format tag, demuxer `asf_o` over a pipe; `codecs.ffaudio`), and is listed
  with the refusal sentence when FFmpeg is absent. Population, one sweep
  (2026-10-23, FFmpeg 2021-12-23): 203 of 203 banks play, all 5,621 waves
  decode at the bank's rate and channel count with no decoder error
  logged, and their lengths run from 12 frames short of to 2,112 frames past
  each wave's ASF play duration (`srcsdk.tests.test_xwbwma`).
* tag 0 is PCM in every XACT version [SUP]; decoded (8- or 16-bit).
* tag 1 is read as Xbox ADPCM [INF] — the XACT 1.x tag order PCM, ADPCM, WMA,
  of which this corpus witnesses only the third — and decoded through
  `codecs.xadpcm` with its 64-samples-per-block convention. **No corpus wave
  exercises it**; the track says so.
* tag 3 is refused by name.

Read-only. Stdlib-only.
"""
import struct
import uuid

from .base import Codec, CONTENT_ERRORS, register
from . import xadpcm
from ..core import locator as locator_mod
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model.audio import Waveform
from ..validate.framework import Checker

MAGIC = b"WBND"
VERSION = 3
SEGMENTS = ("bank data", "entry metadata", "entry names", "wave data")
BANK_SIZE = 40
ENTRY_SIZE = 24

TAG_PCM, TAG_ADPCM, TAG_WMA = 0, 1, 2
TAG_NAMES = {TAG_PCM: "PCM", TAG_ADPCM: "Xbox ADPCM", TAG_WMA: "WMA"}

ASF_HEADER = uuid.UUID("75b22630-668e-11cf-a6d9-00aa0062ce6c")
ASF_FILE_PROPERTIES = uuid.UUID("8cabdca1-a947-11cf-8ee4-00c00c205365")
ASF_STREAM_PROPERTIES = uuid.UUID("b7dc0791-a9b7-11cf-8ee6-00c00c205365")
ASF_AUDIO_MEDIA = uuid.UUID("f8699e40-5b4d-11cf-a8fd-00805f5c442b")
WAVE_FORMAT_NAMES = {0x0160: "WMA v1", 0x0161: "WMA v2", 0x0162: "WMA Pro",
                     0x0163: "WMA Lossless", 0x0001: "PCM"}

CLAIMS = (
    provenance.Claim(
        "xwb.v3",
        "XACT wave bank version 3: four segments (bank data, entry metadata, "
        "entry names, wave data), a 40-byte bank record with a 16-byte name, "
        "and 24-byte entries {flags+duration, mini format, offset, length, "
        "loop start, loop length}.",
        provenance.OBS, ("Burnout 3 Xbox", "Revenge Xbox"),
        "Census population 2026-10-23: on 203 of 203 the entry segment is "
        "count x 24, the wave data segment ends at the file's end, and every "
        "wave lies inside it in ascending order; the mini-format rate and "
        "channel count equal each wave's own ASF stream properties on 5,621 "
        "of 5,621.",
        "python -m unittest srcsdk.tests.test_xwb",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
    provenance.Claim(
        "xwb.wma",
        "Mini-format codec tag 2 in a version-3 bank is WMA stored as a "
        "complete ASF file.",
        provenance.OBS, ("Burnout 3 Xbox", "Revenge Xbox"),
        "5,621 of 5,621 corpus waves carry tag 2 and begin with the ASF "
        "Header Object GUID 75B22630-668E-11CF-A6D9-00AA0062CE6C.",
        "python -m unittest srcsdk.tests.test_xwb",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "xwb.adpcm",
        "Mini-format codec tag 1 in a version-3 bank is Xbox ADPCM.",
        provenance.INF, (),
        "The XACT 1.x tag order (PCM, ADPCM, WMA) of which the corpus "
        "witnesses only tag 2; no corpus wave carries tag 1.",
        "", witnesses=(provenance.INFERENCE,)),
)


# ----------------------------------------------------------------- ASF ------
class AsfInfo(object):
    """What an ASF header says about its first audio stream."""
    __slots__ = ("duration", "format_tag", "channels", "sample_rate",
                 "bitrate", "note")

    def __init__(self):
        self.duration = None
        self.format_tag = None
        self.channels = None
        self.sample_rate = None
        self.bitrate = None
        self.note = ""

    @property
    def format_name(self):
        if self.format_tag is None:
            return "ASF"
        return WAVE_FORMAT_NAMES.get(self.format_tag,
                                     "format 0x%04X" % self.format_tag)


def read_asf_header(data):
    """Duration and audio format from an ASF Header Object (public ASF
    specification). Never raises: a header it cannot read leaves fields None
    and says why in `note`."""
    info = AsfInfo()
    try:
        if len(data) < 30 or uuid.UUID(bytes_le=bytes(data[:16])) != ASF_HEADER:
            info.note = "no ASF Header Object"
            return info
        hsize, count = struct.unpack_from("<QI", data, 16)
        pos, end = 30, min(len(data), hsize)
        preroll = 0
        for _ in range(count):
            if pos + 24 > end:
                break
            guid = uuid.UUID(bytes_le=bytes(data[pos:pos + 16]))
            osize = struct.unpack_from("<Q", data, pos + 16)[0]
            if osize < 24:
                break
            body = pos + 24
            if guid == ASF_FILE_PROPERTIES and body + 80 <= end:
                play, _send, preroll = struct.unpack_from("<QQQ", data,
                                                          body + 40)
                info.duration = max(0.0, play / 1e7 - preroll / 1000.0)
                info.bitrate = struct.unpack_from("<I", data, body + 76)[0]
            elif guid == ASF_STREAM_PROPERTIES and body + 54 + 16 <= end:
                stype = uuid.UUID(bytes_le=bytes(data[body:body + 16]))
                if stype == ASF_AUDIO_MEDIA and info.format_tag is None:
                    wf = body + 54
                    (info.format_tag, info.channels,
                     info.sample_rate) = struct.unpack_from("<HHI", data, wf)
            pos += osize
    except (struct.error, ValueError) as exc:
        info.note = "ASF header not read: %s" % exc
    return info


#: ASF audio format tag -> the FFmpeg decoder (package P1, `core.ffmpeg`).
WMA_DECODERS = {0x0160: "wmav1", 0x0161: "wmav2", 0x0162: "wmapro",
                0x0163: "wmalossless"}


def wma_decoder(wave):
    """The FFmpeg decoder for a tag-2 wave's ASF audio stream, or `""`."""
    info = wave.asf
    if info is None or info.note:
        return ""
    return WMA_DECODERS.get(info.format_tag, "")


# ----------------------------------------------------------------- bank -----
class Wave(object):
    __slots__ = ("index", "flags_duration", "format", "tag", "channels",
                 "sample_rate", "bits16", "play_offset", "play_length",
                 "loop_start", "loop_length", "offset", "record_offset",
                 "asf")

    def __init__(self, index, record_offset, words, data_offset):
        (self.flags_duration, self.format, self.play_offset,
         self.play_length, self.loop_start, self.loop_length) = words
        self.index = index
        self.record_offset = record_offset
        self.tag = self.format & 3
        self.channels = (self.format >> 2) & 7
        self.sample_rate = (self.format >> 5) & 0x3FFFFFF
        self.bits16 = bool(self.format >> 31)
        self.offset = data_offset + self.play_offset      # absolute
        self.asf = None

    @property
    def codec_name(self):
        return TAG_NAMES.get(self.tag, "tag %d" % self.tag)

    @property
    def end(self):
        return self.offset + self.play_length

    def __repr__(self):
        return "Wave(%d %s %dch %dHz +%d)" % (
            self.index, self.codec_name, self.channels, self.sample_rate,
            self.play_length)


class WaveBank(object):
    def __init__(self, version, segments, flags, name, entry_size,
                 name_size, alignment, last_word, waves, length, blob):
        self.version = version
        self.segments = segments
        self.flags = flags
        self.name = name
        self.entry_size = entry_size
        self.name_size = name_size
        self.alignment = alignment
        self.last_word = last_word
        self.waves = waves
        self.length = length
        self.blob = blob

    @property
    def data_offset(self):
        return self.segments[3][0]

    @property
    def cut_short(self):
        """`(bytes the header counts, bytes held)` of a cut file, or None."""
        stated = sum(self.segments[-1])
        return (stated, len(self.blob)) if stated > len(self.blob) else None

    def held(self, wave):
        """How many of a wave's bytes the file has: all, but in a cut one."""
        return max(0, min(wave.play_length, len(self.blob) - wave.offset))

    def wave_bytes(self, wave):
        return self.blob[wave.offset:wave.end]

    def waveform(self, wave, label=""):
        """Decoded samples for one wave, or None for a codec not decoded."""
        data = self.wave_bytes(wave)
        ch = max(1, wave.channels)
        if wave.tag == TAG_PCM:
            if wave.bits16:
                n = len(data) // 2
                samples = list(struct.unpack("<%dh" % n, data[:2 * n]))
            else:
                samples = [(b - 128) << 8 for b in data]
            return Waveform(label or "wave %d" % wave.index, samples,
                            wave.sample_rate, ch)
        if wave.tag == TAG_ADPCM:
            try:
                samples = xadpcm.decode(data, ch)
            except xadpcm.XAdpcmError as exc:
                raise ValueError("wave %d is not Xbox ADPCM as read: %s"
                                 % (wave.index, exc))
            return Waveform(label or "wave %d" % wave.index, samples,
                            wave.sample_rate, ch)
        return None

    def __repr__(self):
        return "WaveBank(%r, v%d, %d waves)" % (self.name, self.version,
                                                len(self.waves))


def parse_xwb(blob):
    n = len(blob)
    if bytes(blob[:4]) != MAGIC:
        if bytes(blob[:4]) == b"DNBW":
            raise ValueError("a big-endian ('DNBW') Xbox 360 wave bank; this "
                             "reader covers the original-Xbox 'WBND' version "
                             "3 layout only")
        raise ValueError("not an XACT wave bank: the file begins %s, not "
                         "'WBND'" % bytes(blob[:4]).hex(" "))
    if n < 0x28:
        raise ValueError("an XACT version-3 header is 40 bytes; the file is "
                         "%d" % n)
    version = struct.unpack_from("<I", blob, 4)[0]
    if version != VERSION:
        raise ValueError("XACT wave bank version %d; only version 3 (the "
                         "original-Xbox layout every corpus bank uses) is "
                         "read" % version)
    segs = [struct.unpack_from("<II", blob, 8 + 8 * i) for i in range(4)]
    for (off, length), label in zip(segs, SEGMENTS):
        # The last one may: that is a file cut short, and it plays up to
        # there (2026-12-23; until then one missing byte cost every sound).
        if length and (off if label == SEGMENTS[3] else off + length) > n:
            raise ValueError("the %s segment %d..%d runs past the %d-byte "
                             "file" % (label, off, off + length, n))
    boff, blen = segs[0]
    if blen != BANK_SIZE:
        raise ValueError("the bank data segment is %d bytes; version 3's "
                         "bank record is 40" % blen)
    flags, count = struct.unpack_from("<II", blob, boff)
    name = bytes(blob[boff + 8:boff + 24]).split(b"\0", 1)[0].decode(
        "latin-1")
    esize, nsize, align, last = struct.unpack_from("<IIII", blob, boff + 24)
    eoff, elen = segs[1]
    if esize != ENTRY_SIZE or elen != count * esize:
        raise ValueError("%d entries of %d bytes do not fill the %d-byte "
                         "entry segment (version 3 entries are 24 bytes)"
                         % (count, esize, elen))
    doff, dlen = segs[3]
    if doff + dlen < n:
        raise ValueError("the wave data segment ends at %d; the file is %d "
                         "bytes" % (doff + dlen, n))
    waves = []
    prev = 0
    for i in range(count):
        rec = eoff + i * ENTRY_SIZE
        w = Wave(i, rec, struct.unpack_from("<6I", blob, rec), doff)
        if w.play_offset < prev or w.play_offset + w.play_length > dlen:
            raise ValueError("wave %d spans %d..%d of a %d-byte data segment "
                             "(previous wave ends at %d)"
                             % (i, w.play_offset,
                                w.play_offset + w.play_length, dlen, prev))
        prev = w.play_offset + w.play_length
        if w.tag == TAG_WMA:
            w.asf = read_asf_header(blob[w.offset:min(w.end,
                                                      w.offset + 4096)])
        waves.append(w)
    return WaveBank(version, segs, flags, name, esize, nsize, align, last,
                    waves, n, blob)


@register
class XwbCodec(Codec):
    name = "xwb"
    ext = (".xwb",)
    magic = MAGIC
    platform = "xbox"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_xwb(blob)

    def validate(self, obj, ctx=None):
        c = Checker("xwb")
        c.error(obj.cut_short is None, "CUT_SHORT",
                "the header counts %d bytes and the file holds %d"
                % (obj.cut_short or (0, 0)), "xwb.v3")
        bad = [w.index for w in obj.waves if w.tag == TAG_WMA
               and obj.held(w) == w.play_length
               and w.asf is not None and w.asf.note]
        c.error(not bad, "WMA_NOT_ASF",
                "tag-2 waves without an ASF header: %s" % bad[:10], "xwb.wma")
        tags = sorted(set(w.tag for w in obj.waves))
        c.warn(all(t in TAG_NAMES for t in tags), "UNKNOWN_TAG",
               "codec tags not interpreted: %s"
               % [t for t in tags if t not in TAG_NAMES], "xwb.v3")
        if any(w.tag == TAG_ADPCM for w in obj.waves):
            c.note("ADPCM_INFERRED", "tag 1 is read as Xbox ADPCM, which no "
                   "corpus bank witnesses", "xwb.adpcm")
        c.count("waves", len(obj.waves))
        c.count("wave_bytes", sum(w.play_length for w in obj.waves))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 0x28, "xwb/header", claim="xwb.v3")
        boff, blen = obj.segments[0]
        led.own(boff, blen, "xwb/bank", claim="xwb.v3")
        for w in obj.waves:
            led.own(w.record_offset, ENTRY_SIZE, "xwb/entry/%d" % w.index,
                    claim="xwb.v3")
            if obj.held(w):
                if w.tag in (TAG_PCM, TAG_ADPCM):
                    led.own(w.offset, obj.held(w), "xwb/wave/%d" % w.index,
                            claim="xwb.v3")
                else:
                    led.carry(w.offset, obj.held(w),
                              "xwb/wave/%d" % w.index,
                              reason=spans_mod.NOT_MODELLED,
                              detail="%s payload; a member"
                                     % w.codec_name)
        return led.seal(reason=spans_mod.PADDING, owner="xwb/(padding)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "XACT wave bank", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="xwb.v3",
            detail="%s: %d waves" % (obj.name, len(obj.waves)),
            fields=[("bank name", obj.name), ("version", obj.version),
                    ("waves", len(obj.waves)),
                    ("flags", "0x%08X" % obj.flags),
                    ("alignment", obj.alignment),
                    ("entry-name size", obj.name_size),
                    ("bank word +36 (unmeasured)", obj.last_word)]
                   + [("%s segment" % label, "%d +%d" % seg)
                      for label, seg in zip(SEGMENTS, obj.segments)],
            obj=obj)
        for w in obj.waves:
            fields = [("index", w.index), ("codec", w.codec_name),
                      ("channels", w.channels),
                      ("sample rate", w.sample_rate),
                      ("bits", 16 if w.bits16 else 8),
                      ("offset", w.offset), ("length", w.play_length),
                      ("loop start", w.loop_start),
                      ("loop length", w.loop_length),
                      ("flags+duration", "0x%08X" % w.flags_duration)]
            if w.asf is not None:
                fields += [("ASF audio", w.asf.format_name),
                           ("ASF duration", "%.3f s" % w.asf.duration
                            if w.asf.duration is not None else "-")]
            root.add(OutlineNode(
                "wave %d" % w.index, kind=outline.AUDIO, offset=w.offset,
                size=w.play_length,
                grade=provenance.OBS if w.tag != TAG_ADPCM
                else provenance.INF,
                claim="xwb.wma" if w.tag == TAG_WMA else "xwb.v3",
                detail="%s, %d Hz, %d ch, %d bytes"
                       % (w.codec_name, w.sample_rate, w.channels,
                          w.play_length),
                fields=fields, obj=w))
        return root

    def members(self, obj, ctx=None):
        return [locator_mod.Member(
            str(w.index), label="wave %d (%s)" % (w.index, w.codec_name),
            kind=outline.AUDIO, opens=obj.held(w) > 0, size=obj.held(w),
            extent=(w.offset, obj.held(w)), obj=w) for w in obj.waves]

    def normalize_member_key(self, key):
        try:
            return str(int(key))
        except (TypeError, ValueError):
            return key

    def previews(self, obj, ctx=None):
        source = ((ctx.source if ctx else "") or "").replace("\\", "/")
        stem = source.rsplit("/", 1)[-1] or obj.name or "bank"
        out = []
        for w in obj.waves:
            label, cut = "%s — wave %d" % (stem, w.index), ""
            held = obj.held(w)
            if held < w.play_length and (w.tag == TAG_WMA or not held):
                out.append(_cut_track(obj, w, label))
                continue
            if w.tag == TAG_WMA and wma_decoder(w):
                # Package P1: the wave is a complete ASF, piped to FFmpeg.
                from . import ffaudio
                info = w.asf
                out.append(ffaudio.track(
                    label, (lambda wv=w: obj.wave_bytes(wv)), wma_decoder(w),
                    info.format_name, input_format="asf_o",
                    rate=w.sample_rate, channels=w.channels,
                    frames=(int(round(info.duration * w.sample_rate))
                            if info.duration is not None else None),
                    duration=info.duration, size=w.play_length,
                    offset=w.offset, obj=w,
                    note="%s, wave %d of the bank"
                         % (info.format_name, w.index)))
                continue
            if w.tag == TAG_WMA:
                info = w.asf
                duration = info.duration if info else None
                note = ("WMA in an ASF container (%s); the SDK has no WMA "
                        "decoder. Open or export the member (wave %d) to play "
                        "it in an ordinary player."
                        % (info.format_name if info else "ASF", w.index))
                decodable = False
            elif w.tag in (TAG_PCM, TAG_ADPCM):
                ch = max(1, w.channels)
                frames = (len(obj.wave_bytes(w)) // (2 * ch) if w.tag ==
                          TAG_PCM and w.bits16 else
                          len(obj.wave_bytes(w)) // ch if w.tag == TAG_PCM
                          else xadpcm.frames(held, ch))
                rate = float(w.sample_rate or 1)
                duration = frames / rate
                if held < w.play_length:
                    cut = preview.cut_short(
                        duration, duration * w.play_length / held)
                note = ("PCM, as the bank declares." if w.tag == TAG_PCM else
                        "Codec tag 1 read as Xbox ADPCM [INF]: no corpus "
                        "bank uses this tag, so this decode is unexercised.")
                decodable = True
            else:
                duration = None
                note = "codec tag %d is not interpreted" % w.tag
                decodable = False
            out.append(preview.AudioTrack(
                label,
                waveform=(lambda wv=w, lab=label: obj.waveform(wv, lab)),
                decodable=decodable, note=note,
                columns=(w.codec_name, "%d Hz" % w.sample_rate, w.channels,
                         preview.format_duration(duration)
                         if duration is not None else "-",
                         "%d" % held, ""),
                offset=w.offset, size=held, obj=w, cut=cut))
        return {preview.AUDIO: out} if out else {}


def _cut_track(bank, wave, label):
    """The row of a WMA wave the file ends in, or of any it ends before. Such
    a wave is a whole WMA file cut short, and `codecs.asf` plays those."""
    from . import asf
    codec, held = asf.AsfCodec(), bank.wave_bytes(wave)
    try:
        tracks = codec.previews(codec.parse(held)).get(preview.AUDIO)
    except CONTENT_ERRORS:                          # not even its header
        tracks = None
    if not tracks:
        return preview.AudioTrack(
            label, cut=preview.MISSING, columns=(
                wave.codec_name, "%d Hz" % wave.sample_rate, wave.channels,
                "-", "%d" % len(held), ""),
            offset=wave.offset, size=len(held), obj=wave)
    track, = tracks
    track.label, track.obj = label, wave
    track.offset, track.size = wave.offset, len(held)
    return track
