"""srcsdk.codecs.b1sfxbank — Burnout 1 sound-effect banks (`.gcb` GameCube, `.iop` PS2).

**Both extensions are sound banks, and the catalog had neither.** `core.formats`
calls `.gcb` a "GameCube asset bundle … a table of NUL-terminated asset
names" and `.iop` an "IOP asset manifest"; the names table is real, and it
is the bank's table of contents. Every one of the 102 `.gcb` (three
GameCube builds, `audio/sfx/` and `playcars/<car>/`) and the 272 Burnout 1
PS2 `.iop` (same folders) is one bank of named waves [observed]:

    +0      the bank's name, NUL, then 0x0A 0x00, padded to 16 (0xCC on
            GameCube, 0x00 on PS2)
    +16     u32 LE count
    +20     count x 64-byte entries: a 16-byte wave name, then twelve u32 LE
            (carried; +16 is 0xFFFFFFFF on all 1,035 GameCube entries, +20
            is 60 or 0, +24 looks like a 14-bit volume)
    then, per entry in the same order, a 48-byte wave header and its data

The wave header is Sony's VAGp layout — big-endian magic, version, a
reserved word, data size, sample rate, 12 reserved bytes, a 16-byte name:

* **PS2 `.iop`**: a real `VAGp` header, version 0x20 on all 2,931 waves, and
  Sony 4-bit ADPCM after it (`rwaudio.decode_vag`).
* **GameCube `.gcb`**: the same 48 bytes with the magic and version zeroed,
  and **big-endian 16-bit PCM** after it.

Measured over every file: the walk header → entries → (header, data) x
count ends exactly at the end of the file on 102 of 102 `.gcb` and 272 of
272 `.iop`; every wave header's name equals its entry's (1,035 of 1,035 on
GameCube); every data size is even (GameCube) or whole 16-byte blocks (PS2)
[observed].

THE SAMPLES AND THE RATE
------------------------
**The rate is stated per wave** (11,025 to 61,106 Hz). Two witnesses that
the field is the playback rate and the GameCube data is big-endian PCM:

* the Burnout 1 Xbox build ships the same sounds as headerless `.raw`
  (`codecs.pcmraw`), and **345 of 345** NTSC-U GameCube waves have an Xbox
  `.raw` of the same name, the same sample count, and r = 1.000 at lag 0
  against it; read little-endian instead, every one of the 345 is rougher
  than read big-endian [decoded];
* the Xbox `vag2bank.csv` beside `2pn/` and `AIN/` gives `freq.` 22050 for
  every wave it names, and the `.gcb` states 22,050 for every wave of those
  two banks [observed].

**Superseded 2026-10-24.** This paragraph read: *"So the GameCube rates
are also the rates of the Xbox `.raw` twins, which `codecs.pcmraw` plays at
22,050 Hz with the rate unmeasured for most of them: on that build 45 of
the 345 twins state 11,025 Hz and 35 state 44,100 (an open question for
that codec, not changed here)."* The first clause was wrong: the Xbox
executable states its own rate per wave (`codecs.pcmraw`, THE RATE), and it
differs from this header for 57 of the 345 names although the samples are
the same. Each platform's rate is read from its own platform; neither is
merged into the other (`test_pcmraw.GameCubeTwins`).

Read-only: no `build()`. Mono: no field states a channel count and nothing
suggests one; stereo is unmeasured.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from . import rwaudio, soundpair

HEAD = 16
ENTRY = 64
WAVE_HEADER = 48
VAGP = b"VAGp"
GC, PS2 = "gc", "ps2"
BLOCK = rwaudio.VAG_BLOCK

CLAIMS = (
    provenance.Claim(
        "b1sfxbank.layout",
        "A Burnout 1 .gcb/.iop is a named bank: name, count, 64-byte "
        "entries, then per entry a 48-byte VAGp-shaped header (magic and "
        "version zeroed on GameCube) and the wave's data.",
        provenance.OBS, ("Burnout 1 GameCube", "Burnout 1 PS2"),
        "The walk ends exactly at EOF on 102 of 102 .gcb and 272 of 272 "
        ".iop; every header names its entry's wave.",
        "python -m unittest srcsdk.tests.test_b1sfxbank",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "b1sfxbank.pcm",
        "GameCube .gcb waves are big-endian 16-bit PCM at the rate the "
        "header states.",
        provenance.SUP, ("Burnout 1 GameCube",),
        "345 of 345 NTSC-U waves match the Xbox .raw of the same name: "
        "same sample count, r = 1.000 at lag 0; big-endian is smoother than "
        "little-endian on all 345; the stated 22,050 Hz agrees with the "
        "Xbox vag2bank.csv on every wave of 2pn and AIN.",
        "python -m unittest srcsdk.tests.test_b1sfxbank",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "b1sfxbank.vag",
        "PS2 .iop waves are Sony 4-bit ADPCM behind a VAGp header (version "
        "0x20) that states the rate.",
        provenance.OBS, ("Burnout 1 PS2",),
        "2,931 of 2,931 headers are VAGp version 0x20 with whole-block "
        "data; every block legal.",
        "python -m unittest srcsdk.tests.test_b1sfxbank",
        witnesses=(provenance.BURNOUT, provenance.OFFICIAL)),
)


class SfxBankError(ValueError):
    """Not a Burnout 1 sound bank. Says which property failed."""


class SfxWave(object):
    __slots__ = ("index", "name", "entry_offset", "entry_fields",
                 "header_offset", "data_offset", "size", "rate", "version")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))


class SfxBank(object):
    __slots__ = ("blob", "flavor", "name", "waves")

    def __init__(self, blob, flavor, name, waves):
        self.blob, self.flavor, self.name, self.waves = (blob, flavor, name,
                                                          waves)

    @property
    def codec_name(self):
        return "16-bit BE PCM" if self.flavor == GC else "Sony ADPCM"

    def frames(self, wave):
        if self.flavor == GC:
            return wave.size // 2
        return wave.size // BLOCK * rwaudio.VAG_SAMPLES

    def decode(self, wave, label=""):
        data = self.blob[wave.data_offset:wave.data_offset + wave.size]
        if self.flavor == GC:
            return rwaudio.decode_pcm16(data, label or wave.name, wave.rate,
                                        1, ">")
        return rwaudio.decode_vag(data, label or wave.name, wave.rate, 1)


def _cname(raw):
    return raw.split(b"\0", 1)[0].decode("latin-1")


def read(blob, flavor):
    """`SfxBank`, or `SfxBankError`. `flavor` is GC or PS2."""
    blob = bytes(blob or b"")
    if len(blob) < HEAD + 4:
        raise SfxBankError("%d bytes is shorter than the bank head"
                           % len(blob))
    nul = blob.find(b"\0", 0, HEAD)
    if nul <= 0 or blob[nul + 1:nul + 3] != b"\x0a\x00":
        raise SfxBankError("the head is not a NUL-terminated name followed "
                           "by 0x0A 0x00 (it reads %r)" % blob[:HEAD])
    count = struct.unpack_from("<I", blob, HEAD)[0]
    table = HEAD + 4
    if count == 0 or table + ENTRY * count > len(blob):
        raise SfxBankError("the bank states %d waves, which do not fit a "
                           "%d-byte file" % (count, len(blob)))
    waves, at = [], table + ENTRY * count
    for i in range(count):
        e = table + ENTRY * i
        name = _cname(blob[e:e + 16])
        if at + WAVE_HEADER > len(blob):
            raise SfxBankError("wave %d (%s): its header at +0x%X runs past "
                               "the end of the file" % (i, name, at))
        magic, version, _resv, size, rate = struct.unpack_from(">4sIIII",
                                                               blob, at)
        head_name = _cname(blob[at + 32:at + 48])
        if flavor == PS2 and magic != VAGP:
            raise SfxBankError("wave %d (%s): no VAGp header at +0x%X"
                               % (i, name, at))
        if flavor == GC and (magic, version) != (bytes(4), 0):
            raise SfxBankError("wave %d (%s): the header at +0x%X is not the "
                               "zeroed VAGp shape the GameCube banks use"
                               % (i, name, at))
        if head_name != name:
            raise SfxBankError("wave %d: the table names %r and its header "
                               "%r" % (i, name, head_name))
        if not rate:
            raise SfxBankError("wave %d (%s) states a rate of 0 Hz"
                               % (i, name))
        data = at + WAVE_HEADER
        if data + size > len(blob):
            raise SfxBankError("wave %d (%s) states %d bytes from +0x%X, past "
                               "the end of the file" % (i, name, size, data))
        if (flavor == GC and size % 2) or (flavor == PS2 and size % BLOCK):
            raise SfxBankError("wave %d (%s) is %d bytes, not whole %s"
                               % (i, name, size, "samples" if flavor == GC
                                  else "ADPCM blocks"))
        waves.append(SfxWave(
            index=i, name=name, entry_offset=e,
            entry_fields=struct.unpack_from("<12I", blob, e + 16),
            header_offset=at, data_offset=data, size=size, rate=rate,
            version=version))
        at = data + size
    if at != len(blob):
        raise SfxBankError("the last wave ends at +0x%X and the file at "
                           "+0x%X" % (at, len(blob)))
    return SfxBank(blob, flavor, _cname(blob[:nul + 1]), waves)


def legal(data):
    for k in range(len(data) // BLOCK):
        head, flag = data[k * BLOCK], data[k * BLOCK + 1]
        if (head >> 4) > 4 or (head & 0x0F) > 12 or flag > 7:
            return k
    return -1


class _SfxBankCodec(Codec):
    flavor = GC
    claims = CLAIMS
    needs_whole_file = True

    def sniff(self, blob):
        """The walk ending exactly at the end of the file is a property no
        other layout satisfies by accident."""
        try:
            return bool(read(blob, self.flavor).waves)
        except (SfxBankError, struct.error):
            return False

    def parse(self, blob, ctx=None):
        return read(blob, self.flavor)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        if obj.flavor == PS2:
            for w in obj.waves:
                bad = legal(obj.blob[w.data_offset:w.data_offset + w.size])
                c.error(bad < 0, "NOT_ADPCM", "%s: block %d is not legal "
                        "Sony ADPCM" % (w.name, bad), claim="b1sfxbank.vag",
                        where=w.name)
                c.warn(w.version == 0x20, "VAGP_VERSION",
                       "%s: VAGp version 0x%X; the corpus has 0x20"
                       % (w.name, w.version), claim="b1sfxbank.vag",
                       where=w.name)
        c.count("waves", len(obj.waves))
        rep = c.done()
        rep.stats.update(waves=len(obj.waves))
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, HEAD + 4, "b1sfxbank/head", grade=provenance.OBS,
                claim="b1sfxbank.layout")
        claim = "b1sfxbank.pcm" if obj.flavor == GC else "b1sfxbank.vag"
        for w in obj.waves:
            led.own(w.entry_offset, ENTRY, "b1sfxbank/entry %s" % w.name,
                    grade=provenance.OBS, claim="b1sfxbank.layout")
            led.own(w.header_offset, WAVE_HEADER,
                    "b1sfxbank/header %s" % w.name, grade=provenance.OBS,
                    claim="b1sfxbank.layout")
            if w.size:
                led.own(w.data_offset, w.size, "b1sfxbank/data %s" % w.name,
                        grade=provenance.SUP, claim=claim)
        return led.seal(reason=spans_mod.PADDING, owner="b1sfxbank/(pad)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Burnout 1 sound bank '%s' (%d waves)" % (obj.name,
                                                      len(obj.waves)),
            kind=outline_mod.CONTAINER, offset=0, size=len(obj.blob),
            grade=provenance.OBS, claim="b1sfxbank.layout",
            detail=obj.codec_name,
            fields=[("bank", obj.name), ("waves", str(len(obj.waves))),
                    ("samples", obj.codec_name),
                    ("rates", ", ".join(sorted(set(
                        "%d Hz" % w.rate for w in obj.waves))))],
            obj=obj)
        for w in obj.waves:
            frames = obj.frames(w)
            root.add(OutlineNode(
                w.name, kind=outline_mod.AUDIO, offset=w.header_offset,
                size=WAVE_HEADER + w.size, grade=provenance.OBS,
                claim="b1sfxbank.layout",
                detail="%d Hz, %d bytes, %s" % (
                    w.rate, w.size,
                    preview.format_duration(frames / float(w.rate))),
                fields=[("entry fields (carried)",
                         " ".join("%X" % v for v in w.entry_fields))],
                obj=w))
        return root

    def previews(self, obj, ctx=None):
        stem = soundpair.stem_of(ctx.source if ctx else "", obj.name)
        note = ("Big-endian 16-bit PCM; the same samples as the Burnout 1 "
                "Xbox .raw of this name. Rate stated by the wave's header."
                if obj.flavor == GC else
                "Sony 4-bit ADPCM behind a VAGp header that states the rate.")
        out = []
        for w in obj.waves:
            label = "%s / %s" % (stem, w.name)
            frames = obj.frames(w)
            out.append(preview.AudioTrack(
                label, waveform=(lambda wv=w, lab=label: obj.decode(wv, lab)),
                decodable=bool(w.size), note=note,
                columns=("PCM16 BE" if obj.flavor == GC else "VAG",
                         "%d Hz" % w.rate, 1,
                         "%.2f s" % (frames / float(w.rate)), "%d" % w.size,
                         ""),
                offset=w.data_offset, size=w.size, obj=w))
        out = preview.name_tracks(out, [w.name for w in obj.waves])
        return {preview.AUDIO: out} if out else {}


@register
class GcSfxBankCodec(_SfxBankCodec):
    name = "b1sfxbank-gc"
    ext = (".gcb",)
    platform = "gc"
    title = "Burnout 1 sound bank (GameCube)"
    flavor = GC


@register
class Ps2SfxBankCodec(_SfxBankCodec):
    name = "b1sfxbank-ps2"
    ext = (".iop",)
    platform = "ps2"
    title = "Burnout 1 sound bank (PS2)"
    flavor = PS2
