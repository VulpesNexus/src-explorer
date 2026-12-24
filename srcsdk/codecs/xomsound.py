"""srcsdk.codecs.xomsound — the Lemmings sound bank on the Burnout Legends PSP demo (`.sbk` + `.sbr`).

Four files on the Burnout Legends PAL PSP demo (2005-07-08), in the
Lemmings demo it carries (`LEMMINGS/Data/PSP/Audio/`): `SFX.sbk`/`SFX.sbr`
and `SFX_GameShare1.sbk`/`SFX_GameShare1.sbr`. Not Criterion's and not a
Burnout format: the `.sbk` is a `MOIK` object file (`MOIK` is `KIOM`
reversed, the XOM container of Team17's tools), and the `.sbr` is the raw
sample data it indexes. `core.formatregistry` filed the `.sbk` as a
SoundFont bank (that row is about Deep Fighter's DirectX `.sbk`, a different
file under the same extension) and the `.sbr` as unidentified.

THE `.sbk`, MEASURED ON BOTH
----------------------------
::

    +0x00   'MOIK', u32 BE 2
    +0x18   u32 type count (4), u32 object count (68)
    +0x40   4 x 64-byte TYPE records: 'TYPE', u32 0, u32 objects of the
            type, u32 0, a 16-byte GUID, a 32-byte name --
            SoundBankHeader 1, SoundBankContainer 1, SoundHeader 66,
            XContainer 0
    then    'GUID' (16 bytes), 'SCHM' (16 bytes), 'STRS': u32 string
            count, u32 string bytes, the offsets, the NUL-terminated strings
    then    one 'CTNR' object per counted object, in TYPE order

A SoundHeader object is 24 bytes after its tag: 3 bytes (carried), an f32
**sample rate**, a u32 0, the sound's **size** and **offset** in the
`.sbr`, a u32 0, and one byte naming the sound in the string table
(`BOING_A`, `CHINK`, `DIE1` …) [observed: 66 of 66 in both banks; each
size and offset lands inside the paired `.sbr`; every sound with samples
states 22,050.0]. `SFX_GameShare1` lists the same 66 names but gives 35 of
them **no samples** (size 0, rate 1.0): the shared-play demo carries a
subset. Those are listed and say so; the other 97 sounds of the two banks
play.

THE `.sbr`
----------
Headerless Sony 4-bit ADPCM at the offsets the `.sbk` states, each sound
opening on a zero block; 85 of the 97 end on a block flagged 3 (end) and
the other 12 run to their stated size on flag 2 (a loop body), and the
`0x5F` fill some of them leave between them lies outside every stated
range [observed]. A sound plays through its end flag, or to its size.
Decoded
by `rwaudio.decode_vag` at the rate the `.sbk` states. `codecs.vag`
refuses to claim this file on content alone, which is right: without the
`.sbk` neither the cuts nor the rate are known, so an `.sbr` opened alone
lists its blocks and plays nothing, and says why.

Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from . import rwaudio, soundpair
from ..core.counts import counted

MAGIC = b"MOIK"
TYPE_RECORD = 64
TYPE_TABLE = 0x40
SOUND_TYPE = "SoundHeader"
SOUND_RECORD = 24
BLOCK = rwaudio.VAG_BLOCK

CLAIMS = (
    provenance.Claim(
        "xomsound.sbk",
        "A Lemmings .sbk is a MOIK object file whose SoundHeader objects "
        "state each sound's rate (f32), size and offset in the paired .sbr, "
        "and its name as a string-table index.",
        provenance.OBS, ("Burnout Legends PSP demo",),
        "Both corpus banks: 66 SoundHeader objects each, every range inside "
        "the paired .sbr, every sound with samples at 22,050.0 (35 empty "
        "ones state size 0 and 1.0), every name a string.",
        "python -m unittest srcsdk.tests.test_xomsound",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "xomsound.sbr",
        "A Lemmings .sbr is headerless Sony 4-bit ADPCM cut by its .sbk.",
        provenance.OBS, ("Burnout Legends PSP demo",),
        "Every block of every sound with samples is legal Sony ADPCM "
        "through its end flag; every one opens on a zero block.",
        "python -m unittest srcsdk.tests.test_xomsound",
        witnesses=(provenance.BURNOUT,)),
)


class XomError(ValueError):
    """Not the MOIK sound bank this module reads. Says where."""


class XomSound(object):
    __slots__ = ("index", "name", "record_offset", "rate", "size", "offset",
                 "fields")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))


class XomBank(object):
    __slots__ = ("blob", "types", "strings", "objects", "sounds")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))


class SampleData(object):
    """A `.sbr`, and the bank that cuts it when one was found."""

    __slots__ = ("blob", "bank", "bank_path", "problem")

    def __init__(self, blob, bank=None, bank_path=None, problem=""):
        self.blob, self.bank, self.bank_path, self.problem = (blob, bank,
                                                              bank_path,
                                                              problem)


def _cstr(blob, at):
    end = blob.find(b"\0", at)
    return blob[at:end if end >= 0 else len(blob)].decode("latin-1")


def read_bank(blob):
    blob = bytes(blob or b"")
    if blob[:4] != MAGIC:
        raise XomError("a MOIK object file opens with 'MOIK'; this one with "
                       "%r" % blob[:4].decode("latin-1"))
    ntypes, nobjects = struct.unpack_from("<II", blob, 0x18)
    if not 0 < ntypes < 64:
        raise XomError("the file states %d object types" % ntypes)
    types, at = [], TYPE_TABLE
    for i in range(ntypes):
        if blob[at:at + 4] != b"TYPE":
            raise XomError("type record %d at +0x%X is not 'TYPE'" % (i, at))
        count = struct.unpack_from("<I", blob, at + 8)[0]
        types.append((_cstr(blob, at + 32)[:32], count))
        at += TYPE_RECORD
    if SOUND_TYPE not in [t for t, _n in types]:
        raise XomError("no %s type: this MOIK file is not a sound bank (its "
                       "types are %s)" % (SOUND_TYPE,
                                          ", ".join(t for t, _n in types)))
    strs = blob.find(b"STRS", at)
    if strs < 0:
        raise XomError("no STRS string table")
    count, size = struct.unpack_from("<II", blob, strs + 4)
    offs = struct.unpack_from("<%dI" % count, blob, strs + 12)
    base = strs + 12 + 4 * count
    if base + size > len(blob):
        raise XomError("the string table states %d bytes past the file"
                       % size)
    strings = [_cstr(blob, base + o) for o in offs]
    # The objects, in TYPE order, each running to the next 'CTNR'.
    starts, at = [], base + size
    while True:
        hit = blob.find(b"CTNR", at)
        if hit < 0:
            break
        starts.append(hit)
        at = hit + 4
    expected = sum(n for _t, n in types)
    if len(starts) != expected:
        raise XomError("the types count %d objects and the file holds %d "
                       "'CTNR' records" % (expected, len(starts)))
    objects, k = [], 0
    for name, n in types:
        for _ in range(n):
            start = starts[k]
            end = starts[k + 1] if k + 1 < len(starts) else len(blob)
            objects.append((name, start, end))
            k += 1
    sounds = []
    for name, start, end in objects:
        if name != SOUND_TYPE:
            continue
        body = start + 4
        if end - body != SOUND_RECORD:
            raise XomError("the SoundHeader at +0x%X is %d bytes; every "
                           "corpus one is %d" % (start, end - body,
                                                 SOUND_RECORD))
        rate = struct.unpack_from("<f", blob, body + 3)[0]
        zero, ssize, soff, zero2 = struct.unpack_from("<4I", blob, body + 7)
        idx = blob[body + 23]
        if idx >= len(strings):
            raise XomError("the SoundHeader at +0x%X names string %d of %d"
                           % (start, idx, len(strings)))
        # An empty SoundHeader (size 0) states 1.0 for its rate in the
        # corpus; only a sound with samples needs a real one.
        if ssize and not 1000.0 <= rate <= 96000.0:
            raise XomError("the SoundHeader at +0x%X states %d bytes and "
                           "no sample rate they could have" % (start, ssize))
        sounds.append(XomSound(index=len(sounds), name=strings[idx],
                               record_offset=start,
                               rate=int(round(rate)) if ssize else 0,
                               size=ssize, offset=soff,
                               fields=(blob[body:body + 3].hex(), zero,
                                       zero2)))
    return XomBank(blob=blob, types=types, strings=strings, objects=objects,
                   sounds=sounds)


def legal(data):
    for k in range(len(data) // BLOCK):
        head, flag = data[k * BLOCK], data[k * BLOCK + 1]
        if (head >> 4) > 4 or (head & 0x0F) > 12 or flag > 7:
            return k
    return -1


def read_samples(blob):
    blob = bytes(blob or b"")
    if not blob or len(blob) % BLOCK:
        raise XomError("an .sbr is whole 16-byte ADPCM blocks and this one "
                       "is %d bytes" % len(blob))
    if blob[:BLOCK] != bytes(BLOCK) or legal(blob[:2 * BLOCK]) >= 0:
        raise XomError("an .sbr opens on a zero block and legal Sony ADPCM; "
                       "this one does not")
    return SampleData(blob)


NAMED = "The bank names it %s."


def _tracks(bank, data, stem, where):
    out = []
    for s in sorted(bank.sounds, key=lambda x: x.offset):
        chunk = data[s.offset:s.offset + s.size]
        label = "%s / %s" % (stem, s.name or "sound %d" % s.index)
        named = dict(name=s.name, named_by=NAMED % s.name if s.name else "")
        if not s.size:
            out.append(preview.AudioTrack(
                label, waveform=None, decodable=False,
                note="The bank lists this sound with no samples (size 0).",
                columns=("VAG", "-", 1, "0.00 s", "0", ""), obj=s, **named))
            continue
        ok = len(chunk) == s.size
        out.append(preview.AudioTrack(
            label,
            waveform=(lambda d=chunk, lab=label, r=s.rate:
                      rwaudio.decode_vag(played(d), lab, r, 1)),
            decodable=ok,
            note=("Sony 4-bit ADPCM from %s, at the rate the .sbk states."
                  % where) if ok else
                 "The .sbk puts this sound past the end of its .sbr.",
            columns=("VAG", "%d Hz" % s.rate, 1,
                     "%.2f s" % (s.size // BLOCK * rwaudio.VAG_SAMPLES
                                 / float(s.rate)), "%d" % s.size, ""),
            offset=s.offset, size=s.size, obj=s, **named))
    return out


def played(data):
    """Through the first block flagged as an end (flag bit 0): what follows
    in an `.sbr` range can be the `0x5F` fill between sounds."""
    for k in range(len(data) // BLOCK):
        if data[k * BLOCK + 1] & 1:
            return data[:(k + 1) * BLOCK]
    return data[:len(data) // BLOCK * BLOCK]


@register
class XomSoundBankCodec(Codec):
    #: Other games' data on a Burnout disc: identified and listed, never
    #: authored (decided 2026-10-23). `tools.assetexport` says so.
    foreign = True
    name = "xomsound-sbk"
    ext = (".sbk",)
    platform = "psp"
    title = "Lemmings sound bank (MOIK)"
    claims = CLAIMS

    def sniff(self, blob):
        """`MOIK` alone is not enough: the same container carries the demo's
        `.bdl`/`.xom` too. A SoundHeader type is."""
        if not blob or blob[:4] != MAGIC:
            return False
        try:
            return bool(read_bank(blob).sounds)
        except (XomError, struct.error):
            return False

    def parse(self, blob, ctx=None):
        return read_bank(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(bool(obj.sounds), "NO_SOUNDS", "the bank lists no sounds",
                claim="xomsound.sbk")
        source = ctx.source if ctx else ""
        path, data = soundpair.read_partner(source, (".sbr",))
        if data is not None:
            past = [s.name for s in obj.sounds
                    if s.offset + s.size > len(data)]
            c.error(not past, "PAST_SAMPLES",
                    "%s past the end of %s (first: %s)"
                    % (counted(len(past), "sound runs", "sounds run"),
                       soundpair.shown(path, source),
                       past[0] if past else "-"), claim="xomsound.sbk")
        elif source:
            c.warn(False, "NO_SAMPLES", "the paired .sbr is not beside this "
                   "file, so nothing can play", claim="xomsound.sbk")
        rep = c.done()
        rep.stats.update(sounds=len(obj.sounds))
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for s in obj.sounds:
            led.own(s.record_offset, 4 + SOUND_RECORD,
                    "xomsound/%s" % s.name, grade=provenance.OBS,
                    claim="xomsound.sbk")
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="xomsound/(MOIK, carried)")

    def outline(self, obj, ctx=None):
        source = ctx.source if ctx else ""
        path = soundpair.partner_path(source, (".sbr",))
        root = OutlineNode(
            "Lemmings sound bank (%d sounds)" % len(obj.sounds),
            kind=outline_mod.CONTAINER, offset=0, size=len(obj.blob),
            grade=provenance.OBS, claim="xomsound.sbk",
            detail="MOIK object file; samples in %s"
                   % (soundpair.shown(path, source) if path else
                      "an .sbr not beside this file"),
            fields=[("types", ", ".join("%s x%d" % t for t in obj.types)),
                    ("strings", str(len(obj.strings)))], obj=obj)
        for s in obj.sounds:
            root.add(OutlineNode(
                s.name or "sound %d" % s.index, kind=outline_mod.AUDIO,
                offset=s.record_offset, size=4 + SOUND_RECORD,
                grade=provenance.OBS, claim="xomsound.sbk",
                detail="%d Hz, %d bytes at .sbr +0x%X" % (s.rate, s.size,
                                                          s.offset),
                obj=s))
        return root

    def previews(self, obj, ctx=None):
        source = ctx.source if ctx else ""
        stem = soundpair.stem_of(source, "bank")
        path, data = soundpair.read_partner(source, (".sbr",))
        if data is None:
            return {preview.AUDIO: [preview.AudioTrack(
                "%s / %s" % (stem, s.name), waveform=None, decodable=False,
                note="A .sbk holds no samples, and its .sbr is not beside "
                     "it.", columns=("VAG", "%d Hz" % s.rate, 1, "-", "-",
                                     ""), obj=s, name=s.name,
                named_by=NAMED % s.name if s.name else "")
                for s in obj.sounds]}
        return {preview.AUDIO: _tracks(obj, data, stem,
                                       soundpair.shown(path, source))}


@register
class XomSampleDataCodec(Codec):
    #: Other games' data on a Burnout disc: identified and listed, never
    #: authored (decided 2026-10-23). `tools.assetexport` says so.
    foreign = True
    name = "xomsound-sbr"
    ext = (".sbr",)
    platform = "psp"
    title = "Lemmings sample data"
    claims = CLAIMS

    def sniff(self, blob):
        """Never on content: headerless ADPCM is an encoding, not a format."""
        return False

    def parse(self, blob, ctx=None):
        obj = read_samples(blob)
        source = ctx.source if ctx else ""
        path, sbk = soundpair.read_partner(source, (".sbk",))
        if sbk is None:
            obj.problem = "its .sbk is not beside it"
            return obj
        try:
            obj.bank, obj.bank_path = read_bank(sbk), path
        except XomError as exc:
            obj.problem = "its .sbk is not readable: %s" % exc
        return obj

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.warn(obj.bank is not None, "NO_BANK",
               "the sounds cannot be cut or timed: %s" % obj.problem,
               claim="xomsound.sbr")
        for s in (obj.bank.sounds if obj.bank is not None else ()):
            chunk = obj.blob[s.offset:s.offset + s.size]
            if not s.size or len(chunk) != s.size:
                continue
            bad = legal(played(chunk))
            c.error(bad < 0, "NOT_ADPCM", "%s: block %d is not legal Sony "
                    "ADPCM" % (s.name, bad), claim="xomsound.sbr",
                    where=s.name)
            c.warn(chunk[:BLOCK] == bytes(BLOCK), "SOUND_START",
                   "%s does not open on a zero block" % s.name,
                   claim="xomsound.sbr", where=s.name)
        rep = c.done()
        rep.stats.update(blocks=len(obj.blob) // BLOCK)
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        if obj.bank is not None:
            seen = set()
            for s in sorted(obj.bank.sounds, key=lambda x: x.offset):
                if s.size and (s.offset, s.size) not in seen and \
                        s.offset + s.size <= len(blob):
                    seen.add((s.offset, s.size))
                    led.own(s.offset, s.size, "xomsound/%s" % s.name,
                            grade=provenance.OBS, claim="xomsound.sbr")
        return led.seal(reason=spans_mod.PADDING, owner="xomsound/(pad)")

    def outline(self, obj, ctx=None):
        source = ctx.source if ctx else ""
        root = OutlineNode(
            "Lemmings sample data", kind=outline_mod.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.OBS, claim="xomsound.sbr",
            detail="%d ADPCM blocks" % (len(obj.blob) // BLOCK),
            fields=[("bank", soundpair.shown(obj.bank_path, source)
                     if obj.bank is not None else obj.problem)], obj=obj)
        if obj.bank is not None:
            for s in sorted(obj.bank.sounds, key=lambda x: x.offset):
                root.add(OutlineNode(
                    s.name, kind=outline_mod.AUDIO, offset=s.offset,
                    size=s.size, grade=provenance.OBS, claim="xomsound.sbr",
                    detail="%d Hz (from the .sbk)" % s.rate, obj=s))
        return root

    def previews(self, obj, ctx=None):
        source = ctx.source if ctx else ""
        stem = soundpair.stem_of(source, "samples")
        if obj.bank is None:
            return {preview.AUDIO: [preview.AudioTrack(
                "%s / (uncut)" % stem, waveform=None, decodable=False,
                note="Sony ADPCM, but %s: the cuts and rates are the bank's, "
                     "so nothing is played." % obj.problem,
                columns=("VAG", "-", 1, "-", "%d" % len(obj.blob), ""),
                offset=0, size=len(obj.blob), obj=obj)]}
        return {preview.AUDIO: _tracks(
            obj.bank, obj.blob, stem,
            "this file, cut by %s" % soundpair.shown(obj.bank_path, source))}
