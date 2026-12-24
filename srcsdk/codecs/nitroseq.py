"""srcsdk.codecs.nitroseq — Nintendo DS sequences (`SSEQ`), read and played.

A DS song is not a recording. It is a list of notes for up to sixteen tracks,
an instrument bank (`SBNK`) that says which sample each instrument plays, and
the samples (`SWAR`). The console's sound processor puts them together while
the game runs. This module does the same, so a song is a sound like any
other: listed, played, and exported.

**What it follows.** The driver in the cartridge's own ARM7 program (Nintendo's
NitroSDK sound library). Its tables are the ones below, and
`tests/test_nitroseq.py` compares them with the bytes of the program when a
cartridge is at hand:

* the driver runs every 64 x 2,728 cycles of a 33,513,982 Hz clock, 191.95
  times a second, and moves the song on by *tempo / 240* ticks each time (48
  ticks to a quarter note);
* loudness adds up in tenths of a decibel: velocity, track volume, expression,
  and the envelope, each through `400 x log10(n / 127)`;
* an instrument's attack, decay, sustain, and release run once per driver
  pass; the vibrato is a sine of 128 steps;
* pitch is in 64ths of a semitone and sets a channel's timer, a whole number
  of 16,756,991 Hz clocks per sample;
* the mixer takes the sample a channel is on, with no interpolation, 32,768
  times a second, and adds the channels up.

**How long a song is.** Every song of the corpus ends in a jump back: the game
repeats it until the race is over. It is rendered once from its first note to
that jump, and the notes still sounding are released there. The point it jumps
back to travels with the sound as its loop. In *Nitrous Racer* one track of
eleven jumps to a point 16 ticks before the others' and so falls behind a
little on every round; the loop is where the other ten go.

**What a damaged song does.** The driver keeps three returns and passes over a
fourth call, a return with no call, a track it does not have or was not told
of, and what a length has beyond 32 bits; so does this module (each was tried
on the driver). A song that goes round without a rest would hang the console
and is refused, as is one that never comes round: `LONGEST` and `BUSIEST`
bound the work, whatever the bytes say.

**How it was checked.** The cartridge's driver was run in a CPU emulator beside
this module, pass by pass, for all ten songs (the counts are in the claim
`dssdat.songs`). The console's tables for volume and pitch are in its BIOS,
which was not at hand; both are computed here from their formulas.

What is not modeled: the 10-bit output of the console (the 16-bit sum is
kept), and the volume the game sets for the player, which is one level for the
whole song. Without it, the loudest moments of some songs pass full scale;
such a song is turned down as a whole until they fit.

Stdlib-only.
"""
import array
import functools
import math
import struct

from ..core import decodecontrol
from ..model.audio import Waveform

#: The DS mixer's output rate, and the clock the channels' timers divide.
RATE = 32768
TIMER_CLOCK = 16756991
#: Output samples per pass of the driver.
STEP = RATE * 64 * 2728 / 33513982.0
CHANNELS = 16
#: The order the driver looks for a free channel in.
CHANNEL_ORDER = (4, 5, 6, 7, 2, 0, 3, 1, 8, 9, 10, 11, 14, 12, 15, 13)
SILENCE = -723                  # tenths of a decibel
TICK = 240

#: `n` of 127 in tenths of a decibel, squared: the driver's own rounding.
SQUARE = tuple([SILENCE, -722] + [round(400 * math.log10(n / 127.0))
                                 for n in range(2, 128)])
ATTACK = (0, 1, 5, 14, 26, 38, 51, 63, 73, 84, 92, 100, 109, 116, 123, 127,
          132, 137, 143)
SINE = (0, 6, 12, 19, 25, 31, 37, 43, 49, 54, 60, 65, 71, 76, 81, 85, 90, 94,
        98, 102, 106, 109, 112, 115, 117, 120, 122, 123, 125, 126, 126, 127,
        127)

NOTE_END, REST, PROGRAM = 0x80, 0x80, 0x81
OPEN_TRACK, JUMP, CALL = 0x93, 0x94, 0x95
RETURN, ALLOCATE, END = 0xFD, 0xFE, 0xFF
#: Commands with one value: how many bytes it takes and whether it is signed.
VALUES = {0xC0: (1, 0), 0xC1: (1, 0), 0xC2: (1, 0), 0xC3: (1, 1),
          0xC4: (1, 1), 0xC5: (1, 0), 0xC6: (1, 0), 0xC7: (1, 0),
          0xCA: (1, 0), 0xCB: (1, 0), 0xCC: (1, 0), 0xCD: (1, 0),
          0xD0: (1, 0), 0xD1: (1, 0), 0xD2: (1, 0), 0xD3: (1, 0),
          0xD5: (1, 0), 0xE0: (2, 1), 0xE1: (2, 0)}
#: A song that has not come round by then, in driver passes and in ticks, is
#: not one this module reads. The longest of the corpus takes 40,551 passes
#: and 25,344 ticks.
LONGEST = 20 * 60 * 192
#: The same for the commands of all its tracks. The largest sequence of the
#: corpus has 72,124 bytes, and no track reads more than 89 of them at once.
BUSIEST = 1 << 20
#: How many returns the driver keeps for a track.
CALLS = 3


class SequenceError(ValueError):
    """The sequence or its bank is not one this module plays. Says where."""


def _u16(blob, at):
    return struct.unpack_from("<H", blob, at)[0]


def _u32(blob, at):
    return struct.unpack_from("<I", blob, at)[0]


# ------------------------------------------------------------ instruments --
class Tone(object):
    """What one key of one instrument plays."""

    __slots__ = ("wave", "archive", "root", "attack", "decay", "sustain",
                 "release", "pan")

    def __init__(self, record):
        (self.wave, self.archive, self.root, self.attack, self.decay,
         self.sustain, self.release, self.pan) = struct.unpack("<HH6B", record)


class InstrumentBank(object):
    """An `SBNK`: instrument number and key -> `Tone`, or None."""

    def __init__(self, blob, base, size):
        if blob[base:base + 4] != b"SBNK" or size < 0x3C:
            raise SequenceError("the instrument bank does not open with SBNK")
        self.blob, self.base, self.size = blob, base, size
        self.count = _u32(blob, base + 0x38)
        if 0x3C + 4 * self.count > size:
            raise SequenceError("the instrument bank lists %d instruments, "
                                "which do not fit" % self.count)

    def _record(self, at):
        if at + 10 > self.size:
            raise SequenceError("an instrument lies past the end of its bank")
        return Tone(self.blob[self.base + at:self.base + at + 10])

    def tone(self, program, key):
        if program >= self.count:
            return None
        end = self.base + self.size
        word = _u32(self.blob, self.base + 0x3C + 4 * program)
        kind, at = word & 0xFF, word >> 8 & 0xFFFF
        if kind == 1:
            return self._record(at)
        b = self.base + at
        if kind in (16, 17) and b + 8 > end:
            raise SequenceError("an instrument lies past the end of its bank")
        if kind == 16:              # one record per key
            low, high = self.blob[b], self.blob[b + 1]
            if not low <= key <= high:
                return None
            at += 2 + 12 * (key - low)
        elif kind == 17:            # up to eight ranges of keys
            ends = [e for e in self.blob[b:b + 8] if e]
            region = next((i for i, e in enumerate(ends) if key <= e), None)
            if region is None:
                return None
            at += 8 + 12 * region
        else:
            return None
        if self.base + at + 2 > end:
            raise SequenceError("an instrument lies past the end of its bank")
        return self._record(at + 2) if _u16(self.blob,
                                            self.base + at) == 1 else None

    def programs(self):
        """`[(number, [Tone])]` for every instrument that plays a sample."""
        out = []
        for n in range(self.count):
            seen, tones = set(), []
            for key in range(128):
                t = self.tone(n, key)
                if t is not None and (t.archive, t.wave) not in seen:
                    seen.add((t.archive, t.wave))
                    tones.append(t)
            if tones:
                out.append((n, tones))
        return out


# --------------------------------------------------------------- playing ---
def _fall(value):
    if value == 127:
        return 0xFFFF
    if value == 126:
        return 0x3C00
    return value * 2 + 1 if value < 50 else 0x1E00 // (126 - value)


def _level(tenths):
    """A loudness as a channel gets it, 7 bits and a divider: `(gain, rank)`.
    The rank is the whole number the driver compares two channels by."""
    shift = 4 if tenths < -240 else 2 if tenths < -120 else \
        1 if tenths < -60 else 0
    value = min(127, int(127 * (1 << shift) * 10 ** (tenths / 200.0) + 0.5))
    return ((128 if value == 127 else value) / float(128 << shift),
            value << 4 >> shift)


_LEVELS = tuple(_level(t) for t in range(SILENCE, 1))


#: 2 ** (n / 768) - 1 in 65,536ths: the console's table of one octave.
_OCTAVE = tuple(round(65536 * (2 ** (n / 768.0) - 1)) for n in range(768))


def _timer(clock, pitch):
    """A sample's timer moved by a pitch in 64ths of a semitone, in the whole
    numbers the driver uses."""
    octaves, step = divmod(-pitch, 768)
    value = clock * (0x10000 + _OCTAVE[step])
    value = value >> 16 - octaves if octaves <= 16 else \
        value << octaves - 16
    return max(16, min(0xFFFF, value))


def _sine(step):
    if step < 32:
        return SINE[step]
    if step < 64:
        return SINE[64 - step]
    if step < 96:
        return -SINE[step - 64]
    return -SINE[128 - step]


class _Track(object):
    def __init__(self, at):
        self.at = at
        self.wait = 0
        self.note_wait = True
        self.program = 0
        self.volume = self.expression = 127
        self.pan = self.bend = self.transpose = 0
        self.bend_range = 2
        self.priority = 64
        self.envelope = [None] * 4
        self.depth, self.speed, self.target, self.range = 0, 16, 0, 1
        self.delay = 0
        self.calls = ()
        self.visited = {}           # (place, returns still due) -> tick
        self.back = None            # the tick it jumps back to, once it has
        self.over = False


class _Voice(object):
    __slots__ = ("track", "pcm", "loop", "clock", "root", "key", "velocity",
                 "attack", "decay", "sustain", "release", "pan", "length",
                 "priority", "env", "phase", "lfo", "waited", "volume",
                 "pitch", "track_pan", "mod", "position", "timer", "left",
                 "right", "rank", "spent")


def _resampled(pcm, loop, first, step, count):
    """`count` samples from `first`, `step` apart, held and never blended."""
    end = first + step * count
    if loop is None or end <= loop[1]:
        size = len(pcm)
        if end > size:
            count = max(0, min(count, int(math.ceil((size - first) / step))))
        return [pcm[int(first + step * k)] for k in range(count)]
    start, stop = loop
    span = stop - start
    out = []
    for k in range(count):
        p = int(first + step * k)
        out.append(pcm[p if p < stop else start + (p - start) % span])
    return out


class Player(object):
    """One sequence, its bank, and its samples, played once through.

    `sample(archive, wave)` gives `(pcm, loop, timer)` of a sample: signed
    16-bit values, `(first, end)` or None, and the timer its header states.
    """

    def __init__(self, data, bank, sample, volume=127):
        self.data, self.bank, self.sample = data, bank, sample
        self.volume = volume
        self.tracks = {0: _Track(0)}
        #: The tracks the song says it uses, in its first command or not at all.
        self.held = _u16(data, 1) | 1 if data[:1] == b"\xFE" \
            and len(data) > 2 else 1
        self.commands = 0
        self.channels = [None] * CHANNELS
        self.tempo, self.counter = 120, TICK
        self.tick = 0
        self.master = 127
        #: How many notes were asked for, and how many found no channel.
        self.notes = self.dropped = 0

    # -- reading ----------------------------------------------------------
    def _byte(self, track):
        if track.at >= len(self.data):
            raise SequenceError("the sequence runs past its end at +0x%X"
                                % track.at)
        track.at += 1
        return self.data[track.at - 1]

    def _length(self, track):
        value = 0
        while True:
            byte = self._byte(track)
            value = (value << 7 | byte & 0x7F) & 0xFFFFFFFF
            if byte < 0x80:
                return value

    def _number(self, track, size, signed=False):
        return int.from_bytes(bytes(self._byte(track) for _ in range(size)),
                              "little", signed=signed)

    def _run(self, track):
        """One track's commands up to its next wait."""
        while not track.wait and not track.over:
            at = track.at
            track.visited.setdefault((at, track.calls), self.tick)
            self.commands += 1
            if self.commands > BUSIEST:
                raise SequenceError("it has no end")
            code = self._byte(track)
            if code < NOTE_END:
                velocity, length = self._byte(track), self._length(track)
                key = max(0, min(127, code + track.transpose))
                self._note(track, key, velocity, length)
                if track.note_wait:
                    track.wait = length
            elif code == REST:
                track.wait = self._length(track)
            elif code == PROGRAM:
                track.program = self._length(track)
            elif code == OPEN_TRACK:
                number, to = self._byte(track), self._number(track, 3)
                if number < 16 and self.held >> number & 1 \
                        and self.tracks.get(number) is not track:
                    self.tracks[number] = _Track(to)
            elif code == JUMP:
                to = self._number(track, 3)
                # The same place with the same returns due is the same song
                # from there on. The place alone is not: two calls can share
                # what they jump to.
                back = track.visited.get((to, track.calls))
                if back == self.tick:
                    raise SequenceError("at +0x%X it goes round without a "
                                        "rest" % at)
                if back is not None:            # round again: once is enough
                    track.back, track.over = back, True
                track.at = to
            elif code == CALL:
                to = self._number(track, 3)
                if len(track.calls) < CALLS:
                    track.calls += (track.at,)
                    track.at = to
            elif code == RETURN:
                if track.calls:
                    track.at = track.calls[-1]
                    track.calls = track.calls[:-1]
            elif code == ALLOCATE:
                self._number(track, 2)
            elif code == END:
                track.over = True
            elif code in VALUES:
                self._set(track, code, self._number(track, *VALUES[code]))
            else:
                raise SequenceError("command 0x%02X at +0x%X is not one this "
                                    "plays" % (code, at))

    def _set(self, track, code, value):
        if code == 0xC0:
            track.pan = value - 64
        elif code == 0xC1:
            track.volume = value
        elif code == 0xC2:
            self.master = value
        elif code == 0xC3:
            track.transpose = value
        elif code == 0xC4:
            track.bend = value
        elif code == 0xC5:
            track.bend_range = value
        elif code == 0xC6:
            track.priority = value
        elif code == 0xC7:
            track.note_wait = bool(value)
        elif code == 0xCA:
            track.depth = value
        elif code == 0xCB:
            track.speed = value
        elif code == 0xCC:
            track.target = value
        elif code == 0xCD:
            track.range = value
        elif 0xD0 <= code <= 0xD3:
            track.envelope[code - 0xD0] = value
        elif code == 0xD5:
            track.expression = value
        elif code == 0xE0:
            track.delay = value
        elif code == 0xE1:
            self.tempo = value

    # -- notes ------------------------------------------------------------
    def _note(self, track, key, velocity, length):
        tone = self.bank.tone(track.program, key)
        if tone is None:
            return
        self.notes += 1
        priority = min(127, 64 + track.priority)
        free = min(CHANNEL_ORDER, key=lambda c: (
            (0, 0) if self.channels[c] is None else
            (self.channels[c].priority, self.channels[c].rank)))
        held = self.channels[free]
        if held is not None and held.priority > priority:
            self.dropped += 1
            return
        v = _Voice()
        v.track, v.key, v.velocity, v.root = track, key, velocity, tone.root
        v.pcm, v.loop, v.clock = self.sample(tone.archive, tone.wave)
        a, d, s, r = (own if own is not None else given for own, given in zip(
            track.envelope, (tone.attack, tone.decay, tone.sustain,
                             tone.release)))
        v.attack = 255 - a if a < 109 else ATTACK[127 - a]
        v.decay, v.sustain, v.release = _fall(d), SQUARE[s] * 128, _fall(r)
        v.pan = tone.pan - 64
        v.length = length or -1
        v.priority = priority
        v.env, v.phase = SILENCE * 128, "attack"
        v.lfo = v.waited = 0
        v.position, v.timer = 0.0, 0
        v.left = v.right = 0.0
        v.rank = 127 << 4           # what a channel counts for until it sounds
        v.spent = False
        self.channels[free] = v

    def _follow(self):
        """The tracks' own settings, for the notes that still belong to them."""
        for v in self.channels:
            if v is None or v.phase == "release":
                continue
            t = v.track
            v.volume = SQUARE[self.master] + SQUARE[t.volume] \
                + SQUARE[t.expression] + SQUARE[self.volume]
            v.pitch = t.bend * (t.bend_range << 6) >> 7
            v.track_pan = t.pan
            v.mod = (t.target, t.depth, t.speed, t.range, t.delay)
            if v.length == 0:
                self._release(v)

    @staticmethod
    def _release(voice):
        voice.phase, voice.priority = "release", 1

    def _sound(self, index):
        """One driver pass over one channel: envelope, vibrato, registers."""
        v = self.channels[index]
        if v.spent:
            # Its sample ran out during the last pass, and the driver only now
            # finds the channel idle: the notes of this pass were still given
            # other channels.
            self.channels[index] = None
            return
        if v.phase == "attack":
            v.env = -(-v.env * v.attack >> 8)
            if v.env == 0:
                v.phase = "decay"
        elif v.phase == "decay":
            v.env -= v.decay
            if v.env <= v.sustain:
                v.env, v.phase = v.sustain, "sustain"
        elif v.phase == "release":
            v.env -= v.release
        volume = SQUARE[v.velocity] + (v.env >> 7) + v.volume
        pitch = (v.key - v.root) * 64 + v.pitch
        pan = v.pan + v.track_pan
        target, depth, speed, reach, delay = v.mod
        if v.waited < delay:
            v.waited += 1
        else:
            if depth:
                swing = _sine(v.lfo >> 8) * depth * reach
                if target == 0:
                    pitch += swing * 64 >> 14
                elif target == 1:
                    volume += swing * 60 >> 14
                else:
                    pan += swing * 64 >> 14
            v.lfo = (v.lfo + (speed << 6)) % 0x8000
        if v.phase == "release" and volume <= SILENCE:
            self.channels[index] = None
            return
        level, v.rank = _LEVELS[max(SILENCE, min(0, volume)) - SILENCE]
        pan = max(0, min(127, pan + 64))
        pan = 128 if pan == 127 else pan
        v.left, v.right = level * (128 - pan) / 128, level * pan / 128
        v.timer = _timer(v.clock, pitch)

    # -- the song ---------------------------------------------------------
    def _advance(self):
        """The ticks this pass owes. True once every track is over."""
        while self.counter >= TICK:
            self.counter -= TICK
            for v in self.channels:
                if v is not None and v.length > 0:
                    v.length -= 1
            # A track can open others while the list is being walked.
            number = 0
            while number < CHANNELS:
                track = self.tracks.get(number)
                if track is not None and not track.over:
                    if track.wait:
                        track.wait -= 1
                    self._run(track)
                number += 1
            if all(t.over for t in self.tracks.values()):
                return True
            self.tick += 1
            if self.tick > LONGEST:
                raise SequenceError("it has no end within 20 minutes")
        self.counter += self.tempo
        return False

    def back(self):
        """The tick the song goes back to, or None when it simply ends. Where
        the tracks disagree, it is where most of them go."""
        backs = [t.back for t in self.tracks.values() if t.back is not None]
        return max(set(backs), key=lambda b: (backs.count(b), b)) \
            if backs else None

    def play(self):
        """`(samples, loop)`: interleaved 16-bit stereo, and the `(first,
        end)` frames the game repeats, or None."""
        out = array.array("f")
        starts = {}
        kept = {}
        done, ending, frame, n = False, None, 0, 0
        while True:
            if n % 192 == 0:
                decodecontrol.poll()
            if n > LONGEST:
                raise SequenceError("it has no end within 20 minutes")
            if not done:
                before = self.tick
                done = self._advance()
                for tick in range(before, self.tick + 1):
                    starts.setdefault(tick, frame)
                if done:
                    ending = frame
            self._follow()
            if done:
                for v in self.channels:
                    if v is not None and v.phase != "release":
                        self._release(v)
            for index in range(CHANNELS):
                if self.channels[index] is not None:
                    self._sound(index)
            if done and not any(self.channels):
                break
            n += 1
            until = int(n * STEP)
            self._mix(out, until - frame, kept)
            frame = until
        back, loop = self.back(), None
        if back is not None and starts.get(back, ending) < ending:
            loop = (starts[back], ending)
        loudest = max(max(out, default=0.0), -min(out, default=0.0))
        gain = 32767.0 / loudest if loudest > 32767.0 else 1.0
        samples = array.array("h")
        for at in range(0, len(out), 1 << 18):
            decodecontrol.poll()
            samples.extend(array.array("h", [
                int(s * gain) for s in out[at:at + (1 << 18)]]))
        return samples, loop

    def _mix(self, out, count, kept):
        left, right = [0.0] * count, [0.0] * count
        for index, v in enumerate(self.channels):
            if v is None or v.spent:
                continue
            step = TIMER_CLOCK / float(v.timer) / RATE
            # The same sample at the same pitch from the same place comes
            # round thousands of times in a song.
            key = (id(v.pcm), v.timer, v.position, count)
            part = kept.get(key)
            if part is None:
                part = _resampled(v.pcm, v.loop, v.position, step, count)
                if len(kept) > 60000:
                    kept.clear()
                kept[key] = part
            v.position += step * count
            if v.loop is None:
                v.spent = v.position >= len(v.pcm)
                if len(part) < count:
                    part = part + [0] * (count - len(part))
            elif v.position >= v.loop[1]:
                span = v.loop[1] - v.loop[0]
                v.position = v.loop[0] + (v.position - v.loop[0]) % span
            a, b = v.left, v.right
            if a:
                left = [s + a * p for s, p in zip(left, part)]
            if b:
                right = [s + b * p for s, p in zip(right, part)]
        both = array.array("f", bytes(8 * count))
        both[0::2] = array.array("f", left)
        both[1::2] = array.array("f", right)
        out.extend(both)


def sequence_data(blob, base, size):
    """The command bytes of an `SSEQ`, which its header points at."""
    if blob[base:base + 4] != b"SSEQ" or size < 0x1C:
        raise SequenceError("the sequence does not open with SSEQ")
    at = _u32(blob, base + 0x18)
    if not 0x1C <= at < size:
        raise SequenceError("the sequence's data offset (+0x%X) is outside it"
                            % at)
    return blob[base + at:base + size]


class _Listener(object):
    """A bank that sounds nothing and remembers what was asked of it."""

    def __init__(self, bank):
        self.bank, self.heard = bank, set()

    def tone(self, program, key):
        t = self.bank.tone(program, key)
        if t is not None:
            self.heard.add((t.archive, t.wave))
        return None


class Facts(object):
    """What the notes alone say: `seconds` once through, `back` (where the
    game goes back to, in seconds, or None), and `tones`, every `(wave
    archive, sample)` it plays."""

    __slots__ = ("seconds", "back", "tones")

    def __init__(self, seconds, back, tones):
        self.seconds, self.back, self.tones = seconds, back, tones


def facts(data, bank):
    """`Facts` of a song. No sample is touched, so a list can show them."""
    return _facts(bytes(data), bytes(bank.blob[bank.base:bank.base
                                               + bank.size]))


@functools.lru_cache(maxsize=32)            # a file is opened more than once
def _facts(data, bank):
    listener = _Listener(InstrumentBank(bank, 0, len(bank)))
    player = Player(data, listener, None)
    starts, n = {}, 0
    while n <= LONGEST:
        before = player.tick
        done = player._advance()
        for tick in range(before, player.tick + 1):
            starts.setdefault(tick, n)
        if done:
            back = player.back()
            return Facts(n * STEP / RATE, starts[back] * STEP / RATE
                         if back is not None else None, listener.heard)
        n += 1 + _skip(player, starts, n)
    raise SequenceError("it has no end within 20 minutes")


def _skip(player, starts, n):
    """Go over the passes before the next command of any track: nothing in
    them is asked of `facts`. Returns how many, and notes in `starts` the pass
    at which the tick of that command begins."""
    ticks = min(t.wait for t in player.tracks.values() if not t.over) - 1
    if ticks < 1:
        return 0
    counter, tempo = player.counter, player.tempo
    # After k more passes, (counter + (k - 1) * tempo) // TICK ticks are done.
    passes = (TICK * (ticks + 1) - 1 - counter) // max(1, tempo) + 1
    if passes < 1:
        return 0
    done = (counter + (passes - 1) * tempo) // TICK
    if done == ticks:
        reached = max(1, -((counter - TICK * ticks) // tempo) + 1)
        starts.setdefault(player.tick + ticks, n + reached)
    player.counter = counter + passes * tempo - TICK * done
    player.tick += done
    for track in player.tracks.values():
        if not track.over:
            track.wait -= done
    return passes


def render(data, bank, sample, volume=127, name="song"):
    """The song as a stereo `Waveform`, once through (module header)."""
    samples, loop = Player(data, bank, sample, volume).play()
    wave = Waveform(name, samples, RATE, 2)
    wave.loop = loop
    return wave
