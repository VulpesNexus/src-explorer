"""srcsdk.codecs.mercurymsc — the Mercury sample banks on the Burnout Legends PSP demo (`.msc`).

Six files on the Burnout Legends PAL PSP demo (2005-07-08), in the Archer
Maclean's Mercury demo it carries (`MERCURY/data/Audio/sfx/`):
`ambience`, `bank1`, `bank2`, `frontend`, `menu`, `pause`. Not Criterion's.
`core.formatregistry` lists them as "unidentified, no constant head", which
is literally true: the first word is the header size, so it differs per
file.

THE LAYOUT, MEASURED ON ALL SIX
-------------------------------
::

    +0   u32 data start   (also the header size)
    +4   u32 pad          == data start - (12 + 16 x count), on 6 of 6
    +8   u32 count
    +12  count x 16 bytes: u32 size, u32 0, u32 offset from the data
         start, u32 sample rate

The records tile the data exactly: each offset is the previous offset plus
the previous size, the first is 0, and the last ends at the end of the
file, on 6 of 6 [observed]. **The rates are stated per record**: 22,050 Hz
on 62 of the 93, 44,100 on 28, 48,000 on 2 and 11,025 on 1 [observed]; the
two records whose names carry a rate (`Roll_02_22k`, `Fanfare_01_22k`) state
22,050, which is the only independent check the files offer. The samples
are Sony 4-bit ADPCM, each opening on a zero block (`rwaudio.decode_vag`).

THE NAMES AND THE CHANNELS
--------------------------
Each bank has a text file beside it with the same stem (`bank1.txt`,
`Ambience.txt`, …): a `[CONTROL]` section counting mono and stereo files
and a `[DATA]` section naming them, `MonoFile N="Name R"` or
`StereoFile N="Name R"`, where R is the first record [observed]. A stereo
file is two consecutive records of equal size: `ambience` holds two stereo
files in its four records, `pause` one in two; the other four banks are
all mono. The codec reads the names from that file when it is there
(`codecs.soundpair`) and labels each record with its name and side; the
`.msc` itself says nothing about either, so without the text the records
are numbered and the channel layout is **unmeasured**. Which record of a
stereo pair is the left speaker is the text's order and otherwise
unmeasured.

Read-only. Stdlib-only.
"""
import re
import struct

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from . import rwaudio, soundpair

HEAD = 12
RECORD = 16
BLOCK = rwaudio.VAG_BLOCK
_ENTRY = re.compile(r'^\s*(Mono|Stereo)File\s+(\d+)\s*=\s*"(.*?)\s+(\d+)"',
                    re.I)

CLAIMS = (
    provenance.Claim(
        "mercurymsc.layout",
        "A Mercury .msc is {u32 data start, u32 pad, u32 count, count x "
        "{u32 size, u32 0, u32 offset, u32 rate}} and then the samples, Sony "
        "4-bit ADPCM, tiling the data.",
        provenance.OBS, ("Burnout Legends PSP demo",),
        "6 of 6: pad == data start - (12 + 16 count); offsets tile the data "
        "to the end of the file; rates 11,025-48,000 stated per record; "
        "every block legal.",
        "python -m unittest srcsdk.tests.test_mercurymsc",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "mercurymsc.names",
        "The .txt beside a bank names its records and says which are "
        "stereo pairs.",
        provenance.OBS, ("Burnout Legends PSP demo",),
        "6 of 6 text files: the counts match the records (mono + 2 x "
        "stereo); each stereo pair is two records of equal size.",
        "python -m unittest srcsdk.tests.test_mercurymsc",
        witnesses=(provenance.BURNOUT,)),
)


class MscError(ValueError):
    """Not a Mercury sample bank. Says which property failed."""


class MscRecord(object):
    __slots__ = ("index", "record_offset", "size", "offset", "rate",
                 "reserved", "name", "side")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))


class MscBank(object):
    __slots__ = ("blob", "data_start", "pad", "records", "names_path",
                 "names_problem")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))

    def data(self, r):
        at = self.data_start + r.offset
        return self.blob[at:at + r.size]


def read(blob):
    blob = bytes(blob or b"")
    if len(blob) < HEAD:
        raise MscError("%d bytes is shorter than the 12-byte head" % len(blob))
    start, pad, count = struct.unpack_from("<III", blob, 0)
    if count == 0 or HEAD + RECORD * count + pad != start or start > len(blob):
        raise MscError("the head states data at +%d, %d pad bytes and %d "
                       "records, which do not add up (12 + 16 x %d + %d)"
                       % (start, pad, count, count, pad))
    records, expect = [], 0
    for i in range(count):
        at = HEAD + RECORD * i
        size, reserved, offset, rate = struct.unpack_from("<4I", blob, at)
        if offset != expect:
            raise MscError("record %d starts at data +%d where the previous "
                           "one ends at +%d" % (i, offset, expect))
        if not rate or rate > 96000:
            raise MscError("record %d states a rate of %d Hz" % (i, rate))
        if size % BLOCK:
            raise MscError("record %d is %d bytes, not whole ADPCM blocks"
                           % (i, size))
        records.append(MscRecord(index=i, record_offset=at, size=size,
                                 offset=offset, rate=rate, reserved=reserved,
                                 name="", side=""))
        expect = offset + size
    if start + expect != len(blob):
        raise MscError("the records end at +%d and the file at +%d"
                       % (start + expect, len(blob)))
    return MscBank(blob=blob, data_start=start, pad=pad, records=records,
                   names_path=None, names_problem="")


def apply_names(bank, text):
    """Label records from the `.txt` beside the bank. Returns a problem
    sentence, or "" when the text agrees with the records."""
    entries = []
    for line in text.splitlines():
        m = _ENTRY.match(line)
        if m:
            entries.append((m.group(1).lower(), m.group(3), int(m.group(4))))
    if not entries:
        return "the name list has no MonoFile or StereoFile entries"
    covered = []
    for kind, name, first in entries:
        width = 2 if kind == "stereo" else 1
        idx = list(range(first, first + width))
        if idx[-1] >= len(bank.records):
            return "the name list names record %d of %d" % (idx[-1],
                                                            len(bank.records))
        covered += idx
        if width == 2 and bank.records[idx[0]].size != \
                bank.records[idx[1]].size:
            return ("the name list makes records %d and %d a stereo pair "
                    "and their sizes differ" % tuple(idx))
        for k, i in enumerate(idx):
            bank.records[i].name = name
            bank.records[i].side = ("left", "right")[k] if width == 2 else ""
    if sorted(covered) != list(range(len(bank.records))):
        return "the name list does not cover every record exactly once"
    return ""


def legal(data):
    for k in range(len(data) // BLOCK):
        head, flag = data[k * BLOCK], data[k * BLOCK + 1]
        if (head >> 4) > 4 or (head & 0x0F) > 12 or flag > 7:
            return k
    return -1


@register
class MercuryMscCodec(Codec):
    #: Other games' data on a Burnout disc: identified and listed, never
    #: authored (decided 2026-10-23). `tools.assetexport` says so.
    foreign = True
    name = "mercurymsc"
    ext = (".msc",)
    platform = "psp"
    title = "Mercury sample bank"
    claims = CLAIMS
    needs_whole_file = True

    def sniff(self, blob):
        """The records tiling the file to its last byte is specific enough."""
        try:
            return bool(read(blob).records)
        except (MscError, struct.error):
            return False

    def parse(self, blob, ctx=None):
        bank = read(blob)
        source = ctx.source if ctx else ""
        path, text = soundpair.read_partner(source, (".txt",), 1 << 16)
        if text is None:
            bank.names_problem = "no name list beside it"
        else:
            problem = apply_names(bank, text.decode("latin-1"))
            if problem:
                for r in bank.records:
                    r.name, r.side = "", ""
                bank.names_problem = problem
            else:
                bank.names_path = path
        return bank

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        for r in obj.records:
            data = obj.data(r)
            bad = legal(data)
            c.error(bad < 0, "NOT_ADPCM", "record %d: block %d is not legal "
                    "Sony ADPCM" % (r.index, bad), claim="mercurymsc.layout",
                    where="record %d" % r.index)
            c.warn(data[:BLOCK] == bytes(BLOCK), "RECORD_START",
                   "record %d does not open on a zero block" % r.index,
                   claim="mercurymsc.layout", where="record %d" % r.index)
        if obj.names_problem:
            c.note("NAMES", "records are numbered, not named: %s"
                   % obj.names_problem, claim="mercurymsc.names")
        rep = c.done()
        rep.stats.update(records=len(obj.records))
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, HEAD + RECORD * len(obj.records), "mercurymsc/header",
                grade=provenance.OBS, claim="mercurymsc.layout")
        for r in obj.records:
            if r.size:
                led.own(obj.data_start + r.offset, r.size,
                        "mercurymsc/record %d" % r.index,
                        grade=provenance.OBS, claim="mercurymsc.layout")
        return led.seal(reason=spans_mod.PADDING, owner="mercurymsc/(pad)")

    def _label(self, r):
        name = r.name or "record %d" % r.index
        return "%s — %s" % (name, r.side) if r.side else name

    def outline(self, obj, ctx=None):
        source = ctx.source if ctx else ""
        root = OutlineNode(
            "Mercury sample bank (%d records)" % len(obj.records),
            kind=outline_mod.CONTAINER, offset=0, size=len(obj.blob),
            grade=provenance.OBS, claim="mercurymsc.layout",
            detail="data at +%d" % obj.data_start,
            fields=[("names", soundpair.shown(obj.names_path, source)
                     if obj.names_path else obj.names_problem),
                    ("rates", ", ".join(sorted(set(
                        "%d Hz" % r.rate for r in obj.records))))],
            obj=obj)
        for r in obj.records:
            root.add(OutlineNode(
                self._label(r), kind=outline_mod.AUDIO,
                offset=obj.data_start + r.offset, size=r.size,
                grade=provenance.OBS, claim="mercurymsc.layout",
                detail="%d Hz, %d bytes" % (r.rate, r.size), obj=r))
        return root

    def previews(self, obj, ctx=None):
        stem = soundpair.stem_of(ctx.source if ctx else "", "bank")
        out = []
        for r in obj.records:
            label = "%s / %s" % (stem, self._label(r))
            data = obj.data(r)
            note = "Sony 4-bit ADPCM at the rate the record states."
            if not r.name:
                note += (" Unnamed: %s; mono or stereo is unmeasured without "
                         "it." % obj.names_problem)
            if r.side:
                note += (" One side of a stereo pair; which is the left "
                         "speaker is the name list's order.")
            out.append(preview.AudioTrack(
                label,
                waveform=(lambda d=data, lab=label, rt=r.rate:
                          rwaudio.decode_vag(d, lab, rt, 1)),
                decodable=bool(data), note=note,
                columns=("VAG", "%d Hz" % r.rate, 1,
                         "%.2f s" % (r.size // BLOCK * rwaudio.VAG_SAMPLES
                                     / float(r.rate)), "%d" % r.size,
                         r.side),
                offset=obj.data_start + r.offset, size=r.size, obj=r,
                name=self._label(r) if r.name else "",
                named_by="The list beside the bank names it %s." % r.name
                if r.name else ""))
        # A stereo sound is two records: a row for the whole, after them.
        for a, b in zip(out, out[1:]):
            if a.name.endswith(" — left") and \
                    b.name == a.name[:-len("left")] + "right" \
                    and a.columns[1:4] == b.columns[1:4]:
                whole = preview.together("%s (stereo)" % a.label, (a, b))
                whole.name = a.name[:-len(" — left")]
                whole.named_by = a.named_by
                a.group = b.group = preview.HALVES
                out.append(whole)
        return {preview.AUDIO: out} if out else {}
