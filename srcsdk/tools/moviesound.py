"""srcsdk.tools.moviesound — the sound a game keeps beside a movie.

    got = moviesound.answer(path)       # core.movie.Outcome
    got.state, got.why, got.sounds      # which, how it is known, the sound

    for sound in moviesound.companions(path):  # the same `sounds`
        ...

Most Burnout movies hold a picture and no sound. The sound is in another
file, and which one belongs to which movie is the game's own decision, so it
is read where the game made it:

=====================  =====================================================
Burnout 3              one table in the executable: a movie name, and the
(PS2 and Xbox)         number of a segment of *OVID/MOVIE.RWS* (PS2) or a
                       wave of *ovid/movie.xwb* (Xbox). 36 is silence, and 34
                       is *TRACKS/_FEMAIN.RWS*.
Burnout Revenge        one function in the executable that compares the
(PS2 and Xbox)         movie's name with a list and returns the number of a
                       segment of *TRACKS/MOVIES.RWS* or a wave of
                       *Tracks/Movies.xwb*. The function is run here, on the
                       name, by a small reader of the instructions it uses.
Burnout Dominator PS2  *OVID/MOVIES.RWS* names each segment after its movie.
PSP                    an *.at3* beside the movie. Burnout Legends lists the
                       pairs; Burnout Dominator builds the sound's name from
                       the movie's.
Burnout 1 PS2          one function starts a stream with each movie:
                       *SPLASH.VAG* in the demos, *MENU.VAG* in the retail
                       game, *CREDITS.VAG*, and *INTROAVI.VAG* for the outro.
Burnout 2 PS2          *FMV.IVS* beside the test movie.
Burnout Legends DS     the first two sounds of *intro.dsxe*, started by the
                       function that plays the logo and then the intro.
Demos and prototypes   a short table of their own (Burnout 3), and four
                       numbered sounds in *TRACKS/E3.RWS* (Revenge).
=====================  =====================================================

Many movies have no sound because the game gives them none, and that is an
answer too: a row that says silence, a name the program never asks for, or a
sound file the disc does not have. `Outcome.why` is the sentence that says
which, and it says no more than was read: a list without a sound, or a name
that is not there. What nothing here can say is `UNKNOWN`, and offers no
sound. A program that is encrypted is one of those: it was not read.

Nothing is listed by build. The Burnout 3 table is found by what it is (129
pointers to movie names, a zero, and 129 small numbers whose track intros are
all 36) and every PS2 and Xbox executable held that has one gives the same
answer; the Revenge function is found by the literal `CREDS` it compares with.
`tools.movieaudio` reads two builds of each game by their SHA-256 and is kept
as the check on this module: `srcsdk.tests.test_moviesound` compares the two.

Only the bytes needed are read: a header, and the one segment. Stdlib-only.
"""
import array
import functools
import os
import posixpath
import re
import struct

from ..core import locator, movie as movie_mod, openable

PAIRED, SILENT, UNKNOWN = movie_mod.PAIRED, movie_mod.SILENT, movie_mod.UNKNOWN


def _silent(why):
    return movie_mod.Outcome(SILENT, why)


def _unknown(why):
    return movie_mod.Outcome(UNKNOWN, why)


def _paired(sounds, source=""):
    for sound in sounds:
        sound.source = source
    return movie_mod.Outcome(PAIRED, "", sounds)


#: What the Burnout 3 table's numbers mean when they are not a segment.
B3_ROWS, B3_SILENT, B3_FRONT_END = 129, 36, 34
#: Rows of that table that show a crash junction, silent in every build.
B3_INTROS = slice(82, 128)

#: The course each of those 46 movies shows, by the start of its name. The
#: map screen takes the movie from the record of the crash event, one of 100,
#: and the event's own name ends in its course. The records are the same in
#: all eight PS2 programs that have them, and the Xbox programs store the same
#: numbers for the same places on the map.
#:
#: On that screen the radio goes on. When the page of an event opens, it plays
#: one line of *TRACKS/<course>_V1/E_DJRACE* (the first letter is the language)
#: over the music, taken from a shuffled order: lines 1 to 22, or 23 to 30 for
#: a crash event. The movie starts nothing, and no line is this movie's.
B3_COURSES = {
    "alpine": "EU/C2", "docksid": "AS/C2", "downtow": "US/C2",
    "goldenc": "AS/C1", "islandp": "AS/C3", "riviera": "EU/C3",
    "silverl": "US/C3", "vineyar": "EU/C4", "waterfr": "US/C1",
    "winterc": "EU/C1"}


class _Unknown(ValueError):
    """The executable does not hold what this module looks for."""


class _NoAnswer(_Unknown):
    """The game's own function has no answer for this movie's name."""


class _NoProgram(_Unknown):
    """The game's program is not beside the movie."""


# --------------------------------------------------- where the files are ----
class _Place(object):
    """A movie's address, and the ones around it: a folder or a disc image."""

    def __init__(self, path):
        self.loc = locator.parse(str(path))
        if self.loc.segments and (len(self.loc.segments) != 1
                                  or self.loc.last.resolver != locator.DISC):
            raise _Unknown("a movie inside another container")
        leaf = (self.loc.last.key if self.loc.segments else self.loc.host)
        self.folder, self.name = posixpath.split(leaf.replace("\\", "/"))

    def beside(self, relative):
        """The address of `relative`, from the folder the movie is in."""
        path = posixpath.normpath(posixpath.join(self.folder, relative))
        if self.loc.segments:
            return str(self.loc.parent.child(locator.DISC, path))
        return path

    def read(self, relative, offset=0, length=None):
        """Bytes of a file near the movie, or None when there is no such file."""
        try:
            source = openable.open_source(self.beside(relative))
        except (OSError, ValueError):
            return None
        try:
            return source.read(offset, source.size if length is None else length)
        finally:
            source.close()

    def neighbors(self):
        """The names in the movie's folder, itself included."""
        return [self.name] + [n for n, _p in openable.siblings(
            self.beside(self.name))]

    def game(self):
        """What identifies the game this movie sits in: `(address, stamp)`.

        The address is of a name in the game's top folder, whether or not
        anything there has it.
        """
        stat = os.stat(self.loc.host if self.loc.segments
                       else self.beside(".."))
        return self.beside("../x"), (stat.st_size, stat.st_mtime_ns)


# ------------------------------------------------------- the executables ----
class _Image(object):
    """An executable's loaded segments: `[(address, bytes)]`."""

    def __init__(self, blob):
        self.parts = []
        if blob[:4] == b"\x7fELF":
            self.kind = "mips"
            at = struct.unpack_from("<I", blob, 28)[0]
            step, count = struct.unpack_from("<HH", blob, 42)
            for i in range(count):
                kind, off, va, _pa, size = struct.unpack_from("<5I", blob,
                                                              at + i * step)
                if kind == 1 and size:
                    self.parts.append((va, blob[off:off + size]))
        elif blob[:4] == b"XBEH":
            self.kind = "x86"
            base = struct.unpack_from("<I", blob, 0x104)[0]
            count, at = struct.unpack_from("<2I", blob, 0x11C)
            for i in range(count):
                _f, va, _vs, off, size = struct.unpack_from(
                    "<5I", blob, at - base + i * 0x38)
                if size:
                    self.parts.append((va, blob[off:off + size]))
        else:
            raise _Unknown("not a PS2 or Xbox executable")

    def read(self, va, n):
        for start, data in self.parts:
            if start <= va < start + len(data):
                return data[va - start:va - start + n]
        return b""

    def text(self, va):
        return self.read(va, 48).split(b"\0", 1)[0].decode("latin-1")

    def word(self, va):
        data = self.read(va, 4)
        # What the file does not hold starts as zero when the game runs.
        return struct.unpack("<I", data)[0] if len(data) == 4 else 0

    def addresses(self, pattern):
        for start, data in self.parts:
            for m in re.finditer(pattern, data):
                yield start + m.start()


def _boot_name(place):
    cnf = place.read("SYSTEM.CNF", 0, 4096) or b""
    m = re.search(rb"BOOT2?\s*=\s*cdrom0:\\?([^;\s]+)", cnf, re.I)
    return m.group(1).decode("ascii", "replace").replace("\\", "/") if m else ""


@functools.lru_cache(maxsize=4)
def _executables(probe, _stamp):
    """`((name, _Image), …)`: the programs in the game's top folder.

    The one the console starts comes first. A demo disc starts a menu, and
    the game is a program beside it.
    """
    place = _Place(probe)
    boot = _boot_name(place)
    others = [n for n, _p in openable.siblings(probe)
              if n.lower().endswith((".xbe", ".elf"))
              and n.lower() not in ("update.xbe", "dashupdate.xbe")]
    # A folder of extracted files may have no list to ask for.
    names = [n for n in [boot, "default.xbe"] if n]
    names += sorted(others, key=lambda n: ("b" not in n.lower()[:1], n))
    out, seen = [], set()
    for name in names:
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        head = place.read(name, 0, 4)
        if head not in (b"\x7fELF", b"XBEH"):
            continue
        try:
            out.append((posixpath.basename(name), _Image(place.read(name))))
        except (_Unknown, struct.error):
            continue
    return tuple(out)


def _programs(place):
    got = _executables(*place.game())
    if not got:
        raise _NoProgram()
    return got


@functools.lru_cache(maxsize=4)
def _portable(address, _stamp):
    """The movie table of a PSP game, from one program file.

    `{movie name: (sound name, …)}`, lower case. Empty when the program has
    no such table, and None when the file is not there or is encrypted.
    Burnout Legends lists 132 movies and then, in the same order, the 132
    sounds they play with.
    """
    try:
        source = openable.open_source(address)
    except (OSError, ValueError):
        return None
    try:
        blob = source.read(0, source.size) if source.size < 64 << 20 else b""
    finally:
        source.close()
    try:
        image = _Image(blob)
    except (_Unknown, struct.error):
        return None
    names = {va: posixpath.basename(image.text(va).replace("\\", "/")).lower()
             for va in image.addresses(rb"(?i)[\w\\/%]+\.(?:pmf|at3)\0")}
    for _start, data in image.parts:
        words = array.array("I", data[:len(data) // 4 * 4])
        run = []
        for word in words:
            if word in names:
                run.append(names[word])
                continue
            half = len(run) // 2
            if half >= 20 and all(n.endswith(".pmf") for n in run[:half]) \
                    and all(n.endswith(".at3") for n in run[half:]):
                table = {}
                for movie, sound in zip(run, run[half:]):
                    table.setdefault(movie, []).append(sound)
                return {k: tuple(v) for k, v in table.items()}
            run = []
    return {}


@functools.lru_cache(maxsize=4)
def b3_table(image):
    """`((movie name, number), …)` from a Burnout 3 executable, or `()`."""
    names = {va: image.text(va).replace("\\", "/").lower() for va in
             image.addresses(rb"(?i)(?:D:\\)?(?:ovid|tracks)\\[\w%]+\.(?:m2v|xmv)\0")}
    for start, data in image.parts:
        words = array.array("I", data[:len(data) // 4 * 4])
        run = 0
        for i, word in enumerate(words):
            if word in names:
                run += 1
                continue
            if run >= B3_ROWS - 1 and word == 0:
                # The Xbox demos put two rating movies before the usual rows.
                more = max(0, run - B3_ROWS)
                rows = [names[w] for w in words[i - run:i]]
                for k in range(i, min(i + 64, len(words) - B3_ROWS)):
                    sound = words[k + 1:k + 1 + B3_ROWS]
                    if words[k + 1] and max(sound) <= B3_SILENT \
                            and set(sound[B3_INTROS]) == {B3_SILENT}:
                        ahead = words[k + 1 - more:k + 1]
                        if any(n > B3_SILENT for n in ahead):
                            rows, ahead = rows[more:], ahead[:0]
                        return tuple(zip(
                            (r[3:] if r.startswith("d:/") else r
                             for r in rows), ahead + sound))
            run = 0
    return ()


class _Compared(Exception):
    """The function called its string comparison."""


class _MipsChoice(object):
    """Burnout Revenge's PS2 function, run on a movie name.

    It takes a place for its answer and the name, and is a chain of
    `if (compare(name, "TR_DT", 5) == 0) return 25;`. The instructions below
    are all it uses. Memory the executable does not fill, which is where the
    game keeps the chosen language, reads as `language`.
    """

    def __init__(self, image):
        self.image = image
        literals = set(image.addresses(rb"(?<=\0)CREDS\0"))
        start = None
        for base, data in image.parts:
            words = array.array("I", data[:len(data) // 4 * 4])
            for i, w in enumerate(words):
                if w >> 16 != 0x24A5:           # addiu a1, a1, low
                    continue
                low = (w & 0xFFFF) - ((w & 0x8000) << 1)
                for j in range(i - 1, max(-1, i - 6), -1):
                    if words[j] >> 16 == 0x3C05:        # lui a1, high
                        if ((words[j] & 0xFFFF) << 16) + low in literals:
                            start = base + 4 * i
                        break
                if start is not None:
                    break
            if start is not None:
                break
        if start is None:
            raise _Unknown("no comparison with the credits movie")
        for back in range(64):                  # to the stack frame's opening
            w = image.word(start - 4 * back)
            if w >> 16 == 0x27BD and w & 0x8000:
                self.entry = start - 4 * back
                return
        raise _Unknown("the comparison's function does not open as expected")

    def __call__(self, name, language=0):
        reg = [0] * 32
        out, text = 0xF0000000, 0xE0000000
        reg[4], reg[5], reg[29], reg[31] = out, text, 0xD0000000, 0xFFFFFFF0
        memory = {}
        asked = []
        pc, after = self.entry, None

        def signed(v):
            return v - (1 << 32) if v & 0x80000000 else v

        for _ in range(20000):
            w, branch = self.image.word(pc), after
            after = None
            op, rs, rt = w >> 26, w >> 21 & 31, w >> 16 & 31
            imm = (w & 0xFFFF) - ((w & 0x8000) << 1)
            if w == 0:
                pass
            elif op == 0x0F:
                reg[rt] = (w & 0xFFFF) << 16
            elif op in (0x08, 0x09, 0x19):              # addi(u), daddiu
                reg[rt] = (reg[rs] + imm) & 0xFFFFFFFF
            elif op == 0x0B:                            # sltiu
                reg[rt] = int(reg[rs] < (imm & 0xFFFFFFFF))
            elif op == 0x0A:                            # slti
                reg[rt] = int(signed(reg[rs]) < imm)
            elif op == 0x0E:                            # xori
                reg[rt] = reg[rs] ^ (w & 0xFFFF)
            elif op in (0x23, 0x37, 0x1E):              # lw, ld, lq
                at = (reg[rs] + imm) & 0xFFFFFFFF
                if at in memory:
                    reg[rt] = memory[at]
                elif self.image.read(at, 4):
                    reg[rt] = self.image.word(at)
                else:
                    reg[rt] = language
                    asked.append(at)
            elif op in (0x2B, 0x3F, 0x1F):              # sw, sd, sq
                memory[(reg[rs] + imm) & 0xFFFFFFFF] = reg[rt]
            elif op in (0x04, 0x05, 0x14, 0x15):        # beq, bne, and likely
                if (reg[rs] == reg[rt]) == (op & 1 == 0):
                    after = pc + 4 + imm * 4
                elif op & 0x10:                 # not taken: skips what follows
                    pc += 4
            elif op == 0x02:
                after = (w & 0x3FFFFFF) << 2
            elif op == 0x03:                            # jal: the comparison
                after = "compare"
            elif op == 0 and w & 0x3F in (0x21, 0x2D, 0x25):    # (d)addu, or
                reg[w >> 11 & 31] = (reg[rs] | reg[rt] if w & 0x3F == 0x25
                                     else (reg[rs] + reg[rt]) & 0xFFFFFFFF)
            elif op == 0 and w & 0x3F == 0x08:          # jr ra
                after = reg[rs]
            elif op == 0 and w & 0x3F in (0x0A, 0x0B):  # movz, movn
                if (reg[rt] == 0) == (w & 0x3F == 0x0A):
                    reg[w >> 11 & 31] = reg[rs]
            else:
                raise _Unknown("an instruction this reader does not know "
                               "(%08X at %X)" % (w, pc))
            reg[0] = 0
            pc += 4
            if branch == "compare":
                if reg[4] != text:
                    raise _Unknown("the function compares something else")
                literal, n = self.image.text(reg[5]), reg[6]
                reg[2] = int(name[:n].lower() != literal[:n].lower())
            elif branch is not None:
                if branch == 0xFFFFFFF0:
                    value = memory.get(out)
                    if value is None:
                        raise _NoAnswer("the function gave no answer")
                    return signed(value), bool(asked)
                pc = branch
        raise _Unknown("the function did not finish")


class _X86Choice(object):
    """The same function as the Xbox compiler wrote it.

    `push n; push literal; push name; call compare; add esp, 12; test eax,
    eax`, then a jump over `mov [edi], number; ret`. Three forms follow the
    test, and PAL's language test is a fourth.
    """

    HEAD = re.compile(rb"\x6A(.)\x68(....)\x56\xE8....\x83\xC4\x0C\x85\xC0",
                      re.S)

    def __init__(self, image):
        self.rows = []
        literals = [struct.pack("<I", va)
                    for va in image.addresses(rb"(?<=\0)CREDS\0")]
        for base, data in image.parts:
            hit = next((m for m in self.HEAD.finditer(data)
                        if m.group(2) in literals), None)
            if hit is not None:
                break
        else:
            raise _Unknown("no comparison with the credits movie")
        first = data.rfind(b"\xCC\xCC", 0, hit.start()) + 2
        at = first
        while True:
            m = self.HEAD.match(data, at)
            if m is None:
                break
            text = image.text(struct.unpack("<I", m.group(2))[0])
            number, at = self._answer(data, m.end())
            self.rows.append((text[:m.group(1)[0]].lower(), number))
        if len(self.rows) < 50:
            raise _Unknown("the comparison's function does not read as expected")

    @staticmethod
    def _answer(data, at):
        """`(number, or (language, base)), offset of the next comparison)`."""
        head = data[at:at + 2]
        if data[at:at + 1] == b"\x75":                  # not equal: skip
            follow = at + 2 + data[at + 1]
            body = data[at + 2:follow]
            if body[:2] == b"\xC7\x07":
                return struct.unpack_from("<i", body, 2)[0], follow
            if body[:2] == b"\x89\x07":
                return 0, follow
            m = re.match(rb"\x83\x3D....(.)\x0F\x95\xC0\x83\xC0(.)\x89\x07",
                         body, re.S)
            if m:
                return (m.group(1)[0], m.group(2)[0]), follow
        else:                                           # equal: elsewhere
            if head == b"\x0F\x84":
                follow = at + 6
                target = follow + struct.unpack_from("<i", data, at + 2)[0]
            elif head[:1] == b"\x74":
                follow = at + 2
                target = follow + data[at + 1]
            else:
                follow = target = at
            if data[target:target + 2] == b"\xC7\x07":
                return struct.unpack_from("<i", data, target + 2)[0], follow
        raise _Unknown("an answer this reader does not know (%s)"
                       % data[at:at + 8].hex(" "))

    def __call__(self, name, language=0):
        for text, number in self.rows:
            if name[:len(text)].lower() == text:
                if isinstance(number, tuple):
                    # setne: the base for the language, one more for the rest
                    return number[1] + (language != number[0]), True
                return number, False
        raise _NoAnswer("the function gave no answer")


@functools.lru_cache(maxsize=4)
def revenge_choice(image):
    return _MipsChoice(image) if image.kind == "mips" else _X86Choice(image)


#: The game's own number for each language, with the name a person knows and
#: the code a player shows. The list is the engine's `EGtLanguage`, spelled out
#: in the debug symbols of the Burnout Dominator prototype of January 31, 2007.
#: Revenge uses two: one PAL disc gives Danish (13) its own attract soundtrack,
#: and the other gives English (0) its own.
LANGUAGES = {
    0: ("English", "eng"), 1: ("US English", "eng"), 2: ("Japanese", "jpn"),
    3: ("German", "ger"), 4: ("French", "fre"), 5: ("Spanish", "spa"),
    6: ("Italian", "ita"), 7: ("Korean", "kor"),
    8: ("Traditional Chinese", "chi"), 9: ("Portuguese", "por"),
    10: ("Dutch", "dut"), 11: ("Swedish", "swe"), 12: ("Finnish", "fin"),
    13: ("Danish", "dan"),
}


def revenge_segments(image, name):
    """`[(segment, sound name, language code)]` for a Revenge movie."""
    choose = revenge_choice(image)
    number, conditional = choose(name)
    if not conditional:
        return [(number, "", "und")] if number >= 0 else []
    found = {}
    for language in range(32):
        found.setdefault(choose(name, language)[0], []).append(language)
    if len(found) == 1:                 # it read the language and did not need it
        return [(number, "", "und")] if number >= 0 else []
    out = []
    for number, languages in found.items():
        if number < 0:
            continue
        if len(languages) == 1:
            label, code = LANGUAGES.get(
                languages[0], ("game language %d" % languages[0], "und"))
        else:
            label, code = "other game languages", "und"
        out.append((number, label, code))
    return out


# --------------------------------------------------------- the sound banks --
class _Range(object):
    """Part of a file as a byte string that is read when it is sliced."""

    def __init__(self, path, start, size):
        self.path, self.start, self.size = path, start, size
        self._source = None

    def __len__(self):
        return self.size

    def __getitem__(self, index):
        start, stop, _step = index.indices(self.size)
        if self._source is None:
            self._source = openable.open_source(self.path)
        return self._source.read(self.start + start, max(0, stop - start))

    def close(self):
        if self._source is not None:
            self._source.close()
            self._source = None


def _rws_bank(place, relative):
    """`(rwaudio.MusicBank, its _Range)` from a bank's first bytes."""
    from ..codecs import rwaudio, xadpcm
    head = place.read(relative, 0, 65536)
    if not head:
        raise _Unknown("%s is not there" % posixpath.basename(relative))
    outer, _size, _v, inner, dsize = struct.unpack_from("<5I", head)
    after = 24 + dsize
    if outer != rwaudio.ID_MUSICBANK or inner != rwaudio.ID_MUSICDICT \
            or after + 12 > len(head):
        raise _Unknown("%s is not a streamed sound bank"
                       % posixpath.basename(relative))
    kind, size = struct.unpack_from("<2I", head, after)
    if kind != rwaudio.ID_MUSICSTREAM:
        raise _Unknown("a sound bank with no samples")
    record = head[24:24 + dsize]
    codec, order, name = rwaudio._music_dictionary(record)
    fmt = xadpcm.read_stream_format(record, rwaudio.DATA_TYPES)
    samples = _Range(place.beside(relative), after + 12, size)
    return rwaudio.MusicBank(None, dsize, size, False, codec, order, name,
                             samples, fmt), samples


def _rws_segment(place, relative, segment):
    def make():
        bank, samples = _rws_bank(place, relative)
        try:
            wave = bank.decode(segment=segment)
        finally:
            samples.close()
        if wave is None:
            raise movie_mod.MovieError(bank.reason() or "the sound did not decode")
        return wave
    return make


def _xwb_wave(place, relative, number):
    def make():
        from ..codecs import ffaudio, xwb
        head = place.read(relative, 0, 40)
        if not head or head[:4] != xwb.MAGIC:
            raise movie_mod.MovieError("%s is not there"
                                       % posixpath.basename(relative))
        _version, _bo, _bl, entries, _el, _no, _nl, data = \
            struct.unpack_from("<8I", head, 4)
        rec = entries + number * xwb.ENTRY_SIZE
        words = struct.unpack("<6I", place.read(relative, rec, xwb.ENTRY_SIZE))
        wave = xwb.Wave(number, rec, words, data)
        payload = place.read(relative, wave.offset, wave.play_length)
        if wave.tag != xwb.TAG_WMA:
            return xwb.WaveBank(3, (), 0, "", 0, 0, 0, 0, (), 0,
                                _At(wave.offset, payload)).waveform(wave)
        wave.asf = xwb.read_asf_header(payload[:4096])
        return ffaudio.decode_checked(
            payload, xwb.wma_decoder(wave), relative, input_format="asf_o",
            rate=wave.sample_rate, channels=wave.channels)
    return make


class _At(object):
    """Bytes that begin at an offset, for a reader that slices a whole file."""

    def __init__(self, start, data):
        self.start, self.data = start, data

    def __getitem__(self, index):
        return self.data[index.start - self.start:index.stop - self.start]


# ------------------------------------------------------------ the answers --
def _bank_sound(place, relative, number, label="", code="und", how=""):
    bank = posixpath.basename(relative)
    xbox = relative.lower().endswith(".xwb")
    make = (_xwb_wave if xbox else _rws_segment)(place, relative, number)
    return movie_mod.waveform_sound(
        "Soundtrack (%s)" % label if label else "Soundtrack", make, code,
        origin="%s, %s %d%s" % (bank, "wave" if xbox else "segment", number + 1,
                                how))


def _with(place, relative, sounds):
    """The sounds of one bank, or where they are when the bank is not here."""
    if place.read(relative, 0, 16):
        return _paired(sounds, place.beside(relative))
    out = _paired(())
    out.why = ("It is in %s, which is not beside this movie."
               % posixpath.basename(relative))
    return out


#: What a list or a screen without a sound for a movie says, and no more.
WITHOUT = "The game plays this movie without a sound of its own. "


def _row_silent(program, more=""):
    return _silent(WITHOUT + "The list in %s that gives each movie its sound "
                   "has none for it.%s" % (program, more))


def _never_named(program):
    return _silent("%s never names this movie, so no sound is known for it."
                   % program)


def _over_the_map(place):
    """What is heard over a movie of a Burnout 3 crash junction, or `""`."""
    course = B3_COURSES.get(re.sub(r"\d+\..*", "", place.name.lower()))
    if course is None:
        return ""
    folder = "TRACKS/%s_V1" % course
    banks = sorted(n.upper() for n, _p in openable.siblings(
        place.beside("../%s/x" % folder))
        if re.fullmatch(r"(?i)[a-z]_djrace\.(rws|xwb)", n))
    if not banks:
        return ""
    return (" It is shown on the page of a crash event. The menu music goes "
            "on there, and the commentator says one line, picked at random "
            "from lines 23 to 30 of %s in %s, so no one sound belongs to the "
            "movie." % ((", ".join(banks[:-1]) + ("," if len(banks) > 2 else "")
                         + " or " if banks[1:] else "") + banks[-1], folder))


def _burnout3(place, program, table, xbox):
    leaf = place.folder.rsplit("/", 1)[-1].lower() + "/" + place.name.lower()
    numbers = {n for name, n in table
               if re.fullmatch(re.escape(name).replace("%d", r"\d+"), leaf)}
    if len(numbers) != 1:
        return _unknown("The list in %s that gives each movie its sound does "
                        "not have this one." % program)
    number = numbers.pop()
    if number == B3_SILENT:
        return _row_silent(program, _over_the_map(place))
    how = ", by the game's own movie table"
    relative = "../TRACKS/_FEMAIN.RWS" if number == B3_FRONT_END else \
        "../OVID/movie.xwb" if xbox else "../OVID/MOVIE.RWS"
    return _with(place, relative, [_bank_sound(
        place, relative, 0 if number == B3_FRONT_END else number, how=how)])


@functools.lru_cache(maxsize=8)
def b3_early_table(image):
    """`((movie, sound or None), …)` from a Burnout 3 demo or early prototype.

    Pointers to at least five names in *Data*, and a second run of the same
    length, no more than 32 words on, whose first entry is a sound in
    *sound\\streams* and whose others are such a sound or nothing.
    """
    def leaves(pattern):
        return {va: posixpath.basename(image.text(va).replace("\\", "/")).lower()
                for va in image.addresses(pattern)}
    movies = leaves(rb"(?i)(?:D:\\)?(?:\w+\\)?data\\\w+\.(?:m2v|xmv)\0")
    sounds = leaves(rb"(?i)(?:\w+\\)?sound\\streams\\\w+\.rws\0")
    for _start, data in image.parts:
        words = array.array("I", data[:len(data) // 4 * 4])
        for i, word in enumerate(words):
            if word not in movies or i and words[i - 1] in movies:
                continue
            run = 0
            while i + run < len(words) and words[i + run] in movies:
                run += 1
            if run < 5:
                continue
            for k in range(i + run, min(i + run + 32, len(words) - run)):
                if words[k] in sounds:
                    # The second list starts here, and rows between the first
                    # run and it are movies this disc does not have.
                    rows = []
                    for n in range(k - i):
                        name = movies.get(words[i + n])
                        if name:
                            rows.append((name, sounds.get(words[k + n])))
                    return tuple(rows)
    return ()


def _burnout3_early(place, program, image):
    """The movies in *DATA*, before the game had its long list.

    The two June 2004 prototypes repeat some names further down their list,
    with another sound. The first row is the one that counts: the Xbox build
    shows numbers 2, 3, 4, and 5 and no other, and the PS2 build starts at 0
    and goes to 3.
    """
    name = place.name.lower()
    rows = b3_early_table(image)
    sound = next((s for movie, s in rows if movie == name), None)
    stem = name.split(".", 1)[0]
    own = "../SOUND/STREAMS/%s.RWS" % stem.upper()
    if sound:
        relative = "../SOUND/STREAMS/" + sound.upper()
        return _with(place, relative, [_bank_sound(
            place, relative, 0, how=", by the game's own movie list")])
    if name in {movie for movie, _s in rows}:
        return _row_silent(program)
    if place.read(own, 0, 16):
        return _paired([_bank_sound(place, own, 0, how=", which has the "
                                    "movie's name")], place.beside(own))
    return _never_named(program)


#: The rank-up movies of Revenge, `RU02` to `RU11`. The rank-up screen starts
#: a stream itself, 13 on from the new rank, before it shows the movie: the
#: same constant in every PS2 and Xbox build that has the screen. The ten
#: pictures and the ten sounds last the same to 0.01 s, and the seven movies
#: that hold their own sound on Xbox hold these.
RANK_UP, RANK_UP_FIRST = re.compile(r"ru(\d\d)_", re.I), 13


def _revenge(place, program, image, xbox):
    revenge_choice(image)               # `_Unknown` when it is not this game
    relative = "../TRACKS/Movies.xwb" if xbox else "../TRACKS/MOVIES.RWS"
    rank = RANK_UP.match(place.name)
    if rank and next(iter(image.addresses(rb"ShowRankUp\0")), None):
        return _with(place, relative, [_bank_sound(
            place, relative, RANK_UP_FIRST + int(rank.group(1)),
            how=", which the rank-up screen starts for this rank")])
    try:
        segments = revenge_segments(image, place.name)
    except _NoAnswer:
        stem = re.escape(place.name[:4].encode("ascii", "replace"))
        if next(iter(image.addresses(b"(?i)" + stem)), None) is None:
            return _never_named(program)
        return _unknown("The list in %s that gives each movie its sound does "
                        "not have this one." % program)
    if not segments:
        return _row_silent(program)
    return _with(place, relative, [
        _bank_sound(place, relative, number, label, code,
                    ", by the game's own choice for this movie")
        for number, label, code in segments])


#: The one Revenge build without the function, the PS2 prototype of July 14,
#: 2005, starts a movie sound from one place only, its EA logo screen. Its
#: bank names two sounds that are a movie's own (88.42 s and 88.47 s for the
#: attract movie), and the other 21 are one 19.27 s placeholder.
NAMED_FOR_A_MOVIE = (("ea_", "00EALogo"), ("attr_", "01Attract"))


def _revenge_named(place):
    bank, samples = _rws_bank(place, "../TRACKS/MOVIES.RWS")
    samples.close()
    names = [segment.name for segment in bank.stream_format.segments]
    if NAMED_FOR_A_MOVIE[0][1] not in names:
        return _unknown("Nothing in the game's program that could be read "
                        "says which sound it plays with this movie.")
    for stem, wanted in NAMED_FOR_A_MOVIE:
        if place.name.lower().startswith(stem) and wanted in names:
            return _paired([_bank_sound(
                place, "../TRACKS/MOVIES.RWS", names.index(wanted),
                how=", which the bank names %s" % wanted)],
                place.beside("../TRACKS/MOVIES.RWS"))
    return _silent(WITHOUT + "This prototype starts a movie sound only for "
                   "the EA logo, and the other sounds in its MOVIES.RWS are a "
                   "placeholder.")


#: The four sounds of a Revenge demo, *TRACKS/E3.RWS*, by the screen that
#: starts each. The screens for the Criterion logo, the legal notice, and the
#: advertisement start none.
REVENGE_DEMO = (("englis", 0), ("ealogo", 0), ("att", 1), ("mainmenu", 2),
                ("traffic", 3), ("cri", None), ("legal", None), ("mrkt", None))


def _revenge_demo(place):
    number = next((n for stem, n in REVENGE_DEMO
                   if place.name.lower().startswith(stem)), -1)
    if number == -1:
        return _unknown("The demo keeps four sounds in E3.RWS, and nothing "
                        "says that one is this movie's.")
    if number is None:
        return _silent(WITHOUT + "The demo's screen for it starts none of the "
                       "four sounds in E3.RWS.")
    return _paired([_bank_sound(
        place, "../TRACKS/E3.RWS", number,
        how=", which the demo's screen for this movie starts")],
        place.beside("../TRACKS/E3.RWS"))


def _dominator(place):
    relative = "../OVID/MOVIES.RWS"
    if not place.read(relative, 0, 16):
        relative = "MOVIES.RWS"
    bank, samples = _rws_bank(place, relative)
    samples.close()
    stem = place.name.rsplit(".", 1)[0]
    for n, segment in enumerate(bank.stream_format.segments):
        if (segment.name or "").lower() == stem.lower():
            return _paired([_bank_sound(place, relative, n, how=", which "
                                        "carries this movie's name")],
                           place.beside(relative))
    return _silent(WITHOUT + "It asks MOVIES.RWS for a sound with the "
                   "movie's name, and there is none called %s." % stem.upper())


def _at3(place, relative, how):
    from ..codecs import riff

    def make():
        codec = riff.RiffCodec()
        from ..core import preview
        tracks = codec.previews(codec.parse(place.read(relative)),
                                None).get(preview.AUDIO, ())
        wave = tracks[0].decode_waveform() if tracks else None
        if wave is None:
            raise movie_mod.MovieError(tracks[0].note if tracks
                                       else "the sound did not decode")
        return wave
    return _paired([movie_mod.waveform_sound(
        "Soundtrack", make,
        origin="%s, %s" % (posixpath.basename(relative), how))],
        place.beside(relative))


PORTABLE_PROGRAMS = ("../../SYSDIR/BOOT.BIN", "../../SYSDIR/EBOOT.BIN",
                     "../BURNOUT.PRX")


def _unread(place):
    """Why no program of a PSP disc could be asked."""
    if any(place.read(name, 0, 4) == b"~PSP" for name in PORTABLE_PROGRAMS):
        return ("SRC cannot read this game's program, which is encrypted, and "
                "the program is what says which sound goes with this movie.")
    return ("The game's program is not beside this movie, and the program is "
            "what says which sound goes with it.")


def _portable_tables(place):
    """The movie table of each program on a PSP disc that can be read."""
    for program in PORTABLE_PROGRAMS:
        address = place.beside(program)
        try:
            stat = os.stat(place.loc.host if place.loc.segments else address)
        except OSError:
            continue
        table = _portable(address, (stat.st_size, stat.st_mtime_ns))
        if table is not None:
            yield table


def _listed(table, name):
    """The sounds a PSP game's list gives a movie. `titles%d.pmf` is a row
    for every number."""
    for movie, sounds in table.items():
        m = re.fullmatch(re.escape(movie).replace("%d", r"(\d+)"), name.lower())
        if m:
            return [s.replace("%d", m.group(1)) if m.groups() else s
                    for s in sounds]
    return []


def _psp(place):
    def there(relative):
        return place.read(relative, 0, 4) == b"RIFF"

    stem = place.name.rsplit(".", 1)[0]
    if stem.lower() == "icon1":
        if there("SND0.AT3"):
            return _at3(place, "SND0.AT3",
                        "which the PSP's own menu plays with this picture")
        return _silent("This is the picture the PSP's own menu shows for the "
                       "game. Its sound would be SND0.AT3, and the disc has no "
                       "such file.")
    own = stem + ".at3"
    tables = list(_portable_tables(place))
    table = next((t for t in tables if t), {})
    rows = _listed(table, place.name)
    for name in rows:
        if there(name):
            return _at3(place, name, "by the game's own list of movies")
    wanted = " or ".join(sorted(r.upper() for r in rows))
    if there(own):
        return _at3(place, own, "the sound file of the same name beside the "
                    "movie" + (". This game's list asks for %s, which the disc "
                               "does not have" % wanted if rows else ""))
    if rows:
        return _silent("The game's list of movies gives this one %s, and the "
                       "disc has no such file." % wanted)
    if table:
        return _silent("The game's list of movies does not have this one, so "
                       "no sound is known for it.")
    if place.read(own, 0, 4) == b"":            # None is no file at all
        return _silent("The game keeps a movie's sound in a file with the "
                       "movie's name, and this one's, %s, is empty."
                       % own.upper())
    pairs = {}
    for name in place.neighbors():
        base, _dot, ext = name.lower().rpartition(".")
        pairs.setdefault(base, set()).add(ext)
    if any({"pmf", "at3"} <= kinds for kinds in pairs.values()):
        if not tables:
            return _unknown(_unread(place) + " No sound file beside it has "
                            "the movie's name.")
        return _silent("The game keeps a movie's sound in a file with the "
                       "movie's name beside it, and the disc has no such file "
                       "for this one.")
    return _unknown("Nothing beside this movie says which sound, if any, was "
                    "played with it.")


#: Burnout 1 on PS2, and the test movie of the Burnout 2 prototypes: the
#: stream each movie starts, by the start of the movie's name.
#:
#: One function of Burnout 1 draws the movie and starts the stream: number 33
#: of its list for the outro, 34 for the credits, and for the splash movie 35,
#: *SPLASH.VAG*, in the three demos and 32, *MENU.VAG*, in the Japanese
#: prototype and both retail builds. The lengths agree where a stream is made
#: for its movie: 50.98 s and 51.3 s for the demos' splash movie, 22.0 s and
#: 21.5 s for their outro, 42.58 s and 42.6 s for the test movie.
EARLY = (("splash", ("SPLASH.VAG", "MENU.VAG")), ("credits", ("CREDITS.VAG",)),
         ("outro", ("INTROAVI.VAG",)), ("testat", ("FMV.IVS",)))


def _track(codec, place, relative, index=0, platform="ps2"):
    """One wave of a sound file beside the movie, decoded when asked for."""
    def make():
        from ..codecs.base import Context
        from ..core import preview
        tracks = codec.previews(
            codec.parse(place.read(relative)),
            Context(platform=platform, source=place.beside(relative))
        ).get(preview.AUDIO, ())
        wave = tracks[index].decode_waveform() if index < len(tracks) else None
        if wave is None:
            raise movie_mod.MovieError("the sound did not decode")
        return wave
    return make


def _ds(place):
    """Burnout Legends on the DS, whose program does it in one function.

    It loads *intro.dsxe*, starts sequence 0, and plays the EA logo of the
    chosen language; then it starts sequence 1 and plays *INTRO.mvi*. Each
    sequence is one wave, and the second lasts 14.63 s for a 14.67 s movie.
    """
    from ..codecs import dssdat
    name = place.name.lower()
    index = 0 if name.startswith("logo_") else 1 if name == "intro.mvi" else None
    relative = "../intro.dsxe"
    if index is None:
        return _unknown("Nothing beside this movie says which sound, if any, "
                        "was played with it.")
    codec = dssdat.SdatCodec()
    return _with(place, relative, [movie_mod.waveform_sound(
        "Soundtrack", _track(codec, place, relative, index, "ds"),
        origin="intro.dsxe, wave %d, which the game starts with this movie"
        % (index + 1))])


def _early(place):
    """`Outcome`, or None when this is not one of those movies."""
    name = place.name.lower()
    if name in ("srcintro.m2v", "srcnscan.m2v"):
        return _silent(WITHOUT + "This prototype starts music only when a "
                       "race starts.")
    wanted = next((f for stem, f in EARLY if name.startswith(stem)), ())
    relative = next((f for f in wanted if place.read(f, 0, 16)), None)
    if relative is None:
        return None
    from ..codecs import ivs, vag
    codec = (vag.VagCodec if relative.endswith(".VAG") else ivs.IvsCodec)()
    return _paired([movie_mod.waveform_sound(
        "Soundtrack", _track(codec, place, relative), origin="%s, %s" % (relative, (
            "the menu music, which the game starts with this movie"
            if relative == "MENU.VAG" else
            "which the game starts with this movie")))], place.beside(relative))


def answer(path):
    """The `core.movie.Outcome` for the movie at `path`, its own sound aside.

    `PAIRED`, `SILENT`, or `UNKNOWN`, with one sentence saying how it is
    known. Never raises for a missing or odd companion: the picture still
    plays, and what could not be read is `UNKNOWN`.
    """
    try:
        return _answer(_Place(path))
    except _NoProgram:
        return _unknown("The game's program, which says which sound goes with "
                        "a movie, is not in the folder above this one. Open "
                        "the whole game, as a folder or a disc image, to hear "
                        "it.")
    except _Unknown as exc:
        return _unknown("%s." % (str(exc)[:1].upper() + str(exc)[1:]))
    except (OSError, ValueError, struct.error, IndexError):
        return _unknown("The files beside this movie could not be read.")


def _answer(place):
    folder = place.folder.rsplit("/", 1)[-1].lower()
    # Two prototypes keep a replaced movie as `CrtGames.xmv.old`.
    ext = next((part for part in reversed(place.name.lower().split(".")[1:])
                if part in ("m2v", "xmv", "pmf", "mvi")), "")
    if ext == "pmf":
        return _psp(place)
    if ext == "mvi":
        return _ds(place)
    if ext not in ("m2v", "xmv"):
        return _unknown("Nothing beside this movie says which sound, if any, "
                        "was played with it.")
    if ext == "m2v" and "/psp_game/" in (place.folder + "/").lower():
        left = "This is a PlayStation 2 movie left on a PSP disc. "
        tables = list(_portable_tables(place))
        if not tables:
            return _unknown(left + _unread(place))
        if not any(tables):
            return _unknown(left + "The game's program has no list of movies "
                            "that could be read.")
        return _silent(left + "The game's list of movies does not have it, so "
                       "no sound is known for it.")
    if ext == "m2v":
        early = _early(place)
        if early is not None:
            return early
        if folder == "tvid" or folder == "ovid" and place.read(
                "MOVIES.RWS", 0, 16):
            return _dominator(place)
    if folder == "ovid" and place.read("../TRACKS/E3.RWS", 0, 16):
        return _revenge_demo(place)
    programs = _programs(place)
    if folder in ("ovid", "tracks"):
        for program, image in programs:
            table = b3_table(image)
            if table:
                return _burnout3(place, program, table, ext == "xmv")
        for program, image in programs:
            try:
                return _revenge(place, program, image, ext == "xmv")
            except _NoAnswer:
                raise
            except _Unknown:
                continue
        return _revenge_named(place)
    for program, image in programs:
        if b3_early_table(image):
            return _burnout3_early(place, program, image)
    if folder == "frontend":            # Burnout 2, whose menus are its own
        stem = re.escape(place.name.split(".", 1)[0].encode("ascii", "replace"))
        if not any(True for _n, image in programs
                   for _va in image.addresses(b"(?i)" + stem)):
            return _never_named(programs[0][0])
    return _unknown("Nothing in the game's program that could be read says "
                    "which sound, if any, it plays with this movie.")


def companions(path):
    """Every `core.movie.Sound` the game keeps for the movie at `path`."""
    return answer(path).sounds
