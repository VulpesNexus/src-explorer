"""srcsdk.codecs.vag — PS2 SPU2 ADPCM samples (`.vag`), with or without a header.

295 corpus files, and two layouts under one extension:

* **headerless SPU2 ADPCM** — 294 files, every one Burnout 1 PS2 (demos,
  prototypes, retail): the front-end music (`MENU.VAG`, `CREDITS.VAG`,
  `SPLASH.VAG`, `INTROAVI.VAG`) and the race music (`TRACKS/*/TRACKn.VAG`,
  `STEREOn.VAG`, and on the January 2002 prototype `MONOn.VAG`). Offset 0 is
  already a 16-byte ADPCM block [observed: the first byte of every file is a
  legal predictor/shift byte, and every block's flag byte is 0x02].
* **Sony `VAGp`** — 1 file, `SCEE_DD/MUSIC.VAG` on the Burnout Revenge PAL
  demo: the published 48-byte big-endian header (magic, version, data size,
  sample rate, name), then mono ADPCM from 0x30 [observed: version 0x20, data
  size = file size - 48, 44,100 Hz, name `music2`].

The block encoding is the one `rwaudio.decode_vag` already reads, written from
`_RwaWaveConvVAGDecode` in the Aug 5 2002 prototype's own symbols: one byte of
predictor (high nibble, 0-4) and shift (low nibble, 0-12), one flag byte, 14
bytes of nibbles. This module is a container reader; it decodes nothing itself.

What the headerless files do not say, and how it was settled
------------------------------------------------------------
**Channels — measured per file, at parse time.** No field states them. A
16-byte de-interleave of a stereo file yields two smooth signals; reading a
mono file that way splices it. `layout()` decodes a 64 KiB window from the
middle of the file three ways (as one channel, and as the two channels of a
16-byte interleave) and calls the file stereo when the mean absolute sample
step of the two channels averages under `STEREO_RATIO` of the mono reading's.
Over the 294 headerless corpus files (35 distinct) the ratio is 0.338-0.935 on
every `TRACKn`, `STEREOn`, `MENU`, `CREDITS`, `SPLASH` and `INTROAVI`, and
1.184-1.964 on every `MONOn` of the 2002-01-03 NTSC-J prototype [decoded; the
file names are an independent witness and agree on 35 of 35 distinct files].
Interleave units of 32 B to 64 KiB were also tried on three stereo files and
never beat 16 B [decoded]. Why it separates: read as one channel, every block
of a stereo file is predicted from the *other* channel's last two samples, so
the error propagates through the predictor; the 1-in-28 boundary jump alone
would not (the mean boundary/inner step ratio is 0.90-1.12 on both kinds).
The margin is therefore a property of real program material: two synthetic
pure tones of equal level can sit near the threshold, which is why the
synthetic test uses tones of different level and why the threshold is a
measured constant rather than a derived one.

**Sample rate — correlated with twins, and only for the music.** The headerless
files declare none. Burnout 1 ships the same music on Xbox as RIFF/WAVE, which
does declare one (48,000 Hz), and on GameCube as mu-law. Frames per channel of
`MENU.VAG` (retail NTSC-U) divided by the Xbox `menu.wav`'s declared duration
is **48,001 Hz**, and for the twelve race tracks 46,938-49,210 Hz (their
masterings end at different points). The decoded envelope of `MENU.VAG` read at
48,000 Hz correlates with the Xbox channel 0 at r = 0.49, lag 0; read at 44,100
or 24,000 Hz the best is r = 0.20-0.23 at a 1.1-1.5 s lag [correlated]. So the
codec plays every headerless file at 48,000 Hz, the SPU2's native rate. For the
files with no twin (`SPLASH`, `INTROAVI` of the demos, the `MONOn` set) the
rate is **unmeasured** and the outline says so.

No writer: `build()` is refused, and the codec is read-only. `rwaudio`
carries an encoder, but no `.vag` round trip has been run through it.

Stdlib-only.
"""
import struct

from .base import STRUCTURAL, Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from . import rwaudio

BLOCK = rwaudio.VAG_BLOCK               # 16 bytes in, 28 samples out
SAMPLES_PER_BLOCK = rwaudio.VAG_SAMPLES
VAGP_MAGIC = b"VAGp"
VAGP_HEADER = 48
#: The SPU2's native rate, and what the music twins measure (module header).
HEADERLESS_RATE = 48000
#: Mean (two-channel step / one-channel step) below this reads as stereo.
#: Measured: stereo 0.338-0.935, mono 1.184-1.964 (module header).
STEREO_RATIO = 1.05
#: How much of a headerless file `layout()` decodes to decide.
LAYOUT_WINDOW = 1 << 16
#: Blocks `sniff` examines.
SNIFF_BLOCKS = 64

CLAIMS = (
    provenance.Claim(
        "vag.adpcm",
        "A .vag payload is PS2 SPU2 4-bit ADPCM in 16-byte blocks: a "
        "predictor (0-4) and shift (0-12) byte, a flag byte, 14 bytes of "
        "nibbles; rwaudio.decode_vag reads it.",
        provenance.OBS, ("Burnout 1 PS2", "Burnout Revenge PS2 demo"),
        "Every 16-byte block of the 294 headerless Burnout 1 files has a "
        "legal predictor and shift and flag byte 0x02; the one VAGp file has "
        "legal blocks from 0x30 and ends on flag 0x03.",
        "python -m unittest srcsdk.tests.test_vag",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "vag.vagp",
        "A file opening with 'VAGp' carries Sony's 48-byte big-endian header: "
        "version, reserved, data size, sample rate, 12 reserved bytes, a "
        "16-byte name; mono samples follow at 0x30.",
        provenance.OBS, ("Burnout Revenge PS2 demo",),
        "SCEE_DD/MUSIC.VAG: version 0x20, data size 2,047,120 = file size - "
        "48, 44,100 Hz, name 'music2'.",
        "python -m unittest srcsdk.tests.test_vag",
        witnesses=(provenance.BURNOUT, provenance.OFFICIAL)),
    provenance.Claim(
        "vag.channels",
        "A headerless Burnout 1 .vag is either mono or stereo interleaved one "
        "16-byte block per channel; which one is measured per file.",
        provenance.SUP, ("Burnout 1 PS2",),
        "Mean two-channel/one-channel decoded step ratio over a 64 KiB "
        "middle window: 0.338-0.935 on 25 distinct TRACK/STEREO/front-end "
        "files, 1.184-1.964 on 10 distinct MONOn files; the names agree on "
        "35 of 35 distinct. Units 32 B-64 KiB never beat 16 B on TRACK1, "
        "STEREO1 and MENU (retail NTSC-U).",
        "python -m unittest srcsdk.tests.test_vag",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "vag.rate",
        "Headerless Burnout 1 music .vag plays at 48,000 Hz.",
        provenance.INF, ("Burnout 1 PS2",),
        "No field declares a rate. Against the Xbox WAV twins (which declare "
        "48,000 Hz): MENU frames / menu.wav duration = 48,001 Hz; the twelve "
        "TRACKn 46,938-49,210 Hz; envelope r = 0.49 at lag 0 at 48 kHz versus "
        "<= 0.23 at 44.1 or 24 kHz. Files with no twin: unmeasured.",
        "scratch twin measurement, recorded in this module's header",
        witnesses=(provenance.BURNOUT, provenance.INFERENCE)),
)


class VagSample(object):
    """A parsed `.vag`: where its ADPCM starts, its layout, and what is known.

    Holds the payload and decodes nothing until `channel()` is called.
    """

    __slots__ = ("layout", "payload", "data_offset", "channels",
                 "sample_rate", "rate_source", "name", "version",
                 "declared_size", "actual_size", "ratio", "trailing")

    def __init__(self, layout, payload, data_offset, channels, sample_rate,
                 rate_source, name="", version=0, declared_size=0,
                 actual_size=0, ratio=None, trailing=0):
        self.layout = layout            # "vagp" | "headerless"
        self.payload = payload          # whole blocks, every channel
        self.data_offset = data_offset
        self.channels = channels
        self.sample_rate = sample_rate
        self.rate_source = rate_source  # a sentence: declared / correlated
        self.name = name
        self.version = version
        self.declared_size = declared_size
        self.actual_size = actual_size
        self.ratio = ratio              # the layout measurement, headerless
        self.trailing = trailing        # bytes after the last whole round

    @property
    def blocks(self):
        return len(self.payload) // BLOCK

    @property
    def blocks_per_channel(self):
        return self.blocks // self.channels if self.channels else 0

    @property
    def frames(self):
        return self.blocks_per_channel * SAMPLES_PER_BLOCK

    @property
    def duration(self):
        return self.frames / float(self.sample_rate or 1)

    def channel_bytes(self, index):
        if not 0 <= index < self.channels:
            raise IndexError("channel %d of %d" % (index, self.channels))
        if self.channels == 1:
            return self.payload
        stride = BLOCK * self.channels
        return b"".join(self.payload[base:base + BLOCK] for base in
                        range(index * BLOCK, len(self.payload) - BLOCK + 1,
                              stride))

    def channel(self, index, label=""):
        return rwaudio.decode_vag(self.channel_bytes(index),
                                  label or "channel %d" % index,
                                  self.sample_rate, 1)


def _mean_step(samples):
    n = len(samples)
    if n < 2:
        return 0.0
    return sum(abs(samples[i] - samples[i - 1]) for i in range(1, n)) / (n - 1)


def layout(payload, window=LAYOUT_WINDOW):
    """`(channels, ratio)` for a headerless payload, measured (module header).

    `ratio` is mean(step of each 16-byte de-interleaved channel) / step of the
    whole read as one channel; None when the payload is too short to judge,
    in which case the answer is mono, which claims the least.
    """
    stride = 2 * BLOCK
    if len(payload) < 64 * stride:
        return 1, None
    start = max(0, (len(payload) // 2 - window // 2)) // stride * stride
    w = payload[start:start + window]
    w = w[:len(w) // stride * stride]
    mono = _mean_step(rwaudio.decode_vag(w).samples)
    if mono <= 0:
        return 1, None
    left = b"".join(w[i:i + BLOCK] for i in range(0, len(w), stride))
    right = b"".join(w[i + BLOCK:i + stride] for i in range(0, len(w), stride))
    pair = (_mean_step(rwaudio.decode_vag(left).samples)
            + _mean_step(rwaudio.decode_vag(right).samples)) / 2.0
    ratio = pair / mono
    return (2 if ratio < STEREO_RATIO else 1), ratio


def _legal_blocks(blob, start, count):
    """Index of the first illegal block header in `count` blocks, or -1."""
    for k in range(count):
        pos = start + k * BLOCK
        if pos + BLOCK > len(blob):
            break
        head = blob[pos]
        if (head >> 4) > 4 or (head & 0x0F) > 12 or blob[pos + 1] > 7:
            return k
    return -1


@register
class VagCodec(Codec):
    name = "vag"
    ext = (".vag",)
    platform = "ps2"
    title = "PS2 ADPCM sample"
    magic = VAGP_MAGIC
    claims = CLAIMS
    needs_whole_file = True

    def match(self, path=None, blob=None):
        """`VAGp` (MAGIC) or the `.vag` extension (DECLARED) — never content
        alone.

        Headerless SPU2 ADPCM is a sample encoding, not a file format: a sniff
        that claimed it under any name took four Burnout Legends PSP demo
        files nothing identifies (`LEMMINGS/.../SFX.sbr`,
        `SFX_GameShare1.sbr`, `MERCURY/.../pause.msc`,
        `VTWT/SPRITE_COMMON_SPR_TITLE.BIN`) in the 2026-10-23 regression
        sweep over 64,455 other corpus files, and would have played them at
        48 kHz. Whether they are ADPCM is a **hypothesis** for whoever reads
        those containers; `sniff()` still answers for `identify()`'s
        content check on a declared `.vag`.
        """
        m = Codec.match(self, path, blob)
        if m is not None and m.confidence == STRUCTURAL:
            return None
        return m

    def sniff(self, blob):
        """`VAGp`, or 64 legal ADPCM blocks of which most carry a flag.

        The flag test keeps an all-zero file out: zero bytes are a legal
        block (predictor 0, shift 0, flag 0) and say nothing.
        """
        if blob is None or len(blob) < SNIFF_BLOCKS * BLOCK:
            return bool(blob) and blob[:4] == VAGP_MAGIC
        if blob[:4] == VAGP_MAGIC:
            return True
        if _legal_blocks(blob, 0, SNIFF_BLOCKS) >= 0:
            return False
        flagged = sum(1 for k in range(SNIFF_BLOCKS)
                      if blob[k * BLOCK + 1] == 0x02)
        return flagged * 4 >= SNIFF_BLOCKS * 3

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        if not blob:
            raise ValueError("this .vag is empty: there is no ADPCM to read")
        if blob[:4] == VAGP_MAGIC:
            return self._parse_vagp(blob)
        if blob[:3] == b"VAG":
            raise ValueError(
                "this file opens with %r, a VAG header variant other than "
                "'VAGp'; no corpus file uses one, so it is refused rather "
                "than read as samples" % blob[:4].decode("latin-1"))
        bad = _legal_blocks(blob, 0, len(blob) // BLOCK)
        if bad >= 0:
            pos = bad * BLOCK
            raise ValueError(
                "the block at +0x%X has header byte 0x%02X and flag 0x%02X; "
                "SPU2 ADPCM defines predictors 0-4, shifts 0-12 and flags "
                "0-7, so these bytes are not headerless ADPCM"
                % (pos, blob[pos], blob[pos + 1]))
        whole = len(blob) // BLOCK * BLOCK
        channels, ratio = layout(blob[:whole])
        stride = BLOCK * channels
        payload = blob[:len(blob) // stride * stride]
        return VagSample(
            "headerless", payload, 0, channels, HEADERLESS_RATE,
            "not declared; 48,000 Hz from the Xbox and GameCube twins of the "
            "music [correlated], unmeasured for files without a twin",
            actual_size=len(blob), ratio=ratio,
            trailing=len(blob) - len(payload))

    def _parse_vagp(self, blob):
        if len(blob) < VAGP_HEADER:
            raise ValueError(
                "a VAGp header is %d bytes and this file is %d"
                % (VAGP_HEADER, len(blob)))
        _magic, version, _resv, size, rate = struct.unpack_from(">4sIIII",
                                                               blob, 0)
        name = blob[32:48].split(b"\x00", 1)[0].decode("latin-1")
        if rate == 0:
            raise ValueError("the VAGp header declares a sample rate of 0 Hz")
        body = blob[VAGP_HEADER:]
        bad = _legal_blocks(body, 0, len(body) // BLOCK)
        if bad >= 0:
            raise ValueError(
                "the block at +0x%X after the VAGp header is not SPU2 ADPCM "
                "(header 0x%02X, flag 0x%02X)"
                % (VAGP_HEADER + bad * BLOCK, body[bad * BLOCK],
                   body[bad * BLOCK + 1]))
        payload = body[:len(body) // BLOCK * BLOCK]
        return VagSample("vagp", payload, VAGP_HEADER, 1, rate,
                         "declared by the VAGp header", name=name,
                         version=version, declared_size=size,
                         actual_size=len(blob),
                         trailing=len(body) - len(payload))

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(bool(obj.payload), "NO_PAYLOAD",
                "no whole ADPCM block for every channel", claim="vag.adpcm")
        if obj.layout == "vagp":
            c.warn(obj.declared_size <= obj.actual_size - VAGP_HEADER,
                   "TRUNCATED",
                   "the header declares %d data bytes and %d follow it"
                   % (obj.declared_size, obj.actual_size - VAGP_HEADER),
                   claim="vag.vagp")
            c.warn(obj.version == 0x20, "VERSION",
                   "VAGp version 0x%X; the corpus file is 0x20" % obj.version,
                   claim="vag.vagp")
        else:
            c.note("RATE_NOT_DECLARED",
                   "a headerless .vag declares no sample rate; it plays at "
                   "%d Hz, the rate the music's Xbox twins measure "
                   "[correlated]" % HEADERLESS_RATE, claim="vag.rate")
            if obj.ratio is None:
                c.note("LAYOUT_UNMEASURED",
                       "too short to measure the channel layout; read as mono",
                       claim="vag.channels")
        c.warn(obj.trailing == 0, "TRAILING",
               "%d bytes after the last whole block round" % obj.trailing,
               claim="vag.adpcm")
        rep = c.done()
        rep.stats.update(channels=obj.channels, frames=obj.frames,
                         blocks=obj.blocks, bytes_total=obj.actual_size)
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        if obj.layout == "vagp":
            led.own(0, VAGP_HEADER, "vag/header", grade=provenance.OBS,
                    claim="vag.vagp")
        if obj.payload:
            led.carry(obj.data_offset, len(obj.payload), "vag/samples",
                      reason=spans_mod.NOT_MODELLED, grade=provenance.OBS,
                      claim="vag.adpcm")
        return led.seal(reason=spans_mod.PADDING, owner="vag/(trailing)")

    def _rows(self, obj):
        rows = [("layout", "VAGp header" if obj.layout == "vagp"
                 else "headerless (offset 0 is a block)"),
                ("codec", "PS2 SPU2 4-bit ADPCM"),
                ("channels", "%d%s" % (obj.channels, (
                    "" if obj.layout == "vagp" else
                    " (measured: step ratio %s, stereo below %.2f)"
                    % ("n/a" if obj.ratio is None else "%.3f" % obj.ratio,
                       STEREO_RATIO)))),
                ("interleave", "one 16-byte block per channel in turn"
                 if obj.channels > 1 else "none"),
                ("sample rate", "%d Hz (%s)" % (obj.sample_rate,
                                                obj.rate_source)),
                ("frames", "%d per channel" % obj.frames),
                ("duration", preview.format_duration(obj.duration)),
                ("blocks", "%d (%d per channel)" % (obj.blocks,
                                                    obj.blocks_per_channel))]
        if obj.layout == "vagp":
            rows += [("version", "0x%X" % obj.version),
                     ("declared data size", "%d bytes" % obj.declared_size),
                     ("name", obj.name or "(empty)")]
        return rows

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "PS2 ADPCM sample", kind=outline_mod.CONTAINER, offset=0,
            size=obj.actual_size, grade=provenance.OBS, claim="vag.adpcm",
            detail="%d ch, %d Hz, %s" % (obj.channels, obj.sample_rate,
                                         preview.format_duration(obj.duration)),
            fields=self._rows(obj), obj=obj)
        if obj.layout == "vagp":
            head = OutlineNode("VAGp header", kind=outline_mod.CONTAINER,
                               offset=0, size=VAGP_HEADER,
                               grade=provenance.OBS, claim="vag.vagp",
                               detail="48 bytes, big-endian")
            for label, off, size, value in (
                    ("magic", 0, 4, "VAGp"),
                    ("version", 4, 4, "0x%X" % obj.version),
                    ("data size", 12, 4, "%d" % obj.declared_size),
                    ("sample rate", 16, 4, "%d Hz" % obj.sample_rate),
                    ("name", 32, 16, obj.name or "(empty)")):
                head.add(OutlineNode(label, kind=outline_mod.LEAF,
                                     offset=off, size=size,
                                     grade=provenance.OBS, claim="vag.vagp",
                                     detail=value))
            root.add(head)
        rate_grade = (provenance.OBS if obj.layout == "vagp"
                      else provenance.INF)
        root.add(OutlineNode(
            "sample data", kind=outline_mod.AUDIO, offset=obj.data_offset,
            size=len(obj.payload), grade=rate_grade, claim="vag.channels"
            if obj.channels > 1 else "vag.adpcm",
            detail="%d blocks, %d ch" % (obj.blocks, obj.channels), obj=obj))
        return root

    def previews(self, obj, ctx=None):
        source = ((ctx.source if ctx else "") or "")
        stem = str(source).replace("\\", "/").rsplit("/", 1)[-1] or "sample"
        names = (("left", "right") if obj.channels == 2
                 else ("mono",) if obj.channels == 1
                 else tuple("channel %d" % (i + 1)
                            for i in range(obj.channels)))
        note = ("Rate declared by the VAGp header." if obj.layout == "vagp"
                else "No rate is declared: played at 48,000 Hz, measured "
                     "against the Xbox and GameCube twins of the music "
                     "[correlated]; unmeasured for files with no twin. "
                     "Channel layout measured from the samples [decoded].")
        if obj.channels == 2:
            note += (" Left/right order is the interleave order; which "
                     "channel is the left speaker is unmeasured.")
        out = []
        for i, side in enumerate(names):
            label = "%s — %s" % (stem, side)
            out.append(preview.AudioTrack(
                label, waveform=(lambda idx=i, lab=label: obj.channel(idx, lab)),
                decodable=bool(obj.payload), note=note,
                columns=("SPU2 ADPCM", "%d Hz" % obj.sample_rate, 1,
                         preview.format_duration(obj.duration),
                         "%d" % (obj.blocks_per_channel * BLOCK), ""),
                size=obj.blocks_per_channel * BLOCK, obj=obj))
        if len(out) == 2:
            out.insert(0, preview.together("%s — stereo" % stem, out))
        return {preview.AUDIO: out} if out else {}
