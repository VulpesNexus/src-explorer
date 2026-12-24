"""
srcsdk.knowledge.gamenames — what each game calls its own vehicles and tracks.

    names(root, base, rule, wanted)  -> {(kind, code, direction): (text, source)}
    display_names(root)              -> {(kind, code, direction): text}
    language_files(files, region)    -> which string file answers
    common_title(names)              -> one title for a track's directions

``root`` is a game folder or a disc image. Every text is read from it when it
is asked for. **No name is written in this module**: it holds where each engine
keeps the string number of a vehicle or track, and nothing the games say.

A code with no name keeps its code. A wrong name is worse than a code, so each
route below is one the engine itself takes, and each has a check that a shifted
table fails.

The routes (all measured 2026-12-23 over every held build)
----------------------------------------------------------
**Revenge, Dominator** (``_keyed``). ``CB4LanguageManager::
GenerateTrackStringID`` unpacks the track's GtID and prints it with ``%s``;
``FindString`` hashes that text and looks the hash up in
``Language/Strings/Main<xx>.bin`` (2005-07-14 PS2 prototype, 0x00106E78 and
0x00106DB8). A vehicle's GtID is looked up the same way. The key is a hash of
the whole id, so a hit is not a coincidence of position.

**Burnout 3, Legends on PSP** (``_columns``). ``CB3HardCodedTrackList`` holds
the track ids, then one column of string numbers in capitals and one in title
case; ``GetTrackString(int, bool)`` picks the column.
``CB3HardCodedVehicleList`` is the same with a series column in between, and a
second list for traffic (names from the link map of the 2004-06-08 prototype;
its addresses are not that executable's). The checks are that the two columns say the same words in two
cases, and that neither goes on past the list of ids. Legends keeps its
vehicles in records instead (``_records``): three string numbers in a row are
the name, the long award text, and the short one. The string numbers index
``GLOBAL<xx>.BIN``.

**The Burnout 3 demos and prototypes of April to June 2004** (``_early``).
``DATA/TRACKE.BIN`` states each track's code beside its name.
``DATA/VEHICLEE.BIN`` has one row per ``VLIST.BIN`` row, in its order (495 of
495 rows that spell their own vehicle agree).

**Burnout 2** (``_program_text``, ``_b2``). The program holds five arrays of
text, one per language, and two tables of menu rows: ``CMenuManager::maTracks``
starts ``{EStringID, ETrackID, length, laps}`` and the car rows are
``{ECarID, EStringID, three floats}``. ``CTrack::GetFileNames`` has the rows
that say which folder an ``ETrackID`` is (``_folders``).

**Burnout 1** (``_program_text``, ``_b1``). ``CGame::Init`` points at a table
of 16 string numbers by ``ETrackID``, followed by one of 10 by ``ECarID``
(2001-09-12 prototype, 0x0012E638). The folder rows are as in Burnout 2, and
have to be read from each program: that prototype numbers the two directions
of ``EUM`` the other way round from every later build.

**Legends on DS** (``_ds``). The program asks for text ``10100 + map[track]``
and ``10342 + car``, where 10000 is ``menutext.bin`` and the same car number
picks the 128-byte record of model file names (0x02015824, 0x020191AC, and
0x02032F74 in the North American ARM9). An extracted cartridge has no ARM9 file
of its own, so the numbers are held here, for the one text file both regions
ship.

Which language
--------------
The window is in English, so a disc's English file answers, the one for its
own region first; a name it lacks, and every name of a disc without one, comes
from the largest file (:func:`language_files`, which
``knowledge.vehiclenames`` asks too). Where the languages are inside one file
or the program (Burnout 1 and 2, and DS), the first is used, which is English.

Stdlib-only.
"""
from __future__ import annotations

import array
import os
import re
import struct
import unicodedata

from ..core import gtid

CAR = "car"
TRACK = "track"

#: A text its own table repeats this often is a placeholder: ``French`` 1,097
#: times on a French demo, ``Korean`` 2,499 times on a European Xbox 360 disc.
#: The most repeated real text of any held table occurs 35 times.
PLACEHOLDER = 40

#: What an unfinished string says in the 2004 builds.
UNWRITTEN = "(No String)"

#: ``ETrackID`` of Burnout 1 on Xbox, where the folder rows are built in code and
#: no table holds them: read from the code of all four held builds.
B1_TRACKS = (("USA2", "forward"), ("USA2", "reverse"), ("USA3", "forward"),
             ("USA3", "reverse"), ("USA4", "forward"), ("USA4", "reverse"),
             ("USA5", "reverse"), ("USAM", "forward"), ("USAM", "reverse"),
             ("EU2", "forward"), ("EU2", "reverse"), ("EU3", "forward"),
             ("EU3", "reverse"), ("EU4", "forward"), ("EUM", "reverse"),
             ("EUM", "forward"))
#: ``ECarID`` of Burnout 1: the ``switch`` in ``CRaceCar::GetFileName``, read
#: from the jump table of all 14 held builds.
B1_CARS = ("COMPACT", "COUPE", "HARDTOP", "MUSCLE", "JMUSCLE", "LUXURY",
           "PICKUP", "LORRY", "FIRE", "BUS")

#: ``ETrackID`` of Burnout 2 on Xbox, for the same reason: from the code of all
#: three held builds.
B2_TRACKS = tuple((code, direction) for direction in ("forward", "reverse")
                  for code in ("CTYS", "CTYL", "APTS", "APTL", "DSTS", "DSTL",
                               "FWYS", "FWYL", "CSTS", "CSTL", "MNTS", "MNTL",
                               "P2P1", "P2P2", "P2P3"))
#: ``ECarID`` of Burnout 2 (``sRaceCarNames``), in every held build.
B2_CARS = ("COMP", "COUPE", "SPORT", "ROAD", "PICK", "USMUS", "SUV", "COMPCS",
           "COUPECS", "SPORTCS", "ROADCS", "PICKCS", "USMUSCS", "SUVCS",
           "COPCAR", "HOTROD", "STOCK", "JMUS", "SUPER", "CLASSIC", "GANGSTA",
           "DRIVEED")

#: Retail Legends on PSP: the tracks in the order of their string numbers, and
#: the vehicles in the order of theirs. For the discs whose executable is
#: encrypted (ULUS-10025 v1.00, ULJM-05228). The six readable retail
#: executables hold these numbers, and the encrypted discs hold the same text
#: at all of them.
LEGENDS_TRACKS = ("B2_C1 B2_C2 EU_C2 B2_C4 AS_C2 US_C2 AS_C1 B1_C1 B2_C5 "
                  "AS_C3 B2_C3 EU_C3 US_C3 B2_C6 EU_C4 US_C1 EU_C1").split()
LEGENDS_CARS = """
    COMP1 COMP10 COMP2 COMP24 COMP25 COMP26 COMP27 COMP3 COMP4 COMP5 COMP6
    COMP7 COMP8 COMP9 CUPE1 CUPE10 CUPE11 CUPE12 CUPE13 CUPE14 CUPE2 CUPE3
    CUPE4 CUPE5 CUPE6 CUPE7 CUPE8 CUPE9 HEVY1 HEVY10 HEVY2 HEVY3 HEVY4 HEVY5
    HEVY6 HEVY7 HEVY8 HEVY9 MSCL1 MSCL10 MSCL11 MSCL12 MSCL13 MSCL14 MSCL2
    MSCL3 MSCL4 MSCL5 MSCL6 MSCL7 MSCL8 MSCL9 HSPC20 HSPC21 HSPC26 HSPC27
    HSPC22 HSPC23 HEVY36 HSPC24 HSPC25 SPRT1 SPRT10 SPRT11 SPRT12 SPRT13
    SPRT14 SPRT2 SPRT3 SPRT4 SPRT5 SPRT6 SPRT7 SPRT8 SPRT9 SUPR1 SUPR10
    SUPR11 SUPR12 SUPR13 SUPR14 SUPR2 SUPR3 SUPR4 SUPR5 SUPR6 SUPR7 SUPR8
    SUPR9""".split()
LEGENDS_CAPS, LEGENDS_TITLE, LEGENDS_CAR = 1168, 2630, 138

#: Legends on DS, the same in both regions' programs: the digest of the text
#: file both ship, the track folders in the order of their string numbers, the
#: model file of each car number (``-`` for two unused ones), and the car
#: numbers of each class by the class's own string number.
DS_TEXT = "c8e339c2c0ae172d8e7ae20beb83bdb00e463dcf6fd7b21a265a1645d5564223"
DS_TRACKS = ("SILVERLAKE PALMBAY DOWNTOWN AIRPORT INTERSTATE BIGSURF RIVIERA "
             "VINEYARD HARBOUR PARADISE GOLDEN DOCKSIDE").split()
DS_TRACK, DS_CAR = 100, 342
DS_CARS = """
    CAR HEAVYSPECIAL22 NHEAVYSPECIAL23 HEAVYSPECIAL24 MUSCLE10 SUPER7 SUPER10
    SPORT10 SPORT7 COMPACT5 CLASSIC COPCAR MUSCLE5 MUSCLE9 MUSCLE4 MUSCLE7
    MUSCLE8 SPORT6 OVALRACER SPORT5 HEAVYSPECIAL25 - - SUPER5 HEAVY5 HEAVY8
    HEAVY9 COMPACT8 COMPACT7 FIRETRUCK HEAVY1 HEAVY10 COMPACT10 GANGSTA
    GANGSTA GANGSTA COMPACT6 MUSCLE6 USCOPCAR2 HEAVY6 HEAVY2 HEAVY7 COMPACT9
    SPORT9 SPORT4 SPORT8 COUPE7 COUPE8 COUPE9 COUPE4 COUPE5 COUPE6 COUPE10
    SUPER4 SUPER6 SUPER8 SUPER9 LEGEND1 JMUSCLE HEAVYSPECIAL23 LEGEND5
    PICKUPFL LEGEND8 LEGEND9 SPECIAL2 COUPECOP COP04 SUPERCOP HEAVY3 HEAVY4
    GANGSTA""".split()
DS_CLASSES = {413: (0, 27, 9, 36, 28, 42, 32, 11, 57, 33, 70),
              414: (14, 16, 12, 37, 15, 13, 4, 38, 10, 58),
              415: (49, 47, 50, 51, 46, 48, 52, 65, 61, 62),
              416: (44, 45, 19, 17, 8, 43, 7, 66, 18, 60),
              417: (53, 55, 23, 54, 5, 56, 6, 67, 63, 59),
              418: (64, 1, 2, 35, 3, 20),
              53: (30, 40, 68, 69, 24, 39, 41, 25, 26, 31, 29)}


# ------------------------------------------------------------------ files --
class _Files(object):
    """The files of a game folder or a disc image, asked for by a path in any
    letter case. ``""`` and ``()`` for what is not there."""

    def __init__(self, root):
        self.root, self.held = root, None
        if os.path.isfile(root):
            from ..core import discfs
            self.held = {}
            for entry in list(discfs.entries(root)) + list(
                    discfs.unlisted(root)):
                path = entry.internal_path.strip("/")
                self.held.setdefault(path.upper(), (path, entry))

    @staticmethod
    def _entries(folder):
        try:
            with os.scandir(folder) as found:
                return list(found)
        except OSError:
            return []

    def _folder(self, path):
        here = self.root
        for part in filter(None, path.split("/")):
            here = next((e.path for e in self._entries(here)
                         if e.name.upper() == part.upper() and e.is_dir()), "")
            if not here:
                return ""
        return here

    def listing(self, folder):
        """``[(name, size)]`` of the files directly in ``folder``."""
        if self.held is None:
            here = self._folder(folder)
            return [(e.name, e.stat().st_size) for e in self._entries(here)
                    if e.is_file()] if here else []
        prefix = folder.strip("/").upper()
        prefix += "/" if prefix else ""
        return [(path[len(prefix):], entry.size)
                for key, (path, entry) in self.held.items()
                if key.startswith(prefix) and "/" not in key[len(prefix):]]

    def read(self, path):
        try:
            if self.held is not None:
                from ..core import discfs
                found = self.held.get(path.strip("/").upper())
                return discfs.read(found[1]) if found else b""
            folder, _sep, name = path.rpartition("/")
            here = self._folder(folder)
            actual = next((e.path for e in self._entries(here)
                           if e.name.upper() == name.upper()), "") \
                if here else ""
            if not actual:
                return b""
            with open(actual, "rb") as fh:
                return fh.read()
        except Exception:                                    # noqa: BLE001
            return b""


def _join(*parts):
    return "/".join(p.strip("/") for p in parts if p)


#: Bigger than any held Burnout program (30.8 MB, a prototype with its debug
#: information), smaller than the archives of a demo disc.
_PROGRAM_LIMIT = 128 << 20


def _programs(files, base):
    """``(name, bytes)`` of each program the build may run, the likeliest
    first: the declared one, then any other beside it or beside the game's
    files."""
    names = []
    if files.held is None:
        from ..core import title
        boot = title.boot_file(files.root)
        if boot:
            names.append(os.path.relpath(boot, files.root).replace("\\", "/"))
    else:
        from ..core import discfs
        try:
            boot = discfs.boot_entry(files.root)
        except Exception:                                    # noqa: BLE001
            boot = None
        if boot is not None:
            names.append(boot.internal_path.strip("/"))
    if base.upper().startswith("PSP_GAME"):
        # ``BOOT.BIN`` is the plain copy of an encrypted ``EBOOT.BIN``.
        names = ["PSP_GAME/SYSDIR/BOOT.BIN", "PSP_GAME/SYSDIR/EBOOT.BIN"]
    for folder in dict.fromkeys(("", base)):
        names += [_join(folder, name) for name, size in
                  sorted(files.listing(folder)) if size < _PROGRAM_LIMIT
                  and name.upper().endswith((".ELF", ".XBE", ".DOL", ".PRX"))]
    seen = set()
    for name in names:
        if name.upper() in seen:
            continue
        seen.add(name.upper())
        blob = files.read(name)
        if blob[:4] in (b"\x7fELF", b"XBEH") or \
                name.upper().endswith("MAIN.DOL"):
            yield name.rpartition("/")[2], blob


# ----------------------------------------------------------- string tables --
#: How the string files spell English: ``US``, and the British one, which is
#: ``EN`` on Burnout 3 and Legends, ``UK`` on Revenge and Dominator, and ``E``
#: in the builds of early 2004.
_ENGLISH = {"US": "US", "EN": "UK", "UK": "UK", "E": "UK", "E1": "UK"}
_STRING_FILE = re.compile(r"^(?:GLOBAL|MAIN)([A-Z]{1,2}\d?)\.BIN$", re.I)


def language_files(files, region=""):
    """The string files to ask, in order, out of ``[(name, size)]``.

    The disc's English file, then the largest file for what the first does not
    say, then the rest for when one of those cannot be read. ``region`` is the
    build's (``core.buildid``): a European disc with two English files answers
    in the British one, and every other disc in the American one.
    """
    by_size = [name for _size, _key, name in sorted(
        (-size, name.upper(), name) for name, size in files)]
    own = "UK" if region == "PAL" else "US"
    english = {}
    for name in by_size:
        found = _STRING_FILE.match(name)
        language = _ENGLISH.get(found.group(1).upper()) if found else None
        if language:
            english.setdefault(language, name)
    first = english.get(own) or english.get("US") or english.get("UK")
    return [first] + [n for n in by_size if n != first] if first else by_size


def _tables(files, folder, prefix, region):
    """``(file name, table)`` for the string files of ``folder`` that answer:
    the first that reads, and the largest that reads when that is another."""
    from ..model import b3strings, gen3stringsbe
    found = [(name, size) for name, size in files.listing(folder)
             if name.upper().startswith(prefix)
             and name.upper().endswith(".BIN")]
    largest = max((size for _name, size in found), default=0)
    sizes, given = dict(found), 0
    for name in language_files(found, region):
        blob = files.read(_join(folder, name))
        try:
            table = (gen3stringsbe if gen3stringsbe.sniff(blob)
                     else b3strings).read(blob)
        except (ValueError, struct.error, IndexError):
            continue
        yield name, table
        given += 1
        if given == 2 or sizes[name] == largest:
            return


def _real(text, repeats=None):
    """``text`` as a name, or ``""`` when it only stands in for one."""
    text = " ".join((text or "").split())
    if not text or UNWRITTEN in text or not any(c.isalnum() for c in text):
        return ""
    if repeats is not None and repeats.get(text, 0) >= PLACEHOLDER:
        return ""
    return text


def _repeats(strings):
    out = {}
    for text in strings:
        text = " ".join(text.split())
        out[text] = out.get(text, 0) + 1
    return out


def _gtid_of(kind, code, direction):
    """The id text the engine uses for one census row."""
    if kind == TRACK:
        return "%s_%s" % (code, direction) if direction else code
    return code.replace("/", "")


def _keyed(files, base, wanted, region):
    """The names in a disc's keyed tables, or ``None`` for a disc without one.
    Revenge also carries Burnout 3's ``GLOBAL`` file, which names nothing of
    its own, so the two answers are kept apart."""
    from ..model import b3strings
    out = None
    for name, table in _tables(files, _join(base, "LANGUAGE/STRINGS"),
                               "MAIN", region):
        if not table.keyed:
            continue
        out, repeats = out or {}, _repeats(table.strings)
        for key in wanted - set(out):
            gid = _gtid_of(*key)
            try:
                text = _real(b3strings.lookup(table, gid), repeats)
            except ValueError:
                continue
            if text:
                out[key] = (text, "%s, the string whose key is the hash of %s"
                            % (name, gid))
        if len(out) == len(wanted):
            break
    return out


# -------------------------------------------------------- Burnout 3's lists --
_TRACK_ID = re.compile(r"^[A-Z][A-Z0-9]_[A-Z0-9]{2}_V\d$")
#: ``COMPCAR1``; the June 2004 lists hold one ``HSPCACT23``.
_CAR_ID = re.compile(r"^[A-Z]{7,10}\d{1,2}$")


def _id_at(blob, at, pattern):
    if at < 0 or at + 8 > len(blob):
        return ""
    try:
        name = gtid.decode(struct.unpack_from("<Q", blob, at)[0]).strip()
    except ValueError:
        return ""
    return name if pattern.match(name) else ""


def _series(blob, wanted, pattern, stride):
    """``(offset, ids)`` for each run of ids ``stride`` bytes apart that holds
    one of ``wanted``.

    The ids of one class or region share their upper half, so the program is
    searched for the few halves and not for each id.
    """
    halves, seen = {}, set()
    for name in wanted:
        try:
            halves[struct.pack("<Q", gtid.encode(name))[4:]] = True
        except ValueError:
            continue
    for half in halves:
        at = blob.find(half)
        while at >= 0:
            first = at - 4
            if at % 4 == 0 and first not in seen and \
                    _id_at(blob, first, pattern):
                while _id_at(blob, first - stride, pattern):
                    first -= stride
                ids, here = [], first
                while _id_at(blob, here, pattern):
                    seen.add(here)
                    ids.append(_id_at(blob, here, pattern))
                    here += stride
                if not wanted.isdisjoint(ids):
                    yield first, ids
            at = blob.find(half, at + 1)


def _folded(text):
    """The letters and digits of ``text`` in one case and without accents, so
    that *Heavy Pickup* and *HEAVY PICK-UP* say the same words."""
    return "".join(c for c in unicodedata.normalize("NFKD", text)
                   if c.isalnum()).upper()


#: The shortest real list has 34 ids.
_SHORTEST = 20


def _twins(blob, end, count, strings):
    """The columns of ``count`` string numbers that follow a list of ids and
    say the same words twice, once in capitals: ``(capitals, titles)``.

    A column that goes on counting before its first row or after its last
    belongs to a longer list than ``count``, and would give every id the name
    of a neighbor.
    """
    limit = len(strings)
    for at in range(end, min(end + 0x400, len(blob) - 8 * count - 16), 4):
        caps = struct.unpack_from("<%dI" % count, blob, at)
        if not 0 < min(caps) <= max(caps) < limit or \
                2 * len(set(caps)) < count or \
                struct.unpack_from("<I", blob, at - 4)[0] == caps[0] - 1:
            continue
        for pad in (0, 4, 8, 12):
            here = at + 4 * count + pad
            titles = struct.unpack_from("<%dI" % count, blob, here)
            after, = struct.unpack_from("<I", blob, here + 4 * count)
            # The June 2004 traffic has the same numbers in both columns; an
            # overlap that is not the whole is a window across two tables.
            if not 0 < min(titles) <= max(titles) < limit or \
                    (titles != caps and set(titles) & set(caps)) or \
                    after == titles[-1] + 1:
                continue
            same = sum(1 for a, b in zip(caps, titles) if strings[a].strip()
                       and _folded(strings[a]) == _folded(strings[b]))
            if 2 * same >= count:
                return caps, titles
    return None


def _columns(blob, wanted, pattern, strings, repeats):
    """``{id: (text, string number)}`` from the lists of ids and their
    columns."""
    out = {}
    for first, ids in _series(blob, wanted, pattern, 8):
        found = _twins(blob, first + 8 * len(ids), len(ids), strings) \
            if len(ids) >= _SHORTEST else None
        for name, caps, title in zip(ids, *(found or ((), ()))):
            # The two differ where one of them was not finished: the title
            # column of June 2004 still says *US Point To Point 1*.
            use = title if _folded(strings[title]) == _folded(strings[caps]) \
                else caps
            text = _real(strings[use], repeats)
            if text:
                out.setdefault(name, (text, use))
    return out


def _records(blob, wanted, strings, repeats):
    """``{id: (text, string number)}`` from Legends' 40-byte vehicle records.

    The name is the first of three string numbers in a row; a word that is 0
    stands before them in the retail records and after them in the 2005-06
    ones, so the place where all three are set in every record is the one.
    """
    for first, ids in _series(blob, wanted, _CAR_ID, 40):
        rows = [struct.unpack_from("<8I", blob, first + 40 * i + 8)
                for i in range(len(ids))]
        for at in (4, 5) if len(ids) >= _SHORTEST else ():
            numbers = [row[at:at + 3] for row in rows]
            if 0 < min(map(min, numbers)) and \
                    max(map(max, numbers)) < len(strings) and \
                    len({n[0] for n in numbers}) == len(ids):
                named = {name: (_real(strings[n[0]], repeats), n[0])
                         for name, n in zip(ids, numbers)}
                return {k: v for k, v in named.items() if v[0]}
    return {}


def _legends_retail(strings):
    """``({track id: number}, {car id: number})`` of retail Legends, or empty
    ones when ``strings`` is not its table: the two track columns must say the
    same words in most rows (they are not finished in every language), which no
    shift of the numbers does."""
    tracks, same = {}, 0
    last = LEGENDS_TITLE + 4 * len(LEGENDS_TRACKS)
    if len(strings) < last:
        return {}, {}
    for i, code in enumerate(LEGENDS_TRACKS):
        for v in (0, 1):
            caps = LEGENDS_CAPS + 2 * i + v
            same += strings[caps] == strings[LEGENDS_TITLE + 4 * i + 2 * v]
            tracks["%s_V%d" % (code, v + 1)] = caps
    if 2 * same < len(tracks):
        return {}, {}
    return tracks, {"%sCAR%s" % (code[:4], code[4:]): LEGENDS_CAR + i
                    for i, code in enumerate(LEGENDS_CARS)}


def _numbered(files, base, wanted, region):
    ids = {_gtid_of(*key): key for key in wanted}
    tracks = {i for i, key in ids.items() if key[0] == TRACK}
    cars = {i for i, key in ids.items() if key[0] == CAR}
    out, programs = {}, None
    for name, table in _tables(files, _join(base, "DATA"), "GLOBAL", region):
        if table.keyed:
            continue
        strings, repeats, found = table.strings, _repeats(table.strings), {}
        if programs is None:
            programs = list(_programs(files, base))
        for _program, blob in programs:
            found = _columns(blob, tracks, _TRACK_ID, strings, repeats)
            found.update(_columns(blob, cars, _CAR_ID, strings, repeats)
                         or _records(blob, cars, strings, repeats))
            if found:
                break
        if not found:
            for part in _legends_retail(strings):
                found.update({i: (_real(strings[n], repeats), n)
                              for i, n in part.items()})
        for i, (text, number) in found.items():
            if i in ids and text:
                out.setdefault(ids[i], (text, "%s, string %d"
                                        % (name, number)))
        if len(out) == len(wanted):
            break
    if out and any(ids[i] not in out for i in cars):
        # A disc with vehicles added has a longer roster somewhere else.
        from . import vehiclenames
        for i, text in vehiclenames.display_names(files.root).items():
            if i in ids:
                out.setdefault(ids[i], (text, "the program's vehicle roster"))
    return out


def _nested(blob):
    """The strings of each table inside a table of tables."""
    if len(blob) < 16:
        return []
    count, at = struct.unpack_from("<II", blob, 8)
    if at != 16 or 16 + 4 * count > len(blob):
        return []
    starts = struct.unpack_from("<%dI" % count, blob, 16)
    out = []
    try:
        for start in starts:
            inner, offset = struct.unpack_from("<II", blob, start + 8)
            row = []
            for o in struct.unpack_from("<%dI" % inner, blob, start + offset):
                end = begin = start + o
                while blob[end] or blob[end + 1]:
                    end += 2
                row.append(blob[begin:end].decode("utf-16-le"))
            out.append(row)
    except (struct.error, IndexError, UnicodeDecodeError):
        return []
    return out


def _early(files, base, wanted):
    """The 2004 demos and prototypes, from the two files of nested tables."""
    from ..model import b3roster
    out, by_id = {}, {_gtid_of(*key): key for key in wanted}
    data = _join(base, "DATA")
    for row in _nested(files.read(_join(data, "TRACKE.BIN"))):
        text = _real(row[0]) if len(row) > 3 else ""
        for key in wanted if text else ():
            if key[0] == TRACK and key[1] == row[3]:
                out[key] = (text, "TRACKE.BIN, the row of %s" % row[3])
    rows = _nested(files.read(_join(data, "VEHICLEE.BIN")))
    if rows:
        try:
            roster = b3roster.read(files.read(_join(base,
                                                    "VEHICLES/VLIST.BIN")))
            ids = [v.name for v in roster.vehicles]
        except (ValueError, struct.error):
            ids = []
        for name, row in zip(ids, rows) if len(ids) == len(rows) else ():
            text = _real(row[0]) if row else ""
            if text and name in by_id:
                out[by_id[name]] = (text, "VEHICLEE.BIN, the row of %s in "
                                    "VLIST.BIN" % name)
    return out


# ------------------------------------------------- text inside the program --
class _Image(object):
    """A loaded program: words and text by address."""

    def __init__(self, blob):
        from ..bin import container
        parsed = container.parse(blob)
        self.blob = blob
        self.end = "<" if parsed.little_endian else ">"
        self.windows = [w for w in parsed.windows if w[1]]
        self.low = min(w[0] for w in self.windows)
        self.high = max(w[0] + w[1] for w in self.windows)
        #: The part of the file that is loaded; a prototype's debug
        #: information follows it and is ten times as long.
        self.loaded = (min(w[2] for w in self.windows),
                       max(w[2] + w[1] for w in self.windows))

    def offset(self, address):
        for start, size, off in self.windows:
            if start <= address < start + size:
                return off + address - start
        return None

    def address(self, offset):
        for start, size, off in self.windows:
            if off <= offset < off + size:
                return start + offset - off
        return None

    def text(self, address):
        """The text at ``address``, or ``None``. The Japanese Burnout 2 stores
        UTF-8 and every other build the Western code page."""
        at = self.offset(address)
        end = self.blob.find(b"\0", at, at + 2000) if at is not None else -1
        if end < 0:
            return None
        raw = self.blob[at:end]
        if any(c < 32 and c not in (9, 10, 13) for c in raw):
            return None
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("cp1252", "replace")


def _program_text(image):
    """The string numbers' text in the program's first language: a list whose
    item 0 is ``None``, or ``[]``.

    Every held program has five arrays of pointers of one length (Burnout 1 on
    European Xbox has six). Each begins with a null pointer, because string 0
    is no string; starting one word later reads every name as its neighbor's.
    """
    runs = []
    for _start, size, off in image.windows:
        size = min(size, len(image.blob) - off) & ~3
        if size < 1600:
            continue
        words = array.array("I")
        words.frombytes(image.blob[off:off + size])
        if (image.end == "<") != (struct.pack("=I", 1)[0] == 1):
            words.byteswap()
        low, high, last = image.low, image.high, -1
        for probe in range(0, len(words), 400):
            if probe <= last or not low <= words[probe] < high:
                continue
            first = last = probe
            while first and low <= words[first - 1] < high:
                first -= 1
            while last + 1 < len(words) and low <= words[last + 1] < high:
                last += 1
            if last - first >= 400 and first and words[first - 1] == 0:
                runs.append(words[first:last + 1])
    for i in range(len(runs) - 4):
        lengths = [len(run) for run in runs[i:i + 5]]
        if max(lengths) - min(lengths) <= 8 and \
                None not in map(image.text, runs[i][:40]):
            return [None] + [image.text(p) for p in runs[i]]
    return []


def _word(end, low, high, second=b"\0"):
    """A pattern for one word below 65,536, by the range of its low byte and
    the pattern of its second."""
    span = b"[\\x%02x-\\x%02x]" % (low, high)
    return span + second + b"\0\0" if end == "<" else b"\0\0" + second + span


def _rows(image, pattern, size):
    """Aligned matches of ``pattern`` as tuples of ``size`` words."""
    found = re.compile(pattern, re.S)
    start, end = image.loaded
    match = found.search(image.blob, start, end)
    while match:
        if match.start() % 4 == 0:
            yield struct.unpack_from("%s%dI" % (image.end, size), image.blob,
                                     match.start())
        match = found.search(image.blob, match.start() + 1, end)


def _by_number(pairs):
    """``{enum value: string number}`` when ``pairs`` covers 0 to n - 1 and
    the string numbers are consecutive in that order; ``{}`` otherwise."""
    out = dict(pairs)
    if sorted(out) != list(range(len(pairs))) or \
            len({number - value for value, number in out.items()}) != 1:
        return {}
    return out


def _folders(image, code, stride):
    """``{ETrackID: (code, direction)}`` from the rows ``{number, folder,
    code}`` of ``CTrack::GetFileNames``, which are ``stride`` bytes apart and
    one of which is ``code``'s. ``{}`` for a program without them."""
    def row(at):
        if not 0 <= at <= len(image.blob) - 12:
            return None
        number, folder, name = struct.unpack_from(image.end + "3I",
                                                  image.blob, at)
        folder, name = image.text(folder) or "", image.text(name) or ""
        if number > 63 or not name or \
                not folder.lower().startswith("tracks"):
            return None
        return number, (name.upper(),
                        "reverse" if "rev" in folder.lower() else "forward")

    start, end = image.loaded
    for found in re.compile(b"(?<=\0)" + code + b"\0").finditer(
            image.blob, start, end):
        address = image.address(found.start())
        if address is None:
            continue
        pointer = struct.pack(image.end + "I", address)
        at = image.blob.find(pointer, start, end)
        while at >= 0:
            first = at - 8
            if at % 4 == 0 and row(first):
                while row(first - stride):
                    first -= stride
                rows = []
                while row(first):
                    rows.append(row(first))
                    first += stride
                if len(dict(rows)) == len(rows) > 1:
                    return dict(rows)
            at = image.blob.find(pointer, at + 1, end)
    return {}


def _b2(image):
    """``{key: string number}`` for Burnout 2."""
    number = _word(image.end, 0, 255, b"[\\x01-\\x03]")
    out = {}
    row = _word(image.end, 0, 21) + number + b".{12}"
    for words in _rows(image, b"(?:%s){22}" % row, 110):
        cars = _by_number([(words[i], words[i + 1])
                           for i in range(0, 110, 5)])
        # The challenge rows look the same; theirs have no floats.
        if cars and all(0x3D000000 < words[i + 2] <= 0x3F800000
                        for i in range(0, 110, 5)):
            out.update({(CAR, B2_CARS[value], ""): n
                        for value, n in cars.items()})
            break
    for count, stride in ((30, 8), (30, 7), (28, 7), (28, 8)):
        row = number + _word(image.end, 0, count - 1) + \
            b".{%d}" % (4 * stride - 8)
        for words in _rows(image, b"(?:%s){%d}" % (row, count),
                           count * stride):
            tracks = _by_number([(words[i + 1], words[i]) for i in
                                 range(0, count * stride, stride)])
            if tracks:
                order = _folders(image, b"ctyl", 12)
                if not order and count == len(B2_TRACKS):
                    order = dict(enumerate(B2_TRACKS))
                out.update({(TRACK, *order[value]): n for value, n
                            in tracks.items() if value in order})
                return out
    return out


def _b1(image):
    """``{key: string number}`` for Burnout 1."""
    row = _word(image.end, 16, 255)
    for words in _rows(image, b"(?:%s){26}" % row, 26):
        tracks, cars = words[:16], words[16:]
        # The tracks take 16 consecutive numbers in the order of the menu,
        # which is not the order of the table, so a table read one word off
        # does not qualify.
        if sorted(tracks) != list(range(min(tracks), min(tracks) + 16)) or \
                sorted(tracks) == list(tracks) or \
                list(cars) != list(range(cars[0], cars[0] + 10)):
            continue
        order = _folders(image, b"usa2", 16) or dict(enumerate(B1_TRACKS))
        out = {(TRACK, *order[value]): n for value, n in enumerate(tracks)
               if value in order}
        out.update({(CAR, code, ""): n for code, n in zip(B1_CARS, cars)})
        return out
    return {}


def _in_program(files, base, wanted, find):
    for program, blob in _programs(files, base):
        try:
            image = _Image(blob)
        except ValueError:
            continue
        text = _program_text(image)
        numbers = find(image) if text else {}
        out = {}
        for key, number in numbers.items():
            # ``|`` is where the menu may break the line.
            name = _real((text[number] or "").replace("|", " ")
                         if number < len(text) else "")
            if name and key in wanted:
                out[key] = (name, "%s, English text, string %d"
                            % (program, number))
        if out:
            return out
    return {}


# --------------------------------------------------------------- Legends DS --
def _ds(files, base, wanted):
    import hashlib
    from ..codecs import dsdata
    blob = files.read(_join(base, "MENUTEXT.BIN"))
    if hashlib.sha256(blob).hexdigest() != DS_TEXT:
        return {}
    text = dsdata.parse_text(blob)
    numbers = {(TRACK, code, ""): DS_TRACK + i
               for i, code in enumerate(DS_TRACKS)}
    classes = {car: n for n, cars in DS_CLASSES.items() for car in cars}
    names = [_real(text.string(DS_CAR + i)) for i in range(len(DS_CARS))]
    out = {}
    for key, number in numbers.items():
        name = _real(text.string(number))
        if key in wanted and name:
            out[key] = (name, "menutext.bin, string %d" % number)
    for car, stem in enumerate(DS_CARS):
        key = (CAR, stem, "")
        if key not in wanted or not names[car] or key in out:
            continue
        name, source = names[car], "menutext.bin, string %d" % (DS_CAR + car)
        # The game shows the class above the name, and one name (*TUNED*)
        # serves a car of every class. Where car numbers share a model, the
        # first is the one that also has the model's own textures.
        if names.count(name) > 1 and car in classes:
            name = "%s · %s" % (_real(text.string(classes[car])), name)
            source += " under string %d" % classes[car]
        out[key] = (name, source)
    return out


# ------------------------------------------------------------------- doors --
def names(root, base, rule, wanted, region=""):
    """``{(kind, code, direction): (text, source)}`` for the rows ``wanted``
    of the census of ``root`` (``knowledge.entities``: ``base`` is where the
    game's files start, ``rule`` how its folders are read, and ``region`` the
    build's). A row the disc does not name is absent. Never raises."""
    wanted = set(wanted)
    try:
        files = _Files(root)
        if rule == "folders":
            return _in_program(files, base, wanted, _b2)
        if rule == "playcars":
            return _in_program(files, base, wanted, _b1)
        if rule == "flat":
            return _ds(files, base, wanted)
        found = _keyed(files, base, wanted, region)
        if found is not None:
            return found
        found = _numbered(files, base, wanted, region)
        if len(found) < len(wanted):
            for key, value in _early(files, base, wanted).items():
                found.setdefault(key, value)
        return found
    except Exception:                                        # noqa: BLE001
        return {}


def display_names(root):
    """``{(kind, code, direction): text}`` for every vehicle and track the
    census of ``root`` lists and the disc names."""
    from . import entities
    return {(e.kind, e.code, e.direction): e.name
            for e in entities.census(root).entities if e.name}


def common_title(names):
    """One title for a track from the names of its directions.

    The words they start with, when there are any: *Motor City Long* for
    *Motor City Long F* and *Motor City Long R*. Otherwise all of them:
    Burnout 1 calls the two directions of one road *Interstate* and *Rush
    Hour*. A name that is the other one and a word more is the title: *Lone
    Peak* and *Lone Peak Crash* are a crash junction, and the race track
    beside it in the list is a *Lone Peak* too.
    """
    names = list(dict.fromkeys(n for n in names if n))
    if len(names) < 2:
        return "".join(names)
    if len(names) == 2:
        short, long = sorted(names, key=len)
        if long.startswith(short + " ") and any(
                sum(c.isalpha() for c in word) > 2
                for word in long[len(short):].split()):
            return long
    words = []
    for column in zip(*(n.split() for n in names)):
        if len(set(column)) > 1:
            break
        words.append(column[0])
    if any(len(w) > 2 for w in words):
        return " ".join(words)
    return " / ".join(names)
