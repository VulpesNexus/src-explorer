"""srcsdk.tools.audionames — the songs of EA Trax, by the game's own list.

    titles(path)            -> {number: {"artist", "title", "album", ...}}
    numbers(path, tracks)   -> the song number of each sound of the file
    find(path)              -> where the game that holds this song file is

``path`` is a song file in a game's folder or on a disc image. **No title is
written in this module or in any table that ships.** Every one is read from
the player's own disc when it is asked for, in the language that
`knowledge.gamenames.language_files` picks, as the names of vehicles and
tracks are. A song file with no game around it has its number and no title.

A song's number is the game's own: the name of its segment in a PS2 stream
(``05``), the number in the name of its file (``EATrax05.mus``, ``05.wma``),
and on the Xbox its place in the bank, where the second bank goes on after the
first (22 songs in Burnout 3, 20 in Revenge). A number means one recording on
every console: by content, 44 of 44 songs of Burnout 3 on the Xbox, 41 of 41 of
Revenge on the Xbox and on the Xbox 360, and 36 of 36 of Dominator on the PSP
are nearest to the PS2 song of their own number, at 0.98 or more (2026-12-23).
The Burnout 3 prototypes of July 2004 have seven other songs, which their own
list names.

The two kinds of list (measured 2026-12-23 over every held build)
-----------------------------------------------------------------
**Burnout 3 and Legends on PSP** (``_records``). The program holds one 24-byte
record per song: the number, 0, the string numbers of title, album, and
artist, and 15. The strings are in ``DATA/GLOBAL<xx>.BIN``. The three string
numbers are told apart by their columns: Burnout 3 writes title, album, and
artist of one song in a row, and Legends keeps each kind together, album
first. In both the third field is the title. Two Legends discs have an
encrypted program (ULUS-10025 v1.00 and ULJM-05228); for those the string
numbers of the readable retail programs are held here, which are numbers and
nothing the game says.

**Revenge and Dominator** (``_keyed``). The program prints ``EATraxArtist%d``,
``EATraxSongTitle%d``, and ``EATraxAlbum%d`` and looks the text up in
``LANGUAGE/STRINGS/MAIN<xx>.BIN`` by its hash. Revenge prints the number plus
one (SLUS_212.42 at 0x251C74 and SLES_535.06 at 0x251C8C); Dominator writes an
underscore before the number and counts from 0. The PS2, Xbox, PSP, and
Xbox 360 files all hold these keys.

An unfinished build has *MUSICTRACK05* or *Song Title 6* where a title will
be. That is not a title, and such a song keeps its number.

Stdlib-only.
"""
import array
import functools
import os
import re
import struct

#: A song file, from the folder that holds the game's files. The Xbox and PS2
#: banks, the Xbox 360 folder of songs, and the PSP's two folders of them.
_SONG_FILE = re.compile(
    r"(?:^|(?<=/))(?:tracks/_?eatrax([01])\.(?:rws|xwb)|"
    r"(?:music|trax)/eatrax(\d\d)\.mus|eatrax/(\d\d)\.wma)$", re.I)

#: Retail Legends: how many strings ``GLOBAL<xx>.BIN`` holds, the numbers of
#: the first artist, title, and album, and each song's place after them. The
#: same in the six readable retail programs and in every language file. Used on
#: any table of that size that has the cut songs' placeholders at their places;
#: which game it came from is not asked.
_PLACED_SIZES = (3759, 3762)
_PLACED_FIRST = (3029, 3073, 2985)
_PLACED_ORDER = {0: 0, 1: 1, 2: 12, 3: 23, 4: 34, 5: 39, 6: 40, 8: 42, 9: 43,
                 12: 4, 13: 5, 14: 6, 15: 7, 16: 8, 17: 9, 18: 10, 19: 11,
                 20: 13, 21: 14, 22: 15, 23: 16}
#: Songs 7, 10, and 11 were cut, and their strings are still MUSICTRACK07 and
#: the like: a table shifted by any number does not have these there.
_PLACED_CUT = {7: 41, 10: 2, 11: 3}
_PLACEHOLDER = re.compile(r"MUSIC(?:TRACK|ARTIST|ALBUM)\s*\d+|"
                          r"(?:Song Title|Artist|Album) \d+", re.I)


class Place(object):
    """Where a song file's game is: ``root`` and ``base`` as
    `knowledge.gamenames` wants them, and the file inside ``base``."""

    __slots__ = ("root", "base", "file")

    def __init__(self, root, base, file):
        self.root, self.base, self.file = root, base, file


def find(path):
    """`Place` of a song file's game, or None for a file that does not lie
    where a game keeps its songs. Looks at the path alone."""
    from ..core import locator
    try:
        loc = locator.parse(str(path))
    except ValueError:
        return None
    if loc.segments and (len(loc.segments) != 1
                         or loc.last.resolver != locator.DISC):
        return None                 # inside another container
    text = (loc.last.key if loc.segments else loc.host).replace("\\", "/")
    m = _SONG_FILE.search(text)
    if not m:
        return None
    above, inside = text[:m.start()].rstrip("/"), text[m.start():]
    psp = re.search(r"(?:^|/)(PSP_GAME/.*)$", above, re.I)
    if loc.segments:
        return Place(loc.host, above.strip("/"), inside)
    if psp:
        return Place(above[:psp.start(1)].rstrip("/"), psp.group(1), inside)
    return Place(above, "", inside)


def is_song_file(path):
    """Does the file have a song file's name, wherever it is?"""
    # The last part of a path, of a disc's, or of another container's.
    leaf = re.split(r"[/\\!:]", str(path))[-1]
    return bool(re.search(r"^_?eatrax(?:[01]\.(?:rws|xwb)|\d\d\.mus)$", leaf,
                          re.I) or find(path))


# ------------------------------------------------------------- the lists ---
def _records(program, count):
    """`{number: (title, album, artist)}` as string numbers, from the longest
    run of song records in a program. ``count`` is how many strings there
    are."""
    best = {}
    # The flags of the first record, and the number and zero of the next.
    mark = struct.pack("<3I", 15, 1, 0)
    at = program.find(mark)
    while at >= 0:
        start, found, last = at - 20, {}, -1
        while start >= 0 and start + 24 <= len(program):
            number, zero, title, album, artist, flags = struct.unpack_from(
                "<6I", program, start)
            if zero or flags != 15 or not last < number < 64 \
                    or max(title, album, artist) >= count \
                    or (last < 0 and number):
                break
            found[number], last = (title, album, artist), number
            start += 24
        if len(found) > len(best):
            best = found
        at = program.find(mark, at + 1)
    return best if len(best) >= 10 else {}


def _numbered(files, base, region):
    from ..knowledge import gamenames as g
    programs = None
    for name, table in g._tables(files, g._join(base, "DATA"), "GLOBAL",
                                 region):
        if table.keyed:
            continue
        if programs is None:
            programs = list(g._programs(files, base))
        strings = table.strings
        for program, blob in programs:
            found = _records(blob, len(strings))
            if found:
                yield name, program, {
                    n: tuple(strings[i] for i in (artist, title, album))
                    for n, (title, album, artist) in found.items()}
                break
        else:
            if len(strings) in _PLACED_SIZES and all(
                    strings[first + k].strip() == "MUSIC%s%02d" % (kind, n)
                    for first, kind in zip(_PLACED_FIRST, (
                        "ARTIST", "TRACK", "ALBUM"))
                    for n, k in _PLACED_CUT.items()):
                yield name, "the string numbers of retail Legends", {
                    n: tuple(strings[first + k] for first in _PLACED_FIRST)
                    for n, k in _PLACED_ORDER.items()}


def _keyed(files, base, region):
    from ..knowledge import gamenames as g
    from ..model import b3strings
    for name, table in g._tables(files, g._join(base, "LANGUAGE/STRINGS"),
                                 "MAIN", region):
        if not table.keyed:
            continue
        for first, pattern in ((1, "EATrax%s%d"), (0, "EATrax%s_%d")):
            found = {}
            while len(found) < 64:
                got = [b3strings.lookup(table, pattern % (
                    part, len(found) + first))
                    for part in ("Artist", "SongTitle", "Album")]
                if got[0] is None or got[1] is None:
                    break
                found[len(found)] = tuple(got)
            if found:
                yield name, "the keys %s and on" % (
                    pattern % ("Artist", first)), found
                break


def _clean(text):
    return " ".join((text or "").split())


class _OneLanguage(object):
    """The files of a game with the string files of one language only."""

    def __init__(self, files, language):
        self._files, self.root, self.held = files, files.root, files.held
        self._string_file = re.compile(
            r"(?:GLOBAL|MAIN)%s\.BIN$" % re.escape(language), re.I)

    def listing(self, folder):
        found = self._files.listing(folder)
        return [f for f in found if self._string_file.match(f[0])
                or not re.match(r"(?:GLOBAL|MAIN)\w+\.BIN$", f[0], re.I)]

    def read(self, path):
        return self._files.read(path)


@functools.lru_cache(maxsize=8)
def _titles(root, base, region, language, _stamp):
    from ..knowledge import gamenames
    files, out = gamenames._Files(root), {}
    if language:
        files = _OneLanguage(files, language)
    for find_list in (_keyed, _numbered):
        for name, how, found in find_list(files, base, region):
            for number, song in found.items():
                artist, title, album = map(_clean, song)
                if number in out or not artist or not title \
                        or _PLACEHOLDER.fullmatch(title):
                    continue
                out[number] = {
                    "id": number, "artist": artist, "title": title,
                    "album": "" if _PLACEHOLDER.fullmatch(album) else album,
                    "provenance": "%s, song %d, by %s" % (name, number, how)}
        if out:
            return out
    return out


def _stamp(root):
    """Changes when the disc image, or the folder's own entries, do."""
    try:
        got = os.stat(root)
        return got.st_size, got.st_mtime_ns
    except OSError:
        return ()


def titles(path, region="", language=""):
    """`{number: {"id", "artist", "title", "album", "provenance"}}` of the
    game a song file belongs to, or {} when there is no game around it or it
    has no list. ``language`` asks for one string file by its two letters
    (``FI`` for ``MAINFI.BIN``) and for no other. Never raises."""
    place = find(path)
    if place is None:
        return {}
    try:
        return _titles(place.root, place.base, region, str(language).upper(),
                       _stamp(place.root))
    except Exception:                                        # noqa: BLE001
        return {}


# ----------------------------------------------------------- the numbers ---
def _waves_before(path):
    """How many songs the first Xbox bank holds, from the second's path."""
    from ..codecs import xwb
    from ..core import openable
    leaf = str(path).replace("\\", "/").rsplit("/", 1)[-1]
    first = leaf.lower().replace("eatrax1", "eatrax0")
    try:
        for name, address in openable.siblings(str(path)):
            if name.lower() == first:
                head = openable.read(address, limit=4096).blob
                if head[:4] == xwb.MAGIC:
                    data = struct.unpack_from("<I", head, 8)[0]
                    return struct.unpack_from("<I", head, data + 4)[0]
    except (OSError, ValueError, struct.error):
        pass
    return None


def numbers(path, tracks, held=()):
    """The song number of each sound of a song file, None where nothing says
    it. ``held`` are the numbers `knowledge/sound_names.json` has for the file,
    for a second Xbox bank with no first one beside it."""
    text = str(path).replace("\\", "/")
    leaf = text.rsplit("/", 1)[-1]
    m = re.search(r"(\d\d)\.(?:mus|wma)$", leaf, re.I)
    if m:
        return [int(m.group(1))] * len(tracks)
    if leaf.lower().endswith(".xwb"):
        first = _waves_before(path) if "eatrax1" in leaf.lower() else 0
        if first is None:
            return [held[i] if i < len(held) else None
                    for i in range(len(tracks))]
        return [first + i for i in range(len(tracks))]
    return [int(t.name) if (t.name or "").isdigit() else None for t in tracks]
