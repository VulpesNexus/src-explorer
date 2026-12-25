"""
srcsdk.codecs.xwbx360 — Xbox 360 XACT wave banks (`DNBW`, big-endian, XMA).

Burnout Revenge on Xbox 360 ships 140 wave banks per build — `.hwb` for the
cars' engine banks (`pveh/`) and `.xwb` for everything else (`sound/`,
`tracks/`) — 980 files over seven builds. `DNBW` is `WBND` with its bytes
reversed: these are Microsoft XACT wave banks, the same family as the
original-Xbox banks `codecs.xwb` reads, written by a big-endian console. The
`.xwb` note in `core.formats` calling the magic Criterion's is contradicted
by this reading (and by vgmstream, which opens them as XACT).

The layout, XACT 2 (big-endian; versions 23 and 34 are the only two in the
corpus):

    +0x00  "DNBW"
    +0x04  u32  version                       34 (most banks) or 23
    +0x08  5 x {u32 offset, u32 length}: bank data, entry metadata, entry
           names, (empty in every corpus bank), wave data
    bank data (96 bytes): u32 flags, u32 entry count, char name[64],
           u32 entry size (40 at v34, 24 at v23), u32 entry-name size (64),
           u32 alignment (2,048), u32 compact format (0), u64 build time
    entry: u32 flags (bits 0-3) + sample count (bits 4-31), u32 mini
           format, u32 play offset, u32 play length, u32 loop start, u32
           loop end (XMA loop region: bit offsets and subframes); v34 adds
           16 bytes, zero in the corpus. The region says where a sound would
           repeat, not that it does: see `repeats`
    mini format (XACT 2 up to version 34): bit 0 codec (0 PCM, 1 XMA),
           bits 1-3 channels, bits 4-22 sample rate, bits 24-31 the
           block-align byte, bit 31 also the 16-bit flag
    names: one 64-byte NUL-padded name per entry

The mini-format layout is the one vgmstream's `xwb.c` reads for XACT 2 up to
version 34 (its `XACT2_2_MAX`), and differs from `codecs.xwb`'s version-3
layout by one bit; read with `codecs.xwb`'s layout every rate here halves and
the channel counts go wrong. It is checked three ways: the rates it gives are
ones a sound designer chooses (48,000, 44,100, 32,768, 32,001, 24,000 …),
FFmpeg decodes each wave at the declared rate and channel count to the
**sample count the entry declares** (to within 64, below), and vgmstream (an
independent reader of the same container, run once as an oracle, never
shipped) agrees with this reader on codec, rate, channels, sample count and
name for 181 of 181 waves of four banks (`srcsdk.tests.test_xwbx360`).

**Decoding: XMA through FFmpeg, inside a RIFF the codec writes.** A bank's XMA
is raw 2,048-byte XMA packets with no header of its own, so `xma1_riff()`
wraps each wave in a RIFF `WAVE` whose `fmt ` chunk is an `XMAWAVEFORMAT`
(format tag 0x0165, one stream per two channels), built **only from the
entry's own fields**: rate, channel count, payload. XMA1 rather than XMA2
because XACT banks before version 39 carry XMA1 (vgmstream's reading; the
corpus banks are 23 and 34). **Validated by decoding the whole population**
(2026-10-23, FFmpeg 2021-12-23, one sweep): 980 of 980 banks parse and
validate, and all 14,819 waves decode at the declared rate and channel
count. The decoded sample count equals the entry's declared count exactly on
7,581 of the 7,749 waves of the sound and music banks, and on 266 of the
7,070 engine-loop waves under `pveh/`; every one of the 14,819 is within 64
samples of it (decoded minus declared from -64 to +63).

**The decoded length is kept; the declared count is not imposed** (decided
2026-10-23 on measurement, `srcsdk.tests.test_xwbx360.LoopLength`). XMA
codes 512 samples per frame and each frame opens with its 15-bit length; the
loop-end bit offset (`loop_b >> 4`) lands exactly on a frame start counted
that way on 23 of 23 waves inspected [decoded], and FFmpeg drops 64 priming
samples and applies the trim fields the frames carry [community: FFmpeg 5.0
`wmaprodec.c`], which is why effects come out at exactly the declared count.
On the engine loops, where the declared count is shorter than the decode the
extra samples are the sound itself, and cutting them makes the loop seam
click (prediction jump 10.8 to 37.9 against 0.0 to 1.5 untrimmed); where it
is longer no coded sample exists, and vgmstream reaches it by padding zeros
(a silent gap in every pass of the loop) [observed, `Car1A.hwb`]. Why the
declared count differs on loops is **unmeasured**. A wrong channel count or rate does not survive the check: read
with `codecs.xwb`'s version-3 bit layout, a 44,100 Hz mono wave becomes
22,050 Hz with 0 channels and decodes to nothing like its declared count.

PCM entries (tag 0) are big-endian 16-bit and decoded here without FFmpeg;
no corpus wave uses them.

Drill (2026-10-23, `tools/drill.py`, restored and hash-checked): the mini
format read with the two-bit-tag layout (`>> 5` rate, `>> 2` channels, which
`codecs.xwb`'s version 3 shares). Four tests went red: the synthetic one
(`(1, 1, 22050, …) != (1, 2, 44100, …)`), the population's `validate` (waves
with no channels), the sampled decode (no waveform for `Gen_HUD.xwb` wave 0)
and the PCM one; green as written.

Read-only. Stdlib-only.
"""
import array
import struct
import sys

from .base import Codec, register
from . import ffaudio
from ..core import locator as locator_mod
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model.audio import Waveform
from ..validate.framework import Checker

MAGIC = b"DNBW"
SEGMENTS = ("bank data", "entry metadata", "entry names", "reserved",
            "wave data")
BANK_SIZE = 96
#: Versions this reader accepts: XACT 2 without a header-version word.
MIN_VERSION, MAX_VERSION = 4, 41
#: Up to here the mini format is tag:1, channels:3, rate:19 (vgmstream).
NARROW_TAG_MAX = 34
#: Up to here tag 1 is XMA1; later XACT 2 banks carry XMA2.
XMA1_MAX = 38
XMA_PACKET = 2048

TAG_PCM, TAG_XMA, TAG_ADPCM = 0, 1, 2
TAG_NAMES = {TAG_PCM: "PCM", TAG_XMA: "XMA", TAG_ADPCM: "MS ADPCM"}

CLAIMS = (
    provenance.Claim(
        "xwbx360.layout",
        "DNBW banks are XACT 2 wave banks written big-endian: five segments "
        "(bank data, entries, names, reserved, wave data), a 96-byte bank "
        "record with a 64-byte name, and 24- or 40-byte entries.",
        provenance.OBS, ("Revenge Xbox 360",),
        "On every corpus bank the entry segment is count x entry size, the "
        "names segment count x 64, the data segment ends at the file's end "
        "and every wave lies inside it.",
        "python -m unittest srcsdk.tests.test_xwbx360",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
    provenance.Claim(
        "xwbx360.miniformat",
        "Up to version 34 the mini format is codec:1, channels:3, rate:19 "
        "from bit 0; tag 1 is XMA1.",
        provenance.OBS, ("Revenge Xbox 360",),
        "vgmstream's XACT 2 reading; FFmpeg decodes each wave, wrapped at "
        "the declared rate and channels, to the declared sample count.",
        "python -m unittest srcsdk.tests.test_xwbx360",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)


def repeats(source):
    """Whether the game repeats the sounds of the bank named `source`.

    A bank cannot say. Its encoder gives every wave longer than two XMA frames
    a loop region over its whole length, breaking glass and horns as well:
    1,090 of the 1,107 waves in the `.xwb` banks of a retail disc, and the
    other 17 are too short for one. The program decides sound by sound: every
    caller of `CGtSoundVoiceManager::TriggerRealVoice` states it, and
    `CGtSoundRealVoice::SetLooped` (0x8234C570 of the 2006-02-07 prototype)
    turns it into an endless loop count or 0. `CB4SoundEngineModelLoop::Start`
    asks for it, and it plays the engine banks, `.hwb`. Until 2026-12-24 every
    sound was listed as looped, and exported with a loop."""
    return str(source or "").lower().endswith(".hwb")


class Wave(object):
    __slots__ = ("index", "record_offset", "info", "format", "play_offset",
                 "play_length", "loop_a", "loop_b", "extra", "name", "offset",
                 "tag", "channels", "sample_rate", "align_byte", "bits16",
                 "version")

    def __init__(self, index, record_offset, words, extra, data_offset,
                 version):
        (self.info, self.format, self.play_offset, self.play_length,
         self.loop_a, self.loop_b) = words
        self.index = index
        self.record_offset = record_offset
        self.extra = extra
        self.version = version
        self.name = ""
        self.offset = data_offset + self.play_offset
        f = self.format
        if version <= NARROW_TAG_MAX:
            self.tag = f & 1
            self.channels = (f >> 1) & 7
            self.sample_rate = (f >> 4) & 0x7FFFF
            self.align_byte = (f >> 24) & 0xFF
        else:
            self.tag = f & 3
            self.channels = (f >> 2) & 7
            self.sample_rate = (f >> 5) & 0x3FFFF
            self.align_byte = (f >> 23) & 0xFF
        self.bits16 = bool(f >> 31)

    @property
    def flags(self):
        return self.info & 0xF

    @property
    def samples(self):
        return self.info >> 4

    @property
    def end(self):
        return self.offset + self.play_length

    @property
    def codec_name(self):
        if self.tag == TAG_XMA:
            return "XMA1" if self.version <= XMA1_MAX else "XMA2"
        return TAG_NAMES.get(self.tag, "tag %d" % self.tag)

    @property
    def duration(self):
        return self.samples / float(self.sample_rate or 1)

    # The XMA loop region as `CGtSoundRealVoice::SetupPacket` unpacks it for
    # the voice (0x8234C160 of the 2006-02-07 prototype, the same code in every
    # retail program): start bit, end bit << 4 | last quarter << 2 | quarters
    # skipped less one [decoded 2026-12-24; vgmstream reads it alike].
    @property
    def loop_start_bit(self):
        return self.loop_a

    @property
    def loop_end_bit(self):
        return self.loop_b >> 4

    def loop_frames(self):
        """`(first sample, None)` when the entry has a loop region, else None.

        Every looped wave held repeats from its first or second XMA frame to
        its end, and the decoded length is the loop's (the seam is clean
        there; see the module docstring). A frame is 512 samples in four
        parts, and playback begins at the third part of the first frame.
        """
        if self.tag != TAG_XMA or not self.loop_end_bit:
            return None
        frame = 0 if self.loop_start_bit <= 32 else 1
        return max(0, frame * 512 + (self.loop_b & 3) * 128 - 256), None

    def __repr__(self):
        return "Wave(%d %r %s %dch %dHz %d samples)" % (
            self.index, self.name, self.codec_name, self.channels,
            self.sample_rate, self.samples)


class WaveBank(object):
    def __init__(self, version, segments, flags, name, entry_size,
                 name_size, alignment, compact, build_time, waves, blob):
        self.version = version
        self.segments = segments
        self.flags = flags
        self.name = name
        self.entry_size = entry_size
        self.name_size = name_size
        self.alignment = alignment
        self.compact = compact
        self.build_time = build_time
        self.waves = waves
        self.blob = blob

    @property
    def length(self):
        return len(self.blob)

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

    def riff(self, wave):
        """The wave as a RIFF FFmpeg's `wav` demuxer reads (XMA only). Of a
        cut one, the packets that are whole."""
        data = self.wave_bytes(wave)
        if len(data) < wave.play_length:
            data = data[:len(data) // XMA_PACKET * XMA_PACKET]
        return xma1_riff(data, wave.sample_rate, wave.channels)

    def pcm_waveform(self, wave, label=""):
        data = self.wave_bytes(wave)
        ch = max(1, wave.channels)
        if wave.bits16:
            samples = array.array("h")
            samples.frombytes(data[:len(data) // 2 * 2])
            if sys.byteorder == "little":
                samples.byteswap()
        else:
            samples = array.array("h", ((b - 128) << 8 for b in data))
        return Waveform(label or "wave %d" % wave.index, samples,
                        wave.sample_rate, ch)


def xma1_riff(payload, rate, channels):
    """A RIFF `WAVE` around raw XMA packets: `fmt ` is an `XMAWAVEFORMAT`
    (tag 0x0165, 16 bits, one `XMASTREAMFORMAT` per two channels), `data` is
    the payload unchanged. Loop fields are left zero: the decode is one pass.
    """
    streams = []
    left = max(1, channels)
    byte_rate = rate * 2
    while left > 0:
        ch = min(2, left)
        left -= ch
        mask = 0x3 if ch == 2 else 0x4
        streams.append(struct.pack("<IIIIBBH", byte_rate, rate, 0, 0, 0, ch,
                                   mask if channels <= 2 else 0))
    fmt = struct.pack("<HHHHHBB", 0x0165, 16, 0, 0, len(streams), 0, 1) \
        + b"".join(streams)
    body = (b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
            + b"data" + struct.pack("<I", len(payload)) + bytes(payload))
    return b"RIFF" + struct.pack("<I", len(body)) + body


def parse_xwbx360(blob):
    n = len(blob)
    if bytes(blob[:4]) != MAGIC:
        raise ValueError("not a big-endian XACT wave bank: the file begins "
                         "%s, not 'DNBW'" % bytes(blob[:4]).hex(" "))
    if n < 0x30:
        raise ValueError("an XACT 2 header is 48 bytes; the file is %d" % n)
    version = struct.unpack_from(">I", blob, 4)[0]
    if not MIN_VERSION <= version <= MAX_VERSION:
        raise ValueError("XACT wave bank version %d; this reader covers the "
                         "XACT 2 layout, versions %d to %d (the corpus holds "
                         "23 and 34)" % (version, MIN_VERSION, MAX_VERSION))
    segs = [struct.unpack_from(">II", blob, 8 + 8 * i) for i in range(5)]
    for (off, length), label in zip(segs, SEGMENTS):
        # The last one may: that is a file cut short, and it plays up to
        # there (2026-12-23; until then one missing byte cost every sound).
        if length and (off if label == SEGMENTS[4] else off + length) > n:
            raise ValueError("the %s segment %d..%d runs past the %d-byte "
                             "file" % (label, off, off + length, n))
    boff, blen = segs[0]
    if blen != BANK_SIZE:
        raise ValueError("the bank data segment is %d bytes; XACT 2's bank "
                         "record is 96" % blen)
    flags, count = struct.unpack_from(">II", blob, boff)
    name = bytes(blob[boff + 8:boff + 72]).split(b"\0", 1)[0].decode(
        "latin-1")
    esize, nsize, align, compact = struct.unpack_from(">IIII", blob,
                                                      boff + 72)
    (build_time,) = struct.unpack_from(">Q", blob, boff + 88)
    if compact:
        raise ValueError("a compact-format bank (format word 0x%08X); every "
                         "corpus bank is the full layout this reader covers"
                         % compact)
    eoff, elen = segs[1]
    if esize < 24 or elen != count * esize:
        raise ValueError("%d entries of %d bytes do not fill the %d-byte "
                         "entry segment" % (count, esize, elen))
    noff, nlen = segs[2]
    if nlen and nlen != count * nsize:
        raise ValueError("the names segment is %d bytes; %d names of %d "
                         "bytes are %d" % (nlen, count, nsize, count * nsize))
    doff, dlen = segs[4]
    if doff + dlen < n:
        raise ValueError("the wave data segment ends at %d; the file is %d "
                         "bytes" % (doff + dlen, n))
    waves = []
    for i in range(count):
        rec = eoff + i * esize
        w = Wave(i, rec, struct.unpack_from(">6I", blob, rec),
                 bytes(blob[rec + 24:rec + esize]), doff, version)
        if w.play_offset + w.play_length > dlen:
            raise ValueError("wave %d spans %d..%d of a %d-byte data segment"
                             % (i, w.play_offset,
                                w.play_offset + w.play_length, dlen))
        if nlen:
            raw = bytes(blob[noff + i * nsize:noff + (i + 1) * nsize])
            w.name = raw.split(b"\0", 1)[0].decode("latin-1")
        waves.append(w)
    return WaveBank(version, segs, flags, name, esize, nsize, align, compact,
                    build_time, waves, bytes(blob))


@register
class XwbX360Codec(Codec):
    name = "xwbx360"
    title = "XACT wave bank (Xbox 360, big-endian)"
    ext = (".hwb",)
    magic = MAGIC
    platform = "x360"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_xwbx360(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.cut_short is None, "CUT_SHORT",
                "the header counts %d bytes and the file holds %d"
                % (obj.cut_short or (0, 0)), "xwbx360.layout")
        tags = sorted(set(w.tag for w in obj.waves))
        c.warn(all(t in (TAG_PCM, TAG_XMA) for t in tags), "UNKNOWN_TAG",
               "codec tags not interpreted: %s" % tags, "xwbx360.miniformat")
        odd = [w.index for w in obj.waves if w.tag == TAG_XMA
               and w.play_length % XMA_PACKET]
        c.error(not odd, "XMA_PACKETS",
                "XMA waves whose length is not whole 2,048-byte packets: %s"
                % odd[:10], "xwbx360.layout")
        bad = [w.index for w in obj.waves
               if not w.channels or not w.sample_rate]
        c.error(not bad, "FORMAT", "waves with no channels or rate: %s"
                % bad[:10], "xwbx360.miniformat")
        c.warn(obj.version <= NARROW_TAG_MAX, "VERSION_UNWITNESSED",
               "version %d: the mini-format layout above 34 is vgmstream's "
               "and no corpus bank witnesses it" % obj.version,
               "xwbx360.miniformat")
        c.count("waves", len(obj.waves))
        c.count("wave_bytes", sum(w.play_length for w in obj.waves))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 0x30, "xwbx360/header", claim="xwbx360.layout")
        boff, blen = obj.segments[0]
        led.own(boff, blen, "xwbx360/bank", claim="xwbx360.layout")
        noff, _nlen = obj.segments[2]
        for w in obj.waves:
            led.own(w.record_offset, obj.entry_size,
                    "xwbx360/entry/%d" % w.index, claim="xwbx360.layout")
            if _nlen:
                led.own(noff + w.index * obj.name_size, obj.name_size,
                        "xwbx360/name/%d" % w.index, claim="xwbx360.layout")
            if obj.held(w):
                led.carry(w.offset, obj.held(w), "xwbx360/wave/%d" % w.index,
                          reason=spans_mod.NOT_MODELLED,
                          detail="%s payload; a member" % w.codec_name)
        return led.seal(reason=spans_mod.PADDING, owner="xwbx360/(padding)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "XACT wave bank (Xbox 360)", kind=outline_mod.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="xwbx360.layout",
            detail="%s: %d waves, version %d" % (obj.name, len(obj.waves),
                                                 obj.version),
            fields=[("bank name", obj.name), ("version", obj.version),
                    ("waves", len(obj.waves)),
                    ("flags", "0x%08X" % obj.flags),
                    ("entry size", obj.entry_size),
                    ("entry-name size", obj.name_size),
                    ("alignment", obj.alignment),
                    ("build time (FILETIME)", "0x%016X" % obj.build_time)]
                   + [("%s segment" % label, "%d +%d" % seg)
                      for label, seg in zip(SEGMENTS, obj.segments)],
            obj=obj)
        for w in obj.waves:
            root.add(OutlineNode(
                w.name or "wave %d" % w.index, kind=outline_mod.AUDIO,
                offset=w.offset, size=w.play_length, grade=provenance.OBS,
                claim="xwbx360.miniformat",
                detail="%s, %d Hz, %d ch, %d samples" % (
                    w.codec_name, w.sample_rate, w.channels, w.samples),
                fields=[("index", w.index), ("name", w.name),
                        ("codec", w.codec_name), ("channels", w.channels),
                        ("sample rate", w.sample_rate),
                        ("samples", w.samples),
                        ("duration", preview.format_duration(w.duration)),
                        ("entry flags", w.flags),
                        ("offset", w.offset), ("length", w.play_length),
                        ("loop region, first bit",
                         w.loop_start_bit),
                        ("loop region, last bit",
                         w.loop_end_bit),
                        ("loop word", "0x%08X" % w.loop_b),
                        ("mini format", "0x%08X" % w.format)],
                obj=w))
        return root

    def members(self, obj, ctx=None):
        if obj is None:
            return []
        return [locator_mod.Member(
            str(w.index), label="%s (%s)" % (w.name or "wave %d" % w.index,
                                            w.codec_name),
            kind=outline_mod.AUDIO, opens=obj.held(w) > 0,
            size=obj.held(w), extent=(w.offset, obj.held(w)), obj=w)
            for w in obj.waves]

    def normalize_member_key(self, key):
        try:
            return str(int(key))
        except (TypeError, ValueError):
            return key

    def previews(self, obj, ctx=None):
        source = ((ctx.source if ctx else "") or "").replace("\\", "/")
        stem = source.rsplit("/", 1)[-1] or obj.name or "bank"
        looped = repeats(source)
        out = []
        for w in obj.waves:
            label = "%s — %s" % (stem, w.name or "wave %d" % w.index)
            held, frames, cut = obj.held(w), w.samples, ""
            if held < w.play_length:
                # How long an XMA packet lasts varies a little.
                whole = held // XMA_PACKET * XMA_PACKET \
                    if w.tag == TAG_XMA else held
                frames = w.samples * whole // w.play_length
                cut = preview.cut_short(
                    frames / float(w.sample_rate or 1), w.duration,
                    about=w.tag == TAG_XMA)
            if w.tag == TAG_XMA:
                decoder = "xma1" if w.version <= XMA1_MAX else "xma2"
                out.append(ffaudio.track(
                    label, (lambda wv=w: obj.riff(wv)), decoder, w.codec_name,
                    input_format="wav", rate=w.sample_rate,
                    channels=w.channels, frames=frames,
                    size=held, offset=w.offset, obj=w, cut=cut,
                    partial=bool(cut),
                    loop=w.loop_frames() if looped and not cut else None,
                    note="XMA packets wrapped in a RIFF built from the bank "
                         "entry's own rate and channel count"))
            elif w.tag == TAG_PCM:
                out.append(preview.AudioTrack(
                    label,
                    waveform=(lambda wv=w, lab=label:
                              obj.pcm_waveform(wv, lab)),
                    decodable=True,
                    note="Big-endian PCM, as the bank declares; no corpus "
                         "wave uses it.",
                    columns=("PCM", "%d Hz" % w.sample_rate, w.channels,
                             preview.format_duration(
                                 frames / float(w.sample_rate or 1)),
                             "%d" % held, ""),
                    offset=w.offset, size=held, obj=w, cut=cut))
            else:
                out.append(preview.AudioTrack(
                    label, waveform=None, decodable=False,
                    note="Listed, not decoded: codec tag %d (%s) is not "
                         "decoded by this reader." % (w.tag, w.codec_name),
                    columns=(w.codec_name, "%d Hz" % w.sample_rate,
                             w.channels, "-", "%d" % w.play_length, ""),
                    offset=w.offset, size=w.play_length, obj=w))
        out = preview.name_tracks(out, [w.name for w in obj.waves])
        return {preview.AUDIO: out} if out else {}
