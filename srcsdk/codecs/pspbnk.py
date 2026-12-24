"""srcsdk.codecs.pspbnk — EA `BNKl` sound banks on PSP (`.hdt`, `.ldt`, `.sdt`).

2,522 corpus files, Burnout Legends (1,692 + 386 = 2,078 over the PSP
builds) and Burnout Dominator PSP (444): the whole of the PSP titles' sound
effects, vehicle engines and track ambience. **This is Electronic Arts'
bank format, not Criterion's** (`core.formats` already says so): the PSP
titles kept Criterion's file names and moved the samples onto EA's sound
tools, which is why the PSP `.hwd`/`.lwd` shrink to a table of ids
(`codecs.pspwave`).

THE LAYOUT, MEASURED OVER ALL 2,522
-----------------------------------
::

    +0x00  'BNKl'        2,522 of 2,522 ('l' = little-endian)
    +0x04  u16 version   5 on 2,522 of 2,522
    +0x06  u16 count     sounds in the bank
    +0x08  u32 header    where the sample data starts
    +0x0C  u32 data      sample bytes; header + data == file size, 2,522/2,522
    +0x10  u32 0         2,522 of 2,522
    +0x14  count x u32   each a byte offset FROM ITS OWN POSITION to a
                         sound's 'PT' header

and a sound's header is EA's `PT` patch list: `'P' 'T'`, a u16 platform
(**0x000A on all 25,654 sounds**, EA's PSP code), then tags until `0xFF`.
`0xFD` opens a section and carries no value; every other tag is followed by
a one-byte length and that many big-endian bytes. The tags the corpus
carries, with the counts over the 25,654 sounds [observed]::

    0x85  sample count               25,654
    0xA0  codec (5)                  25,654   5 on every sound
    0x8C  flags (0x200)              25,654   0x200 on every sound
    0x8A  (0)                        25,654   zero on every sound
    0x88  channel 1 data offset      25,654   absolute, into this file
    0x84  sample rate                11,947
    0x86  loop start sample          12,723
    0x87  loop end sample            12,723
    0x82  channels (2)                  146
    0x89  channel 2 data offset         146
    0x9C, 0x9D  (per-channel; kept)     146

The tag meanings are the published EA SCHl/BNK header's (vgmstream's
`ea_schl.c` reads the same list) [external]; what makes them facts here is
that the file checks them: codec 5 is PS-ADPCM and every channel range
decodes as legal Sony ADPCM blocks, each range of `ceil(n / 28)` blocks
ends inside the file, and a stereo sound's second channel starts where its
first ends (counts in `tests/test_pspbnk`). The `0x85` count is a whole
number of 28-sample blocks on **25,654 of 25,654** sounds [observed], so no
corpus sound ends inside a block; the reader still rounds up, for a bank
that does.

The sample encoding is Sony's 4-bit ADPCM — the PS2's SPU2 format, which
the PSP shares — read by `rwaudio.decode_vag`, one 16-byte block to 28
samples. A stereo sound is two mono ranges, not an interleave.

THE SAMPLE RATE
---------------
**Stated by 11,947 sounds** (tag 0x84): 20,667 to 22,085 Hz, and never
22,050 — not once in 11,947 [observed]. Every one of them also carries a
loop (0x86/0x87), which is what an encoder that nudges the rate to land a
loop on a block boundary would produce.

**Not stated by the other 13,707.** They play at **22,050 Hz**, graded
inferred, on two witnesses: (1) the tag's value distribution is centered on
22,050 and excludes it exactly, which is the signature of a field written
only when it differs from a default of 22,050; (2) every PSP wave directory
paired with these banks (`.swd`, `.hwd`, `.lwd`, `.hwm`, `.swm`;
`codecs.pspwave`) declares 22,050.0 for every record it lists, 25,826 of the
25,828 records (the other two say 0.0). The outline says which sounds state
their rate and which do not.

WHAT IS NOT CLAIMED
-------------------
Read-only: no `build()`. The loop points are shown, not applied: a preview
plays the sound once. Which of a stereo pair is the left speaker is the tag
order (0x88 then 0x89) and is otherwise unmeasured. `0x8A`, `0x8C`,
`0x9C`/`0x9D` are carried, not interpreted.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..model.audio import Waveform
from ..validate.framework import Checker
from . import rwaudio, soundpair
from ..core.counts import counted

MAGIC = b"BNKl"
VERSION = 5
TABLE = 0x14
PLATFORM_PSP = 0x0A
CODEC_PSADPCM = 5
#: The rate a sound plays at when its header states none (module header).
DEFAULT_RATE = 22050
BLOCK = rwaudio.VAG_BLOCK
SAMPLES_PER_BLOCK = rwaudio.VAG_SAMPLES

TAG_CHANNELS = 0x82
TAG_RATE = 0x84
TAG_SAMPLES = 0x85
TAG_LOOP_START = 0x86
TAG_LOOP_END = 0x87
TAG_OFFSET = (0x88, 0x89, 0x94, 0x95, 0x96, 0x97)
TAG_CODEC = 0xA0
#: Tags that open a section or pad, and carry no value.
VALUELESS = (0xFC, 0xFD, 0xFE)
TAG_END = 0xFF
TAG_NAMES = {
    0x82: "channels", 0x84: "sample rate", 0x85: "sample count",
    0x86: "loop start", 0x87: "loop end", 0x88: "channel 1 offset",
    0x89: "channel 2 offset", 0x8A: "(0x8A, carried)",
    0x8C: "flags (carried)", 0x9C: "(0x9C, carried)",
    0x9D: "(0x9D, carried)", 0xA0: "codec",
}

CLAIMS = (
    provenance.Claim(
        "pspbnk.layout",
        "A PSP .hdt/.ldt/.sdt is EA's BNKl v5: magic, u16 version 5, u16 "
        "count, u32 header size, u32 data size, u32 0, then count u32 "
        "offsets each relative to its own position, each to a 'PT' header.",
        provenance.SUP, ("Burnout Legends PSP", "Burnout Dominator PSP"),
        "2,522 of 2,522 corpus files: magic, version 5, header + data == "
        "file size; 25,654 of 25,654 table entries land on 'PT'.",
        "python -m unittest srcsdk.tests.test_pspbnk",
        witnesses=(provenance.BURNOUT, provenance.COMMUNITY)),
    provenance.Claim(
        "pspbnk.tags",
        "A 'PT' header is a list of tags, each a byte, a length byte and "
        "that many big-endian bytes, ended by 0xFF; 0x85 is the sample "
        "count, 0xA0 the codec, 0x88/0x89 the channels' absolute data "
        "offsets, 0x82 the channel count, 0x84 the rate, 0x86/0x87 a loop.",
        provenance.SUP, ("Burnout Legends PSP", "Burnout Dominator PSP"),
        "Every header ends on 0xFF inside the file; ceil(0x85 / 28) blocks "
        "from each offset end inside the file and decode as legal Sony "
        "ADPCM; a stereo sound's two ranges are equally long. Tag names as "
        "in the public EA SCHl/BNK reader (vgmstream ea_schl.c).",
        "python -m unittest srcsdk.tests.test_pspbnk",
        witnesses=(provenance.BURNOUT, provenance.COMMUNITY)),
    provenance.Claim(
        "pspbnk.adpcm",
        "Codec 5 is Sony 4-bit ADPCM in 16-byte blocks, 28 samples each.",
        provenance.SUP, ("Burnout Legends PSP", "Burnout Dominator PSP"),
        "Codec 5 on 25,654 of 25,654 sounds; every block of every channel "
        "range has a legal predictor, shift and flag (test_pspbnk).",
        "python -m unittest srcsdk.tests.test_pspbnk",
        witnesses=(provenance.BURNOUT, provenance.COMMUNITY)),
    provenance.Claim(
        "pspbnk.rate",
        "A sound with no 0x84 tag plays at 22,050 Hz.",
        provenance.INF, ("Burnout Legends PSP", "Burnout Dominator PSP"),
        "11,947 stated rates span 20,667-22,085 Hz and none is 22,050; "
        "every paired PSP wave directory declares 22,050.0 per record "
        "(codecs.pspwave). Not a twin recording.",
        "python -m unittest srcsdk.tests.test_pspbnk",
        witnesses=(provenance.BURNOUT, provenance.INFERENCE)),
)


class BnkError(ValueError):
    """The bytes are not a BNKl bank this module reads. Says where."""


class BnkSound(object):
    """One sound: its header's tags, and where each channel's blocks are."""

    __slots__ = ("index", "entry_offset", "header_offset", "header_end",
                 "platform", "tags", "samples", "channels", "rate",
                 "rate_stated", "loop", "offsets", "codec")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))

    @property
    def channel_size(self):
        """Bytes of one channel: whole blocks covering `samples`."""
        return -(-(self.samples or 0) // SAMPLES_PER_BLOCK) * BLOCK

    @property
    def duration(self):
        return (self.samples or 0) / float(self.rate or 1)

    def ranges(self):
        return [(off, self.channel_size) for off in self.offsets]

    def __repr__(self):
        return "BnkSound(%d, %d ch, %d Hz, %d samples)" % (
            self.index, self.channels, self.rate, self.samples)


class Bank(object):
    __slots__ = ("blob", "version", "count", "header_size", "data_size",
                 "reserved", "sounds")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))

    def channel_bytes(self, sound, channel):
        off = sound.offsets[channel]
        return self.blob[off:off + sound.channel_size]

    def decode(self, sound, label=""):
        """The sound as a `Waveform`, both channels interleaved, cut to the
        stated sample count (the last block's padding is not a sample)."""
        chans = [rwaudio.decode_vag(self.channel_bytes(sound, c)).samples
                 [:sound.samples] for c in range(sound.channels)]
        if len(chans) == 1:
            samples = chans[0]
        else:
            n = min(len(c) for c in chans)
            samples = [0] * (n * len(chans))
            for c, data in enumerate(chans):
                samples[c::len(chans)] = data[:n]
        wave = Waveform(label or "sound %d" % sound.index, samples,
                        sound.rate, sound.channels)
        if sound.loop is not None and sound.loop[1]:
            # The bank names the last sample of the loop, not the one after.
            wave.loop = (sound.loop[0] or 0, sound.loop[1] + 1)
        return wave


def _tags(blob, at, limit):
    """`(tags, end)`: {tag: [values]} from the PT body at `at`."""
    tags = {}
    while True:
        if at >= limit:
            raise BnkError("the header at +0x%X runs past +0x%X without its "
                           "0xFF end tag" % (at, limit))
        tag = blob[at]
        at += 1
        if tag == TAG_END:
            return tags, at
        if tag in VALUELESS:
            continue
        size = blob[at]
        at += 1
        if size > 8 or at + size > limit:
            raise BnkError("tag 0x%02X at +0x%X declares %d value bytes, "
                           "which do not fit" % (tag, at - 2, size))
        tags.setdefault(tag, []).append(
            int.from_bytes(blob[at:at + size], "big"))
        at += size


def read(blob):
    """`Bank` from the bytes, or `BnkError` with a sentence. Reads only."""
    blob = bytes(blob or b"")
    if len(blob) < TABLE:
        raise BnkError("a BNKl header is %d bytes and this file is %d"
                       % (TABLE, len(blob)))
    if blob[:4] != MAGIC:
        if blob[:4] == b"BNKb":
            raise BnkError("this is a big-endian EA bank ('BNKb'); only the "
                           "little-endian PSP layout ('BNKl') is read")
        raise BnkError("the file opens with %r, not 'BNKl'"
                       % blob[:4].decode("latin-1"))
    version, count = struct.unpack_from("<HH", blob, 4)
    header, data, reserved = struct.unpack_from("<III", blob, 8)
    if version != VERSION:
        raise BnkError("BNKl version %d; every corpus bank is version %d and "
                       "no other layout is modeled" % (version, VERSION))
    if not TABLE + 4 * count <= header <= len(blob):
        raise BnkError("the header claims %d bytes and %d sounds in a file "
                       "of %d" % (header, count, len(blob)))
    sounds = []
    for i in range(count):
        entry = TABLE + 4 * i
        rel = struct.unpack_from("<I", blob, entry)[0]
        at = entry + rel
        if rel == 0 or at + 4 > header:
            raise BnkError("sound %d's header offset (+0x%X from +0x%X) is "
                           "outside the %d-byte header" % (i, rel, entry,
                                                           header))
        if blob[at:at + 2] != b"PT":
            raise BnkError("sound %d's header at +0x%X does not open with "
                           "'PT'" % (i, at))
        platform = struct.unpack_from("<H", blob, at + 2)[0]
        tags, end = _tags(blob, at + 4, header)
        first = lambda t, d=None: tags.get(t, [d])[0]
        samples = first(TAG_SAMPLES)
        if not samples:
            raise BnkError("sound %d states no sample count (tag 0x85)" % i)
        channels = first(TAG_CHANNELS, 1)
        codec = first(TAG_CODEC)
        offsets = [first(t) for t in TAG_OFFSET[:channels]]
        if channels < 1 or None in offsets:
            raise BnkError("sound %d declares %s and %s"
                           % (i, counted(channels, "channel"),
                              counted(len([o for o in offsets if o]),
                                      "data offset")))
        rate = first(TAG_RATE)
        sound = BnkSound(
            index=i, entry_offset=entry, header_offset=at, header_end=end,
            platform=platform, tags=tags, samples=samples, channels=channels,
            rate=rate or DEFAULT_RATE, rate_stated=rate is not None,
            loop=((first(TAG_LOOP_START), first(TAG_LOOP_END))
                  if TAG_LOOP_END in tags else None),
            offsets=offsets, codec=codec)
        for c, off in enumerate(offsets):
            if not (header <= off and off + sound.channel_size <= len(blob)):
                raise BnkError(
                    "sound %d channel %d: %d samples need %d bytes from "
                    "+0x%X, past the end of the file (%d bytes)"
                    % (i, c + 1, samples, sound.channel_size, off, len(blob)))
        sounds.append(sound)
    return Bank(blob=blob, version=version, count=count, header_size=header,
                data_size=data, reserved=reserved, sounds=sounds)


def legal_blocks(data):
    """Index of the first block whose header is not Sony ADPCM, or -1."""
    for k in range(0, len(data) // BLOCK):
        head, flag = data[k * BLOCK], data[k * BLOCK + 1]
        if (head >> 4) > 4 or (head & 0x0F) > 12 or flag > 7:
            return k
    return -1


@register
class PspBnkCodec(Codec):
    name = "pspbnk"
    ext = (".hdt", ".ldt", ".sdt")
    platform = "psp"
    title = "EA BNKl sound bank (PSP)"
    magic = MAGIC
    claims = CLAIMS
    needs_whole_file = True

    def parse(self, blob, ctx=None):
        return read(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.count > 0, "BANK_EMPTY", "this bank declares no sounds",
                claim="pspbnk.layout")
        c.warn(obj.header_size + obj.data_size == len(obj.blob),
               "SIZE_FIELDS",
               "header (%d) + data (%d) is not the file size (%d)"
               % (obj.header_size, obj.data_size, len(obj.blob)),
               claim="pspbnk.layout")
        unstated = 0
        for s in obj.sounds:
            where = "sound %d" % s.index
            c.error(s.codec == CODEC_PSADPCM, "CODEC",
                    "%s is codec %s; only 5 (Sony ADPCM) is decoded"
                    % (where, s.codec), claim="pspbnk.adpcm", where=where)
            c.warn(s.platform == PLATFORM_PSP, "PLATFORM",
                   "%s names EA platform 0x%X, not the PSP's 0x0A"
                   % (where, s.platform), claim="pspbnk.tags", where=where)
            for ch in range(s.channels):
                bad = legal_blocks(obj.channel_bytes(s, ch))
                c.error(bad < 0, "NOT_ADPCM",
                        "%s channel %d: block %d is not a legal Sony ADPCM "
                        "block" % (where, ch + 1, bad), claim="pspbnk.adpcm",
                        where=where)
            if s.loop is not None:
                c.warn(0 <= (s.loop[0] or 0) <= (s.loop[1] or 0) <= s.samples,
                       "LOOP_RANGE", "%s loops %s-%s of %d samples"
                       % (where, s.loop[0], s.loop[1], s.samples),
                       claim="pspbnk.tags", where=where)
            unstated += not s.rate_stated
        if unstated:
            c.note("RATE_NOT_STATED",
                   "%d of %d sounds state no rate and play at %d Hz "
                   "[inferred]" % (unstated, obj.count, DEFAULT_RATE),
                   claim="pspbnk.rate")
        c.count("sounds", obj.count)
        rep = c.done()
        rep.stats.update(sounds=obj.count, rate_unstated=unstated,
                         stereo=sum(1 for s in obj.sounds if s.channels > 1))
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, TABLE, "pspbnk/header", grade=provenance.SUP,
                claim="pspbnk.layout")
        if obj.count:
            led.own(TABLE, 4 * obj.count, "pspbnk/offset table",
                    grade=provenance.SUP, claim="pspbnk.layout")
        seen = set()
        for s in obj.sounds:
            led.own(s.header_offset, s.header_end - s.header_offset,
                    "pspbnk/sound %d header" % s.index, grade=provenance.SUP,
                    claim="pspbnk.tags")
            for c, (off, size) in enumerate(s.ranges()):
                if (off, size) in seen or not size:
                    continue
                seen.add((off, size))
                led.own(off, size, "pspbnk/sound %d channel %d"
                        % (s.index, c + 1), grade=provenance.SUP,
                        claim="pspbnk.adpcm")
        return led.seal(reason=spans_mod.PADDING, owner="pspbnk/(padding)")

    def outline(self, obj, ctx=None):
        stated = sum(1 for s in obj.sounds if s.rate_stated)
        root = OutlineNode(
            "EA BNKl bank (%d sounds)" % obj.count,
            kind=outline_mod.CONTAINER, offset=0, size=len(obj.blob),
            grade=provenance.SUP, claim="pspbnk.layout",
            detail="version %d, %d header bytes, %d sample bytes"
                   % (obj.version, obj.header_size, obj.data_size),
            fields=[("magic", "BNKl (little-endian)"),
                    ("version", str(obj.version)),
                    ("sounds", str(obj.count)),
                    ("header size", "%d bytes" % obj.header_size),
                    ("data size", "%d bytes" % obj.data_size),
                    ("rates", "%d stated, %d not stated (played at %d Hz, "
                              "inferred)" % (stated, obj.count - stated,
                                             DEFAULT_RATE))],
            obj=obj)
        for s in obj.sounds:
            fields = [(TAG_NAMES.get(t, "tag 0x%02X" % t),
                       ", ".join(("0x%X" % v) if t in TAG_OFFSET else str(v)
                                 for v in vals))
                      for t, vals in sorted(s.tags.items())]
            fields.append(("rate", "%d Hz (%s)" % (
                s.rate, "stated" if s.rate_stated
                else "not stated; 22,050 inferred")))
            node = OutlineNode(
                "sound %d" % s.index, kind=outline_mod.AUDIO,
                offset=s.header_offset,
                size=s.header_end - s.header_offset,
                grade=provenance.SUP if s.rate_stated else provenance.INF,
                claim="pspbnk.tags" if s.rate_stated else "pspbnk.rate",
                detail="%d ch, %d Hz, %s%s" % (
                    s.channels, s.rate, preview.format_duration(s.duration),
                    ", looped" if s.loop else ""),
                fields=fields, obj=s)
            for c, (off, size) in enumerate(s.ranges()):
                node.add(OutlineNode(
                    "channel %d samples" % (c + 1), kind=outline_mod.LEAF,
                    offset=off, size=size, grade=provenance.SUP,
                    claim="pspbnk.adpcm",
                    detail="%d ADPCM blocks" % (size // BLOCK)))
            root.add(node)
        return root

    def previews(self, obj, ctx=None):
        # The bank has no names. The directory beside it, which the PSP kept
        # from the console games, has one per sound (codecs.pspwave).
        from . import pspwave
        source = ctx.source if ctx else ""
        stem = soundpair.stem_of(source, "bank")
        path, directory = pspwave.beside(source)
        names = pspwave.names(directory) if directory is not None else []
        out = []
        for s in obj.sounds:
            label = "%s / sound %d" % (stem, s.index)
            name = names[s.index][0] if s.index < len(names) else ""
            named_by = ("%s beside it names it %s." % (
                soundpair.shown(path, source),
                directory.records[s.index].name.upper())) if name else ""
            note = ("Sony 4-bit ADPCM from an EA BNKl bank. Rate %s." % (
                "stated by the sound's header" if s.rate_stated else
                "not stated; played at 22,050 Hz, the value every paired "
                "PSP wave directory declares [inferred]"))
            if s.channels == 2:
                note += (" Stereo: channel order is the header's; which is "
                         "the left speaker is unmeasured.")
            if s.loop:
                note += " Loops %d-%d; the preview plays once." % s.loop
            out.append(preview.AudioTrack(
                label,
                waveform=(lambda snd=s, lab=label: obj.decode(snd, lab)),
                decodable=s.codec == CODEC_PSADPCM, note=note, name=name,
                named_by=named_by,
                columns=("PS-ADPCM", "%d Hz" % s.rate, s.channels,
                         "%.2f s" % s.duration,
                         "%d" % (s.channel_size * s.channels),
                         "looped" if s.loop else ""),
                offset=s.offsets[0], size=s.channel_size * s.channels,
                obj=s))
        out = preview.with_stereo(out, [t.name for t in out])
        return {preview.AUDIO: out} if out else {}
