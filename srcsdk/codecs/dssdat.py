"""srcsdk.codecs.dssdat — the Nintendo DS sound archive (`SDAT`, shipped as `.dsxe`).

10 corpus files: `game_data/{ingame,intro,light,menu,music}.dsxe` on the
Burnout Legends DS NTSC-U and PAL cartridges, the same five on both
(byte-identical pairs). `core.formats` already identifies them as
Nintendo's own SDAT, publicly documented; this module reads the archive and
plays its samples.

WHAT IS IN THEM, MEASURED
-------------------------
The standard SDAT shape [external; checked here]: a 64-byte header (`SDAT`,
BOM 0xFEFF, version 0x0100, size, then SYMB, INFO, FAT and FILE block
offsets and sizes), a FAT of `{offset, size}` entries, and the files.
Over the five distinct archives:

    ingame, intro, light, menu   one SSAR (sequence archive), one SBNK
                                 (instrument bank), one SWAR (wave archive)
    music                        ten SSEQ (sequences), one SBNK, one SWAR

So **the samples are the SWARs**, and every one of their **414 waves**
(35 + 2 + 17 + 15 + 345) is IMA-ADPCM (SWAV type 2) [observed]. A SWAV
states its own rate, and a second field corroborates it: the hardware
timer value equals `16,756,991 / rate` rounded down on 411 of 414, and is
one less on the other 3 (a rate 0.1 % higher) [observed]. The rate field is
what plays. The waves sit back to back: each SWAV's data length, `(loop
offset + loop length) x 4` bytes, reaches exactly the next one's offset on
414 of 414.

IMA-ADPCM as the DS plays it: the first word is the initial sample (s16)
and step index, then nibbles low-first through the standard IMA tables
(`codecs.xadpcm.STEP` and `INDEX`), clamped to +/-32,767 [external].

**The nibble order was measured, and the first instrument lied.** Decoded
high-nibble-first, 404 of the 414 waves come out *smoother* (median
normalized step 0.18 against 0.39), which reads like evidence against the
documented order. A control killed that reading: 42 Burnout 3 Xbox PCM
waves IMA-encoded low-first and decoded both ways look smoother in the
*wrong* order on 39 of 42, and encoded high-first, smoother in the wrong
(low-first) order on 39 of 42. Swapping the nibbles of IMA smooths it,
whichever order is true. Calibrated that way, the corpus's 404 of 414
favoring high-first is the signature of data that is low-first [decoded],
which agrees with the documentation.

Every archive has a **trailer past the size its header states** (164 to
484 bytes): a u32 equal to the SWAR's wave count on 5 of 5, then a u32
equal to the SWAR's size on 4 of 5 (`music`: 157,056 against 2,543,884),
then per-wave records [observed]. It is carried and outlined, not
interpreted; it is the DS port's own, not Nintendo's.

THE SONGS
---------
The ten SSEQ of `music.dsxe` are the game's music: notes for the console's
sequencer, played through the instrument bank. `codecs.nitroseq` plays them
as the cartridge's own sound driver does, and each is a row of its own, before
the 345 samples its instruments are made of. The names are the archive's:
`SEQ_bnds_5_FancyBlend_v2` is the song *Fancy Blend*, fifth of a list whose
number 9 is missing, second revision [observed]. The samples have no names
anywhere on the cartridge. Every one belongs to the songs whose instruments
play it, read from the songs' own notes; one of the 345 is played by none.

THE SOUND EFFECTS
-----------------
The sequences inside each SSAR are the other archives' sound effects, and
every one of the 69 is the same four commands: instrument *i*, no vibrato, one
note at the sample's own pitch and full loudness, held until the sample ends
[observed]. So effect *i* **is** sample *i*, and the sample takes the effect's
name. The names are French and English (`FX_generic_derapage_5verylow`).

Read-only. Stdlib-only.
"""
import re
import struct

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..model.audio import Waveform
from ..validate.framework import Checker
from . import nitroseq, soundpair, xadpcm

MAGIC = b"SDAT"
HEADER = 0x40
BLOCKS = ("SYMB", "INFO", "FAT", "FILE")
RECORD_KINDS = ("SEQ", "SEQARC", "BANK", "WAVEARC", "PLAYER", "GROUP",
                "PLAYER2", "STRM")
SWAV_TYPES = {0: "PCM8", 1: "PCM16", 2: "IMA-ADPCM"}
#: The DS sound timer's clock: `timer = CLOCK // rate` (module header).
TIMER_CLOCK = 16756991
SWAV_HEADER = 12

CLAIMS = (
    provenance.Claim(
        "dssdat.layout",
        "A .dsxe is a Nintendo SDAT: header, SYMB, INFO, FAT and FILE "
        "blocks; the FAT names each file's offset and size.",
        provenance.SUP, ("Burnout Legends DS",),
        "10 of 10 corpus files: magic, BOM, version 0x0100, four blocks "
        "inside the file, every FAT entry lands on an SSEQ/SSAR/SBNK/SWAR "
        "tag. Layout as Nintendo's public SDAT documentation.",
        "python -m unittest srcsdk.tests.test_dssdat",
        witnesses=(provenance.BURNOUT, provenance.COMMUNITY)),
    provenance.Claim(
        "dssdat.swav",
        "A SWAR holds SWAVs {u8 type, u8 loop, u16 rate, u16 timer, u16 "
        "loop offset, u32 loop length} followed by (offset + length) words "
        "of data; every corpus SWAV is IMA-ADPCM at the rate it states.",
        provenance.SUP, ("Burnout Legends DS",),
        "414 of 414 SWAVs: type 2, data reaches the next SWAV exactly; "
        "timer == 16,756,991 // rate on 411, one less on 3.",
        "python -m unittest srcsdk.tests.test_dssdat",
        witnesses=(provenance.BURNOUT, provenance.COMMUNITY)),
    provenance.Claim(
        "dssdat.songs",
        "An SSEQ is a song: up to 16 tracks of notes played through the "
        "archive's instrument bank by the console's sound driver.",
        provenance.SUP, ("Burnout Legends DS",),
        "The driver in the cartridge's ARM7 program was run in a CPU emulator "
        "beside codecs.nitroseq, all ten songs from the first note to the jump "
        "back (2026-12-23): 2,303,505 states of a sounding channel, each with "
        "the same loudness, pan, and timer. The two tables that the console "
        "keeps in its BIOS, for volume and pitch, are computed from their "
        "formulas on both sides, so they are not part of that proof; the "
        "driver's own four tables are, and test_nitroseq finds them in the "
        "program byte for byte.",
        "python -m unittest srcsdk.tests.test_nitroseq",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "dssdat.effects",
        "Entry i of a sound-effect SSAR plays sample i of the archive, once, "
        "at its own pitch: the entry's name is the sample's.",
        provenance.OBS, ("Burnout Legends DS",),
        "69 of 69 entries: program i, vibrato depth 0, note 60 at velocity "
        "127 with no length, end; instrument i is sample i at key 60.",
        "python -m unittest srcsdk.tests.test_dssdat",
        witnesses=(provenance.BURNOUT,)),
)

#: What the ten songs' labels carry around the title.
_SONG = re.compile(r"^SEQ_(?:bnds_\d+_)?(.+?)(?:_v\d+)?$", re.I)


def song_title(label):
    """`SEQ_bnds_5_FancyBlend_v2` -> `Fancy Blend`."""
    m = _SONG.match(label or "")
    text = (m.group(1) if m else label or "").replace("_", " ")
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text).strip()


class SdatError(ValueError):
    """Not an SDAT this module reads. Says where."""


class SdatFile(object):
    __slots__ = ("index", "offset", "size", "kind", "name", "waves")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))
        self.waves = kw.get("waves") or []


class Swav(object):
    __slots__ = ("index", "offset", "kind", "loop", "rate", "timer",
                 "loop_offset", "loop_length", "data_offset", "data_size")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))

    @property
    def frames(self):
        if self.kind == 2:
            return max(0, (self.data_size - 4) * 2)
        if self.kind == 1:
            return self.data_size // 2
        return self.data_size


class Song(object):
    """One SSEQ, the bank it plays through, and what its notes say."""

    __slots__ = ("archive", "file", "title", "volume", "bank", "archives",
                 "facts", "problem")

    def __init__(self, archive, file, record):
        self.archive, self.file = archive, file
        self.title = song_title(file.name)
        self.volume = record[6]
        self.archives, self.facts, self.problem = [], None, ""
        try:
            self.bank, self.archives = archive.bank_of(record)
            self.facts = nitroseq.facts(self.commands, self.bank)
        except nitroseq.SequenceError as exc:
            self.problem = str(exc)

    @property
    def commands(self):
        return nitroseq.sequence_data(self.archive.blob, self.file.offset,
                                      self.file.size)

    def play(self):
        """The song as a stereo `Waveform`, once through."""
        kept = {}

        def sample(slot, number):
            if (slot, number) not in kept:
                f = self.archives[slot] if slot < len(self.archives) else None
                if f is None or number >= len(f.waves):
                    raise nitroseq.SequenceError(
                        "sample %d of wave archive %d is not in the archive"
                        % (number, slot))
                wave = self.archive.decode(f.waves[number])
                kept[(slot, number)] = (wave.samples, wave.loop,
                                        f.waves[number].timer)
            return kept[(slot, number)]

        return nitroseq.render(self.commands, self.bank, sample, self.volume,
                               self.title)


class Archive(object):
    __slots__ = ("blob", "size", "blocks", "files", "names", "trailer",
                 "records", "_songs")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))

    def waves(self):
        for f in self.files:
            for w in f.waves:
                yield f, w

    # -- the songs ---------------------------------------------------------
    def _file(self, kind, index):
        ids = self.records.get(kind) or []
        if index < len(ids) and ids[index]:
            number = _u16(ids[index], 0)
            if number < len(self.files):
                return self.files[number]
        return None

    def songs(self):
        """`[Song]` in the archive's own order. Their notes are read once."""
        if self._songs is None:
            self._songs = [Song(self, self._file("SEQ", i), record)
                           for i, record in enumerate(
                               self.records.get("SEQ") or []) if record
                           and getattr(self._file("SEQ", i), "kind", "")
                           == "SSEQ"]
        return self._songs

    def bank_of(self, record):
        """`(InstrumentBank, [SdatFile or None])` a song's record names."""
        number = _u16(record, 4)
        f = self._file("BANK", number)
        if f is None or f.kind != "SBNK":
            raise nitroseq.SequenceError(
                "its instrument bank (%d) is not in the archive" % number)
        slots = struct.unpack_from("<4H", self.records["BANK"][number], 4)
        return (nitroseq.InstrumentBank(self.blob, f.offset, f.size),
                [self._file("WAVEARC", s) if s != 0xFFFF else None
                 for s in slots])

    def players_of_samples(self):
        """{(file index, sample index): [song title]} from the songs' notes."""
        out = {}
        for song in self.songs():
            for slot, number in sorted(song.facts.tones if song.facts
                                       else ()):
                f = song.archives[slot] if slot < len(song.archives) else None
                if f is not None:
                    out.setdefault((f.index, number), []).append(song.title)
        return out

    def effect_names(self):
        """{(file index, sample index): name} from the sequence archives.

        Only an entry that plays one sample as it is names it: one program,
        one note at the sample's own key, and nothing that would change it.
        """
        out = {}
        for i, record in enumerate(self.records.get("SEQARC") or []):
            f = self._file("SEQARC", i)
            if f is None or f.kind != "SSAR":
                continue
            names = self.names.get("SEQARC entries") or []
            names = names[i] if i < len(names) else []
            base = f.offset + _u32(self.blob, f.offset + 0x18)
            for k in range(_u32(self.blob, f.offset + 0x1C)):
                at = f.offset + 0x20 + 12 * k
                rel = _u32(self.blob, at)
                if rel == 0xFFFFFFFF or k >= len(names) or not names[k]:
                    continue
                d = self.blob[base + rel:base + rel + 8]
                if len(d) < 8 or d[0] != 0x81 or d[1] > 127 or \
                        d[2:4] != b"\xCA\0" or d[4] > 127 or d[6] or \
                        d[7] != 0xFF:
                    continue
                try:
                    bank, archives = self.bank_of(
                        b"\0" * 4 + self.blob[at + 4:at + 6])
                    tone = bank.tone(d[1], d[4])
                except nitroseq.SequenceError:
                    continue
                arc = archives[tone.archive] if tone is not None and \
                    tone.archive < len(archives) else None
                if arc is not None and tone.root == d[4]:
                    out.setdefault((arc.index, tone.wave), names[k])
        return out

    def decode(self, swav, label=""):
        data = self.blob[swav.data_offset:swav.data_offset + swav.data_size]
        if swav.kind == 2:
            samples = decode_ima(data)
        elif swav.kind == 1:
            n = len(data) // 2
            samples = list(struct.unpack("<%dh" % n, data[:2 * n]))
        else:
            samples = [(b - 256 if b > 127 else b) << 8 for b in data]
        wave = Waveform(label or "wave %d" % swav.index, samples, swav.rate, 1)
        if swav.loop:
            # In 32-bit words from the data's start; an IMA wave's first word
            # is its predictor and holds no sample.
            per = {0: 4, 1: 2, 2: 8}[swav.kind]
            first = max(0, swav.loop_offset * per - (8 if swav.kind == 2 else 0))
            wave.loop = (first, first + swav.loop_length * per)
        return wave


def decode_ima(data):
    """DS IMA-ADPCM: a {s16 sample, u8 index, u8 0} word, then nibbles
    low-first; the predictor is clamped to +/-32,767."""
    if len(data) < 4:
        return []
    pred, index = struct.unpack_from("<hB", data, 0)
    index = min(index, xadpcm.MAX_INDEX)
    out = []
    step, table = xadpcm.STEP, xadpcm.INDEX
    for byte in data[4:]:
        for nib in (byte & 0x0F, byte >> 4):
            pred += xadpcm.expand(nib, step[index])
            if pred > 32767:
                pred = 32767
            elif pred < -32767:
                pred = -32767
            out.append(pred)
            index += table[nib & 7]
            if index < 0:
                index = 0
            elif index > xadpcm.MAX_INDEX:
                index = xadpcm.MAX_INDEX
    return out


def _u16(blob, at):
    return struct.unpack_from("<H", blob, at)[0]


def _u32(blob, at):
    return struct.unpack_from("<I", blob, at)[0]


def _cstr(blob, at):
    end = blob.find(b"\0", at)
    return blob[at:end if end >= 0 else len(blob)].decode("latin-1")


def _symbols(blob, symb):
    """{kind: [name or None]} from the SYMB block. SEQARC entries are `(name,
    sub-table)` pairs; the sub-tables are kept under `SEQARC entries`."""
    out = {}
    if not symb:
        return out
    base = symb[0]
    for k, kind in enumerate(RECORD_KINDS):
        rel = _u32(blob, base + 8 + 4 * k)
        if not rel:
            continue
        at = base + rel
        count = _u32(blob, at)
        stride = 8 if kind == "SEQARC" else 4
        names = []
        for i in range(min(count, 4096)):
            off = _u32(blob, at + 4 + stride * i)
            names.append(_cstr(blob, base + off) if off else None)
        out[kind] = names
        if kind == "SEQARC":
            out["SEQARC entries"] = [
                _name_list(blob, base, _u32(blob, at + 8 + 8 * i))
                for i in range(min(count, 4096))]
    return out


def _name_list(blob, base, rel):
    if not rel:
        return []
    count = min(_u32(blob, base + rel), 4096)
    offs = [_u32(blob, base + rel + 4 + 4 * i) for i in range(count)]
    return [_cstr(blob, base + off) if off else None for off in offs]


def _info_records(blob, info):
    """{kind: [12 bytes of the record, or None]} from the INFO block. Every
    record that names a file opens with the file's number (u16)."""
    out = {}
    base = info[0]
    for k, kind in enumerate(RECORD_KINDS):
        rel = _u32(blob, base + 8 + 4 * k)
        if not rel:
            continue
        at = base + rel
        count = _u32(blob, at)
        ids = []
        for i in range(min(count, 4096)):
            off = _u32(blob, at + 4 + 4 * i)
            ids.append(bytes(blob[base + off:base + off + 12])
                       if off else None)
        out[kind] = ids
    return out


def _swar(blob, base, size, file_index):
    if blob[base:base + 4] != b"SWAR" or blob[base + 0x10:base + 0x14] != \
            b"DATA":
        raise SdatError("file %d is not a SWAR with a DATA block"
                        % file_index)
    count = _u32(blob, base + 0x38)
    if 0x3C + 4 * count > size:
        raise SdatError("file %d's SWAR lists %d waves, which do not fit"
                        % (file_index, count))
    offsets = [_u32(blob, base + 0x3C + 4 * i) for i in range(count)]
    waves = []
    for i, rel in enumerate(offsets):
        at = base + rel
        if rel + SWAV_HEADER > size:
            raise SdatError("SWAR %d wave %d starts past the archive"
                            % (file_index, i))
        kind, loop, rate, timer, lo, ln = struct.unpack_from("<BBHHHI", blob,
                                                             at)
        data_size = (lo + ln) * 4
        if kind not in SWAV_TYPES:
            raise SdatError("SWAR %d wave %d has type %d; SWAV types are 0-2"
                            % (file_index, i, kind))
        if not rate:
            raise SdatError("SWAR %d wave %d states a rate of 0 Hz"
                            % (file_index, i))
        if rel + SWAV_HEADER + data_size > size:
            raise SdatError("SWAR %d wave %d states %d data bytes, past the "
                            "archive's end" % (file_index, i, data_size))
        waves.append(Swav(index=i, offset=at, kind=kind, loop=loop,
                          rate=rate, timer=timer, loop_offset=lo,
                          loop_length=ln, data_offset=at + SWAV_HEADER,
                          data_size=data_size))
    return waves


def read(blob):
    blob = bytes(blob or b"")
    if len(blob) < HEADER or blob[:4] != MAGIC:
        raise SdatError("an SDAT opens with 'SDAT' and a 64-byte header; "
                        "this file opens with %r" % blob[:4].decode("latin-1"))
    bom, version, size, hsize, nblocks = struct.unpack_from("<HHIHH", blob, 4)
    if bom != 0xFEFF or hsize != HEADER:
        raise SdatError("BOM 0x%04X and header size %d; an SDAT has 0xFEFF "
                        "and 64" % (bom, hsize))
    if size > len(blob):
        raise SdatError("the header states %d bytes and the file has %d"
                        % (size, len(blob)))
    blocks = {}
    for i, name in enumerate(BLOCKS):
        off, bsize = struct.unpack_from("<II", blob, 0x10 + 8 * i)
        if off and (off + bsize > size or blob[off:off + 4].rstrip()
                    != name.encode()):
            raise SdatError("the %s block at +0x%X is not where the header "
                            "says" % (name, off))
        if off:
            blocks[name] = (off, bsize)
    for need in ("INFO", "FAT", "FILE"):
        if need not in blocks:
            raise SdatError("no %s block" % need)
    fat = blocks["FAT"][0]
    count = _u32(blob, fat + 8)
    files = []
    for i in range(count):
        off, fsize = struct.unpack_from("<II", blob, fat + 12 + 16 * i)
        if off + fsize > size:
            raise SdatError("FAT entry %d runs past the archive" % i)
        kind = blob[off:off + 4].decode("latin-1")
        f = SdatFile(index=i, offset=off, size=fsize, kind=kind)
        if kind == "SWAR":
            f.waves = _swar(blob, off, fsize, i)
        files.append(f)
    names = _symbols(blob, blocks.get("SYMB"))
    records = _info_records(blob, blocks["INFO"])
    for kind in ("SEQ", "SEQARC", "BANK", "WAVEARC", "STRM"):
        for k, record in enumerate(records.get(kind) or ()):
            fid = _u16(record, 0) if record else len(files)
            if fid < len(files):
                label = (names.get(kind) or [])[k:k + 1]
                files[fid].name = (label[0] if label and label[0]
                                   else "%s %d" % (kind, k))
    return Archive(blob=blob, size=size, blocks=blocks, files=files,
                   names=names, trailer=len(blob) - size, records=records)


@register
class SdatCodec(Codec):
    name = "dssdat"
    ext = (".dsxe", ".sdat")
    platform = "ds"
    title = "Nintendo DS sound archive (SDAT)"
    magic = MAGIC
    claims = CLAIMS
    needs_whole_file = True

    def parse(self, blob, ctx=None):
        return read(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        waves = list(obj.waves())
        c.error(bool(waves), "NO_WAVES", "the archive holds no wave archive "
                "samples", claim="dssdat.swav")
        for f, w in waves:
            where = "%s wave %d" % (f.name or "SWAR", w.index)
            c.warn(abs(w.timer - TIMER_CLOCK // w.rate) <= 1, "TIMER",
                   "%s: timer %d where %d Hz gives %d" % (
                       where, w.timer, w.rate, TIMER_CLOCK // w.rate),
                   claim="dssdat.swav", where=where)
        songs = obj.songs()
        for s in songs:
            c.warn(not s.problem, "SONG", "%s cannot be played: %s"
                   % (s.file.name, s.problem), claim="dssdat.songs",
                   where=s.file.name)
        rep = c.done()
        rep.stats.update(files=len(obj.files), waves=len(waves),
                         songs=len(songs), trailer=obj.trailer)
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, HEADER, "dssdat/header", grade=provenance.SUP,
                claim="dssdat.layout")
        for name in ("SYMB", "INFO", "FAT"):
            if name in obj.blocks:
                off, size = obj.blocks[name]
                led.own(off, size, "dssdat/%s" % name, grade=provenance.SUP,
                        claim="dssdat.layout")
        for f in obj.files:
            if f.kind == "SWAR":
                for w in f.waves:
                    led.own(w.offset, SWAV_HEADER + w.data_size,
                            "dssdat/%s/wave %d" % (f.name, w.index),
                            grade=provenance.SUP, claim="dssdat.swav")
            elif f.size:
                led.carry(f.offset, f.size, "dssdat/%s %s"
                          % (f.kind, f.name), reason=spans_mod.NOT_MODELLED,
                          claim="dssdat.layout")
        if obj.trailer > 0:
            led.carry(obj.size, obj.trailer, "dssdat/(trailer)",
                      reason=spans_mod.NOT_MODELLED, claim="dssdat.layout")
        return led.seal(reason=spans_mod.PADDING, owner="dssdat/(padding)")

    def outline(self, obj, ctx=None):
        waves = list(obj.waves())
        root = OutlineNode(
            "Nintendo DS sound archive (%d files, %d waves)"
            % (len(obj.files), len(waves)), kind=outline_mod.CONTAINER,
            offset=0, size=len(obj.blob), grade=provenance.SUP,
            claim="dssdat.layout",
            detail="%d bytes stated, %d-byte trailer" % (obj.size,
                                                          obj.trailer),
            fields=[("files", ", ".join("%s %s" % (f.kind, f.name or "")
                                         for f in obj.files)),
                    ("trailer", "%d bytes past the stated size (carried)"
                     % obj.trailer)],
            obj=obj)
        for f in obj.files:
            node = OutlineNode(
                "%s %s" % (f.kind, f.name or f.index),
                kind=outline_mod.CONTAINER if f.waves else outline_mod.LEAF,
                offset=f.offset, size=f.size,
                grade=provenance.SUP if f.kind == "SWAR" else provenance.UNK,
                claim="dssdat.swav" if f.kind == "SWAR" else "dssdat.layout",
                detail=("%d waves" % len(f.waves)) if f.kind == "SWAR" else
                ("a song: %s" % song_title(f.name) if f.kind == "SSEQ" else
                 "the names of the sound effects, one per sample"
                 if f.kind == "SSAR" else "carried"))
            for w in f.waves:
                node.add(OutlineNode(
                    "wave %d" % w.index, kind=outline_mod.AUDIO,
                    offset=w.offset, size=SWAV_HEADER + w.data_size,
                    grade=provenance.SUP, claim="dssdat.swav",
                    detail="%s, %d Hz, %s%s" % (
                        SWAV_TYPES[w.kind], w.rate,
                        preview.format_duration(w.frames / float(w.rate)),
                        ", looped" if w.loop else ""), obj=w))
            root.add(node)
        return root

    def previews(self, obj, ctx=None):
        stem = soundpair.stem_of(ctx.source if ctx else "", "archive")
        out = []
        for s in obj.songs():
            facts = s.facts
            if facts is None:
                note = "This song cannot be played: %s." % s.problem
            else:
                note = ("This song is not a recording: the game plays its "
                        "notes through the instruments of this archive, and "
                        "so does this row. " + (
                            "The game plays it once." if facts.back is None
                            else "At its end the game goes back to %s and "
                            "repeats it from there."
                            % preview.format_duration(facts.back)
                            if facts.back else
                            "The game repeats it from the start."))
            out.append(preview.AudioTrack(
                "%s / %s" % (stem, s.title), waveform=s.play,
                decodable=facts is not None, note=note, name=s.title,
                named_by="The archive labels it %s." % s.file.name,
                group="Songs",
                columns=("Sequence", "%d Hz" % nitroseq.RATE, 2,
                         preview.format_duration(facts.seconds)
                         if facts else "-", "%d" % s.file.size,
                         "looped" if facts and facts.back is not None
                         else ""),
                offset=s.file.offset, size=s.file.size, obj=s))
        effects = obj.effect_names()
        players = obj.players_of_samples() if out else {}
        for f, w in obj.waves():
            label = "%s / %s / wave %d" % (stem, f.name or "SWAR", w.index)
            effect = effects.get((f.index, w.index), "")
            songs = players.get((f.index, w.index), [])
            if effect:
                named_by = ("The archive's effect list calls it %s and plays "
                            "it as it is." % effect)
                group = ""
            elif songs:
                named_by = ("The cartridge has no name for it. It is an "
                            "instrument's sample, played in %s."
                            % " and ".join(songs))
                group = "Samples of %s" % " and ".join(songs)
            else:
                named_by = ("The cartridge has no name for it%s."
                            % (", and none of its songs plays it" if out
                               else ""))
                group = "Samples no song plays" if out else ""
            out.append(preview.AudioTrack(
                label, waveform=(lambda sw=w, lab=label: obj.decode(sw, lab)),
                decodable=True, name=effect, named_by=named_by, group=group,
                note="%s from a DS wave archive; rate stated by the SWAV "
                     "header (its timer agrees)%s." % (
                         SWAV_TYPES[w.kind],
                         "; loops, played once here" if w.loop else ""),
                columns=(SWAV_TYPES[w.kind], "%d Hz" % w.rate, 1,
                         "%.2f s" % (w.frames / float(w.rate)),
                         "%d" % w.data_size, "looped" if w.loop else ""),
                offset=w.data_offset, size=w.data_size, obj=w))
        return {preview.AUDIO: out} if out else {}
