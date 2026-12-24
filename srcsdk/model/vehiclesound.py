r"""
srcsdk.model.vehiclesound — a custom engine note, from a WAV to a wave bank.

    banks   = profile_banks(build_root, "MSCLCAR1")
    offer   = offers(open(hwd, "rb").read())      # what each wave will take
    plan    = plan_replacement(blob, "eng_4317", "engine.wav")
    written = apply(plan)                         # the whole bank, edited
    said    = coherence(esm_block, written)       # does the ESM resolve here?

**The container, the encoder and the writer all existed and no modder could
reach any of them.** `codecs.rwaudiobank` reads and rebuilds 3,196 banks
byte-exact and `replace_wave` takes PCM in and hands a whole bank back; what
was missing was the *contract* — what a person may hand it, what it costs,
and what happens when the answer is no. This module is that contract and
nothing else: it decodes no format, walks no bank, and owns no byte.

**The contract has a second clause, and until 2026-09-03 only the first was
enforced.** A vehicle's voice is a *pair* — a state machine in the `.BGV` and
the two banks beside it — and the halves address each other by wave name.
`profile_banks` has said so since it was written and nothing measured it, so
an authoring pipeline could emit a `.BGV` whose ESM names one car's waves
next to another car's banks and no reader would object. `coherence` at the
foot of this module is that sentence turned into a measurement.

THE SOURCE CONTRACT, AND WHY IT IS THIS NARROW
-----------------------------------------------
**RIFF WAVE, format tag 1 (PCM), 16-bit, one channel, at the wave's own
rate.** Every clause is a measurement rather than a preference:

* *One channel* — all 761 waves in Burnout 3's 134 vehicle banks are mono,
  and the SPU2 voice the ESM addresses is a mono voice.
* *16-bit PCM* — what `rwaudio.encode_vag` takes. Nothing here decodes a
  compressed source: a decoder is a second reader of somebody else's format
  and the failure would land inside this pipeline wearing our name.
* *At the wave's own rate* — `RATES` states what each family ships (engine
  and exhaust 32,000 Hz on every vehicle, the gear family 20,000 or 44,100,
  the turbine 22,000 or ~28,000) and **nothing here resamples**. A resampler
  nobody has measured against the console is an invention, and the wave's
  rate is a field in the bank, so an author converting deliberately is
  converting to a number the file states.

WHAT A VEHICLE WAVE IS, WHICH IS A LOOP
----------------------------------------
Measured over those 761 waves: **flag 7 (`END`) occurs on none of them** --
an engine note does not terminate — and a loop start is `6`
(`LOOP_START|LOOP_REGION`) on 630, never a bare `4`. So a replacement is
written as a loop, and by default the loop is the whole wave, which is
exactly the shape 124 of the 761 carry.

**What is NOT claimed**: 364 of the 761 carry a loop start away from block 0
*and* a loop end away from the last block, with unflagged blocks between --
several regions inside one wave, which is what an ESM addressing twelve
partials of one recording looks like. Reproducing that from a plain WAV is
not something this module attempts, and a replacement of such a wave replaces
all of its regions with one. `MULTI_REGION` says so before anything is
written rather than after it sounds wrong.

THE BUDGET
----------
A bank declares its own payload size and its waves do not fill it: the
reserve runs **48 to 2,000 bytes** over the 134 Burnout 3 banks, median 1,168
(`RESERVE_BYTES`, `RESERVE_MEDIAN`).
(The figure was *"144 to 2,640"* until 2026-08-29, when the placement rule was
corrected — that number counted every inter-wave pad as free, and no wave
could ever have had it. `Bank.room_for` owns the arithmetic now, because
growing a wave that is not the last also moves every wave after it up to its
own 128-byte boundary.) So a replacement may be longer than what it replaces,
and
`codecs.rwaudiobank.build` refuses anything past it — one refusal, measured
in both directions on 134 of 134. Encoded size is `ceil(samples / 28) * 16`,
so the budget converts to a duration the moment the rate is known.

THE XBOX BANKS ARE PCM16, AND THE OFFER SAYS SO (2026-10-24)
-------------------------------------------------------------
`codecs.rwaudiobank` reads the Burnout 3 and Revenge Xbox banks since
2026-10-23: their waves are **16-bit little-endian PCM** on a 144-byte grid,
not SPU2 ADPCM. **Until 2026-10-24 this module did not know**, and the offer
the Sound window shows was false three ways on such a bank: the room was
converted to seconds with ADPCM arithmetic (28 samples per 16 bytes, so
every figure was 3.5 times too long); the loop-region count read ADPCM flag
bytes out of PCM samples; and `plan_replacement` encoded the WAV as VAG and
**accepted** it, so the refusal (`rwaudiobank`'s `pcm-bank`) came only from
`apply`, at save time, as an error this module's callers do not catch.

**Offered, because the writer supports it.** `rwaudiobank.build(...,
pcm16=True)` (what `replace_wave` calls for a PCM bank) rebuilds every Xbox
bank byte for byte with no replacement and with each wave handed its own
bytes, and a PCM replacement reads back as exactly what was written
(`test_rwaudiobank_layouts`). So on a PCM bank an `Offer` says
`encoding="PCM16"`, its seconds are `bytes / 2 / rate`, and a plan writes the
WAV's samples as they are, two bytes each. What is **not** offered is a loop:
where an Xbox bank keeps a wave's loop is not modeled (`rwaudiobank`'s
`loop-not-modeled`), so a stated loop is refused here with that sentence,
and an unstated one writes the samples and their length and nothing else.
Whether the console then loops the new sound as it looped the stock one is
**unmeasured**, and `Offer.note` says so on every Xbox wave.

Layer 3. Reads content, plans, writes nothing to storage.
Stdlib-only apart from the SDK.
"""

#: The measured reserve, as numbers rather than as prose in a docstring.
#: **The prose was copied into `knowledge.vehicleauthoring.SOUND_CONTRACT`
#: and went stale there**, so the Sound dialog told authors a bank reserves
#: "144 to 2,640" — the figure retracted on 2026-08-29 for counting every
#: inter-wave pad as free — overstating the budget by up to 32%. A test now
#: compares the two.
RESERVE_BYTES = (48, 2000)
RESERVE_MEDIAN = 1168

import collections
import io
import math
import os

from ..codecs import rwaudio, rwaudiobank
from ..core import gtid

__all__ = ["SoundRefused", "REFUSALS", "SOURCE_FORMAT", "VAG", "PCM16",
           "PCM_NOTE", "Source", "Offer",
           "Replacement", "read_source", "offers", "offers_for", "capacity",
           "plan_replacement", "apply", "profile_banks", "BANK_SUFFIXES",
           "seconds_for", "bytes_for", "Coherence", "bank_wave_ids",
           "coherence"]

#: The two banks a vehicle's sound is: the high-detail one the player's own
#: car uses and the low-detail one every other car on the track uses. They
#: hold different wave sets — 6 to 10 waves in a `.HWD`, 2 or 3 in a `.LWD`
#: -- so a name present in one may be absent from the other, and an author
#: replacing "the engine" is replacing one wave in each.
BANK_SUFFIXES = (".HWD", ".LWD")

#: The accepted source, clause by clause. Data rather than prose so the
#: validator and the dialog's filter cannot disagree about it.
SOURCE_FORMAT = collections.OrderedDict((
    ("container", "RIFF WAVE (.wav)"),
    ("encoding", "linear PCM, format tag 1 -- no compression of any kind"),
    ("bit_depth", "16-bit signed"),
    ("channels", "1 (mono)"),
    ("sample_rate", "the rate the wave being replaced already states; "
                    "SRC does not resample"),
    ("headroom", "peak at or below full scale. SRC does not normalise, "
                 "amplify or limit, so the level you supply is the level the "
                 "console plays"),
    ("loop", "the whole wave, unless loop points are stated. A vehicle wave "
             "is a loop: 0 of Burnout 3's 761 carry a one-shot terminator"),
))

#: Every way this module says no, and what each protects. Closed, and the
#: text is the sentence the user reads.
REFUSALS = collections.OrderedDict((
    ("not-a-wav", "the file is not a RIFF WAVE, or its header does not parse"),
    ("not-pcm", "the WAV is compressed; SRC takes linear PCM only"),
    ("not-16-bit", "the WAV is not 16-bit"),
    ("not-mono", "the WAV has more than one channel and an SPU2 voice is one"),
    ("wrong-rate", "the WAV's sample rate is not the rate this wave states"),
    ("empty", "the WAV holds no samples"),
    ("too-long", "the encoded sound is larger than this wave plus the bank's "
                 "own reserved slack"),
    ("unknown-wave", "this bank has no wave of that name"),
    ("loop-outside", "a stated loop point is outside the sound"),
    ("loop-not-modeled", "this is an Xbox bank, and where an Xbox bank keeps "
                         "a wave's loop is not modeled, so SRC cannot place "
                         "one; leave the loop unstated and the samples are "
                         "written without one"),
))

#: The two sample encodings a vehicle bank holds, as an `Offer` names them.
VAG, PCM16 = "VAG", "PCM16"

#: What every Xbox (PCM) wave's offer carries, in the user's words.
PCM_NOTE = (
    "An Xbox bank: its waves are 16-bit PCM, so your WAV is written as it "
    "is, two bytes a sample. Where an Xbox bank keeps a wave's loop is not "
    "modeled: SRC writes the samples and their length and leaves the rest of "
    "the wave's record as it was, so whether the console loops your sound "
    "the way it looped the stock one is unmeasured.")

#: How many regions in a retail wave, and how many this module can reproduce.
MULTI_REGION = (
    "364 of Burnout 3's 761 vehicle waves carry more than one loop region -- "
    "several engine notes inside one recording, which the state machine's "
    "partials address separately. A replacement is a single loop, so it "
    "replaces all of them with one.")


class SoundRefused(ValueError):
    """A replacement this module will not plan, carrying the reason."""

    def __init__(self, kind, detail=""):
        if kind not in REFUSALS:
            raise KeyError("%r is not one of %s"
                           % (kind, ", ".join(REFUSALS)))
        ValueError.__init__(self, "%s: %s" % (kind, detail) if detail
                            else REFUSALS[kind])
        self.kind = kind
        self.detail = detail


Source = collections.namedtuple("Source", "path samples rate seconds")
#: `encoding` is `VAG` or `PCM16`; `note` is the sentence a chooser shows
#: beside the wave (`PCM_NOTE` on an Xbox bank, `""` on a PS2 one).
#: `regions` is the count of loop starts on a VAG wave and 0 on a PCM wave,
#: whose loop is not modeled.
Offer = collections.namedtuple(
    "Offer", "name rate length free maximum seconds_now seconds_max regions "
             "encoding note")
Replacement = collections.namedtuple(
    "Replacement", "blob name source encoded loop offer")


def bytes_for(sample_count, pcm16=False):
    """The encoded size of `sample_count` mono samples, in bytes: SPU2
    ADPCM blocks, or two bytes a sample when `pcm16`."""
    if pcm16:
        return 2 * int(sample_count)
    return int(math.ceil(sample_count / float(rwaudio.VAG_SAMPLES))) \
        * rwaudio.VAG_BLOCK


def seconds_for(byte_budget, rate, pcm16=False):
    """How long a sound of `byte_budget` encoded bytes runs at `rate`."""
    if not rate:
        return 0.0
    if pcm16:
        return (byte_budget // 2) / float(rate)
    blocks = byte_budget // rwaudio.VAG_BLOCK
    return blocks * rwaudio.VAG_SAMPLES / float(rate)


def read_source(path):
    """A `Source` from a WAV, or `SoundRefused` naming the clause it fails.

    Uses the standard library's `wave`, which reads exactly the subset
    `SOURCE_FORMAT` names and refuses the rest — so the contract is enforced
    by a reader rather than by a check somebody has to remember to write.
    """
    import struct
    import wave as wavemodule
    try:
        with contextlib_closing(wavemodule.open(path, "rb")) as fh:
            channels = fh.getnchannels()
            width = fh.getsampwidth()
            rate = fh.getframerate()
            frames = fh.getnframes()
            raw = fh.readframes(frames)
    except (wavemodule.Error, EOFError, OSError) as exc:
        raise SoundRefused("not-a-wav", "%s (%s)" % (path, exc))
    if width != 2:
        raise SoundRefused(
            "not-16-bit",
            "%s is %d-bit and SRC takes 16-bit signed PCM" % (path, width * 8))
    if channels != 1:
        raise SoundRefused(
            "not-mono",
            "%s has %d channels. A Burnout 3 vehicle wave is mono on 761 of "
            "761, and the voice that plays it is a mono SPU2 voice."
            % (path, channels))
    count = len(raw) // 2
    if not count:
        raise SoundRefused("empty", path)
    samples = list(struct.unpack("<%dh" % count, raw[:count * 2]))
    return Source(path, samples, rate, count / float(rate or 1))


def contextlib_closing(thing):
    import contextlib
    return contextlib.closing(thing)


def _bank(blob):
    try:
        return rwaudiobank.read(blob)
    except rwaudiobank.BankWaveError as exc:
        raise SoundRefused("not-a-wav", str(exc))


def capacity(blob, name):
    """`(current bytes, free slack, maximum bytes)` for one wave."""
    bank = _bank(blob)
    wave = bank.find(name)
    if wave is None:
        raise SoundRefused(
            "unknown-wave",
            "%s. This bank holds %s." % (name, ", ".join(bank.names()) or "none"))
    return wave.length, bank.free(), bank.room_for(wave)


def _regions(bank, wave):
    """How many loop starts the wave being replaced carries: ADPCM flag
    bytes on a VAG wave; 0 on a PCM wave, which has no flag bytes and whose
    loop is not modeled."""
    if bank.is_pcm:
        return 0
    data = bank.samples_of(wave)
    return sum(1 for i in range(len(data) // rwaudio.VAG_BLOCK)
               if data[i * rwaudio.VAG_BLOCK + 1] == rwaudio.VAG_LOOP_START)


def _offer(bank, wave):
    pcm = bank.is_pcm
    maximum = bank.room_for(wave)
    return Offer(name=wave.name, rate=wave.rate, length=wave.length,
                 free=bank.free(), maximum=maximum,
                 seconds_now=seconds_for(wave.length, wave.rate, pcm),
                 seconds_max=seconds_for(maximum, wave.rate, pcm),
                 regions=_regions(bank, wave),
                 encoding=PCM16 if pcm else VAG,
                 note=PCM_NOTE if pcm else "")


def offers(blob):
    """What every wave in this bank will accept, for a chooser to render."""
    bank = _bank(blob)
    return [_offer(bank, wave) for wave in bank.waves]


def offers_for(path):
    """`(blob, offers)` for one bank on disc.

    **The panel may not open the file.** Reading a bank's bytes is storage,
    which the Explorer's layer audit forbids a panel from touching, and the
    rule is not bureaucracy here: the chooser needs the blob *and* its offers,
    so a panel doing its own read becomes the second place that knows how a
    bank is loaded.
    """
    with io.open(path, "rb") as fh:
        blob = fh.read()
    return blob, offers(blob)


def plan_replacement(blob, name, wav_path, loop=None):
    """Validate a replacement and return it. **Nothing is written.**

    Every refusal names the wave, what the source is, what it encodes to and
    what the bank has room for, because *"too big"* with no numbers is a
    sentence nobody can act on.
    """
    bank = _bank(blob)
    wave = bank.find(name)
    if wave is None:
        raise SoundRefused(
            "unknown-wave",
            "%s. This bank holds %s." % (name, ", ".join(bank.names()) or "none"))
    source = read_source(wav_path)
    if wave.rate and source.rate != wave.rate:
        raise SoundRefused(
            "wrong-rate",
            "%s is %d Hz and the wave %s states %d Hz. SRC does not resample "
            "-- convert the file to %d Hz and try again."
            % (os.path.basename(wav_path), source.rate, name, wave.rate,
               wave.rate))
    pcm = bank.is_pcm
    if pcm and loop is not None:
        raise SoundRefused(
            "loop-not-modeled",
            "%s is in an Xbox bank, whose waves are 16-bit PCM, and where such "
            "a bank keeps a loop is not modeled. Choose the file again "
            "without loop points." % name)
    start, end = (loop or (None, None))
    if start is None and end is None:
        start, end = 0, len(source.samples)
    for point, what in ((start, "loop start"), (end, "loop end")):
        if not 0 <= point <= len(source.samples):
            raise SoundRefused(
                "loop-outside",
                "the %s is sample %d and the sound has %d"
                % (what, point, len(source.samples)))
    if end <= start:
        raise SoundRefused(
            "loop-outside",
            "the loop end (%d) is not after the loop start (%d)" % (end, start))

    if pcm:
        # **Written as it is.** No loop is stated in the bytes because none
        # is modeled; `loop` records only that the whole sound was supplied.
        import struct
        encoded = struct.pack("<%dh" % len(source.samples), *source.samples)
    else:
        encoded = rwaudio.encode_vag(source.samples, start, end)
    maximum = bank.room_for(wave)
    if len(encoded) > maximum:
        raise SoundRefused(
            "too-long",
            "%s encodes to %s bytes, and this bank has room for %s -- the "
            "%s the wave uses now plus %s of reserved slack. That is %.2f "
            "seconds at %d Hz against %.2f available. Shorten the sound, or "
            "choose a stock sound profile."
            % (name, "{:,}".format(len(encoded)), "{:,}".format(maximum),
               "{:,}".format(wave.length), "{:,}".format(bank.free()),
               source.seconds, source.rate or 0,
               seconds_for(maximum, wave.rate or source.rate, pcm)))
    return Replacement(blob=blob, name=name, source=source, encoded=encoded,
                       loop=(start, end), offer=_offer(bank, wave))


def apply(replacement):
    """The whole bank with the replacement in it. Byte-identical elsewhere.

    The encoding is the bank's: VAG for a PS2 bank, PCM16 (declared to the
    writer, which refuses undeclared bytes in a PCM bank) for an Xbox one.
    """
    bank = _bank(replacement.blob)
    return rwaudiobank.build(bank, {replacement.name: replacement.encoded},
                             pcm16=bank.is_pcm)


def profile_banks(build_root, profile):
    """`{suffix: path}` for a `stock:NAME` sound profile, or `{}`.

    The pair travels together: the state machine and its banks address each
    other by wave name, so a vehicle with one of them is a vehicle with a
    voice it cannot play.
    """
    name = profile[6:] if str(profile).startswith("stock:") else str(profile)
    if len(name) < 5:
        return {}
    directory, stem = name[:4], name[4:]
    out = collections.OrderedDict()
    for suffix in BANK_SUFFIXES:
        path = os.path.join(build_root, "PVEH", directory, stem + suffix)
        if os.path.isfile(path):
            out[suffix] = path
    return out if len(out) == len(BANK_SUFFIXES) else {}


# ------------------------------------------------------- the pair, checked
#
# **`profile_banks` states the invariant and nothing measured it.** Its
# docstring — *"the state machine and its banks address each other by wave
# name, so a vehicle with one of them is a vehicle with a voice it cannot
# play"* — has been true and unenforced since the module was written, and the
# two halves of a vehicle's voice do not have to come from the same car for a
# package to be emitted. `coherence` is the measurement of that sentence: it
# joins one `CB4SoundESMStruct` block to one bank and returns the waves the
# block addresses that the bank cannot answer.
#
# **The join is by GtID, not by a case-folded string compare**, because that
# is what the engine does. A partial stores
# `CB4SoundESMPartialStruct.mWaveID`, a 64-bit `GtIDCompress` of the wave's
# name, and `core.gtid.encode` upper-cases before packing because the GtID
# alphabet has no lower case. Measured over the 761 waves in the 134 vehicle
# banks of Burnout 3 NTSC-U (SLUS-21050), read by `codecs.rwaudiobank`:
#
#   * every inline bank name is 4 to 12 characters and inside the alphabet,
#     so 761 of 761 encode -- there is no wave this join cannot express;
#   * every one of those 761 names ships lower case and every one of the 699
#     partials that names a wave decodes upper case, so a case-SENSITIVE
#     compare resolves 0 of the 134 (block, bank) pairs;
#   * the GtID join resolves **134 of 134** -- every retail car's own ESM
#     resolves entirely in its own bank, in both detail levels.
#
# And the negative control, over the same instrument: of the 4,422 ordered
# cross pairs (one car's block against another car's bank of the same
# suffix), **4,316 of 4,422 are unresolved for `.HWD` and 4,252 of 4,422 for
# `.LWD`**. So the invariant is not vacuous and mismatching the pair is not a
# theoretical hazard: it is what 97.6% / 96.2% of the possible mismatches do.

#: What one ESM block asked of one bank, and what the bank could not answer.
#: **`addressed` is here so a zero cannot be read as a pass.** A block with no
#: partials — the shape the July 2004 Burnout 3 prototype ships — addresses
#: nothing and is therefore trivially resolved, which is a different fact from
#: a block whose seven waves were all found, and a caller reporting "0
#: unresolved" without saying "of how many" would not be able to tell them
#: apart.
Coherence = collections.namedtuple("Coherence", "addressed holds unresolved")


def bank_wave_ids(blob):
    """`{GtID: inline name}` for every wave in one bank.

    The key is what a partial's `mWaveID` holds, so a caller can join without
    knowing how a name is packed. A name the GtID alphabet cannot express
    would be a wave no ESM could address; none of the 761 in Burnout 3's
    vehicle banks is one, and such a wave is omitted from the map rather than
    raising, because it is the bank's fact and not this join's.
    """
    out = collections.OrderedDict()
    for wave in _bank(blob).waves:
        try:
            out[gtid.encode(wave.name)] = wave.name
        except gtid.GtIDError:
            continue
    return out


def coherence(block, blob):
    """`Coherence` — does this sound block resolve in this wave bank?

    `block` is a `model.soundesm.Block` (anything with `.partials` carrying
    `.wave_id` and `.wave` will do) and `blob` is the bank's bytes. Nothing is
    written, nothing is refused: the caller decides what an unresolved wave
    means for it, because the same finding is a refusal in an authoring
    pipeline and an observation in a census.

    `unresolved` holds the partial's own decoded name, in the order the block
    addresses them and without repeats, so a refusal can print the name the
    author will see in the ESM rather than a 64-bit integer.
    """
    holds = bank_wave_ids(blob)
    addressed = collections.OrderedDict()
    for partial in block.partials:
        if partial.wave_id:
            addressed.setdefault(partial.wave_id, partial.wave)
    unresolved = [name for wave_id, name in addressed.items()
                  if wave_id not in holds]
    return Coherence(addressed=tuple(addressed.values()),
                     holds=tuple(holds.values()),
                     unresolved=tuple(unresolved))
