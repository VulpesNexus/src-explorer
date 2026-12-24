"""srcsdk.codecs.pcmraw — Burnout 1 Xbox headerless PCM sound effects (`.raw`).

1,468 corpus files carry the extension: **1,464** are Burnout 1 Xbox sound
effects under `audio/sfx/` (366 per build, four builds), and **4** are Burnout
Legends DS bitmap fonts (`game_data/font8x16.raw`, `menus/menufont.raw`), a
different thing wearing the same suffix.

**The sample format is measured, not assumed.** No header: `formatregistry`
counts 236 distinct 8-byte openings over 361 files and no recurring magic
[observed]. Read as signed 16-bit little-endian, the normalized step (mean
absolute sample-to-sample difference over mean absolute deviation; about 1.41
for white noise, small for audio) is the lowest of LE16 / BE16 / unsigned 8-bit
on 1,440 of 1,464 Xbox files, median 0.227 [decoded]. The 24 exceptions are
six distinct noise-like sounds (gravel, hedge, bus and lorry surfaces) whose
first bytes are unmistakably LE16 near zero (`0000 ffff 0000 ffff f7ff …`)
[observed]. Every file has an even length [observed].

THE RATE: THE EXECUTABLE STATES IT PER WAVE (2026-10-24)
--------------------------------------------------------
**Superseded.** Until 2026-10-24 this section read: *"The sample rate is
partly declared. Two of the 34 SFX directories carry a `vag2bank.csv`
(`2pn/`, `AIN/`) whose `freq.` column says **22050** for every row naming a
sound: 72 rows over the four builds, each matching a `.raw` in its directory
[observed]. For the other 1,392 files no rate is written anywhere this project
has looked, so the codec plays them at the same 22,050 Hz and the outline says
the rate is **unmeasured** for them."* The CSV rows still say 22,050 and still
agree; "no rate is written anywhere" was a statement about where we had
looked, and the place not looked was the game's own executable. Playing every
file at 22,050 was wrong for **111 of the 366** files of each build.

**`default.xbe` carries one 44-byte record per sound** [observed]: a pointer
to the wave's name, `60` or `0`, **the rate**, then a volume-like float and
seven more words, two of which the loader fills at run time. Found by
scanning for records whose first word points at a NUL-terminated name and
whose third is an audio rate; 346 records name 345 distinct waves (`carh1`
twice, both 22,050), and every one names a `.raw` in `audio/sfx/`. The four
held Xbox builds (prototypes 2002-03-07 RF and 2002-03-21 NTSC-U, retail
NTSC-U and PAL) carry **the same 346 records**, word for word, and the same
366 `.raw` files, digest for digest.

**The field is the playback rate, by the code that reads it** [decoded, with
capstone, over the retail NTSC-U XBE]: the loader at VA `0x6BB80` builds
`"%s%s/%s%s"` from the bank, `/audio/sfx/`, the record's name and `.raw`,
reads the file, and stores its address and size at record `+0x20`/`+0x24`;
the voice routine at VA `0x6C240` follows a pointer at voice `+0x20` to a
structure whose `+0x20`/`+0x24` it hands over as the samples and their size
(the loader's two fields, so the structure is the record — that join is
inferred from the offsets), and fills a `WAVEFORMATEX` from it (the only
pair of word stores of 1 and 16 within 40 instructions that a linear sweep
of the XBE's first section finds; other sections were not swept): `wFormatTag 1` (PCM), `nChannels 1`,
`nSamplesPerSec` = **record `+8`**, `nAvgBytesPerSec` = twice that,
`nBlockAlign 2`, `wBitsPerSample 16`. That is also the first witness that
the effects are **mono**. What the game does to a voice's frequency after
that (engine notes follow the revs) is **unmeasured**; the record is the
rate the buffer is created at.

The per-file effect, over each build's 366 files: 243 at 22,050, **64 at
11,025, 41 at 44,100**, one each at 21,050, 23,000, 23,750 and 26,000, two at
23,050 — and **12 the table does not name** (`aisr02`, `bssr02`, `cpsr02`,
`htsr02`, `lrsr02`, `lxsr02`, `mssr02`, `scsr02`, `cursor32l`, `cursor32r`,
`lxexh3`, `pkfund2`). The 12 keep 22,050 and say why: nothing states their
rate, they have no GameCube or PS2 twin of the same name, and 22,050 is the
rate `vag2bank.csv` gives every sound it names. That CSV names `aisr02` only
in a commented-out row (`#aisr02,60,22050,0,1,1,,`, the "concrete" surface),
which is also why the table has no record for it; that the other eleven are
likewise unused by the game is **inferred**, not traced.

**The table and the CSV are one witness, not two.** A record's words are the
CSV's columns in order — `note` (60), `freq.`, `samples` (0), `volume`,
`vol.ch.` (1), then the two unnamed columns (e.g. 0.1, 100) — so the records
are those sheets compiled into the program [observed on `2pn` and `AIN`;
some volumes differ, so the executable was built from a later revision of
the sheets than the ones shipped]. The executable is the copy the game runs.

**The table is keyed by content.** `XBE_RATES` maps the first 16 hex digits
of a file's SHA-256 to its rate: 254 digests (the 354 named files share
content: 46 digests are carried by more than one name), and **no digest is
given two rates** by the names that carry it. A digest key survives a
rename and a move; a path key would not, and `parse()` often has no path.
The codec still opens no sibling file: the table was derived once from the
executable and `test_pcmraw` re-derives it from every held XBE and requires
equality, both ways.

THE GAMECUBE AND PS2 TWINS DISAGREE, AND BOTH OBSERVATIONS ARE KEPT
-------------------------------------------------------------------
`codecs.b1sfxbank` found every named Xbox wave in the GameCube `.gcb` banks
with **the same samples** (the 354 named files equal their GameCube twin byte
for byte once the twin is byte-swapped). The GameCube headers state a rate
too, and it **differs from the executable's for 57 names (59 files)**: the AI
cars' `*lchar` layers (Xbox 11,025, GameCube 22,050), the bus and lorry
`*char` (22,050 against 11,025), several `*high` (22,050 against 44,100),
exhausts (44,100 against 40,000 to 61,106), `hedgei2` and `sweet6` (22,050
against 44,100), and the five odd Xbox rates (GameCube 22,050). The PS2
`.iop` headers side with the GameCube on all of them but `scexh1`. Each
platform's executable plays its own number; this codec reads the Xbox one.

**A pitch measurement cannot choose between them, and that is measured, not
assumed.** With byte-identical samples, `_pitch.ratio` between an Xbox and a
GameCube decode returns `1200 * log2(rate_a / rate_b)` by construction: it
measures the two stated rates, not the sound. The one independent stream with
a twin is `bslfund` (PS2: 11,452 frames at 5,000 Hz against the Xbox 25,200),
and there the executable's 11,025 is **0 c** from the PS2 sound and 22,050 is
+1,200 c (`test_pcmraw.TwinPitch`). Where the PS2 re-edited a sound the
platforms were tuned apart on purpose: `2psr20`, `cpsr20`, `scsr20`,
`htsr01`, `lxsr01`, `lrsr20`, `lrsr21` and `mids2` play 80 to 180 c away
from their PS2 versions with every Xbox and GameCube witness agreeing on
22,050, so a PS2 re-edit is not a pitch oracle for the Xbox (scratch study
of 2026-10-24 with `tests._pitch`, retail NTSC-U Xbox against retail NTSC-U
PS2, every same-name pair whose frame counts differ by more than 28; waves
under one 4,096-sample analysis frame could not be measured).

**The DS fonts are not claimed.** The matcher accepts only `.raw` files
under `audio/sfx/`; the four Legends DS font files remain available to a DS
graphics reader. Read as 16-bit samples, they are rougher than read as bytes —
normalized step 1.142 against 0.410 (`menufont.raw`) and 0.725 against 0.208
(`font8x16.raw`). The direct `parse()` guard still declines such data if a
caller bypasses matching. All 1,464 held Xbox effects remain claimed [decoded].

Mono: the voice routine above creates every effect's buffer with
`nChannels 1` [decoded]. (Until 2026-10-24: *"nothing suggests otherwise and
a stereo reading would halve every duration; whether any effect is stereo is
**unmeasured**."*)

Read-only: no `build()`.

Stdlib-only.
"""
import array
import hashlib
import sys

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..model.audio import Waveform
from ..validate.framework import Checker

#: The rate of a file the executable's table does not name (module header).
RATE = 22050
#: Hex digits of SHA-256 that key `XBE_RATES`.
DIGEST_HEX = 16


def _table(text):
    out = {}
    rate = None
    for token in text.split():
        if token.endswith(":"):
            rate = int(token[:-1])
        else:
            out[token] = rate
    return out


#: Per-file rates `default.xbe` states (module header, THE RATE), keyed by
#: `digest(blob)`. Identical in the four held Xbox builds; `test_pcmraw`
#: re-derives it from every held XBE and requires equality both ways.
XBE_RATES = _table("""
11025: 06cca95140fca21d 095d3dbdd9ce1bad 0c468c427ece951f 0db30eca8a3eca99
      10f8780045a39ed0 135799cb11b44560 15b123e722a31716 192cdf13c100f55f
      2762b4e925aa7f7e 2fc2925eb06985e1 3906ffece1759ab4 47805a03191559d2
      5148514dc8c5f1fc 53e6bf3fd7a1f622 5871bfc48e188dcf 5bc58d47c7ca58a3
      5d600293dc05767c 5f22f1c000494889 5f2fbc435bbba077 600593d451c190f5
      6351f8407acbce40 64914fce792ac164 67f8344072c7673b 6d08d21871d21d9b
      7edf73691d1dceec 87e916b370e768fc 8de629318f40dcd2 8e75ca609c05728d
      91b6f36000903b5c 93e6c558837a1ce0 973fb21379a69bd9 9aa615188f5e499c
      9e529fe7c0e45442 a1e90db5e9b7f138 b7e4f1b17e010fba b8b734921dea8bff
      bbefd24ac5d6ea97 bcbc2cdb0656da8b c134200418d02f2a c5b836de17721982
      c71ba3e0180ed2be cbf12298f3fb7680 ce343adf864c12a0 d13f017e6bf52264
      f23384fc1131ec0c f7aed8bfe9609cd3 fb78b429791d2ea4 ff569f7b94f242de
21050: a7be51e749e8e663
22050: 00dfe3fdc11b689c 02b5f6b9dbedf8f5 086d138d23380705 0ab0b74a2bf1b047
      0b1101ead20eecbf 0e0a2c2868de9275 0f15d19dbe1abc58 115531ea5da8a663
      1369b1220a6eda58 140eb52a5d269d78 14d40716efc7a941 15c7addaace539b9
      15fdd798b039e39a 165fe42ac36bca23 17cc8d1c0f12e078 1be4f9c9f7a95146
      1cb5a8a79b3a8d5c 1d2c513f78da9c8b 1dd602775989eb54 1fc26d2fc20794a8
      2146a720f0e25849 263a2ab4d4315385 2647c8b15d151ddc 29f69aca2b3a086d
      2b42e0f6bc1bfefe 2c6d7bd57e34ebed 2e093567dfeb61f9 2e4df307af0446de
      2ef0dd01d2d14de2 3063111e4b9d051f 315cd6b1180514f4 32336ba78ad7ad34
      3241368685417825 3421e4fb1b654b4e 3449a2e5d0a4e98c 35b849569570ca8d
      375e6dd54a302aed 39e1821f07fa9f61 3b52a91eb59ac871 405f25b905e60654
      434cd6f7180d9e6c 43761fdc55c82d1c 43fafed35c13f377 452e882cbab6c2d1
      4a837f1393447eb0 4c716d9c0c67ed85 4f9a5681e18a7251 50ef4b9f815e3c72
      5445cf124df48cb0 54e6671e827e8d56 55fb17f91684e5b5 560125f6902e6e64
      59d7315f35492a08 5ad0e2264598b02b 5e184ed9e601bdda 5efa0957f55a9e26
      5fe7805ed3c49ebe 60a4feb2d8e1e61d 60e9d4c406924afb 621b9497be9dc4ea
      6263e7cc882bc2b9 629a57624cb6accb 6462840e854f9e3f 64c07410efc61c12
      67b6dd369d80ccd2 6b14326c46a84a6b 6db72dc3e247403c 6e0a636ec8263dab
      6e1bbcc2c254f080 7243ea24198b75b9 744126b7372ec96f 77186df97158fc92
      77381c2f7a8fd5ff 77a723ab38abeeb5 788a79a2560ab504 7922f96e9c0fca62
      7a34bb5f7b262ca8 7a35554a03cc89f7 7e0d13619eaf0938 7e4e6d68ed910034
      7e56f74572fd51fe 7fea62f5b79f3f56 816c8f52d47f0740 816fd8ec51d41b00
      82491b80262c1de3 837e373b86aa03a6 8bff68392ff743f4 8cf459c3fb22fcc0
      8e2883bd8b552d63 8f042d883415f99a 92007ff1d23f0ca1 92450842ba4946b4
      93fc67df576f0ab9 94e89a27079a3794 9837f020ce98e810 9899d6ddc33145f8
      9aef9f6f97ffc9d1 9c45af2dce183797 9e267d01dcf390bc 9e35362c0a830b2f
      9ed67d37a783cb87 a019c347e3b23a00 a3ac660d38480db6 a5bb04e780837f80
      a68f8064db3cfedd a6fdafeb860d398e aa45ec001c597c57 ab3391d57d7b62ba
      abb37406a3ea44e1 ac62a8affc7d7967 ac7702553af6776d ad4505f45826c432
      af2498a1d026d63e af68e0e731d8ff60 b049db7b07059e22 b228f4f70b5aebd7
      b4509aad7ff52d69 b6e427d1858c5d40 b77f528075afc316 b7a5e29046aac952
      b7afdaef78ae59e3 b96c300017a3785e b9c5c4a6bf468757 ba13ee9b25d62c22
      bb557cbf30cc1c68 bedf373b5c751803 bfda21abcf3fa266 c3f0aee0807ecf0b
      c457530c22eee9a1 c75bf4d3259f22b7 c7c2918343f826d7 c891ed8422916add
      ca2a1895e47ae89f caa3d53a26d1c15c cae999eaef44b955 cb11c49e9261d792
      cc2144afd8cd91a7 cf08728dfdb1f5c2 cf35b631d0cf6569 d1094622d13a2d0e
      d34a6b6bc51c9fb5 d4835475b4077e89 d599062b9f3f7406 d7c340e69f1d33c9
      e1b7d15a6f3a6c84 e201b11549a1c0cb e2c621bcd0c30754 e312dd8ed209b5d1
      e45e883eab948f6c e47c6f92c3502b51 e4e1f576600d0800 ebd714501d1732b4
      ec2972ed8c24a043 ed3d997a8aa5a660 ed82a7ce760a47a1 f10ae22932cb3a77
      f23c1a54b96db8cc f2e697f26a40be6f f3008102110aa455 f3b8f57d40796c99
      f3eb6fce0232ffa9 f62a254dfc83d062 f656ca7f7e597e79 f6e2f18e472d09ef
      f70232d72630c08b fdb8f333054fb61f fe6986cc49f7436e fe7f699d0b64757f
23000: f826d19d87a938d1
23050: 134fc0107544f81c 89d74960157cdadf
23750: b166039b828b0d2a
26000: cd762342f28a0469
44100: 095361926162fd60 0d4bb408dbd43a3f 17118bb141c1a9ee 31303e88290f2c15
      31411821ef3690dd 39675c493ebde5ec 3ac0412a027c8229 3b72fcd1d0ac8bcc
      42fa7ae0bff8f741 50e91f669078ec8c 63491dc29b6492eb 64413a336605a24a
      6766793d72189333 884fa8a605470a44 932a53bab50a4651 960ed68fdb0706c6
      9c5cfeb4196e1a53 a3033ff63c111f6b ac253c4b66efd146 b49952d06d6840d8
      bc3f2f18b7e9982b bff514c0a3e25881 d271575580e067eb d8faa2447e489efb
      d9da1b9725cd36d5 d9f85e273921a8e4 e79124f1be1c8b60 fe34b04a766b529a
      fe40239b698bf552 ff52d5a897d00687 ffe3b4c21ca26726 fff667d397f62d86
""")

#: Where a file's rate came from: the executable's table, or nothing.
FROM_XBE, UNSTATED = "xbe", "unstated"


def digest(blob):
    """The `XBE_RATES` key of a file's bytes."""
    return hashlib.sha256(bytes(blob)).hexdigest()[:DIGEST_HEX]


def rate_for(blob):
    """`(rate, source)`: the executable's rate for these bytes, else
    `(RATE, UNSTATED)`."""
    rate = XBE_RATES.get(digest(blob))
    return (rate, FROM_XBE) if rate else (RATE, UNSTATED)


def rate_sentence(rate, source):
    """What the outline and the audio row say about the rate."""
    if source == FROM_XBE:
        return ("{:,} Hz, the rate Burnout 1's Xbox executable states for "
                "this wave in its sound table and creates the wave's buffer "
                "at".format(rate))
    return ("{:,} Hz, assumed: the executable's sound table does not name "
            "these bytes (12 files of each Xbox build, none with a GameCube "
            "or PS2 twin), and 22,050 is what vag2bank.csv states for every "
            "sound it names".format(rate))


#: The window the sample-format measurement reads.
WINDOW = 1 << 16
#: A file whose unsigned-8-bit normalized step is below this, and below half
#: its 16-bit one, is not 16-bit PCM (module header).
BYTE_STEP_MAX = 0.5

CLAIMS = (
    provenance.Claim(
        "pcmraw.format",
        "A Burnout 1 Xbox .raw is headerless signed 16-bit little-endian "
        "PCM, mono.",
        provenance.SUP, ("Burnout 1 Xbox",),
        "LE16 is the smoothest of LE16/BE16/U8 on 1,440 of 1,464 files "
        "(median normalized step 0.227); the 24 others are six distinct "
        "noise-like sounds whose opening words are LE16 near zero; every "
        "length is even. Mono: the executable creates each effect's buffer "
        "with nChannels 1 (the voice routine at VA 0x6C240, decoded).",
        "python -m unittest srcsdk.tests.test_pcmraw",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    # Superseded 2026-10-24: "Burnout 1 Xbox sound effects play at 22,050
    # Hz." [INF], resting on vag2bank.csv's 72 rows and "the other 1,392
    # files: unmeasured, played at the same rate".
    provenance.Claim(
        "pcmraw.rate",
        "A Burnout 1 Xbox sound effect plays at the rate the executable's "
        "sound table states for it (XBE_RATES, by content digest).",
        provenance.SUP, ("Burnout 1 Xbox",),
        "default.xbe holds 346 44-byte records naming 345 waves with a rate "
        "at +8, identical in all four held builds [observed]; the voice "
        "routine copies record +8 into the nSamplesPerSec of the "
        "WAVEFORMATEX it creates the buffer with [decoded]; vag2bank.csv's "
        "22,050 agrees on every row it shares with the table (the same "
        "sheets compiled in, so one witness, not two). 111 of 366 "
        "files per build are not 22,050. The GameCube/PS2 headers state "
        "other rates for 57 of the names (same samples); kept, not merged.",
        "python -m unittest srcsdk.tests.test_pcmraw",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "pcmraw.rate-unstated",
        "A .raw the executable's sound table does not name is played at "
        "22,050 Hz, which nothing states for it.",
        provenance.INF, ("Burnout 1 Xbox",),
        "12 files per build (aisr02, bssr02, cpsr02, htsr02, lrsr02, "
        "lxsr02, mssr02, scsr02, cursor32l, cursor32r, lxexh3, pkfund2): no "
        "record, no GameCube or PS2 twin. vag2bank.csv says 22050 for "
        "every sound it names and names aisr02 only in a commented-out row; "
        "that the 12 are unused by the game is inferred.",
        "python -m unittest srcsdk.tests.test_pcmraw",
        witnesses=(provenance.BURNOUT, provenance.INFERENCE)),
)


def normalized_step(values):
    """Mean |x[n] - x[n-1]| / mean |x - mean|; 0.0 for a constant signal."""
    n = len(values)
    if n < 4:
        return None
    mean = sum(values) / float(n)
    dev = sum(abs(v - mean) for v in values) / n
    if dev == 0:
        return 0.0
    step = sum(abs(values[i] - values[i - 1]) for i in range(1, n)) / (n - 1)
    return step / dev


def pcm16(data):
    """Little-endian signed 16-bit bytes -> `array('h')`."""
    out = array.array("h")
    out.frombytes(bytes(data[:len(data) & ~1]))
    if sys.byteorder == "big":                          # pragma: no cover
        out.byteswap()
    return out


def format_steps(blob, window=WINDOW):
    """`(step16, step8)` over the opening window — the parse-time measurement."""
    w = blob[:window]
    w = w[:len(w) & ~1]
    return normalized_step(pcm16(w)), normalized_step(list(w))


class RawPcm(object):
    __slots__ = ("data", "sample_rate", "step16", "step8", "silent",
                 "rate_source")

    def __init__(self, data, sample_rate, step16, step8, silent,
                 rate_source=UNSTATED):
        self.data = data
        self.sample_rate = sample_rate
        self.step16 = step16
        self.step8 = step8
        self.silent = silent
        self.rate_source = rate_source

    @property
    def rate_claim(self):
        return ("pcmraw.rate" if self.rate_source == FROM_XBE
                else "pcmraw.rate-unstated")

    @property
    def frames(self):
        return len(self.data) // 2

    @property
    def duration(self):
        return self.frames / float(self.sample_rate)

    def waveform(self, label="mono"):
        return Waveform(label, pcm16(self.data), self.sample_rate, 1)


@register
class RawPcmCodec(Codec):
    name = "pcmraw"
    ext = (".raw",)
    platform = "xbox"
    title = "Headerless PCM sound effect"
    claims = CLAIMS
    needs_whole_file = True

    def match(self, path=None, blob=None):
        # The only held PCM .raw files live under Xbox audio/sfx/. The DS
        # font .raw files have the same suffix but are graphics, not sound.
        normalized = (path or "").replace("\\", "/").lower()
        if "/audio/sfx/" not in normalized:
            return None
        return super().match(path, blob)

    def sniff(self, blob):
        """Never: headerless PCM has no signature to recognize."""
        return False

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        if not blob:
            raise ValueError("this .raw is empty: there are no samples")
        if len(blob) & 1:
            raise ValueError(
                "this .raw is %d bytes, an odd length, so it cannot be 16-bit "
                "samples; every Burnout 1 Xbox sound effect has an even length"
                % len(blob))
        s16, s8 = format_steps(blob)
        if (s16 is not None and s8 is not None and s8 < BYTE_STEP_MAX
                and s8 < s16 / 2.0):
            raise ValueError(
                "these bytes are much smoother read one byte at a time "
                "(normalized step %.3f) than as 16-bit samples (%.3f), which "
                "is the signature of 8-bit data such as a bitmap, not 16-bit "
                "audio; Burnout Legends DS ships its fonts under .raw"
                % (s8, s16))
        silent = not any(blob)
        rate, source = rate_for(blob)
        return RawPcm(blob, rate, s16, s8, silent, source)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        if obj.rate_source == FROM_XBE:
            c.note("RATE_FROM_EXECUTABLE",
                   "the file declares no rate; %s"
                   % rate_sentence(obj.sample_rate, obj.rate_source),
                   claim=obj.rate_claim)
        else:
            c.note("RATE_NOT_DECLARED",
                   "the file declares no rate; %s"
                   % rate_sentence(obj.sample_rate, obj.rate_source),
                   claim=obj.rate_claim)
        c.warn(not obj.silent, "SILENT", "every sample is zero",
               claim="pcmraw.format")
        rep = c.done()
        rep.stats.update(frames=obj.frames, bytes_total=len(obj.data))
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        if obj.data:
            led.carry(0, len(obj.data), "pcmraw/samples",
                      reason=spans_mod.NOT_MODELLED, grade=provenance.SUP,
                      claim="pcmraw.format")
        return led.seal(reason=spans_mod.PADDING, owner="pcmraw/(trailing)")

    def outline(self, obj, ctx=None):
        fields = [
            ("codec", "signed 16-bit little-endian PCM, no header"),
            ("channels", "1 (the executable creates the buffer mono)"),
            ("sample rate", "%s (not in the file)"
             % rate_sentence(obj.sample_rate, obj.rate_source)),
            ("frames", "%d" % obj.frames),
            ("duration", preview.format_duration(obj.duration)),
            ("normalized step", "16-bit %s, 8-bit %s (measured; small means "
             "smooth)" % ("n/a" if obj.step16 is None else "%.3f" % obj.step16,
                          "n/a" if obj.step8 is None else "%.3f" % obj.step8)),
        ]
        root = OutlineNode(
            "Headerless PCM sound effect", kind=outline_mod.CONTAINER,
            offset=0, size=len(obj.data), grade=provenance.SUP,
            claim="pcmraw.format",
            detail="16-bit mono, %d Hz, %s"
                   % (obj.sample_rate, preview.format_duration(obj.duration)),
            fields=fields, obj=obj)
        root.add(OutlineNode("sample data", kind=outline_mod.AUDIO, offset=0,
                             size=len(obj.data),
                             grade=(provenance.SUP
                                    if obj.rate_source == FROM_XBE
                                    else provenance.INF),
                             claim=obj.rate_claim,
                             detail="%d frames" % obj.frames, obj=obj))
        return root

    def previews(self, obj, ctx=None):
        source = ((ctx.source if ctx else "") or "")
        stem = str(source).replace("\\", "/").rsplit("/", 1)[-1] or "sound"
        return {preview.AUDIO: [preview.AudioTrack(
            "%s — mono" % stem,
            waveform=(lambda: obj.waveform("%s — mono" % stem)),
            decodable=bool(obj.data),
            note="Signed 16-bit little-endian mono [decoded]. No rate in the "
                 "file: played at %s." % rate_sentence(obj.sample_rate,
                                                      obj.rate_source),
            columns=("PCM16", "%d Hz" % obj.sample_rate, 1,
                     "%.2f s" % obj.duration,
                     "%d" % len(obj.data), ""),
            size=len(obj.data), obj=obj)]}
