"""srcsdk.codecs.ivs — Burnout 2's PS2 streamed audio (`.ivs`).

**The largest single block of the corpus no codec claimed.** 419 files,
4,353,110,272 bytes, and on PS2 it is where all of Burnout 2's music lives:
`AUDIO/FE_MENU.IVS` is the front end, and every track directory carries
`INTRO.IVS`, `MUSIC.IVS` and `REPLAY.IVS`. The ports put the same content in
`.rws` streamed music banks, which is why a platform-by-platform reading of
`rebuilt` used to rank the ports ahead of PS2 — it was measuring *which
container a platform put its audio in*, not what anybody understood.

**This was implementation, not investigation, and the register said so.** T23
located the header in 2026; T192 measured every field across the corpus. What
was missing was a header parser and a de-interleave, because `rwaudio.decode_vag`
-- written from `_RwaWaveConvVAGDecode` @`0x2704D0` in the Aug 5 prototype's own
symbols — has been able to read the payload the whole time.

The header, sixteen bytes, little-endian, measured on **419 of 419**:

    +0   u32   play length, in units of 24,000 frames per channel   [INF]
    +4   u32   file size                419 of 419 exact
    +8   u32   sample rate = 48,000     419 of 419
    +12  u8    channel count            2 (283 files) or 4 (136)
    +13  u8    channel mask             0x03 with 2ch, 0x0F with 4ch, always
    +14  u16   zero                     419 of 419
    +16  …   channel-interleaved SPU2 ADPCM

**Corrected 2026-10-12 (lane ivsphase): the samples start at 0x800, not
0x10.** The table above is kept as it was measured; its last row is wrong.
The header is one 2,048-byte DVD sector — the sixteen bytes of fields, then
2,032 zero bytes — and the interleave begins at 2048 with channel 0. Three
witnesses, none sharing an assumption with another:

* **the game's own streamer** (`B2STREAM.IRX`, which kept DWARF-1 in retail).
  Its header type (`@anon1`, `mHeader` in the stream record) is 2,048 bytes:
  `mnStreamLengthMs` +0, `mnStreamLengthBytes` +4, `mnStreamFrequency` +8,
  `mnNumTracks8` +12, `mxTrackFlags` +13, `manPad8` +14. `IVSOpen` reads 2,048
  bytes into it and then the samples; `IVSStreamReadThread` seeks to a stream
  position *plus 2048*; the loop end is `mnStreamLengthBytes - 2048` floored
  to whole rounds of 16 x channels; `B2StreamFillBuffers` deals the read data
  out 16 bytes per channel in turn, channel 0 first. The same constants are in
  all four held builds of the module (Jul 27/29, Aug 5 and the demos, Aug 31
  and every retail region) [OBS, same-build disassembly];
* **the files**: bytes 16..2047 are zero on 1,801 of 1,801 held `.ivs` (13
  PS2 builds, 83 distinct), the first nonzero block is at 2048 on all of them,
  and the length from 2048 is whole rounds of 16 x channels on 1,801 of 1,801
  (from 16 on none: 16 bytes over on every stereo file, 48 on every 4-channel
  one). Word +0 is `floor(frames / 24,000)` on 1,801 of 1,801 with the frames
  counted from 2048; counted from 16 it was one short on 96 — the "20 of 419"
  below was this misplaced origin, not a declared field [OBS];
* **independent twins**: the GameCube release of the same music (DSP ADPCM,
  another decoder, another layout). De-interleaved from 2048, all 140
  channels of the 51 distinct files that have a twin (1,056 held copies)
  follow their own GameCube channel at lag 2, the lag the retail Xbox
  release shows against the same GameCube streams; from 16, SRC's channel k
  was the twin's channel k - 1 (mod n) and channel 0 ran 28 samples late,
  which swapped left and right on every stereo file [correlated; lane
  gcnadpcm's GC-S006, settled here]. Lane gcnadpcm's own reading, from 32,
  put the channels in order on stereo files but not on 4-channel ones: there
  its two pairs ran one block apart (lags 898 and 870) and came out swapped.

What reading from 16 did: the 127 zero blocks were dealt into the channels
as if they were samples, so each channel opened with 63-64 (stereo) or 31-32
(4-channel) blocks of silence and the real first block landed on channel
`127 mod n` — channel 1 of a stereo file and channel 3 of a 4-channel one.

**The payload interleaves one 16-byte ADPCM block per channel, round robin.**
Decided by measurement rather than by convention: de-interleaving at unit 16 and
measuring the mean absolute sample delta of the result scores **616** against
693–1,043 at every other unit from 32 to 16,384 and 953 for no de-interleave at
all — a correct de-interleave produces a smoother signal because a wrong one
splices unrelated waveforms together. On a 4-channel file the tell is sharper:
at unit 16 the four channels score **1075 / 1577 / 1662 / 952**, four distinct
signals, and at every other unit all four converge on ~1,420, which is the
signature of each "channel" holding a sample of all of them.

**What that measurement could not see (2026-10-12).** It is blind to where
the interleave starts: shifting the origin by one block rotates the channels
and leaves every channel's sample-to-sample delta as it was, so the 0x10
origin passed it. Re-run from 0x800 on all 83 distinct held files, unit 16
still wins on 83 of 83 (claim `ivs.interleave`); the origin and channel
order rest on the streamer and the twins instead (`ivs.origin`,
`ivs.channels`).

**Superseded 2026-10-12 / restated 2026-11-12 (claim `ivs.playlength`).** The
paragraph below counted frames from 0x10. Counted from 0x800, `+0` equals
`floor(frames_per_channel / 24,000)` on 1,801 of 1,801 held files, so the
"declared rather than derived" conclusion has no support left. The paragraph is
kept as it was written.

**`+0` is the one field this does not claim to have identified.** It is
`floor(frames_per_channel / 24,000)` on **399 of 419** files and one less on the
other 20, so it is *declared* rather than derived and must not be recomputed. It
never exceeds what the payload holds (419 of 419), which is checkable and is
what `validate()` checks. Half a second at the declared 48 kHz is 24,000 frames,
so "a play length in half-second buffers" fits — and the alternative reading,
that each channel runs at 24 kHz and `+0` is whole seconds, is not excluded by
the header. The music is: a 4-channel `MUSIC.IVS` autocorrelates to a beat period
of 0.46 s, which is **130 BPM at 48 kHz** and 65 at 24 — and 65 BPM is not what
this soundtrack is. Graded `[INF]`, and the codec plays at the rate the file
declares.

**Corrected 2026-10-12 (lane ivsphase).** The 20 files where `+0` looked one
short were counted from the wrong origin: with the frames counted from 2048,
`+0 == floor(frames_per_channel / 24,000)` on **1,801 of 1,801** held files
(13 builds; from 16 it held on 1,705). The streamer names the field
`mnStreamLengthMs` while its value is in half-second units (24,000 frames at
48 kHz); the name is the game's and the unit is the measurement. The retail
streamer never loads it (no load of `mHeader+0` in its 27 functions; it reads
`+4`, `+8` and `+12`, and never `+13`), and whether the EE does is unmeasured,
so the codec still reports `+0` rather than recomputing it.

**No writer.** `build()` is refused. Not for want of an encoder:
`codecs.rwaudio.encode_vag` packs PS-ADPCM, and this module already imports
`rwaudio`. It is refused because no `.ivs` round trip has been run through that
encoder, and a writer with no measured round trip is an untested writer. The
span ledger reconstructs the files exactly (RC21 Lane C: 200 of 200 sampled)
by carrying the samples, which is not the same claim.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..bin.binio import BinaryError
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from . import rwaudio

#: The header's fields. `sniff` and the field reads need no more than this.
HEADER_SIZE = 16
#: Where the samples start: the header is one 2,048-byte sector (B2STREAM's
#: `@anon1`, fields then `manPad8`), and bytes 16..2047 are zero on every held
#: file. Until 2026-10-12 the payload was read from `HEADER_SIZE`, which dealt
#: the 127 zero blocks into the channels and rotated them by one.
DATA_OFFSET = 2048
#: One ADPCM block per channel, in turn. Not a guess — see the module header.
INTERLEAVE = rwaudio.VAG_BLOCK
#: Every corpus file declares this. Kept as a constant so `validate` can say
#: "this file declares 44100, which no corpus file does" rather than accepting
#: it silently.
CORPUS_RATE = 48000
#: The unit `+0` counts, measured. Used only to *explain* the field, never to
#: recompute it — 20 files would disagree.
PLAY_UNIT_FRAMES = 24000
CORPUS_CHANNELS = (2, 4)
#: `+13` against `+12`, on every file.
CHANNEL_MASKS = {2: 0x03, 4: 0x0F}

CLAIMS = (
    provenance.Claim(
        "ivs.header",
        "A .ivs opens with a 2,048-byte header sector: a play length, the "
        "file's own size, a 48,000 Hz sample rate, a channel count and a "
        "matching channel mask in the first 16 bytes, then 2,032 zero bytes. "
        "The payload begins at 0x800.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype", "PS2 Demo"),
        "Measured across all 419 corpus .ivs: +4 equals the file size on "
        "419 of 419, +8 is 48000 on 419 of 419, +12 is 2 or 4, +13 is 0x03 "
        "or 0x0F and always agrees with +12, and +14 is zero on 419 of 419. "
        "Corrected 2026-10-12; the statement read 'a 16-byte "
        "header ... The payload begins at 0x10.' Re-measured on 1,801 held "
        ".ivs (13 PS2 builds, 83 distinct): +4 is the file size and bytes "
        "16..2047 are zero on 1,801 of 1,801. B2STREAM.IRX's DWARF types the "
        "header (@anon1) as 2,048 bytes: mnStreamLengthMs, "
        "mnStreamLengthBytes, mnStreamFrequency, mnNumTracks8, mxTrackFlags, "
        "manPad8. Re-measured 2026-11-12 on the same 1,801 held files (13 "
        "builds, 83 distinct), superseding the 419-file counts above: +4 is "
        "the file size, +8 is 48000, +13 agrees with +12 (0x03 with 2 "
        "channels, 0x0F with 4) and +14 is zero, each on 1,801 of 1,801; +12 "
        "is 2 on 1,213 and 4 on 588.",
        "python -m srcsdk.tools.codeccensus --ext .ivs",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "ivs.origin",
        "The interleaved samples start at file offset 2048 with channel 0; "
        "the first 2,048 bytes are the header sector and hold no samples.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype", "PS2 Demo"),
        "B2STREAM.IRX (Jul 27/29, Aug 5 and demos, Aug 31 and every retail "
        "region; four held binaries, three distinct .text): IVSOpen reads "
        "2,048 header bytes before the samples, IVSStreamReadThread seeks to "
        "a stream position + 2048 and subtracts 2048 back, the loop end is "
        "mnStreamLengthBytes - 2048 floored to 16 x channels, and "
        "B2StreamFillBuffers deals 16 bytes to each channel in turn from "
        "channel 0. On the files: the first nonzero block is at 2048 on "
        "1,801 of 1,801 and the length from 2048 is whole rounds of 16 x "
        "channels on 1,801 of 1,801 (from 0x10, on none). Twins: on the 51 "
        "distinct files with a GameCube twin (1,056 held copies) every one "
        "of 140 channels follows its own twin channel at lag 2, the Xbox "
        "twins' lag; read from 0x10 the channels were rotated by one and "
        "channel 0 ran 28 samples late. Supersedes the 0x10 origin of "
        "ivs.header and ivs.adpcm before 2026-10-12.",
        "measured once, on 2026-10-12; no command here repeats it",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "ivs.adpcm",
        "The payload from 0x800 is PS2 SPU2 4-bit ADPCM, the same encoding "
        "rwaudio.decode_vag reads out of a RenderWare wave bank.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype"),
        "Every 16-byte block's header byte carries a predictor index of 0-4 "
        "and a shift of 0-12: 502,800 blocks sampled across all 419 files, "
        "zero illegal. The payload length is a multiple of 16 on 419 of 419. "
        "Corrected 2026-10-12: the statement read 'from "
        "0x10'; blocks 0x10..0x7FF are the header's zero padding. Every "
        "block of 1,801 held files checked, 1,179,953,551 from 0x10: zero "
        "illegal; every block from 0x800 has flag byte 0x02.",
        "python -m srcsdk.tools.codeccensus --ext .ivs",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "ivs.interleave",
        "Channels interleave one 16-byte ADPCM block at a time, round robin.",
        provenance.SUP, ("PS2 Retail",),
        "De-interleaving at unit 16 minimizes the decoded mean absolute "
        "sample delta -- 616 against 693-1043 for units 32..16384 and 953 "
        "undivided. On a 4-channel file only unit 16 yields four distinct "
        "per-channel statistics (1075/1577/1662/952); every other unit "
        "converges on ~1420, which is what mixing all four produces. "
        "Re-measured 2026-10-12 on the first 4 MiB of all 83 "
        "distinct held .ivs, from 0x800: unit 16 is below every unit "
        "32..16384 and below the undivided payload on 83 of 83 (medians 790 "
        "against 906 and 915), and identically from 0x10 -- the statistic "
        "cannot see where the interleave starts, which is how the 0x10 "
        "origin passed it. B2STREAM's B2StreamFillBuffers copies 16-byte "
        "units, one per channel in turn (same-build disassembly).",
        "python -m srcsdk.tools.codeccensus --ext .ivs",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "ivs.channels",
        "Channel 0 of a stereo .ivs is left and channel 1 right. A 4-channel "
        ".ivs is two stereo pairs: channels 0-1 are the music of the race, "
        "which the GameCube release names 'ig', channels 2-3 the music while "
        "the player boosts, which it names 'bs'.",
        provenance.SUP, ("PS2 Retail",),
        "Read from 0x800, each channel follows the same-index channel of its "
        "GameCube twin (and of the Xbox release, which the GameCube matches "
        "channel for channel) on 32 of 32 twinned distinct stereo files and "
        "19 of 19 4-channel ones (trkNNigst -> channels 0-1, trkNNbsst -> "
        "2-3), |corr| >= 0.992. Left/right is the twins' channel order, not "
        "an independent measurement of the speakers. The 32 distinct files "
        "with no twin (the Pro Logic *PL/*P mixes and FMV.IVS) are read the "
        "same way because the streamer reads every file the same way; their "
        "labels are inferred: no GameCube or Xbox mix matches them, their "
        "stereo siblings correlate at only 0.2-0.9 with no consistent channel "
        "or lag, and on their 10 4-channel files 0-1 and 2-3 are the "
        "pairs (each pair's weaker correlation beats every cross pair, 10 of "
        "10 from 0x800, 0 of 10 from 0x10) but which is 'ig' is unmeasured. "
        "What the pairs are for is the game's own code (2026-12-23): in the "
        "2002-08-05 prototype, CMusic::Update @0x2016C0 fades volumes 0 and 1 "
        "toward mrMusicInGameVolumeValue (or mrMusicReplayVolumeValue) and "
        "volumes 2 and 3 toward mrMusicBoostingVolumeValue, and sets the first "
        "to 0 while the player boosts and the second to 0 otherwise.",
        "measured once, on 2026-10-12; no command here repeats it",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "ivs.playlength",
        "Word +0 (mnStreamLengthMs in B2STREAM's DWARF) equals "
        "floor(frames_per_channel / 24000) with the frames counted from 0x800, "
        "so it never overruns the payload. Whether it is in half-second units "
        "or something else is not settled, and the streamer never loads it.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype", "PS2 Demo"),
        "floor(frames_per_channel / 24000) equals +0 on 399 of 419 files and "
        "exceeds it by exactly one on the other 20, so the field is declared "
        "rather than computed from the file's length. It is never greater "
        "than the payload supports -- 419 of 419 -- which is the property "
        "validate() asserts. Corrected 2026-10-12: the 20 "
        "came from counting frames from 0x10; from 0x800 +0 equals "
        "floor(frames_per_channel / 24000) on 1,801 of 1,801 held files. "
        "B2STREAM names it mnStreamLengthMs and never loads it. Restated "
        "2026-11-12 from [INF] to [OBS]: the statement read 'Word +0 is a "
        "declared play length in units of 24,000 frames per channel; it is "
        "not derived from the payload and never overruns it.' The 'not "
        "derived' half rested on the 20 files the wrong origin produced, so "
        "it is withdrawn; 1,801 of 1,801 again on 2026-11-12.",
        "python -m srcsdk.tools.codeccensus --ext .ivs",
        witnesses=(provenance.REVERSED,)),
)


class IvsStream(object):
    """A parsed `.ivs`: its header, and where its samples are.

    Holds the payload and decodes nothing. A 22.6 MB stream is 39.5 million
    samples and pure-Python ADPCM runs at 0.37 s/MiB, so decoding at parse time
    would put eight seconds in front of anybody who opened a track folder.
    `channel()` is the decode, and `previews()` hands it to `AudioTrack` as a
    loader rather than calling it.
    """

    __slots__ = ("play_length", "declared_size", "sample_rate", "channels",
                 "channel_mask", "reserved", "payload", "actual_size",
                 "pad_nonzero")

    def __init__(self, play_length=0, declared_size=0, sample_rate=0,
                 channels=0, channel_mask=0, reserved=0, payload=b"",
                 actual_size=0, pad_nonzero=0):
        self.play_length = play_length
        self.declared_size = declared_size
        self.sample_rate = sample_rate
        self.channels = channels
        self.channel_mask = channel_mask
        self.reserved = reserved
        self.payload = payload
        self.actual_size = actual_size
        #: Nonzero bytes in the header's padding (16..2047); zero on every
        #: held file.
        self.pad_nonzero = pad_nonzero

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        return (self.declared_size, self.actual_size) \
            if self.declared_size > self.actual_size else None

    # -- geometry of the payload --------------------------------------------
    @property
    def blocks(self):
        """Total 16-byte ADPCM blocks, across all channels."""
        return len(self.payload) // INTERLEAVE

    @property
    def blocks_per_channel(self):
        return self.blocks // self.channels if self.channels else 0

    @property
    def frames(self):
        """Frames per channel, from the payload's own extent."""
        return self.blocks_per_channel * rwaudio.VAG_SAMPLES

    @property
    def duration(self):
        return self.frames / float(self.sample_rate or 1)

    @property
    def declared_frames(self):
        """Frames per channel the header asks for, as opposed to holds."""
        return self.play_length * PLAY_UNIT_FRAMES

    @property
    def truncated(self):
        return self.actual_size < self.declared_size

    def channel_bytes(self, index):
        """This channel's ADPCM blocks, gathered out of the interleave.

        The payload starts at `DATA_OFFSET`, so its first block is channel
        0's (corrected 2026-10-12; from 0x10 this returned the header's zero
        padding and then the previous channel's blocks)."""
        if not 0 <= index < self.channels:
            raise IndexError("channel %d of %d" % (index, self.channels))
        stride = INTERLEAVE * self.channels
        out = bytearray()
        for base in range(index * INTERLEAVE, len(self.payload) - INTERLEAVE + 1,
                          stride):
            out += self.payload[base:base + INTERLEAVE]
        return bytes(out)

    def channel(self, index, label=""):
        """One channel as a `model.audio.Waveform`. This is where the time goes."""
        return rwaudio.decode_vag(self.channel_bytes(index),
                                  label or "channel %d" % index,
                                  self.sample_rate, 1)

    def _asdict(self):
        return {"channels": self.channels, "sample_rate": self.sample_rate,
                "frames": self.frames, "duration": round(self.duration, 3)}


#: The two stereo pairs of a 4-channel file (claim `ivs.channels`).
PAIRS = ("Racing", "Boosting")


def _channel_labels(count):
    """Names for a stream's channels.

    Two is a stereo pair and says so. **Four is not called quad**: the corpus
    has 136 four-channel files and nothing states what the second pair is for
    -- a rear pair, an alternate mix and a crossfade layer are all consistent
    with the bytes — so they are numbered, which claims nothing.

    **Corrected 2026-10-12 (lane ivsphase).** The twins now say what the pairs
    are: read from 0x800, a 4-channel `.ivs` is two stereo pairs of two
    different pieces of music, channels 1-2 the GameCube release's `ig`
    substream and 3-4 its `bs` substream, each left then right (claim
    `ivs.channels`). They stay numbered, and say which pair and side they
    are. Since 2026-12-23 they also say what the pairs are for, which the
    game's `CMusic::Update` settles (same claim): `ig` is the music of the
    race, `bs` the music while the player boosts. Before the correction the
    track labelled "left" was the right channel, 28 samples late, on every
    stereo file.
    """
    if count == 2:
        return ("left", "right")
    if count == 4:
        return tuple("%s, %s" % (pair, side) for pair in PAIRS
                     for side in ("left", "right"))
    return tuple("channel %d" % (i + 1) for i in range(count))


@register
class IvsCodec(Codec):
    name = "ivs"
    ext = (".ivs",)
    platform = "ps2"
    title = "PS2 streamed audio"
    claims = CLAIMS
    # The header is in the first 16 bytes, so a window is enough to *identify*
    # one — but the samples are the asset, and a stream silently missing its
    # last two thirds is the failure mode this flag exists to prevent. The
    # largest corpus `.ivs` is 22.6 MB against a 64 MiB window, so this never
    # fires today and is correct the day a longer one appears.
    needs_whole_file = True

    def sniff(self, blob):
        """Identify by the three fields a non-`.ivs` cannot satisfy together.

        The size field is deliberately **not** one of them: a partial read is
        legitimate here (`core.openable` caps at 64 MiB and the largest stream
        is 22.6 MB, but a truncated file is a real thing), and a sniff that
        compares a declared extent against `len(blob)` is exactly the shape
        that put `GLOBAL.DIC` into the disguise report.
        """
        if len(blob) < HEADER_SIZE:
            return False
        rate, ch, mask, resv = struct.unpack_from("<IBBH", blob, 8)
        return (rate == CORPUS_RATE and ch in CORPUS_CHANNELS
                and mask == CHANNEL_MASKS[ch] and resv == 0)

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        if len(blob) < HEADER_SIZE:
            raise BinaryError(
                "a .ivs header is %d bytes and this file is %d"
                % (HEADER_SIZE, len(blob)), offset=0, path="ivs/header")
        play, size, rate, ch, mask, resv = struct.unpack_from("<IIIBBH", blob, 0)
        if ch == 0:
            raise BinaryError(
                "the header declares 0 channels, so the payload cannot be "
                "divided", offset=12, path="ivs/channels")
        # The samples start after the 2,048-byte header sector, not after its
        # 16 bytes of fields (corrected 2026-10-12, claim `ivs.origin`).
        pad = blob[HEADER_SIZE:DATA_OFFSET]
        payload = blob[DATA_OFFSET:]
        # Trailing bytes that do not complete a block for every channel are not
        # addressable by the interleave, so they are excluded from the model
        # rather than half-decoded. `spans()` reports them.
        stride = INTERLEAVE * ch
        payload = payload[:(len(payload) // stride) * stride]
        return IvsStream(play, size, rate, ch, mask, resv, payload, len(blob),
                         len(pad) - pad.count(0))

    # -- validate ------------------------------------------------------------
    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.channels in CORPUS_CHANNELS, "CHANNEL_COUNT",
                "declares %d channels; every corpus file declares 2 or 4"
                % obj.channels, claim="ivs.header")
        c.error(obj.channel_mask == CHANNEL_MASKS.get(obj.channels,
                                                      obj.channel_mask),
                "CHANNEL_MASK",
                "the channel mask 0x%02X does not match the %d channels "
                "declared beside it" % (obj.channel_mask, obj.channels),
                claim="ivs.header")
        c.error(bool(obj.payload), "NO_PAYLOAD",
                "no complete ADPCM block for every channel follows the header",
                claim="ivs.adpcm")
        # The declared length must be reachable. This is the check that would
        # break if `+0` meant something other than a play length — it holds on
        # 419 of 419 and is what licenses the [INF]. (2026-11-12: 1,801 of
        # 1,801 held files; the claim is now [OBS], see `ivs.playlength`.)
        c.error(obj.declared_frames <= obj.frames or obj.truncated,
                "PLAY_LENGTH_OVERRUNS",
                "the header asks for %d frames per channel and the payload "
                "holds %d" % (obj.declared_frames, obj.frames),
                claim="ivs.playlength")
        c.warn(obj.sample_rate == CORPUS_RATE, "SAMPLE_RATE",
               "declares %d Hz; every corpus file declares %d"
               % (obj.sample_rate, CORPUS_RATE), claim="ivs.header")
        c.warn(not obj.truncated, "TRUNCATED",
               "the header says %d bytes and %d were read, so this copy of "
               "the stream is incomplete -- a fact about this file, not about "
               "the format" % (obj.declared_size, obj.actual_size),
               claim="ivs.header")
        c.warn(obj.reserved == 0, "RESERVED_NONZERO",
               "+14 is 0x%04X; it is zero on every corpus file"
               % obj.reserved, claim="ivs.header")
        c.warn(obj.pad_nonzero == 0, "PAD_NONZERO",
               "%d bytes of the header's padding (16..2047) are not zero; "
               "they are zero on every corpus file" % obj.pad_nonzero,
               claim="ivs.header")
        rep = c.done()
        rep.stats["bytes_total"] = obj.actual_size
        rep.stats["channels"] = obj.channels
        rep.stats["frames"] = obj.frames
        rep.stats["blocks"] = obj.blocks
        return rep

    # -- byte ownership ------------------------------------------------------
    def spans(self, obj, blob, ctx=None):
        """The header is interpreted; the samples decode and do not rebuild.

        `core.spans.INTERPRETED` means *a parser read it **and can rebuild
        it***, and this codec does not re-encode ADPCM (an encoder exists in
        `rwaudio`; no `.ivs` round trip through it has run) — so the payload is
        `carried`, exactly as `rwstream` carries a wave bank's. **That is not
        the same as not understanding it**, and quoting this ledger as a
        measure of what `.ivs` means would repeat the mistake that had audio
        reading 0.0003% while a decoder sat beside it.
        """
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, min(HEADER_SIZE, len(blob)), "ivs/header",
                grade=provenance.OBS, claim="ivs.header")
        # The rest of the header sector: zero on every held file, carried so
        # a file whose padding is not zero still rebuilds byte for byte.
        if len(blob) > HEADER_SIZE:
            led.carry(HEADER_SIZE, min(DATA_OFFSET, len(blob)) - HEADER_SIZE,
                      "ivs/header/pad", reason=spans_mod.PADDING,
                      grade=provenance.OBS, claim="ivs.header")
        if obj.payload:
            led.carry(DATA_OFFSET, len(obj.payload), "ivs/samples",
                      reason=spans_mod.NOT_MODELLED, grade=provenance.OBS,
                      claim="ivs.adpcm")
        return led.seal(reason=spans_mod.PADDING, owner="ivs/(trailing)")

    # -- presentation --------------------------------------------------------
    def _columns(self, obj):
        return [
            ("codec", "PS2 SPU2 4-bit ADPCM"),
            ("channels", "%d (mask 0x%02X), interleaved one %d-byte block at "
                         "a time" % (obj.channels, obj.channel_mask,
                                     INTERLEAVE)),
            ("sample rate", "%d Hz" % obj.sample_rate),
            ("frames", "%d per channel" % obj.frames),
            ("duration", preview.format_duration(obj.duration)),
            ("play length", "%d x %d frames = %d (header +0, [INF])"
                            % (obj.play_length, PLAY_UNIT_FRAMES,
                               obj.declared_frames)),
            ("blocks", "%d (%d per channel)"
                       % (obj.blocks, obj.blocks_per_channel)),
            ("declared size", "%d bytes" % obj.declared_size),
        ]

    def previews(self, obj, ctx=None):
        """One `AudioTrack` per channel, each decoding only when looked at.

        Per channel rather than one interleaved row because that is what the
        file is: four independent SPU2 voices, which the browser should let
        somebody listen to one at a time. **None of them is decoded here** --
        `channel()` travels as a loader, so opening a track folder costs the
        header and nothing else.
        """
        source = ((ctx.source if ctx else "") or "").replace("\\", "/")
        stem = source.rsplit("/", 1)[-1] or "stream"
        out = []
        # Every held file has two or four. A file that is not one of these
        # and only has the name asks for as many as a byte can say.
        if not 1 <= obj.channels <= 8:
            return {}
        for i, name in enumerate(_channel_labels(obj.channels)):
            label = "%s — %s" % (stem, name)
            out.append(preview.AudioTrack(
                label,
                waveform=(lambda idx=i, lab=label: obj.channel(idx, lab)),
                decodable=bool(obj.payload),
                note="Sony 4-bit ADPCM at the sample rate the file states.",
                columns=("SPU2 ADPCM", "%d Hz" % obj.sample_rate, 1,
                         preview.format_duration(obj.duration),
                         "%d" % (obj.blocks_per_channel * INTERLEAVE), ""),
                size=obj.blocks_per_channel * INTERLEAVE,
                raw=None, obj=obj))
        pairs = [preview.together(
            "%s — %s" % (stem, "stereo" if len(out) == 2 else
                         PAIRS[i // 2] if len(out) == 4 else
                         "channels %d and %d, stereo" % (i + 1, i + 2)),
            out[i:i + 2]) for i in range(0, len(out) - 1, 2)]
        return {preview.AUDIO: pairs + out} if out else {}

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "PS2 streamed audio", kind=outline_mod.CONTAINER,
            size=obj.actual_size, offset=0, grade=provenance.OBS,
            detail="%d channels, %d Hz, %s"
                   % (obj.channels, obj.sample_rate,
                      preview.format_duration(obj.duration)))
        head = OutlineNode("header", kind=outline_mod.CONTAINER,
                           size=DATA_OFFSET, offset=0, grade=provenance.OBS,
                           detail="one 2,048-byte sector: 16 bytes of fields, "
                                  "every one measured, then zero padding")
        for name, value in self._columns(obj):
            head.add(OutlineNode(name, kind=outline_mod.LEAF, size=0, offset=0,
                                 grade=(provenance.INF
                                        if name == "play length"
                                        else provenance.OBS),
                                 detail=str(value)))
        root.add(head)
        root.add(OutlineNode(
            "sample data", kind=outline_mod.AUDIO, size=len(obj.payload),
            offset=DATA_OFFSET, grade=provenance.OBS, claim="ivs.adpcm",
            detail="%d ADPCM blocks, %d per channel" % (obj.blocks,
                                                        obj.blocks_per_channel),
            obj=obj))
        return root
