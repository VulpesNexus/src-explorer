"""srcsdk.codecs.pspwave — PSP wave directories (`.hwd`, `.lwd`, `.swd`, `.hwm`, `.swm`).

**The PSP titles kept Criterion's wave-bank names and emptied them.** On PS2
and Xbox a `.hwd` is a RenderWare Audio wave bank (`codecs.rwaudiobank`); on
PSP the samples moved into EA `BNKl` banks (`codecs.pspbnk`) and the files
with the old names became directories of those banks: one fixed-size record
per sound, no samples. 3,904 corpus files, every one PSP:

    Burnout Legends    .hwd 846, .lwd 846, .swd 386   16-byte records
    Burnout Dominator  .hwm 216, .swm 228             20-byte records

THE RECORDS, MEASURED OVER ALL 3,904 FILES AND 25,828 RECORDS
--------------------------------------------------------------
::

    16-byte (Legends)            20-byte (Dominator)
    +0   8 bytes  name           +0   8 bytes  name
    +8   u16 0                   +8   u16 variant (0-6)
    +10  u16 index               +10  u16 100
                                 +12  u16 0
                                 +14  u16 index
    +12  f32 rate                +16  f32 rate

Every file is a whole number of records (3,904 of 3,904); the index is the
record's own position on every record of every file; the zero is zero on
all 25,828; the Dominator `100` is 100 on all 6,150; the Dominator `+8` is
0 on every `.hwm` record and 0 to 6 on `.swm` (984 of 4,218 records, in 36
of 228 files, are not 0); the rate is
**22,050.0 on 25,826** and 0.0 on 2 (Legends `.swd`) [observed]. The
`.hwm`/`.swm` layout was first decoded into `core.formatregistry` on
2026-08-01 from a hex dump; this module re-measures it over the corpus.

**The 8 bytes are the sound's name** [decoded 2026-12-23]. They were read as an
id of unknown meaning until then. They are a packed name (`core.gtid`), the
same encoding a car's sound model uses for the waves of its bank: all 1,712
records of the 132 distinct directories decode, and every one packs back to the
same 8 bytes. `CAR6.hwd` lists `ENG_5990`, `EX_1979`, `TURBINE`, `DUMP`, and
`SIREN01`, as the PS2 bank of the same car does. A packed name keeps no letter
case, so the names are shown in lower case.

**Several sounds can share one name.** On PS2 the last two of a name's twelve
characters say which variant it is and of how many (`core.wavename`); the PSP
drops them, and the game picks among the sounds of one name. Dominator's
`+8` field is the variant: where a name comes back in a file that fills the
field in, it counts 1, 2, 3 over them [observed].

THE PAIRED BANK
---------------
A directory names the bank beside it by its stem: `.hwd` → `.hdt`, `.lwd` →
`.ldt`, `.swd` → `.sdt`, `.hwm` → `.hdt`, `.swm` → `.sdt`. The record count
equals the bank's sound count on **3,872 of 3,904** pairs; the 32 that
disagree always list more records than the bank holds (`SPRT/Car2`,
`SPRT/Car7`, `comp/CAR1` 11 against 9; `Generic.swd` 45 against 31 or 32;
`fe.swd` 51 against 50), on the Legends prototype, demo and retail builds
alike [observed]. The 20 `.hwd` mismatches have 40 trailing records; the 12
`.swd` mismatches have 134. Of these 174 extra records, 114 repeat a name
from the bank-length prefix and 60 do not. A name cannot find a sound for
them: the prefix itself has one name on sounds of different lengths
[observed].

So `previews()` reads the paired bank (`codecs.soundpair`, beside the file
only) and offers record *i* as bank sound *i*. For a count mismatch, the
positional prefix of the bank remains playable [inferred]; the records past
the bank count are listed without audio, under their names: the game's own
list goes on where its bank has ended.
The rate a track plays at is the bank's
(`codecs.pspbnk`), and the directory's 22,050.0 is shown beside it.

`build()` packs the records back; every corpus directory rebuilds byte for
byte (`tests/test_pspwave`). Nothing here has been edited and run.

Stdlib-only.
"""
import math
import struct

from .base import Codec, register
from ..core import gtid, outline as outline_mod
from ..core import preview, provenance, spans as spans_mod, wavename
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from . import pspbnk, soundpair
from ..core.counts import counted

SHORT, LONG = 16, 20
#: A directory's extension → its paired bank's.
PAIRS = {".hwd": ".hdt", ".lwd": ".ldt", ".swd": ".sdt", ".hwm": ".hdt",
         ".swm": ".sdt"}
#: A rate field outside this range is not a rate; 0.0 is allowed (2 records).
RATE_RANGE = (4000.0, 96000.0)
#: The word at +10 of every 20-byte record (the layout only Dominator ships).
LONG_RECORD_CONSTANT = 100

#: Where the names go that a directory lists after its bank's last sound.
NO_SOUND = "Listed by the game, with no sound in the bank"

CLAIMS = (
    provenance.Claim(
        "pspwave.records",
        "A PSP wave directory is a whole number of 16-byte records {8-byte "
        "id, u16 0, u16 index, f32 rate} (Legends .hwd/.lwd/.swd) or "
        "20-byte records {8-byte id, u16 kept, u16 100, u16 0, u16 index, "
        "f32 rate} (Dominator .hwm/.swm).",
        provenance.OBS, ("Burnout Legends PSP", "Burnout Dominator PSP"),
        "3,904 of 3,904 files divide into records; the index equals the "
        "position and the zero is zero on 25,828 of 25,828 records; 100 on "
        "6,150 of 6,150 Dominator records; the rate is 22,050.0 on 25,826 "
        "and 0.0 on 2.",
        "python -m unittest srcsdk.tests.test_pspwave",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "pspwave.names",
        "A record's 8-byte id is its sound's name, packed as every resource "
        "name of these games is (core.gtid).",
        provenance.SUP, ("Burnout Legends PSP", "Burnout Dominator PSP"),
        "1,712 of 1,712 records of the 132 distinct directories decode to a "
        "name that packs back to the same bytes. By content, blind: of the "
        "sounds whose name a PS2 bank also has, the nearest PS2 recording has "
        "the same name for 1,031 of 1,112 (Legends, against Burnout 3) and "
        "439 of 501 (Dominator); the PSP encoded them anew, and some it "
        "recorded or named anew (tools.soundcarry --check, 2026-12-23).",
        "python -m unittest srcsdk.tests.test_pspwave",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "pspwave.pairing",
        "For the bank-length prefix, record i of a directory describes sound i "
        "of the BNKl bank with the same stem (.hwd/.hwm->.hdt, "
        ".lwd->.ldt, .swd/.swm->.sdt).",
        provenance.SUP, ("Burnout Legends PSP", "Burnout Dominator PSP"),
        "Counts agree on 3,872 of 3,904 pairs; where a .lwd id recurs in "
        "the .hwd, the paired banks' sounds at those positions have equal "
        "sample counts on 1,770 of 1,770. In the 32 count-mismatched "
        "pairs, the bank-length prefix is inferred by position; 174 "
        "trailing records have no paired-bank position.",
        "python -m unittest srcsdk.tests.test_pspwave",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)


class DirectoryError(ValueError):
    """Not a PSP wave directory. Says which property failed."""


class WaveRecord(object):
    __slots__ = ("index", "offset", "ident", "constant", "kept", "rate",
                 "rate_bits")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))

    @property
    def ident_text(self):
        return self.ident.hex()

    @property
    def name(self):
        """The packed name in lower case, or "" for bytes that are not one."""
        try:
            return gtid.decode_bytes(self.ident).lower()
        except gtid.GtIDError:
            return ""


class Directory(object):
    """A PSP wave directory: every record, and every byte accounted for."""

    __slots__ = ("blob", "record_size", "records")

    def __init__(self, blob, record_size, records):
        self.blob = blob
        self.record_size = record_size
        self.records = records

    @property
    def title(self):
        return "16-byte" if self.record_size == SHORT else "20-byte"

    def __repr__(self):
        return "Directory(%d x %d-byte records)" % (len(self.records),
                                                    self.record_size)


def _records(blob, size):
    if not blob or len(blob) % size:
        raise DirectoryError("%d bytes is not a whole number of %d-byte "
                             "records" % (len(blob or b""), size))
    out = []
    for i in range(len(blob) // size):
        at = i * size
        ident = blob[at:at + 8]
        if size == SHORT:
            zero, index = struct.unpack_from("<HH", blob, at + 8)
            constant, kept = None, None
            rate_at = at + 12
        else:
            kept, constant, zero, index = struct.unpack_from("<4H", blob,
                                                             at + 8)
            rate_at = at + 16
        bits = blob[rate_at:rate_at + 4]
        rate = struct.unpack("<f", bits)[0]
        if zero != 0:
            raise DirectoryError("record %d has %d where every corpus record "
                                 "has 0 (+%d)" % (i, zero, at + (
                                     8 if size == SHORT else 12)))
        if index != i:
            raise DirectoryError("record %d states index %d; the index is the "
                                 "record's position on every corpus file"
                                 % (i, index))
        if constant is not None and constant != LONG_RECORD_CONSTANT:
            raise DirectoryError("record %d has %d at +10 where every "
                                 "20-byte record has 100" % (i, constant))
        if not (rate == 0.0 or (math.isfinite(rate)
                                and RATE_RANGE[0] <= rate <= RATE_RANGE[1])):
            raise DirectoryError("record %d holds no sample rate where every "
                                 "record has one" % i)
        out.append(WaveRecord(index=i, offset=at, ident=ident,
                              constant=constant, kept=kept, rate=rate,
                              rate_bits=bits))
    return out


def read(blob, record_size=None):
    """`Directory` from the bytes, or `DirectoryError`.

    `record_size` None tries the 16-byte layout and then the 20-byte one: the
    index must equal each record's position, which a file read at the wrong
    stride does not satisfy past its first record.
    """
    blob = bytes(blob or b"")
    sizes = (record_size,) if record_size else (SHORT, LONG)
    problems = []
    for size in sizes:
        try:
            return Directory(blob, size, _records(blob, size))
        except DirectoryError as exc:
            problems.append("as %d-byte records: %s" % (size, exc))
    raise DirectoryError("not a PSP wave directory (%s)" % "; ".join(problems))


def build(directory):
    """The records packed back. Identity on every corpus file."""
    out = bytearray()
    for r in directory.records:
        out += r.ident
        if directory.record_size == SHORT:
            out += struct.pack("<HH", 0, r.index)
        else:
            out += struct.pack("<4H", r.kept, r.constant, 0, r.index)
        out += r.rate_bits
    return bytes(out)


def names(directory):
    """One `(text, stem, variant, of)` per record (`wavename.numbered`). A
    variant the file states wins over the order of the records."""
    out = wavename.numbered([r.name for r in directory.records])
    for i, r in enumerate(directory.records):
        if r.kept and out[i][3] >= r.kept:
            _text, stem, _variant, of = out[i]
            out[i] = ("%s, %d of %d" % (stem, r.kept, of), stem, r.kept, of)
    return out


#: A bank's extension -> its directories', the retail spelling first.
DIRECTORIES = {".hdt": (".hwd", ".hwm"), ".ldt": (".lwd",),
               ".sdt": (".swd", ".swm")}


def beside(source):
    """`(path, Directory)` of the directory that names the bank `source`, or
    `(None, None)`."""
    for ext in DIRECTORIES.get(_ext(source), ()):
        path, blob = soundpair.read_partner(source, (ext,))
        if blob is None:
            continue
        try:
            return path, read(blob, size_for(ext))
        except DirectoryError:
            continue
    return None, None


def size_for(ext):
    """The record size an extension's directories use, or None."""
    return {".hwm": LONG, ".swm": LONG, ".hwd": SHORT, ".lwd": SHORT,
            ".swd": SHORT}.get((ext or "").lower())


def _ext(source):
    text = str(source or "")
    dot = text.rfind(".")
    return text[dot:].lower() if dot > text.replace("\\", "/").rfind("/") \
        else ""


def paired_bank(directory, source):
    """`(path, Bank or None, reason)` for the bank this directory indexes."""
    ext = _ext(source)
    want = PAIRS.get(ext)
    if want is None:
        return None, None, ("the directory's own name does not say which "
                            "bank it indexes")
    path, blob = soundpair.read_partner(source, (want,))
    if path is None:
        return None, None, ("its bank (%s) is not beside it"
                            % (soundpair.stem_of(source)[:-len(ext)] + want))
    if blob is None:
        return path, None, "its bank could not be read"
    try:
        return path, pspbnk.read(blob), ""
    except pspbnk.BnkError as exc:
        return path, None, "its bank is not readable: %s" % exc


def validate(directory, checker):
    c = checker
    c.error(bool(directory.records), "EMPTY", "the directory lists no waves",
            claim="pspwave.records")
    odd = [r.index for r in directory.records if r.rate != 22050.0]
    c.warn(not odd, "RATE_NOT_22050",
           "%s a rate other than 22,050.0 (first: record %s)"
           % (counted(len(odd), "record states", "records state"),
              odd[0] if odd else "-"), claim="pspwave.records")
    c.count("records", len(directory.records))
    return c


def spans(directory, name):
    led = spans_mod.SpanLedger(len(directory.blob), name)
    for r in directory.records:
        led.own(r.offset, directory.record_size, "%s/record %d"
                % (name, r.index), grade=provenance.OBS,
                claim="pspwave.records")
    return led.seal(reason=spans_mod.PADDING, owner="%s/(trailing)" % name)


def outline(directory, source=""):
    path, bank, why = paired_bank(directory, source) if source else (
        None, None, "")
    pairing = ("%s, %d sounds" % (soundpair.shown(path, source),
                                  len(bank.sounds)) if bank is not None
               else (why or "not looked up"))
    root = OutlineNode(
        "PSP wave directory (%d records)" % len(directory.records),
        kind=outline_mod.CONTAINER, offset=0, size=len(directory.blob),
        grade=provenance.OBS, claim="pspwave.records",
        detail="%d-byte records (%s layout)" % (directory.record_size,
                                                directory.title),
        fields=[("records", str(len(directory.records))),
                ("record size", "%d bytes" % directory.record_size),
                ("samples", "none: this file indexes an EA BNKl bank"),
                ("paired bank", pairing)],
        obj=directory)
    for r in directory.records:
        fields = [("name", r.name or "(not a packed name)"),
                  ("packed", r.ident_text), ("index", str(r.index)),
                  ("rate", "%.1f Hz" % r.rate)]
        if r.constant is not None:
            fields[3:3] = [("variant", str(r.kept)),
                           ("+10", str(r.constant))]
        root.add(OutlineNode(
            "record %d" % r.index, kind=outline_mod.LEAF, offset=r.offset,
            size=directory.record_size, grade=provenance.OBS,
            claim="pspwave.records",
            detail="%s, %.0f Hz" % (r.name or r.ident_text, r.rate),
            fields=fields,
            obj=r))
    return root


def previews(directory, source=""):
    """One track per record; a short bank maps only the positional prefix.

    The suffix has no paired-bank position, and a name does not find it one:
    one name can be on several sounds.
    """
    if not directory.records:
        return {}
    stem = soundpair.stem_of(source, "directory")
    path, bank, why = paired_bank(directory, source)
    partial = bank is not None and len(bank.sounds) != len(directory.records)
    if partial:
        why = ("its bank %s ends after %d sounds while this directory lists "
               "%d, so there is no sound under this name"
               % (soundpair.shown(path, source), len(bank.sounds),
                  len(directory.records)))
    out = []
    for r, (text, _stem, _variant, _of) in zip(directory.records,
                                               names(directory)):
        label = "%s / record %d" % (stem, r.index)
        named_by = "This directory names it %s." % r.name.upper() \
            if r.name else ""
        if bank is None or r.index >= len(bank.sounds):
            out.append(preview.AudioTrack(
                label, waveform=None, decodable=False, name=text,
                named_by=named_by,
                group=NO_SOUND if bank is not None else "",
                note="This directory holds no samples, and %s." % why,
                columns=("(directory)", "%.0f Hz" % r.rate, 1, "-", "-", ""),
                offset=r.offset, size=0, obj=r))
            continue
        s = bank.sounds[r.index]
        note = ("Bank sound %d of %s, which this record indexes%s. "
                "Rate %d Hz %s; the directory says %.1f."
                % (s.index, soundpair.shown(path, source),
                   " by inferred positional prefix" if partial else "",
                   s.rate, "stated by the bank" if s.rate_stated else
                   "(not stated; inferred)", r.rate))
        out.append(preview.AudioTrack(
            label,
            waveform=(lambda snd=s, lab=label, bk=bank: bk.decode(snd, lab)),
            decodable=s.codec == pspbnk.CODEC_PSADPCM, note=note,
            name=text, named_by=named_by,
            columns=("PS-ADPCM", "%d Hz" % s.rate, s.channels,
                     "%.2f s" % s.duration,
                     "%d" % (s.channel_size * s.channels),
                     "looped" if s.loop else ""),
            offset=r.offset, size=directory.record_size, obj=r))
    return {preview.AUDIO: out}


@register
class PspWaveCodec(Codec):
    """`.swd`, `.hwm`, `.swm`. The Legends `.hwd`/`.lwd` reach this layout
    through `codecs.rwaudiobank`, which owns those two extensions."""
    name = "pspwave"
    ext = (".swd", ".hwm", ".swm")
    platform = "psp"
    title = "PSP wave directory"
    claims = CLAIMS
    round_trip_proven = True

    def sniff(self, blob):
        """Never on content alone: a table of small integers and a float is
        too common a shape to name a file by."""
        return False

    def parse(self, blob, ctx=None):
        return read(blob, size_for(_ext(ctx.source if ctx else "")))

    def validate(self, obj, ctx=None):
        return validate(obj, Checker(self.name)).done()

    def spans(self, obj, blob, ctx=None):
        return spans(obj, self.name)

    def build(self, obj, ctx=None):
        return build(obj)

    def outline(self, obj, ctx=None):
        return outline(obj, ctx.source if ctx else "")

    def previews(self, obj, ctx=None):
        return previews(obj, ctx.source if ctx else "")
