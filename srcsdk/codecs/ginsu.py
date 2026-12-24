"""srcsdk.codecs.ginsu — Ginsu granular engine sound (`.gin`, Burnout Revenge Xbox 360).

1,260 corpus files: 180 per build on the seven Xbox 360 Revenge builds, under
`pveh/<detail>/<series>/Car<N><V><a|d>.gin`, byte-identical across the seven
builds and **17 distinct contents** in all [observed]. Each file is one engine
recording cut into engine cycles, with a table that says where in the
recording the engine turns at which speed. That is what makes it granular
synthesis: the game plays cycles ("grains") chosen by RPM.

**Where the knowledge comes from.** The Xbox 360 executable's consumer is
PowerPC and was not read here. Its sibling was: the Burnout Revenge PS2
prototype of 2005-07-14 (`SLUS_212.42`) carries the same engine class,
`CGtSoundGinsu`, with mdebug types, and its `CGinsuDataLayout` struct names
every header field (`Software/mdebug/gen3_mdebug.sqlite`, types 1763/1764)
[decoded: debug symbols]. Its `BindToData` (0x314D10) and `DecodeBlock`
(0x314E00) were disassembled for this module (`srcsdk.bin.isa`) [decoded:
consumer]. Every statement below then had to hold on the Xbox 360 bytes, and
did on 180 of 180 [observed].

**Layout** (little-endian on a big-endian console, as GE-144 found):

    +0   char[4]  macID          'Gnsu'                         [observed 180/180]
    +4   char[2]  macVer         '20'                           [observed 180/180]
    +6   u16      mx16Flags      0 on 180 of 180; meaning       [unmeasured]
    +8   f32      mrMinFrequency lowest engine speed, RPM       [decoded]
    +12  f32      mrMaxFrequency highest engine speed, RPM      [decoded]
    +16  u32      mnSegCount     50 on 180 of 180               [observed]
    +20  u32      mnCycleCount   engine cycles in the recording [decoded]
    +24  u32      mnSampleCount  decoded samples                [decoded]
    +28  u32      mnSampleRate   24000 / 32000 / 48000 Hz       [decoded]
    +32  u32[seg+1]   mpFreqPos   sample where the engine reaches RPM step i
    ...  u32[cycle+1] mpCyclePos  first sample of each engine cycle
    ...  19-byte blocks of 32 samples to the end of the file

The PS2 `BindToData` computes exactly those three pointers: `+32`, then
`+ 4*(seg+1)`, then `+ 4*(cycle+1)` [decoded: consumer]. The file size is
`32 + 4*(seg+1) + 4*(cycle+1) + 19*ceil(samples/32)` on 180 of 180, with no
byte to spare [observed]. GE-144 read `+24` as "a decompressed working-set
size" and `+32..+44` as "four indices"; they are the sample count (its ratio
to the file size, about 5/3, is 32 samples per 19 bytes less the tables) and
the first entries of `mpFreqPos`.

**The sample codec is decoded.** Each 19-byte block is two 16-bit header
samples whose low nibbles carry a predictor index (byte 0) and a shift (byte
2), then 15 bytes holding 30 four-bit residuals, high nibble first. The PS2
`DecodeBlock` multiplies the block number by 19, masks the header samples with
0xFFF0, indexes a coefficient table at 0x4B2188 that holds EA-XA's familiar
pairs (0, 0), (0.9375, 0), (1.796875, -0.8125), (1.53125, -0.859375), and a
residual table at 0x4B21A8 equal to `(n << 12) >> shift` for shifts 0-12 and
zero for 13-15 [decoded: consumer]. On the Xbox 360 data the decode is
seamless: the header sample that opens each block continues the previous
block's decoded tail at the same step size as samples inside a block: seam
step / in-block step 0.977–1.024 over the 17 contents. On `pveh/high/as/
Car1Aa.gin` the wrong readings give 1.31 (low nibble first), 9.77 and 4.86
(residual shifted from bit 11 or 13), and 8.60 (big-endian header samples)
[decoded: measured 2026-10-23, held by `test_ginsu`]. Arithmetic follows the
PS2 routine: floating-point prediction with unclamped history, then a clamp
to ±32,767 and truncation. Python's double precision against the PS2's single
precision may move a sample by one step [unmeasured].

**The RPM map is decoded.** At `mpFreqPos[i]` the engine cycle that contains
that sample is `rate × 120 / rpm_i` samples long, where `rpm_i` steps
linearly from `+8` to `+12` in `seg` steps: median error 0.06 %, 852 of 867
segment points within 5 % over the 17 contents [decoded]. So `+8`/`+12` are
RPM, and one cycle is two crank revolutions (a four-stroke cycle). The PS2
consumer names the cycle table's differences cycle periods (`ma16CycleInfo`,
`mnMin/MaxCyclePeriod`) [decoded: consumer].

**What the letters mean is inferred.** `mpFreqPos` ascends in 90 of 90 `a`
files and descends in 73 of 90 `d` files [observed]; with
`CB4SoundFakeEnginePhysics::UpdateAccelDecelVolumes` beside it, `a` is the
on-throttle (acceleration) recording and `d` the off-throttle one [inferred].

**Two previews.** The recording itself, as stored, and a sweep: SRC's own
rendering, from the grains and the RPM map, of the engine running from idle to
redline (or back, following the recording's own direction). It is **not the
game's mix**: the game's grain choice, crossfade, LFO, pitch and volume rules
(`SetNextSlice`, `mnCrossFadeSamples`, `mrLFOAmp`, `mrPitchScalar`) were not
read, so the sweep shows what the data holds, not what a player hears.

**Open.** `mx16Flags`; how the Xbox 360 consumer reads the decel files whose
periods grow along the file (the PS2 `BindToData` forces its period table
strictly decreasing, an ascending-RPM assumption); how the game blends the
`a` and `d` files; one-step agreement with the hardware decode.

Read-only: no `build()`. Stdlib-only.
"""
import array
import bisect
import math
import struct
import sys

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..model.audio import Waveform
from ..validate.framework import Checker

MAGIC = b"Gnsu"
VERSION = b"20"
HEADER_SIZE = 32
BLOCK_BYTES = 19
BLOCK_SAMPLES = 32
#: EA-XA predictor pairs, read from the PS2 consumer's table at 0x4B2188.
COEF1 = (0.0, 0.9375, 1.796875, 1.53125)
COEF2 = (0.0, 0.0, -0.8125, -0.859375)
#: `(n << 12) >> shift` for shifts 0-12, zero for 13-15 (0x4B21A8).
RESIDUAL = tuple(
    tuple(float((((n - 16) if n >= 8 else n) << 12) >> s) if s <= 12 else 0.0
          for n in range(16))
    for s in range(16))
CLAMP = 32767.0
#: One engine cycle is two crank revolutions: period = rate * 120 / rpm.
SECONDS_PER_CYCLE_AT_1RPM = 120.0
#: The sweep preview: length, and the crossfade between grains.
SWEEP_SECONDS = 8.0
CROSSFADE = 48
#: A header outside these is refused rather than read.
MAX_RATE = 192000
MAX_COUNT = 1 << 24
#: Median relative disagreement above which the RPM map is reported as
#: not agreeing with the cycle table.
RPM_TOLERANCE = 0.05

_T = ("python -m unittest srcsdk.tests.test_ginsu",)
CLAIMS = (
    provenance.Claim(
        "ginsu.header",
        "A .gin opens with the 32-byte CGinsuDataLayout: 'Gnsu', '20', u16 "
        "flags, f32 min/max RPM, u32 segment count, cycle count, sample "
        "count, sample rate; little-endian.",
        provenance.SUP, ("Burnout Revenge Xbox 360",),
        "Field names and order from the PS2 2005-07-14 prototype's mdebug "
        "(CGinsuDataLayout, 36 bytes with ma8Data at +32); the PS2 "
        "BindToData loads exactly these offsets; the Xbox 360 files satisfy "
        "the resulting size equation on 180 of 180.",
        _T[0], witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "ginsu.tables",
        "Two u32 tables follow the header: seg+1 RPM-step sample positions "
        "(mpFreqPos), then cycle+1 cycle start positions (mpCyclePos), then "
        "the sample blocks.",
        provenance.SUP, ("Burnout Revenge Xbox 360",),
        "PS2 BindToData sets mpFreqPos = +32, mpCyclePos = mpFreqPos + "
        "4(seg+1), mp8SampleData = mpCyclePos + 4(cycle+1); on the Xbox 360 "
        "data mpCyclePos starts at 0, rises strictly and ends at "
        "samples - 1 on 180 of 180.",
        _T[0], witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "ginsu.codec",
        "Samples are 19-byte blocks of 32: two 16-bit header samples with "
        "predictor and shift nibbles, then 30 four-bit residuals, high "
        "nibble first, predicted with EA-XA's coefficients.",
        provenance.SUP, ("Burnout Revenge Xbox 360",),
        "PS2 DecodeBlock: stride 19, 0xFFF0 header masks, coefficient table "
        "0x4B2188, residual table 0x4B21A8. Xbox 360: sizes exact on "
        "180/180, decoded blocks join seamlessly (seam step / in-block "
        "step near 1 on every content). The Xbox 360 decoder itself is "
        "unread.",
        _T[0], witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "ginsu.rpm",
        "+8/+12 are engine RPM; mpFreqPos[i] is the sample where the engine "
        "runs at min + i(max - min)/seg RPM; a cycle is two revolutions.",
        provenance.SUP, ("Burnout Revenge Xbox 360",),
        "The cycle containing mpFreqPos[i] is rate*120/rpm_i samples long: "
        "median error 0.06%, 852 of 867 points within 5% over the 17 "
        "contents. The Xbox 360 PDB names FrequencyToSample(float) -> int.",
        _T[0], witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "ginsu.accel",
        "'a' files are the on-throttle recording, 'd' files the off-throttle "
        "one.",
        provenance.INF, ("Burnout Revenge Xbox 360",),
        "mpFreqPos ascends in 90/90 'a' files and descends in 73/90 'd' "
        "files; the engine model has UpdateAccelDecelVolumes. Nothing "
        "states the letters.",
        _T[0], witnesses=(provenance.INFERENCE,)),
    provenance.Claim(
        "ginsu.sweep",
        "The sweep preview is SRC's rendering from the grains and the RPM "
        "map, not the game's mix.",
        provenance.INF, ("Burnout Revenge Xbox 360",),
        "Grains are the cycles mpCyclePos delimits, chosen through mpFreqPos "
        "and pitched to rate*120/rpm; the game's own selection, crossfade, "
        "LFO and volume rules were not read.",
        _T[0], witnesses=(provenance.INFERENCE,)),
)


def _need(blob, end, what):
    if len(blob) < end:
        raise ValueError(
            "this .gin is truncated: %s needs %d bytes and the file has %d"
            % (what, end, len(blob)))


def decode_blocks(data, count):
    """`count` 19-byte blocks of `data` -> `array('h')` of `32 * count`.

    The PS2 consumer's arithmetic: float prediction from unclamped history,
    then clamp to ±32,767 and truncate (module header).
    """
    out = array.array("h")
    put = out.append
    c1s, c2s, res = COEF1, COEF2, RESIDUAL
    hi = CLAMP
    lo = -CLAMP
    for k in range(count):
        o = k * BLOCK_BYTES
        b0, b1, b2, b3 = data[o], data[o + 1], data[o + 2], data[o + 3]
        s0 = (((b1 << 8) | (b0 & 0xF0)) ^ 0x8000) - 0x8000
        s1 = (((b3 << 8) | (b2 & 0xF0)) ^ 0x8000) - 0x8000
        ci = b0 & 0x0F
        if ci > 3:
            raise ValueError(
                "block %d names predictor %d; the consumer's table has four "
                "(0-3), so this block cannot be decoded" % (k, ci))
        c1 = c1s[ci]
        c2 = c2s[ci]
        t = res[b2 & 0x0F]
        # The consumer clamps its whole block buffer, header samples included,
        # so 0x8000 leaves as -32767; the history keeps the stored value.
        put(s0 if s0 > -32767 else -32767)
        put(s1 if s1 > -32767 else -32767)
        h2 = float(s0)
        h1 = float(s1)
        for byte in data[o + 4:o + BLOCK_BYTES]:
            x = t[byte >> 4] + c1 * h1 + c2 * h2
            h2 = h1
            h1 = x
            put(int(hi if x > hi else lo if x < lo else x))
            x = t[byte & 0x0F] + c1 * h1 + c2 * h2
            h2 = h1
            h1 = x
            put(int(hi if x > hi else lo if x < lo else x))
    return out


class Ginsu(object):
    """One parsed `.gin`: the header, both tables and the sample blocks."""

    __slots__ = ("size", "version", "flags", "rpm_min", "rpm_max",
                 "seg_count", "cycle_count", "sample_count", "sample_rate",
                 "freq_pos", "cycle_pos", "freq_off", "cycle_off",
                 "data_off", "data", "blocks", "trailing", "bad_predictors",
                 "_pcm")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))
        self._pcm = None

    # ---- shape ---------------------------------------------------------
    @property
    def duration(self):
        return self.sample_count / float(self.sample_rate)

    @property
    def data_size(self):
        return self.blocks * BLOCK_BYTES

    @property
    def rises(self):
        """Does the recording run from low RPM to high? (`mpFreqPos` order.)"""
        return self.freq_pos[0] <= self.freq_pos[-1]

    def rpm_at(self, i):
        """The engine speed RPM step `i` names [decoded]."""
        return self.rpm_min + (self.rpm_max - self.rpm_min) * i / float(
            self.seg_count)

    def cycle_periods(self):
        cp = self.cycle_pos
        return [cp[i + 1] - cp[i] for i in range(self.cycle_count)]

    # ---- the maps the PDB names ----------------------------------------
    def frequency_to_sample(self, rpm):
        """Sample position where the engine runs at `rpm` (linear between
        the table's steps, clamped to its range)."""
        span = self.rpm_max - self.rpm_min
        x = 0.0 if span <= 0 else (rpm - self.rpm_min) / span * self.seg_count
        x = min(max(x, 0.0), float(self.seg_count))
        k = min(int(x), self.seg_count - 1)
        a, b = self.freq_pos[k], self.freq_pos[k + 1]
        return a + (x - k) * (b - a)

    def sample_to_cycle(self, pos):
        """Index of the engine cycle that contains sample `pos`."""
        j = bisect.bisect_right(self.cycle_pos, pos) - 1
        return min(max(j, 0), self.cycle_count - 1)

    def rpm_agreement(self):
        """`[(i, rpm, expected period, period found there)]` per RPM step.

        The decode's own check: the cycle at `mpFreqPos[i]` must be
        `rate * 120 / rpm_i` samples long if the reading is right.
        """
        out = []
        for i in range(self.seg_count + 1):
            rpm = self.rpm_at(i)
            if rpm <= 0:
                continue
            j = self.sample_to_cycle(self.freq_pos[i])
            per = self.cycle_pos[j + 1] - self.cycle_pos[j]
            out.append((i, rpm, self.sample_rate * SECONDS_PER_CYCLE_AT_1RPM
                        / rpm, per))
        return out

    def rpm_error(self):
        """Median |period found / period expected - 1| over the RPM steps."""
        errs = sorted(abs(per / exp - 1.0)
                      for _i, _r, exp, per in self.rpm_agreement() if exp > 0)
        return errs[len(errs) // 2] if errs else None

    @property
    def has_speeds(self):
        """Is the RPM range one an engine can run through?"""
        return math.isfinite(self.rpm_min) and math.isfinite(self.rpm_max) \
            and 0 < self.rpm_min < self.rpm_max < 1e6

    def problems(self):
        """Sentences for every way the tables are not what the reading
        needs; empty when both previews can be made."""
        out = []
        if not self.has_speeds:
            out.append("its header does not hold the engine speeds it goes "
                       "from and to")
        cp = self.cycle_pos
        if any(cp[i] >= cp[i + 1] for i in range(self.cycle_count)):
            out.append("the cycle table does not rise strictly")
        if cp[-1] >= self.sample_count:
            out.append("the cycle table runs to sample %d of %d"
                       % (cp[-1], self.sample_count))
        if any(p >= self.sample_count for p in self.freq_pos):
            out.append("an RPM step points past the last sample")
        return out

    @property
    def decodable(self):
        return not self.bad_predictors

    def predictor_problem(self):
        if not self.bad_predictors:
            return ""
        return ("%d sample blocks name a predictor above 3, which the "
                "consumer's four-entry table cannot serve"
                % self.bad_predictors)

    # ---- samples -------------------------------------------------------
    def pcm(self):
        """The whole recording as `array('h')`, decoded once."""
        if self._pcm is None:
            pcm = decode_blocks(self.data, self.blocks)
            del pcm[self.sample_count:]
            self._pcm = pcm
        return self._pcm

    def waveform(self, label="recording"):
        return Waveform(label, self.pcm(), self.sample_rate, 1)

    def sweep_plan(self, seconds=SWEEP_SECONDS, rising=None, rpm_from=None,
                   rpm_to=None):
        """`[(rpm, cycle index, output length)]`, one per rendered cycle.

        RPM moves linearly in time from `rpm_from` to `rpm_to` (default: the
        file's range, in the recording's own direction when `rising` is None);
        each cycle is the grain the RPM map places at that speed, rendered
        `rate * 120 / rpm` samples long.
        """
        bad = self.problems() + ([self.predictor_problem()]
                                 if self.bad_predictors else [])
        if bad:
            raise ValueError("no sweep can be rendered: " + "; ".join(bad))
        if rising is None:
            rising = self.rises
        lo, hi = self.rpm_min, self.rpm_max
        if rpm_from is None:
            rpm_from = lo if rising else hi
        if rpm_to is None:
            rpm_to = hi if rising else lo
        if not (rpm_from > 0 and rpm_to > 0):
            raise ValueError("a sweep needs positive engine speeds, not "
                             "%r..%r" % (rpm_from, rpm_to))
        sr = self.sample_rate
        total = int(seconds * sr)
        plan = []
        n = 0
        while n < total:
            rpm = rpm_from + (rpm_to - rpm_from) * (n / float(total))
            j = self.sample_to_cycle(self.frequency_to_sample(rpm))
            length = max(2, int(round(sr * SECONDS_PER_CYCLE_AT_1RPM / rpm)))
            plan.append((rpm, j, length))
            n += length
        return plan

    def render_sweep(self, seconds=SWEEP_SECONDS, rising=None, rpm_from=None,
                     rpm_to=None):
        """SRC's rendering of the engine sweeping its RPM range [inferred].

        Follows `sweep_plan`: each grain (engine cycle) is resampled to its
        planned length, so it sounds at exactly the planned speed, and
        crossfaded `CROSSFADE` samples into the previous one with the samples
        that follow it in the recording. **Not the game's mix** (module
        header).
        """
        plan = self.sweep_plan(seconds, rising, rpm_from, rpm_to)
        pcm = self.pcm()
        last = len(pcm) - 1
        cp = self.cycle_pos
        out = array.array("h")
        tail = None
        for _rpm, j, length in plan:
            a, period = cp[j], cp[j + 1] - cp[j]
            step = period / float(length)
            grain = []
            for k in range(length + CROSSFADE):
                x = a + k * step
                i = int(x)
                if i >= last:
                    grain.append(float(pcm[last]))
                    continue
                f = x - i
                grain.append(pcm[i] + (pcm[i + 1] - pcm[i]) * f)
            if tail is not None:
                for k in range(CROSSFADE):
                    w = (k + 0.5) / CROSSFADE
                    grain[k] = grain[k] * w + tail[k] * (1.0 - w)
            for v in grain[:length]:
                out.append(int(CLAMP if v > CLAMP else -CLAMP if v < -CLAMP
                               else v))
            tail = grain[length:]
        return out

    def sweep_waveform(self, label="sweep", seconds=SWEEP_SECONDS):
        return Waveform(label, self.render_sweep(seconds), self.sample_rate, 1)


def parse_ginsu(blob):
    blob = bytes(blob)
    if not blob:
        raise ValueError("this .gin is empty: it has no Ginsu header and no "
                         "samples")
    _need(blob, HEADER_SIZE, "the 32-byte Ginsu header")
    if blob[:4] != MAGIC:
        raise ValueError("this is not a Ginsu file: it opens %r, not 'Gnsu'"
                         % blob[:4])
    if blob[4:6] != VERSION:
        raise ValueError(
            "this Ginsu file is version %r; this reader knows only '20', the "
            "version all 1,260 Burnout Revenge Xbox 360 files carry"
            % blob[4:6])
    flags, = struct.unpack_from("<H", blob, 6)
    rpm_min, rpm_max = struct.unpack_from("<ff", blob, 8)
    seg, cyc, ns, sr = struct.unpack_from("<4I", blob, 16)
    for name, v in (("segment count", seg), ("cycle count", cyc),
                    ("sample count", ns)):
        if not 0 < v < MAX_COUNT:
            raise ValueError(
                "the header's %s is %d, which no Ginsu file can have (it must "
                "be between 1 and %d)" % (name, v, MAX_COUNT - 1))
    if not 0 < sr <= MAX_RATE:
        raise ValueError("the header's sample rate is %d Hz, outside "
                         "1..%d" % (sr, MAX_RATE))
    freq_off = HEADER_SIZE
    cycle_off = freq_off + 4 * (seg + 1)
    data_off = cycle_off + 4 * (cyc + 1)
    _need(blob, data_off, "the RPM and cycle tables (%d + %d entries)"
          % (seg + 1, cyc + 1))
    blocks = (ns + BLOCK_SAMPLES - 1) // BLOCK_SAMPLES
    end = data_off + blocks * BLOCK_BYTES
    _need(blob, end, "%d samples in %d blocks of 19 bytes" % (ns, blocks))
    data = blob[data_off:end]
    return Ginsu(
        bad_predictors=sum(1 for o in range(0, len(data), BLOCK_BYTES)
                           if data[o] & 0x0F > 3),
        size=len(blob), version=blob[4:6].decode("ascii", "replace"),
        flags=flags, rpm_min=rpm_min, rpm_max=rpm_max, seg_count=seg,
        cycle_count=cyc, sample_count=ns, sample_rate=sr,
        freq_pos=struct.unpack_from("<%dI" % (seg + 1), blob, freq_off),
        cycle_pos=struct.unpack_from("<%dI" % (cyc + 1), blob, cycle_off),
        freq_off=freq_off, cycle_off=cycle_off, data_off=data_off,
        data=data, blocks=blocks, trailing=len(blob) - end)


@register
class GinsuCodec(Codec):
    name = "ginsu"
    ext = (".gin",)
    magic = MAGIC
    platform = "x360"
    title = "Ginsu granular engine sound"
    claims = CLAIMS
    needs_whole_file = True

    def parse(self, blob, ctx=None):
        return parse_ginsu(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        for msg in obj.problems():
            c.error(False, "TABLES", msg, claim="ginsu.tables")
        c.error(obj.decodable, "PREDICTOR", obj.predictor_problem(),
                claim="ginsu.codec")
        c.warn(obj.trailing == 0, "TRAILING",
               "%d bytes follow the last sample block; no Revenge file has "
               "any" % obj.trailing, claim="ginsu.codec")
        c.warn(obj.flags == 0, "FLAGS",
               "mx16Flags is 0x%04X; every Revenge file has 0 and what a set "
               "bit means is unmeasured" % obj.flags, claim="ginsu.header")
        err = None if obj.problems() else obj.rpm_error()
        if err is not None:
            c.warn(err <= RPM_TOLERANCE, "RPM_MAP",
                   "the cycle lengths disagree with the RPM map by a median "
                   "%.1f%%; on the Revenge files they agree to 0.06%%"
                   % (100 * err), claim="ginsu.rpm")
        rep = c.done()
        rep.stats.update(samples=obj.sample_count, cycles=obj.cycle_count,
                         rpm_steps=obj.seg_count + 1, blocks=obj.blocks,
                         rpm_error=err)
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, HEADER_SIZE, "ginsu/header", grade=provenance.SUP,
                claim="ginsu.header")
        led.own(obj.freq_off, obj.cycle_off - obj.freq_off,
                "ginsu/rpm-steps", grade=provenance.SUP, claim="ginsu.rpm")
        led.own(obj.cycle_off, obj.data_off - obj.cycle_off,
                "ginsu/cycles", grade=provenance.SUP, claim="ginsu.tables")
        led.own(obj.data_off, obj.data_size, "ginsu/samples",
                grade=provenance.SUP, claim="ginsu.codec")
        return led.seal(reason=spans_mod.UNKNOWN, owner="ginsu/(trailing)")

    def outline(self, obj, ctx=None):
        per = obj.cycle_periods()
        err = None if obj.problems() else obj.rpm_error()
        root = OutlineNode(
            "Ginsu engine sound", kind=outline_mod.CONTAINER, offset=0,
            size=obj.size, grade=provenance.SUP, claim="ginsu.header",
            detail="%.0f–%.0f RPM, %d cycles, %d Hz, %s"
                   % (obj.rpm_min, obj.rpm_max, obj.cycle_count,
                      obj.sample_rate, preview.format_duration(obj.duration)),
            fields=[
                ("magic", "'Gnsu' version '%s' [observed]" % obj.version),
                ("flags (+6)", "0x%04X (meaning unmeasured)" % obj.flags),
                ("min RPM (+8)", "%.1f [decoded]" % obj.rpm_min),
                ("max RPM (+12)", "%.1f [decoded]" % obj.rpm_max),
                ("RPM steps (+16)", "%d, so %d table entries [decoded]"
                 % (obj.seg_count, obj.seg_count + 1)),
                ("cycles (+20)", "%d [decoded]" % obj.cycle_count),
                ("samples (+24)", "%d [decoded]" % obj.sample_count),
                ("sample rate (+28)", "%d Hz [decoded]" % obj.sample_rate),
                ("direction", "%s RPM along the recording [observed]"
                 % ("rising" if obj.rises else "falling")),
                ("RPM map check", "n/a" if err is None else
                 "median %.2f%% between cycle length and rate×120/RPM "
                 "[decoded]" % (100 * err)),
            ], obj=obj)
        root.add(OutlineNode(
            "header", offset=0, size=HEADER_SIZE, grade=provenance.SUP,
            claim="ginsu.header", detail="CGinsuDataLayout, 32 bytes"))
        steps = OutlineNode(
            "RPM steps (mpFreqPos)", kind=outline_mod.CONTAINER,
            offset=obj.freq_off, size=obj.cycle_off - obj.freq_off,
            grade=provenance.SUP, claim="ginsu.rpm",
            detail="%d sample positions" % (obj.seg_count + 1),
            fields=[("%.0f RPM" % obj.rpm_at(i), "sample %d" % p)
                    for i, p in enumerate(obj.freq_pos)])
        root.add(steps)
        root.add(OutlineNode(
            "engine cycles (mpCyclePos)", offset=obj.cycle_off,
            size=obj.data_off - obj.cycle_off, grade=provenance.SUP,
            claim="ginsu.tables",
            detail="%d cycles, %d–%d samples long"
                   % (obj.cycle_count, min(per), max(per)),
            fields=[("first sample", "%d" % obj.cycle_pos[0]),
                    ("last boundary", "%d" % obj.cycle_pos[-1]),
                    ("shortest cycle", "%d samples" % min(per)),
                    ("longest cycle", "%d samples" % max(per))]))
        root.add(OutlineNode(
            "sample blocks", kind=outline_mod.AUDIO, offset=obj.data_off,
            size=obj.data_size, grade=provenance.SUP, claim="ginsu.codec",
            detail="%d blocks of 19 bytes, 32 samples each" % obj.blocks))
        return root

    def previews(self, obj, ctx=None):
        source = ((ctx.source if ctx else "") or "")
        stem = str(source).replace("\\", "/").rsplit("/", 1)[-1] or "engine"
        bad = obj.problems() + ([obj.predictor_problem()]
                                if obj.bad_predictors else [])
        ok = not bad
        rate = "%d Hz" % obj.sample_rate
        rec = "%s — recording" % stem
        tracks = [preview.AudioTrack(
            rec, waveform=(lambda: obj.waveform(rec)) if obj.decodable
            else None, decodable=obj.decodable,
            note=("The engine recording as stored: Ginsu 19-byte ADPCM blocks "
                  "decoded with the PS2 consumer's arithmetic [decoded]%s."
                  % ("; %s RPM from %.0f to %.0f along the file [decoded]" % (
                      "rising" if obj.rises else "falling",
                      obj.rpm_min if obj.rises else obj.rpm_max,
                      obj.rpm_max if obj.rises else obj.rpm_min)
                     if obj.has_speeds else ""))
            if obj.decodable else "Not decoded: %s." % obj.predictor_problem(),
            columns=("Ginsu ADPCM", rate, 1, "%.2f s" % obj.duration,
                     "%d" % obj.data_size, ""),
            offset=obj.data_off, size=obj.data_size, obj=obj)]
        a, b = ((obj.rpm_min, obj.rpm_max) if obj.rises
                else (obj.rpm_max, obj.rpm_min))
        # It ends on a whole engine cycle, a little after `SWEEP_SECONDS`.
        lasts = sum(n for _rpm, _j, n in obj.sweep_plan()) \
            / float(obj.sample_rate) if ok else 0.0
        sw = "%s — sweep %s(SRC rendering)" % (
            stem, "%.0f→%.0f RPM " % (a, b) if obj.has_speeds else "")
        tracks.append(preview.AudioTrack(
            sw, waveform=(lambda: obj.sweep_waveform(sw)) if ok else None,
            decodable=ok,
            note=("SRC's rendering, not the game's mix: each output cycle is "
                  "the grain the RPM map places at that speed, pitched to "
                  "exactly that RPM and crossfaded into the last [inferred]. "
                  "The game's grain choice, crossfade, LFO and volume rules "
                  "were not read." if ok else
                  "No sweep: " + "; ".join(bad) + "."),
            columns=("SRC sweep", rate, 1, "%.2f s" % lasts if ok else "-", "",
                     ""),
            obj=obj))
        return {preview.AUDIO: tracks}


if sys.byteorder == "big":                                  # pragma: no cover
    raise ImportError("srcsdk.codecs.ginsu assumes a little-endian host")
