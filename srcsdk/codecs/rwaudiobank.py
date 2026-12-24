"""
srcsdk.codecs.rwaudiobank — the Generation 3 wave bank (`.AWD`, `.HWD`, `.LWD`).

**A vehicle's engine is two files and no codec claimed either of them.**
`core.formats` has carried `.hwd`/`.lwd` as `OBS` since the audio census --
described, measured, and read by nothing — so the SDK could say a Burnout 3
car's engine note is a RenderWare Audio wave bank and then do nothing with it.
That is the whole of why custom engine sound has been `stock only`: not a
missing decoder, a missing destination.

WHAT THE FILE IS
----------------
A **fixed-up memory image** of a `0x0809` wave dictionary, not a RenderWare
chunk stream — which is why `rwstream` correctly declines it and why the word
at +4 does not tile. `codecs.rwaudio` owns the wave semantics and the VAG
codec; this module owns the container, the offsets and the writer.

Measured over the 134 Burnout 3 NTSC-U PS2 vehicle banks, 0 refused::

    +0    id            constant over all 134
    +8    header        where the sample payload starts — 2048 on all 134
    +20   payload       declared payload bytes
    +24   RwaUUID       16 bytes, one value over all 134
    +48   name_off      -> the dictionary's own name (`high` x67, `low` x67)

then, from `name_off + pad4(len(name) + 1)`, one record per wave::

    rec+0    id_off     -> this wave's 16-byte uid; the NEXT record is +16 on
    rec+4    name_off   == rec + 104 on every wave in the corpus
    rec+16   rate       32000 for engine and exhaust; see RATES
    rec+24   length     the wave's ADPCM bytes

**A wave record states where its samples are, at `rec+76`.** It is the byte
offset from the start of the payload, on **18,756 of 18,756** waves over all
3,196 banks. Nothing else fits: read as an absolute offset it scores 0, and
as a block or sample index it scores 3,196 — one per bank, which is just the
first wave of each sitting at zero, where every reading agrees.

**That field was missed twice, and both misses are the same mistake.** The
search that concluded *"a wave record does not say where its samples are"*
was correct arithmetic over wrong inputs: it looked for
`header + sum(lengths[:i])`, which the audio recovery later showed lands on
the wrong block for 506 of Burnout 3's 630 looped waves. Re-run against the
real offsets, the identical search returns 627 of 627 on the first field it
tries. A negative result is only as good as the positive control behind it,
and there was none.

So the reader takes `+76`. The **placement policy** below is what produced
those values and is what the writer reproduces::

    offset[0] = header
    offset[i] = align(offset[i - 1] + length[i - 1], 128)

**128 bytes, and the file is its own witness twice over.** A looped wave's
first ADPCM block carries flag `6`, which is a fact about the payload's bytes
and owes nothing to the record table, so a wrong placement disagrees with the
file. Over the codec's whole reach — **3,196 banks** — there are **5,768**
flag-6 blocks, every one of them is a computed wave start, and **no computed
start of a looped wave lacks one**. Both directions, zero exceptions; and the
stored `+76` agrees with the computed offset on all 18,756. The
running-sum rule scored **68 right and 103 wrong** on the 67 Burnout 3
vehicle banks where the count of loop starts equals the count of waves;
aligning to 16, 32, 64, 256, 512, 1,024 or 2,048 scored 68/103, 84/87,
114/57, 98/73, 72/99, 67/104 and 67/104. Only 128 scored **171 and 0**.

128 bytes is eight ADPCM blocks, which is the granularity an SPU2 DMA
transfer works in — so the number is what the hardware would predict, and
that is a reason to believe it rather than the evidence for it.

**The gap between one wave and the next is zeros.** 2,946 of the 2,980 gap
blocks in Burnout 3's vehicle banks are sixteen zero bytes, and the tail past
the last wave is all-zero and a multiple of 128 in every one of the 134. So a
writer that has to move a wave knows what to put behind it, and is not
guessing.

TWO BOUNDS THE FILE STATES ABOUT ITSELF
----------------------------------------
`len(file) == header + payload` on **134 of 134**, and the payload reserves
space past its last wave. **That reserve is smaller than it was reported to
be**, and the difference is the alignment: the earlier figure, *"144 to 2,640
bytes"*, was `payload - sum(lengths)`, which counts every inter-wave pad as
if it were free. Under the placement rule above the free space is what lies
past the last wave's aligned end, and it is a multiple of 128 — measured 0 to
1,664 bytes over the 134, all-zero in every one.

`build()` enforces the file's own bound: the last wave's aligned end may not
pass `payload`. A writer that keeps to it produces a file of exactly the
original length with every byte outside the payload where it was.

THE WRITER IS THE LEDGER RUN BACKWARDS
---------------------------------------
`spans()` names every byte: head, dictionary name, and per wave a record, a
name and a uid, then slack and payload. Those regions **tile all 134 files
with 0 gaps and 0 overlaps**, and concatenating them reproduces every file
byte for byte — which is what makes `build()` a substitution rather than a
reconstruction. An earlier hand-written rebuild scored 51 of 134 and reported
*"differs at 68"*; the ledger formulation was right on its first run, because
a byte that belongs to no region is a defect the model reports before any
comparison happens.

HOW FAR IT REACHES
------------------
Written for Burnout 3 and measured across the corpus: the codec **claims
3,196 files carrying 18,756 waves** — Burnout 3 1,200, Burnout Revenge
1,492, Burnout Dominator 504 — and `build()` reproduces every one of them
byte-exact, both with no replacement and with every wave handed its own
bytes. It **declines every Xbox and every PSP build and raises on none**:
Xbox banks are big-endian, and PSP reuses the extension for a ~200-byte
descriptor pointing into EA's BNKl banks. Both refusals are facts about
those files.

State the denominator with the number. **134** is this sprint's subject --
the Burnout 3 NTSC-U PS2 vehicle banks, which is where the layout, the
bounds and the writer's controls were measured — and **3,196** is the
codec's reach. Neither figure is the other.

**Re-measured 2026-09-03, and `.awd` joined the reach it always had.** The
paragraph above is `.hwd`/`.lwd` only, and it reproduced exactly on that day:
**3,196 of 5,930** held `.hwd`/`.lwd` yield a bank with waves, carrying
**18,756** of them, split 1,598 `.hwd` / 1,598 `.lwd`. The third role name was
never in `Codec.ext`, so no surface that asks the codec what it reads could
see it. Over all **3,187** held `.awd` (`os.walk` of `Reversing/Source
Files`): **2,433** yield a bank with waves carrying **30,437** waves, 749
reduce to a zero-wave bank and 5 refuse the tiling test. So the codec's reach
is **5,629 banks and 49,193 waves over 9,117 held files**, and 3,196/18,756 is
the two-extension figure inside it.

The 754 `.awd` it does not read are named rather than rounded off: **745 are
Xbox** (every Burnout 3 and Revenge Xbox build; *superseded 2026-10-23, see
THE XBOX BANKS below: they read, and carry 16-bit PCM*), 4 are PS2 prototype files
(3 in Burnout 3's 2004-06-08 build, 1 in Revenge's 2005-07-14), and 5 are
Criterion's **Black** (August 2005 prototype), held under `Reference Only`.
On PS2 Burnout builds the codec reads **2,433 of 2,437**.

Black's five are the only `.awd` in the whole corpus that `read()` refuses
outright — on the **tiling** test — rather than reducing to an empty bank,
and that is a finding about the extension rather than about the codec: a
`.awd` on a non-Burnout Criterion PS2 title is not automatically this layout.
Nothing is claimed here about what it is instead; the file was refused, not
diagnosed.

**And the `+76` invariant now stands on a second population.** `read()`
refuses a bank whose stated offset disagrees with the 128-byte placement, so
every one of those 30,437 `.awd` waves agreed — the same property the field
was established on, re-measured on files that took no part in establishing
it. Total: **49,193 of 49,193**.

THE XBOX BANKS (2026-10-23)
---------------------------
**"Xbox banks are big-endian" (above) was wrong, and so was "declines every
Xbox build".** Every one of the 1,883 Burnout 3 and Revenge Xbox
`.awd`/`.hwd`/`.lwd` was in fact *read* — the head is the same
little-endian one — and reduced to a bank of **zero waves**, which is why
`validate` failed every one with `BANK_EMPTY` and the Explorer played
nothing. The cause was one field: an Xbox wave record is **4 bytes longer**,
so its name sits at `rec + 108`, not `rec + 104`, and the `name_off ==
rec + NAME_AT` test that ends the record walk stopped on the first record.

Measured over all 1,883 [observed / decoded]::

    rec+4    name_off   == rec + 108 on every wave of 1,880 banks (16,667
                        waves); rec + 112 on the other 3 (see below)
    rec+16   rate       stated per wave, as on PS2
    rec+20   1          (0 on all 49,193 PS2-layout waves)
    rec+24   length     the wave's sample bytes
    rec+28   16, 1      bits per sample and channels, on all 16,667
                        (4 and 1 on all 49,193 PS2-layout waves: the
                        RwaWaveFormat bit depth)
    rec+76   offset     from the payload start, as on PS2
    rec+80   rec + 104  a self-pointer (0 on PS2)

**The samples are 16-bit little-endian PCM, not Xbox ADPCM.** Decoded as
PCM16, Burnout 3 NTSC-U Xbox waves correlate with their PS2 twins (same
bank path, same wave name, VAG-decoded) at lag 0 with **r > 0.9 on 599 of
600** pairs compared, median r = 1.000; the stated rates agree on 1,574 of
1,575 same-name pairs, and the sample counts agree to within the PS2
encoder's 28-sample block padding (`Tracks/AS/C1_V1/SOUND.AWD`:
`woodenboxh22` 8,656 against 8,680). Read as Xbox ADPCM the same bytes fail
on the fourth block with a step index of 248 [decoded]. The tests repeat
the twin comparison on one bank.

**Waves start on a 144-byte boundary**, the Xbox's own placement policy:
the stated `+76` offsets equal `align(previous end, 144)` on **14,787 of
14,787** wave-to-wave transitions, and `read()` checks them exactly as it
checks the PS2 rule. 144 is `lcm(16, 36)`, a VAG block and an Xbox ADPCM
block — a reason to believe the number, not the evidence for it.

**The record length belongs to the bank, not the platform** (constants
`LAYOUTS`): the 108-byte PCM record is also on one Burnout Revenge PS2
prototype bank, a 108-byte *VAG* record on three Burnout 3 PS2 prototype
banks, and a 112-byte PCM record on three Burnout 3 Xbox prototype banks,
which are what read to zero waves under the first version of this fix. So
every one of the 1,883 Xbox banks now carries waves (16,670 in all), and so
do 4 PS2 prototype banks and the 140 Xbox demo duplicates under `Reference
Only` that read empty before. Every bank whose reading changed rebuilds
byte for byte, both with no replacement and with each wave handed its own
bytes; the 5,629 PS2 banks that read before read identically.

A writer for the PCM banks takes PCM16 (`replace_wave`); `build` refuses
raw replacement bytes for a PCM bank unless told they are PCM16, so a
PS2-shaped (VAG) replacement cannot be written into a PCM bank.

THE PSP FILES (2026-10-23)
--------------------------
The 1,692 Burnout Legends PSP `.hwd`/`.lwd` are not wave banks at all: they
are directories into EA `BNKl` banks, 16 bytes a record, and
`codecs.pspwave` reads them. `read()` still refuses them (they are not this
container); `WaveBankCodec.parse` hands such a file to the registered
`pspwave` codec, so the codec that owns the extensions opens it, outlines
it and plays its sounds from the paired `.hdt`/`.ldt`. It asks the registry
rather than importing the module, so this file registers nothing on
another's behalf: where `pspwave` is not registered the refusal is the one
this codec always gave.

WHAT IS NOT CLAIMED
-------------------
Nothing here has run. A bank this module writes has been read back and
compared; it has not been played, and `model.encoders` grades it accordingly.
The engine's own allocation is not modeled either, which is exactly why
growth past the declared payload is refused rather than attempted.
"""
import collections
import struct

from ..core import spans as spans_mod
from ..validate.framework import Checker
from .base import Codec, get_codec, register
from . import rwaudio
from ..core.counts import counted

__all__ = ["Bank", "BankWave", "read", "build", "replace_wave",
           "decode_wave", "WaveBankCodec", "REFUSALS", "RATES"]

#: The sample payload starts here on all 134 corpus banks. Read from the file
#: rather than assumed — this is the value it carries, not a constant.
TYPICAL_HEADER = 2048

#: `rec + NAME_AT` is where a wave record's name sits, and the record's own
#: `name_off` equals it on every wave in the corpus. A record whose pointer
#: disagrees is not this layout and `read` refuses it.
NAME_AT = 104

#: Bytes between one record's `id_off` and the next record.
UID_SIZE = 16

#: Sample rates, measured by wave family over all 134 banks. Quoted so a
#: conversion contract has numbers rather than a habit: engine and exhaust are
#: 32,000 on every vehicle, and only the gear and turbine families differ.
RATES = {
    "eng": (32000,), "ex": (32000, 4000), "dum": (32000,), "c9": (32000,),
    "rev": (32000,), "gear": (20000, 44100),
    "tur": (22000, 28002, 28008, 28012),
}

#: Why a write is refused, and each is a property of the file or of what is
#: not modeled — never an unimplemented case. `model.ladder`'s rule.
REFUSALS = collections.OrderedDict((
    ("unknown-wave",
     "the bank has no wave of that name; `Bank.names()` lists what it has"),
    ("not-adpcm-blocks",
     "PS2 SPU2 ADPCM is 16-byte blocks and the replacement is not a whole "
     "number of them. `rwaudio.encode_vag` produces them"),
    ("payload-overrun",
     "the replacement would push the bank's waves past the payload size the "
     "file declares for itself. Growing the file would change its length, "
     "and nothing here has modeled how the engine allocates for it"),
    ("not-a-bank",
     "the regions this module models do not tile the file, so it is not the "
     "layout described here and a write would be guesswork"),
    ("pcm-bank",
     "this is an Xbox bank, whose waves are 16-bit PCM, and the replacement "
     "was not declared as PCM16; `replace_wave` encodes for the bank it is "
     "given"),
    ("not-pcm16-samples",
     "16-bit PCM is two bytes a sample and the replacement is an odd number "
     "of bytes"),
    ("loop-not-modeled",
     "where an Xbox PCM wave keeps its loop is not modeled, so a loop "
     "cannot be written into one"),
    ("format-not-modeled",
     "the wave record states a bit depth or channel count no corpus bank of "
     "this layout uses"),
))


class BankWaveError(ValueError):
    """A refusal about the file or the request. Never a defect in the SDK."""

    def __init__(self, kind, detail=""):
        self.kind = kind
        text = REFUSALS.get(kind, kind)
        ValueError.__init__(self, "%s%s" % (text,
                                            (" (%s)" % detail) if detail
                                            else ""))


class BankWave(object):
    """One wave: its record, its name, its uid and its samples."""

    __slots__ = ("index", "name", "rate", "length", "record_offset",
                 "name_offset", "id_offset", "data_offset", "bits",
                 "channels")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))

    @property
    def blocks(self):
        return self.length // rwaudio.VAG_BLOCK

    @property
    def pcm_samples(self):
        """Samples of a 16-bit PCM (Xbox) wave."""
        return self.length // 2

    def __repr__(self):
        return "BankWave(%r, %d Hz, %d B)" % (self.name, self.rate or 0,
                                              self.length or 0)


class Bank(object):
    """A `.HWD`/`.LWD` wave bank, with every byte accounted for."""

    __slots__ = ("blob", "header", "payload", "uuid", "name", "waves",
                 "first_record", "slack_at", "layout")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))
        self.waves = list(kw.get("waves") or ())
        self.layout = kw.get("layout") or PS2

    @property
    def align(self):
        return LAYOUTS[self.layout]["align"]

    @property
    def name_at(self):
        return LAYOUTS[self.layout]["name_at"]

    @property
    def is_pcm(self):
        return LAYOUTS[self.layout]["pcm"]

    def names(self):
        return [w.name for w in self.waves]

    def find(self, name):
        for wave in self.waves:
            if wave.name == name:
                return wave
        return None

    def used(self):
        """Payload bytes the waves occupy, **pads included**.

        The distance from the payload's start to the aligned end of the last
        wave. It is not `sum(lengths)`: the inter-wave padding is space a
        wave's neighbor cannot have, so counting it as free was what made
        the old `free()` too generous by up to 2,496 bytes.
        """
        if not self.waves:
            return 0
        last = self.waves[-1]
        return last.data_offset + last.length - self.header

    def declared(self):
        """`sum(lengths)` — the waves' own bytes, without their padding."""
        return sum(w.length for w in self.waves)

    def free(self):
        """Payload bytes past the last wave's own bytes. 48..2,000.

        **Two different reserves, and the superseded figure measured a
        third.** This one is `payload - (end of the last wave)`, which is what
        a wave may grow into: 48 to 2,000 bytes over Burnout 3's 134 vehicle
        banks, median 1,168. The space past the last wave's *aligned* end is
        0 to 1,664 and always a multiple of 128. The old
        `payload - sum(lengths)` reported 144 to 2,640 because it counted
        every inter-wave pad as free, and no wave could ever have had it.
        """
        return self.payload - self.used()

    def room_for(self, wave):
        """The largest length `wave` may take without overrunning `payload`.

        **Not `wave.length + free()`.** Every wave starts on a 128-byte
        boundary, so growing one that is not the last moves each later wave
        by `align(new) - align(old)` — a multiple of 128 — and the bytes
        between `align(new)` and `new` are padding the wave gets for free.
        The last wave has nothing after it and simply runs to the end of the
        payload.

            last       length + free()
            otherwise  the largest L with align(L) <= align(length) + free()

        A wave may also shrink to nothing, which the encoder refuses for its
        own reasons; this answers only about the container.
        """
        free = self.free()
        if not self.waves or wave.index == self.waves[-1].index:
            return wave.length + free
        ceiling = _align(wave.length, self.align) + free
        return ceiling - (ceiling % self.align)


    def samples_of(self, wave):
        return self.blob[wave.data_offset:wave.data_offset + wave.length]

    def __repr__(self):
        return "Bank(%r, %d waves, %d/%d payload bytes)" % (
            self.name, len(self.waves), self.used(), self.payload)


#: Where a wave record states its own data offset, measured from the start
#: of the payload. 18,756 of 18,756; see the module docstring for why this
#: took two attempts to find.
DATA_OFFSET_AT = 76

#: **Waves start on a 128-byte boundary.** Not a preference and not the ADPCM
#: block size — a measurement. See the module docstring: 5,768 of 5,768 loop
#: starts across 3,196 banks, in both directions, and 128 is the only value in
#: {16, 32, 64, 128, 256, 512, 1024, 2048} with no counter-example.
DATA_ALIGN = 128

#: The two record layouts, told apart by where the first record's name is.
#: PS2: name at rec+104, SPU2 ADPCM, 128-byte placement. Xbox (2026-10-23):
#: name at rec+108, 16-bit LE PCM, 144-byte placement; see the module
#: docstring's THE XBOX BANKS for the measurements.
#:
#: **The layout is the record's, not the platform's.** The 108-byte record
#: with 16-bit PCM is on every Xbox bank, and also on one Burnout Revenge PS2
#: prototype bank (2005-07-14, `TRACKS/US/S7_V1/SOUND.AWD`); a 108-byte
#: record with 4-bit VAG is on three Burnout 3 PS2 prototype banks
#: (2004-06-08, `SOUND/IDENT0-2.AWD`), one wave each, so their placement rule
#: is never exercised and is taken as the PS2 one, which `read()`'s offset
#: check would refuse if a second wave disagreed. A 112-byte record with
#: 16-bit PCM is on the three Burnout 3 Xbox prototype banks of the same
#: month (2004-06-22, `sound/Ident0-2.awd`), one wave each, placement taken
#: as the Xbox one on the same terms.
PS2, XBOX, PS2_LONG, XBOX_LONG = "ps2", "xbox", "ps2-108", "xbox-112"
XBOX_NAME_AT = 108
XBOX_DATA_ALIGN = 144
LAYOUTS = {
    PS2: {"name_at": NAME_AT, "align": DATA_ALIGN, "pcm": False},
    XBOX: {"name_at": XBOX_NAME_AT, "align": XBOX_DATA_ALIGN, "pcm": True},
    PS2_LONG: {"name_at": XBOX_NAME_AT, "align": DATA_ALIGN, "pcm": False},
    XBOX_LONG: {"name_at": 112, "align": XBOX_DATA_ALIGN, "pcm": True},
}
#: `(name_at, bits, channels)` of a bank's first wave record -> its layout,
#: for the records longer than the PS2 retail 104: 16-bit mono at 108 on
#: 16,667 of 16,667 Xbox waves; 4-bit mono at 108 and 16-bit mono at 112 on
#: the six prototype waves named above.
LONG_FORMATS = {(108, 16, 1): XBOX, (108, 4, 1): PS2_LONG,
                (112, 16, 1): XBOX_LONG}


def _align(n, to=DATA_ALIGN):
    return (n + to - 1) // to * to


def _pad4(n):
    return (n + 3) & ~3


def _cstring(blob, off):
    end = blob.index(b"\x00", off)
    return blob[off:end].decode("latin-1")


def read(blob):
    """`Bank` from the bytes, or `BankWaveError`. Reads; never writes."""
    if blob is None or len(blob) < 64:
        raise BankWaveError("not-a-bank", "%d bytes" % len(blob or b""))
    try:
        u = lambda o: struct.unpack_from("<I", blob, o)[0]
        header, payload, name_off = u(8), u(20), u(48)
        if not 0 < name_off < header <= len(blob):
            raise BankWaveError("not-a-bank",
                                "header %d, name at %d" % (header, name_off))
        name = _cstring(blob, name_off)
        rec = name_off + _pad4(len(name) + 1)
        first_record = rec
        # **Which layout, from the first record.** Its name pointer says how
        # long a record is; nothing else in the head differs between the two.
        layout = PS2
        long_format = None
        for longer in (108, 112):
            if (rec + longer + UID_SIZE <= header
                    and u(rec + 4) == rec + longer):
                long_format = (blob[rec + 28], blob[rec + 29])
                layout = LONG_FORMATS.get((longer,) + long_format)
                if layout is None:
                    raise BankWaveError(
                        "format-not-modeled",
                        "the first wave's %d-byte record states %d bits and "
                        "%s, a combination no corpus bank uses"
                        % (longer, long_format[0],
                           counted(long_format[1], "channel")))
                break
        name_at, align = (LAYOUTS[layout]["name_at"],
                          LAYOUTS[layout]["align"])
        waves, at, index = [], header, 0
        while rec + name_at + UID_SIZE <= header:
            id_off, wave_name_off = u(rec), u(rec + 4)
            if wave_name_off != rec + name_at:
                break
            wave_name = _cstring(blob, wave_name_off)
            rate, _zero, length = struct.unpack_from("<3I", blob, rec + 16)
            bits, channels = blob[rec + 28], blob[rec + 29]
            if long_format is not None and (bits, channels) != long_format:
                raise BankWaveError(
                    "format-not-modeled",
                    "wave %d states %d bits and %s and the first "
                    "wave %d and %d; no corpus bank mixes them"
                    % ((index, bits, counted(channels, "channel"))
                       + long_format))
            # **The file says where its own samples are; the policy says
            # where they SHOULD be. Take the first and check the second.**
            # Two independent measurements that disagree mean this is not the
            # container this module models, and a bank that plays the wrong
            # bytes is worth refusing.
            stated = u(rec + DATA_OFFSET_AT) + header
            if stated != at:
                raise BankWaveError(
                    "offset-disagrees",
                    "wave %d states its data at payload+%d and the %d-byte "
                    "placement puts it at payload+%d"
                    % (index, stated - header, align, at - header))
            waves.append(BankWave(
                index=index, name=wave_name, rate=rate, length=length,
                record_offset=rec, name_offset=wave_name_off,
                id_offset=id_off, data_offset=at, bits=bits,
                channels=channels))
            # **Aligned, not accumulated.** `at += length` put 506 of the 630
            # looped waves in Burnout 3's vehicle banks 1 to 43 blocks before
            # their real first sample — and the first wave of every bank at
            # block 0 regardless, which is why every earlier check passed.
            #
            # **From the payload's start, not the file's.** The two agree on
            # PS2, where the header is a multiple of 128; the Xbox header is
            # 4,096 and its 144-byte grid starts at the payload.
            at = header + _align(at - header + length, align)
            rec = id_off + UID_SIZE
            index += 1
    except (struct.error, ValueError) as exc:
        if isinstance(exc, BankWaveError):
            raise
        raise BankWaveError("not-a-bank", "%s: %s" % (type(exc).__name__,
                                                      exc))
    bank = Bank(blob=blob, header=header, payload=payload, uuid=blob[24:40],
                name=name, waves=waves, first_record=first_record,
                slack_at=rec, layout=layout)
    problem = _tiles(bank)
    if problem:
        raise BankWaveError("not-a-bank", problem)
    return bank


def _regions(bank):
    """`[(start, end, label)]` covering the file. The writer's own order."""
    out = [(0, bank.first_record - _pad4(len(bank.name) + 1), "head"),
           (bank.first_record - _pad4(len(bank.name) + 1), bank.first_record,
            "dictionary name")]
    name_at = bank.name_at
    for wave in bank.waves:
        out.append((wave.record_offset, wave.record_offset + name_at,
                    "wave %d record" % wave.index))
        out.append((wave.record_offset + name_at, wave.id_offset,
                    "wave %d name" % wave.index))
        out.append((wave.id_offset, wave.id_offset + UID_SIZE,
                    "wave %d uid" % wave.index))
    out.append((bank.slack_at, bank.header, "record slack"))
    out.append((bank.header, len(bank.blob), "payload"))
    return out


def _tiles(bank):
    """`""` when the regions tile the file. **Checked before any write.**"""
    at = 0
    for start, end, label in _regions(bank):
        if start != at:
            return ("%s %s at %d, expected %d"
                    % ("gap before" if start > at else "overlap at", label,
                       start, at))
        if end < start:
            return "%s has a negative extent" % label
        at = end
    if at != len(bank.blob):
        return "the regions stop %d bytes short" % (len(bank.blob) - at)
    if bank.header + bank.payload != len(bank.blob):
        return ("the declared payload (%d) and the header (%d) do not sum to "
                "the file's length (%d)"
                % (bank.payload, bank.header, len(bank.blob)))
    return ""


def spans(bank):
    """The byte ledger, for `Codec.spans` and for anybody auditing a write.

    **This raised `TypeError` on every bank in the corpus until 2026-08-31**,
    because it passed `name=label` and `core.spans.Span` has no such field --
    the label belongs in the *owner*, which is how all eleven other codecs
    that build a ledger spell it. Fifth instance of the class `m2v.outline`,
    `png.spans`, `mvi.outline` and this module's own `validate` are the other
    four: a misspelled member that no static check catches and that only
    fires when a real file reaches it.

    It stayed hidden because `tools.capability` walks `validate` before
    `spans`, and `validate` was raising first — so **fixing S-11 is what
    exposed this**, in the same module, the same afternoon. A defect behind a
    defect is not a rare shape; it is what a crash on stage N does to stage
    N+1.
    """
    ledger = spans_mod.SpanLedger(len(bank.blob), "rwaudiobank")
    for start, end, label in _regions(bank):
        if end > start:
            ledger.own(start, end - start, "rwaudiobank/%s" % label)
    return ledger


def build(bank, replacements=None, pcm16=False):
    """The bank's bytes with named waves substituted. Refuses, never guesses.

    `pcm16` says the replacement bytes are 16-bit LE PCM. An Xbox bank
    (`bank.is_pcm`) refuses replacements without it, because the bytes alone
    cannot say whether they are PCM or a PS2 caller's VAG; a PS2 bank refuses
    it, for the same reason the other way round.

    `replacements` is `{wave name: ADPCM bytes}`. A replacement may be
    shorter or longer than the wave it replaces; what it may not do is push
    the total past the payload size the file declares, because the file's
    length is `header + payload` on every bank measured and growing it would
    change a number nothing here has modeled the engine reading.

    **Identity is the property to check first.** `build(bank)` with no
    replacements, and `build(bank, {name: bank.samples_of(wave)})`, must both
    return the original bytes — the first proves the ledger is complete and
    the second proves the writer does not invent. A writer that merely copies
    passes the first; only a real edit catches what it fails to write.
    """
    replacements = dict(replacements or {})
    for name, data in replacements.items():
        if bank.find(name) is None:
            raise BankWaveError("unknown-wave", name)
        if bank.is_pcm:
            if not pcm16:
                raise BankWaveError("pcm-bank", name)
            if len(data) % 2:
                raise BankWaveError("not-pcm16-samples",
                                    "%s is %d bytes" % (name, len(data)))
            continue
        if pcm16:
            raise BankWaveError("not-adpcm-blocks",
                                "%s was declared PCM16 and this PS2 bank "
                                "holds SPU2 ADPCM" % name)
        if len(data) % rwaudio.VAG_BLOCK:
            raise BankWaveError("not-adpcm-blocks",
                                "%s is %d bytes" % (name, len(data)))
    lengths = [len(replacements[w.name]) if w.name in replacements
               else w.length for w in bank.waves]
    # **The bound is the aligned extent, not the sum of the lengths.** Each
    # wave starts on a 128-byte boundary, so lengths that sum under the
    # payload can still overrun it once the pads are counted — and the old
    # check, which compared `sum(lengths)`, would have let them.
    at = bank.header
    offsets = []
    for length in lengths:
        offsets.append(at)
        at = bank.header + _align(at - bank.header + length, bank.align)
    wanted = (offsets[-1] + lengths[-1] - bank.header) if lengths else 0
    if wanted > bank.payload:
        raise BankWaveError(
            "payload-overrun",
            "%d bytes wanted once every wave sits on its %d-byte boundary, "
            "%d declared, %d free"
            % (wanted, bank.align, bank.payload, bank.free()))

    out = bytearray(bank.blob)
    # 1. the records, in place: `length` and the stated data offset. Both,
    #    because a writer that moved the samples and left `+76` behind would
    #    produce a bank this reader accepts and the console plays wrong.
    for wave, length, off in zip(bank.waves, lengths, offsets):
        struct.pack_into("<I", out, wave.record_offset + 24, length)
        struct.pack_into("<I", out, wave.record_offset + DATA_OFFSET_AT,
                         off - bank.header)
    # 2. the payload, rebuilt wave by wave at the ALIGNED offsets. Bytes no
    #    wave claims keep whatever the file had there, which is what makes an
    #    unmodified rebuild byte-identical — pads and reserve included. The
    #    one exception is a wave that shrank in place: its vacated tail is
    #    zeroed, because zero is what retail writes between waves and because
    #    a decoder walking the flag chain would otherwise still meet the dead
    #    wave's last frames.
    payload = bytearray(bank.blob[bank.header:])
    zero = bytes(1)
    for wave, length, off in zip(bank.waves, lengths, offsets):
        data = replacements.get(wave.name)
        if data is None:
            data = bank.blob[wave.data_offset:wave.data_offset + wave.length]
        rel = off - bank.header
        was_rel, was_len = wave.data_offset - bank.header, wave.length
        if rel == was_rel and length < was_len:
            payload[rel + length:rel + was_len] = zero * (was_len - length)
        payload[rel:rel + length] = data
    out[bank.header:] = payload
    return bytes(out)


def replace_wave(blob, name, samples, loop=None):
    """PCM in, a whole bank out. The one call a sound author needs.

    `samples` is signed 16-bit mono PCM at the wave's own rate --
    **resampling is not done here**, because a resampler nobody has measured
    against the console is an invention, and `RATES` states what each family
    ships so a caller can convert deliberately.
    """
    bank = read(blob)
    wave = bank.find(name)
    if wave is None:
        raise BankWaveError("unknown-wave", name)
    if bank.is_pcm:
        if loop is not None:
            raise BankWaveError("loop-not-modeled", name)
        return build(bank, {name: struct.pack("<%dh" % len(samples),
                                              *samples)}, pcm16=True)
    start, end = (loop or (None, None))
    return build(bank, {name: rwaudio.encode_vag(samples, start, end)})


def decode_wave(bank, wave, label=""):
    """One wave as a `Waveform`: SPU2 ADPCM on PS2, 16-bit LE PCM on Xbox."""
    data = bank.samples_of(wave)
    rate = wave.rate or 22050
    if bank.is_pcm:
        return rwaudio.decode_pcm16(data, label or wave.name, rate, 1, "<")
    return rwaudio.decode_vag(data, label or wave.name, rate, 1)


@register
class WaveBankCodec(Codec):
    name = "rwaudiobank"
    #: **`.awd` was added 2026-09-03; it read `(".hwd", ".lwd")` before.**
    #: The three extensions are one container under three role names -- this
    #: module's own `magic` note said so (*"`.awd` shares the family"*),
    #: `core.formats`'s `.hwd` row says so (*"the same container as `.awd` at
    #: high detail -- the high/low pair is a role, not a format"*), and
    #: `core.ecology`'s `wave-dictionary` concept projects all three. Only
    #: `Codec.ext` disagreed, and two surfaces read it:
    #:
    #:   * `core.formats._registry_codecs` derives the catalog's `codec`
    #:     field from `Codec.ext` **only**, so the `.awd` row kept the
    #:     hand-written `None` the derivation exists to abolish; and
    #:   * `codecs.base.identify` then refused the codec's own structural
    #:     match, because *"a structural sniff may not override the format
    #:     catalog"* and the catalog named no codec for `.awd`.
    #:
    #: Measured over every `.awd` in the corpus (3,187 files, `os.walk` of
    #: `Reversing/Source Files`, 2026-09-03): `codecs.base.identify` returned
    #: **None on 3,187 of 3,187** while `read()` produced a bank with waves on
    #: **2,433** of them, and `core.identify.verdict` called those same 2,433
    #: a **mismatch** -- `_names_it` asks the codec for its extensions, so the
    #: Explorer was accusing Criterion of misnaming files this codec reads.
    #: One tuple entry repairs all three surfaces; nothing else changed.
    ext = (".awd", ".hwd", ".lwd")
    platform = "ps2"
    title = "RenderWare Audio wave bank (fixed-up image)"
    # **An ecology ID, not its family.** `core.ecology` defines
    # `("wave-dictionary", "audio", "Wave dictionary and bank")` — the first
    # is the id and the second is the family this codec was declaring. The
    # `concept` field is a pointer INTO ecology, not a second copy of it, and
    # a `.HWD`/`.LWD` pair is exactly a wave dictionary and its bank.
    concept = "wave-dictionary"
    #: 134 of 134 Burnout 3 NTSC-U PS2 vehicle banks rebuild byte-exact
    #: through `build()` with no replacements, and through a replacement of
    #: every wave by its own bytes.
    round_trip_proven = True

    #: **Deliberately no `magic`.** The first word is constant over the
    #: corpus and is a runtime-looking value rather than a signature, and
    #: `.awd` shares the family; `sniff` asks whether this module's own
    #: regions tile the file, which is the property a writer depends on and
    #: the one no other layout satisfies by accident.
    magic = None

    def sniff(self, blob):
        try:
            bank = read(blob)
        except (BankWaveError, ValueError, struct.error):
            return False
        return bool(bank.waves)

    def previews(self, obj, ctx=None):
        """One `preview.AudioTrack` per wave, so the Audio tab has content.

        **This returned `{}` for every `.HWD` and `.LWD` in the game.** The
        base class's default is "most formats have structure and no picture",
        which is not true of a wave bank: `codecs.rwaudio.decode_vag` decodes
        these very bytes, `tools.audiopanel` already draws, plays and exports
        an `AudioTrack`, and `rwstream` has emitted them for streamed audio
        all along. So a modder could replace a car's engine note and had no
        way to hear the stock one, or their own, anywhere in the product --
        which is most of what was left of "there is no sound editor" (F-1).

        A wave that will not decode still becomes a row carrying the reason,
        which is the contract `rwstream._audio_track` already honors: a
        silent omission is the thing being fixed.
        """
        from ..core import preview
        directory = self._directory_codec(obj)
        if directory is not None:
            return directory.previews(obj, ctx)
        bank = obj if isinstance(obj, Bank) else None
        if bank is None:
            return {}
        # **Deferred since 2026-10-23.** The Xbox track banks are 0.5-1 MB of
        # PCM each, and a bank's tracks used to be decoded the moment it
        # opened; `AudioTrack` takes a loader for exactly this. The duration
        # column is the block (or sample) arithmetic, which needs no decode.
        tracks = []
        for wave in bank.waves:
            data = bank.samples_of(wave)
            rate = wave.rate or 22050
            blocks, samples, cut = wave.blocks, wave.pcm_samples, ""
            if len(data) < (wave.length or 0):  # what is there, not what was
                blocks, samples = len(data) // 16, len(data) // 2
                cut = " The file ends before this sound does."
            if bank.is_pcm:
                frames, kind = samples, "PCM16"
                note = ("16-bit PCM from an Xbox RenderWare Audio bank "
                        "(measured against the PS2 twin's waves). The game "
                        "asks for the sound by this name.")
            else:
                frames, kind = blocks * rwaudio.VAG_SAMPLES, "VAG"
                note = ("Decoded from PS2 SPU2 4-bit ADPCM. The game asks for "
                        "the sound by this name.")
            tracks.append(preview.AudioTrack(
                "%s / %s" % (bank.name or "bank", wave.name),
                waveform=(lambda w=wave: decode_wave(bank, w)),
                decodable=bool(data), note=note + cut,
                columns=(kind, "%d Hz" % (wave.rate or 0), 1,
                         "%.2f s" % (frames / float(rate)),
                         "%d" % len(data),
                         "%d free" % bank.room_for(wave)),
                offset=wave.data_offset, size=wave.length,
                raw=data, obj=wave))
        tracks = preview.name_tracks(tracks, [w.name for w in bank.waves])
        return {preview.AUDIO: tracks} if tracks else {}

    @staticmethod
    def _directory_codec(obj):
        """The `pspwave` codec when `obj` is one of its directories."""
        if isinstance(obj, Bank) or obj is None:
            return None
        codec = get_codec("pspwave")
        return codec if codec is not None and hasattr(obj, "records") \
            else None

    def parse(self, blob, ctx=None):
        """A RenderWare Audio bank, or a Burnout Legends PSP directory.

        The PSP `.hwd`/`.lwd` are 16-byte-record directories into EA banks
        (module docstring, THE PSP FILES). `read()` refuses them; the
        registered `pspwave` codec reads them, and this codec dispatches to
        it for every later stage. Without `pspwave` the refusal stands.
        """
        try:
            return read(blob)
        except BankWaveError as exc:
            if exc.kind != "not-a-bank":
                raise
            codec = get_codec("pspwave")
            if codec is None:
                raise
            try:
                from . import pspwave as _pspwave
                return _pspwave.read(blob, _pspwave.SHORT)
            except ValueError:
                raise exc

    def validate(self, obj, ctx=None):
        """model → Report, like every other codec in this package.

        **This returned a bare `[(code, message)]` list until 2026-08-31, and
        that was not a style difference — it was a crash in the shipped
        product.** The contract is written down three times (`base.py`'s five
        obligations, the `Codec.validate` default, and `SDK_SPEC.md` @2 and
        @3), 27 of the 28 registered codecs honored it, and this one did not.
        Nothing mechanical checked, so nobody found out until a consumer
        dereferenced the result:

            capability.py:189    report.issues      AttributeError
            explorer_gui.py:733  report.warnings()  AttributeError

        The second is the one that mattered. It runs inside
        `OpenAsset.__init__`, so the asset never finished constructing and
        **the Explorer could not open a Burnout 3 wave bank at all** — not a
        degraded pane, the file simply failing to open, on every `.HWD` and
        `.LWD` in the game. `codec_base.attempt` did not catch it either: that
        wraps the *call*, and the dereference happens after it returns.

        Severities come from what the corpus does, not from what reads well.
        `WAVE_RATE_UNSEEN` is a **warning** because it fires on 13 of 13
        retail `.LWD` files — its own message says the corpus ships another
        rate "for that family", and unseen is not malformed. Grading it ERROR
        would set `report.ok` false on every low-detail bank Criterion
        shipped, and `core.diagnostics` would then tell an author not to
        build from the game's own audio. The other two are errors: `sniff`
        already answers `bool(bank.waves)`, so a bank with no waves is not a
        bank, and the 16-byte ADPCM block is an [OBS] invariant measured over
        18,756 of 18,756 waves.
        """
        # **`Checker` takes the claim, not the violation.** `_emit` records
        # when `not cond`, so every argument below is the thing that must be
        # TRUE. Writing the conditions the other way up — which is the
        # natural reading of "error(...)" — put ten ERRORs on all 46 banks
        # in the corpus, including files Criterion shipped.
        directory = self._directory_codec(obj)
        if directory is not None:
            return directory.validate(obj, ctx)
        c = Checker(self.name)
        c.error(bool(obj.waves), "BANK_EMPTY", "this bank declares no waves")
        for wave in obj.waves:
            if obj.is_pcm:
                c.error(wave.length % 2 == 0, "WAVE_NOT_SAMPLE_ALIGNED",
                        "%s is %d bytes, not a whole number of 16-bit "
                        "samples" % (wave.name, wave.length), where=wave.name)
            else:
                c.error(wave.length % rwaudio.VAG_BLOCK == 0,
                        "WAVE_NOT_BLOCK_ALIGNED",
                        "%s is %d bytes, not a whole number of 16-byte ADPCM "
                        "blocks" % (wave.name, wave.length), where=wave.name)
            family = wave.name.split("_")[0] if "_" in wave.name                 else wave.name[:3]
            known = RATES.get(family)
            c.warn(not known or wave.rate in known,
                   "WAVE_RATE_UNSEEN",
                   "%s is %d Hz and the corpus ships %s for that family"
                   % (wave.name, wave.rate, ", ".join(map(str, known or ()))),
                   where=wave.name)
        c.count("waves", len(obj.waves))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        directory = self._directory_codec(obj)
        if directory is not None:
            return directory.spans(obj, blob, ctx)
        # Sealed, as `Codec.spans` promises; the regions tile the file, so
        # sealing adds no span (it was returned unsealed until 2026-10-23).
        return spans(obj).seal()

    def build(self, obj, ctx=None):
        directory = self._directory_codec(obj)
        if directory is not None:
            return directory.build(obj, ctx)
        return build(obj)

    def outline(self, obj, ctx=None):
        from ..core import outline as outline_mod
        directory = self._directory_codec(obj)
        if directory is not None:
            return directory.outline(obj, ctx)
        root = outline_mod.OutlineNode(
            "%s (%d waves)" % (obj.name, len(obj.waves)),
            offset=0, size=len(obj.blob),
            detail="%d of %d payload bytes used, %d reserved%s"
                   % (obj.used(), obj.payload, obj.free(),
                      ", Xbox layout (16-bit PCM)" if obj.is_pcm else ""))
        for wave in obj.waves:
            if obj.is_pcm:
                detail = ("%d Hz, %d bytes, %d PCM16 samples"
                          % (wave.rate or 0, wave.length, wave.pcm_samples))
            else:
                detail = ("%d Hz, %d bytes, %d ADPCM blocks"
                          % (wave.rate or 0, wave.length, wave.blocks))
            root.children.append(outline_mod.OutlineNode(
                wave.name, offset=wave.data_offset, size=wave.length,
                detail=detail, obj=wave))
        return root
