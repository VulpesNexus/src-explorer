"""srcsdk.tools.soundnames — what a sound file is, and what each sound in it is.

    got = soundnames.listing(asset)     # an open file: `tools.openasset`
    got.about                           # "Engine sounds of the car CUPECAR6 ..."
    for row in got.rows:                # in the order to show and to export
        row.index, row.label, row.words, row.group, row.note

A codec lists the sounds of its own file. This module adds what the file does
not say, and never guesses:

1. **The name.** The codec's (`AudioTrack.name`): from the bank's own
   directory, or from the file beside it. A song of EA Trax has the title the
   player's own disc gives it (`tools.audionames`). Then
   `knowledge/sound_names.json`: the name another disc gives to the same
   recording (`tools.soundcarry`). A sound no disc names keeps its number.
2. **The words.** `knowledge/sound_words.json` says in plain words what a name
   means, and which function or variable of the game stands for it where a
   build with symbols shows it. Where that is missing, the note says that the
   words are only a reading of the name.
3. **The file.** `about` is one or two sentences: whose engine, which course,
   which part of the game. It follows from where the file is on the disc.
4. **The order.** By group, then by name with its numbers in number order.
   A file whose order means something (songs, speech, a movie's sounds) and one
   with a single group keep their own order.

Every row's note names the witness of its name. Stdlib-only; reads the file's
path and first bytes, the two tables, and, for the names of songs, cars, and
courses, the game's own program and strings.
"""
import functools
import json
import os
import re

from ..core import preview

HERE = os.path.dirname(os.path.abspath(__file__))
KNOWLEDGE = os.path.join(os.path.dirname(HERE), "knowledge")


@functools.lru_cache(maxsize=None)
def _table(name):
    try:
        with open(os.path.join(KNOWLEDGE, name), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


#: `Row.named`: the bank, a file beside it, or the game's own program names the
#: sound; or it was compared with a recording that another disc names.
BY_DISC, BY_COMPARISON = "disc", "comparison"
BY_BURNOUT_1 = "Named by comparison with the songs on the discs of Burnout 1."
#: Said above a list that has a name of the second kind.
COMPARED = ("Some of these names are from the PlayStation 2 disc, by comparison "
            "of the recordings. The note of a sound says so.")
ALL_COMPARED = ("This disc has no names for these sounds: they are named by "
                "comparison with the same recordings on PlayStation 2.")


class Row(object):
    """One sound as a person reads it. `index` is its place in the codec's
    list, which is what plays and exports it. `named` is `BY_DISC`,
    `BY_COMPARISON`, or "" for a sound that only has a number."""

    __slots__ = ("index", "label", "words", "group", "note", "named")

    def __init__(self, index, label, words="", group="", note="",
                 named=""):
        self.index, self.label = index, label
        self.words, self.group, self.note = words, group, note
        self.named = named


class Listing(object):
    __slots__ = ("about", "rows")

    def __init__(self, about, rows):
        self.about, self.rows = about, rows


# ---------------------------------------------------------------- words ----
#: The groups in the order a list shows them. One that is not here comes
#: after these, in the order the file has it.
GROUPS = ("Songs", "Engine", "Exhaust", "Boost", "Car", "Tires and road",
          "Passing by", "Traffic", "Crash", "Glass", "Explosions",
          "After a crash", "Things hit", "Places", "Takedowns",
          "Race messages", "Medals", "Crash mode", "Pursuit", "Crowd",
          "Speech", "Radio", "Menus", "Keyboard", "Online", "Driving 101",
          "Intro", "Special", "Other", "Whole sound", "Made by SRC",
          preview.HALVES)

#: The symbol builds the vocabulary's witnesses come from.
_BUILDS = {"R": "the Burnout Revenge PS2 prototype of 2005-07-14",
           "D": "the Burnout Dominator PS2 prototype of 2007-01-31",
           "B3": "Burnout 3"}
_EARLY = {"1": "the Burnout 1 PS2 prototype of 2001-09-12",
          "2": "the Burnout 2 PS2 prototype of 2002-08-05"}

_SIDE = re.compile(r"^(.+?)_*([lr])$")

#: An engine sample is named for the engine speed it was recorded at: at that
#: speed the car's sound model (`model.soundesm`) plays it at its own rate, or
#: at one round fraction of it for the whole car. Of the 2,436 curves over the
#: throttle, every `A` rises (1,284), every `D` (864) and `DEC` (144) falls,
#: and `ACC` rises on 108 and is flat on 36; none goes the other way.
_ENGINE = (
    (re.compile(r"^(?:c\d+_)?(eng|ex|x)_?(\d{3,5})$"), None),
    (re.compile(r"^m(?:tr|\d+r)(\d{3,5})$"), "Engine"),
    (re.compile(r"^m(?:tx|\d+x)a?(\d{3,5})$"), "Exhaust"),
    (re.compile(r"^acc_?(\d{3,5})$"), "on"),
    (re.compile(r"^dec_?(\d{3,5})$"), "off"),
    (re.compile(r"^(?:[a-z0-9]{2}_?)a(\d{3,5})$"), "on"),
    (re.compile(r"^(?:[a-z0-9]{2}_?)d(\d{3,5})$"), "off"),
    (re.compile(r"^(?:[a-z0-9]{2}_?)i(\d{3,5})$"), "idle"),
)
#: Burnout 1 and 2: a car's letters, then the part of its engine.
_EARLY_ENGINE = re.compile(
    r"^([a-z0-9]{2,4}?)(l?)(fund|char|exh|high|real)([a-c]?\d*)$|"
    r"^([a-z]{3})(\d{4})$")
_PARTS = {"fund": ("Engine", "Fundamental tone of the engine"),
          "char": ("Engine", "Character of the engine"),
          "exh": ("Exhaust", "Exhaust"), "high": ("Engine", "High revs"),
          "real": ("Engine", "Recording of the engine")}
_CROWD = re.compile(r"^\d\dcrw([a-z]+?)\d*$")
_CROWDS = {"neghig": "Crowd, very disappointed", "neglow": "Crowd, "
           "disappointed", "anticp": "Crowd holds its breath",
           "poslow": "Crowd, pleased", "posmed": "Crowd, happy",
           "poshig": "Crowd, thrilled", "nrmiss": "Crowd at a near miss",
           "fadboo": "Crowd boos and fades"}
_DJ = re.compile(r"^dj_([a-z]{2,3})(\d?)_(\d\d)\.([a-z]{3})$")
_LANGUAGES = {"eng": "English", "fre": "French", "ger": "German",
              "ita": "Italian", "jap": "Japanese", "spa": "Spanish"}
#: What the commentator talks about, by the letters in a line's name.
_DJ_ABOUT = {"asi": "Asia", "eur": "Europe", "usa": "the USA",
             "gen": "anything", "mbl": "Burning Lap", "mcr": "Crash",
             "mel": "Eliminator", "mfo": "Face-Off", "mgp": "Grand Prix",
             "mra": "races", "mrr": "Road Rage", "www": "playing online"}


#: The courses that play each song, by the codes of their folders; their names
#: are read from the player's disc (`knowledge.gamenames`). Burnout 1 has two
#: songs per course: the Xbox program holds the pairs in the order of its
#: courses (`eTRACK`), and the PS2 folders hold the same pairs. No program of
#: any console names the files of 5 and 6.
_SONGS_1 = {1: ("EU2", "EU4"), 2: ("EU2", "EU4", "USA4"),
            3: ("USA3", "USA5"), 4: ("USA3", "USA5"),
            7: ("USA2",), 8: ("USA2",), 9: ("EU3", "EUM"),
            10: ("EU3", "EUM"), 11: ("USA4", "USAM"), 12: ("USAM",)}
#: Burnout 2: a table of the Xbox program, in the order of its courses, says
#: which song each one has, and the GameCube's is the same. The PS2 names its
#: files by the course instead.
_SONGS_2 = {1: ("P2P2",), 2: ("CTYS",), 3: ("P2P3",), 4: ("APTS", "APTL"),
            5: ("CTYL",), 6: ("MNTS", "MNTL"), 7: ("P2P1",),
            8: ("CSTS", "CSTL"), 9: ("FWYS", "FWYL"), 10: ("DSTS", "DSTL")}
#: The Xbox discs of Burnout 2 hold the songs of Burnout 1 as well (the retail
#: folder is `b1wma`), in another order. Matched by content against the PS2 and
#: GameCube files of Burnout 1: each is one song's surround mix, at 0.90 to
#: 0.998, 0.08 or more ahead of any other song.
_B1WMA = {1: 1, 2: 2, 3: 9, 4: 10, 5: 3, 6: 4, 7: 7, 8: 8, 9: 11, 10: 12,
          11: 5, 12: 6}
_SONG_2 = re.compile(r"^trk(\d\d)(menu|ig|bs|rp|st)(st|pl|dd)(cs|lr|lsrs|wm)?$|"
                     r"^(credits)(st|pl|dd)?(cs|lr|lsrs)?$")
_PLAYED = {"ig": "While racing", "bs": "While boosting", "rp": "In the replay",
           "st": "Before the start"}
#: The program's own words for the two mixes are in its sound menu.
_MIXES = {"st": "stereo", "pl": "Dolby Pro Logic II", "dd": "Dolby Digital",
          "": ""}
_GROUPS_2 = {"cs": ", center and low bass", "lr": ", front left and right",
             "lsrs": ", back left and right", "wm": "", "": ""}
_SONG_1 = re.compile(r"^(track|stereo|mono|dolby)(\d+)$")
_KINDS_1 = {"stereo": "Stereo", "mono": "Mono", "dolby": "Dolby Surround"}
_FILES_1 = {"menu": "Music of the menus", "credits": "Music of the credits",
            "splash": "Music of the first screens",
            "introavi": "Sound of the opening movie",
            "itroavi": "Sound of the opening movie",
            "menux": "Music of the menus, a second version"}


def _early_song(name, extension="", game=None):
    """`(what the file is, what sets the sound apart, witness)` of a music
    file or stream of Burnout 1 or 2, or None."""
    m = _SONG_2.match(name)
    if m:
        number, played, mix, groups, credits, mix2, groups2 = m.groups()
        where = apart = ""
        if credits:
            song = "Music of the credits"
        elif played == "menu":
            song = "Music of the menus"
        else:
            where = _courses(game, "2", _SONGS_2.get(int(number), ()))
            song = "Music of %s" % (where or "a race")
            apart = _PLAYED[played]
        mix = _MIXES[mix or mix2 or ""]
        apart += _GROUPS_2[groups or groups2 or ""]
        apart = apart[2:].capitalize() if apart.startswith(", ") else apart
        return song + (", " + mix if mix else ""), apart, (
            _JOINED if where else "")
    m = _SONG_1.match(name)
    if m:
        number = int(m.group(2))
        kind = _KINDS_1.get(m.group(1)) or {
            "vag": "Dolby Surround", "wav": "Six speakers",
            "ac3": "Dolby Digital"}.get(extension, "")
        where = _courses(game, "1", _SONGS_1.get(number, ()))
        if number not in _SONGS_1:
            return "Song %d, which no course plays" % number, kind, \
                "None of the programs names this file."
        return "Song %d%s" % (number, ", music of %s" % where if where
                              else ""), kind, _JOINED if where else ""
    for prefix, kind in (("", ""), ("m", "Mono"), ("s", "Stereo"),
                         ("d", "Dolby Surround")):
        words = _FILES_1.get(name[len(prefix):]) \
            if name.startswith(prefix) else None
        if words:
            return words, kind, ""
    return None


_JOINED = "The Xbox program's table gives the courses of each song."
_STREAM_2 = re.compile(r"/tracks/(forward|reverse)/([a-z0-9]{4})/"
                       r"(l(\d)([imr])p?|(intro|music|replay)(pl)?)\.ivs$")


def _early_stream(low, game=None):
    """`(what the file is, when it is heard)` of a Burnout 2 `.ivs`, from
    where it is on the disc, or None. The second is "" for a file with one
    layer for racing and one for boosting."""
    m = _STREAM_2.search(low)
    if not m:
        m = re.search(r"/audio/(fe_menu|credits)(p?)\.ivs$", low)
        return m and ("Music of the %s, %s" % (
            {"fe_menu": "menus"}.get(m[1], m[1]),
            _MIXES["pl" if m[2] else "st"]), "")
    what = {"i": "intro", "m": "music", "r": "replay"}.get(m[5]) or m[6]
    if m[4]:
        course = "Driving 101, lesson %s" % m[4]
    else:
        code = m[2].upper()
        course = game.name("track", code, m[1]) if game else ""
        course = course or code + (" in reverse" if m[1] == "reverse" else "")
    return "Music of %s, %s" % (
        course, _MIXES["pl" if m[7] or low.endswith("p.ivs") else "st"]), {
            "intro": _PLAYED["st"], "music": "", "replay": _PLAYED["rp"]}[what]


# ------------------------------------------------- the game around a file --
class _Game(object):
    """The game that holds a file, and what it calls its cars and courses
    (`knowledge.gamenames`: the player's own disc, never a list here)."""

    __slots__ = ("root", "base", "rule", "_found")
    #: The folder of the cars, by which `knowledge.entities` knows each kind.
    RULES = {"RACECARS": "folders", "PLAYCARS": "playcars",
             "PVEH": "classes", "VEHICLES": "classes"}

    def __init__(self, root, base, rule):
        self.root, self.base, self.rule = root, base, rule
        self._found = {}

    def names(self, wanted):
        """`{key: text}` for the keys `(kind, code, direction)` it names."""
        new = [k for k in wanted if k not in self._found]
        if new:
            from ..knowledge import gamenames
            got = gamenames.names(self.root, self.base, self.rule, new)
            self._found.update((k, got.get(k, ("",))[0]) for k in new)
        return {k: self._found[k] for k in wanted if self._found[k]}

    def name(self, kind, code, direction=""):
        key = (kind, code, direction)
        return self.names([key]).get(key, "")


@functools.lru_cache(maxsize=32)
def _game_in(folder, image, _stamp):
    """`_Game` of a folder that holds a folder of cars, or None."""
    if image:
        from ..core import discfs
        try:
            held = {n.upper() for n, _p, is_dir, *_r in _listed(discfs, image,
                                                               folder)
                    if is_dir}
        except Exception:                                    # noqa: BLE001
            return None
    else:
        try:
            with os.scandir(folder) as found:
                held = {e.name.upper() for e in found if e.is_dir()}
        except OSError:
            return None
    rule = next((r for n, r in _Game.RULES.items() if n in held), None)
    if rule is None:
        return None
    if image:
        return _Game(image, folder.strip("/"), rule)
    m = re.search(r"(?:^|/)(PSP_GAME/.*)$", folder, re.I)
    if m:
        return _Game(folder[:m.start(1)].rstrip("/"), m.group(1), rule)
    return _Game(folder, "", rule)


def _listed(discfs, image, folder):
    for entry in discfs.listdir(image, "/" + folder.strip("/")):
        name = getattr(entry, "name", None) or \
            str(entry.internal_path).rstrip("/").rsplit("/", 1)[-1]
        yield name, entry, bool(getattr(entry, "is_dir", False))


def game_of(asset):
    """The game a file belongs to, or None: the nearest folder above it that
    holds a folder of cars, at most six up."""
    from ..core import locator
    try:
        loc = locator.parse(str(getattr(asset, "path", "") or ""))
    except ValueError:
        return None
    if loc.segments and loc.segments[0].resolver != locator.DISC:
        return None
    image = loc.host if loc.segments else ""
    folder = (loc.segments[0].key if image else loc.host).replace("\\", "/")
    try:
        stamp = os.stat(image).st_mtime_ns if image else 0
    except OSError:
        return None
    for _level in range(6):
        folder, slash, _leaf = folder.rpartition("/")
        if not slash and not folder and not image:
            return None
        found = _game_in(folder, image, stamp)
        if found is not None:
            return found
        if not folder:
            return None
    return None


class _LazyGame(object):
    """The game of a file, looked for only when a name is asked of it."""

    __slots__ = ("asset", "_game")

    def __init__(self, asset):
        self.asset, self._game = asset, False

    def _found(self):
        if self._game is False:
            self._game = game_of(self.asset)
        return self._game

    def names(self, wanted):
        game = self._found()
        return game.names(wanted) if game else {}

    def name(self, kind, code, direction=""):
        return self.names([(kind, code, direction)]).get(
            (kind, code, direction), "")


def _courses(game, generation, codes):
    """The names of courses, as a phrase, or "" when the disc is not there to
    name any: a code like USA2 says nothing by itself. A course that the disc
    leaves out keeps its code beside the others."""
    if not codes:
        return ""
    found = game.names([("track", c, d) for c in codes
                        for d in ("forward", "reverse")]) if game else {}
    if not found:
        return ""
    said = []
    for code in codes:
        # Burnout 1 gives the two directions of a road two names; Burnout 2
        # adds an R.
        ways = [found.get(("track", code, d), "") for d in (
            ("forward", "reverse") if generation == "1" else ("forward",))]
        said += [w for w in ways if w] or [code]
    said = list(dict.fromkeys(said))
    return said[0] if len(said) == 1 else "%s%s and %s" % (
        ", ".join(said[:-1]), "," if len(said) > 2 else "", said[-1])


def _rpm(text):
    return "{:,}".format(int(text))


def _engine(name):
    for pattern, kind in _ENGINE:
        m = pattern.match(name)
        if not m:
            continue
        rpm = _rpm(m.groups()[-1])
        if kind is None:
            kind = "Engine" if m.group(1) == "eng" else "Exhaust"
        if kind in ("Engine", "Exhaust"):
            return kind, "%s at %s rpm" % (kind, rpm)
        return "Engine", "Engine at %s rpm%s" % (rpm, {
            "on": ", on the throttle", "off": ", off the throttle",
            "idle": ", idling"}[kind])
    return None


def _early_engine(name):
    m = _EARLY_ENGINE.match(name)
    if not m:
        return None
    if m.group(6):
        return "Engine", "Engine at %s rpm" % _rpm(m.group(6))
    group, words = _PARTS[m.group(3)]
    number = m.group(4).lstrip("abc")
    return group, words + (" %s" % number if number else "")


def words_for(name, sections=("later", "2", "1"), game=None):
    """`(group, words, witness)` of a sound's name, `("", "", "")` when the
    vocabulary has nothing. `sections` are the vocabulary's, first wins;
    `game` names the courses of a song."""
    low = (name or "").casefold()
    if not low or not sections:
        return "", "", ""
    m = _early_song(low, game=game)
    if m:
        return "Songs", m[1], m[2].rstrip(".")
    m = _DJ.match(low)
    if m:
        place, number, line, language = m.groups()
        about = _DJ_ABOUT.get(place)
        return "Speech", "Commentator%s, line %d, %s" % (
            " on %s" % about if about and not number else "", int(line),
            _LANGUAGES.get(language, language)), ""
    m = _CROWD.match(low)
    if m and m.group(1) in _CROWDS:
        return "Crowd", _CROWDS[m.group(1)], (
            "%s has the reactions as EB4SoundCrowdReaction" % _BUILDS["R"])
    book = _table("sound_words.json")
    for candidate, side in _spellings(low):
        for section in sections:
            found = (book.get(section) or {}).get(candidate)
            if found is None:
                continue
            words = found[1]
            if words and side:
                words += ", " + side
            by = ""
            if len(found) > 2:
                build, _space, symbol = found[2].partition(" ")
                if section in _EARLY:
                    by = "%s has it as %s" % (_EARLY[section], found[2])
                elif build in _BUILDS:
                    by = "%s has it as %s" % (_BUILDS[build], symbol)
            return found[0], words, by
    if "1" in sections[:1] or "2" in sections[:1]:
        got = _early_engine(low) or _engine(low)
    else:
        got = _engine(low) or _early_engine(low)
    return (got[0], got[1], "") if got else ("", "", "")


def _spellings(low):
    """`(spelling to look up, side)`: the name, then without its number, then
    without the letter that says left or right."""
    yield low, ""
    bare = re.sub(r"[._]*\d+[a-d]?$", "", low)
    if bare and bare != low:
        yield bare, ""
    # Burnout 1: two letters for the car, then sr and a number.
    m = re.match(r"^[a-z0-9]{2}(sr\d\d)[a-d]?$", low)
    if m:
        yield m.group(1), ""
    m = _SIDE.match(low)
    if m:
        side = {"l": "left", "r": "right"}[m.group(2)]
        yield m.group(1), side
        bare = re.sub(r"_*\d+$", "", m.group(1))
        if bare and bare != m.group(1):
            yield bare, side


# ------------------------------------------------------------- the file ----
def _inner(asset):
    """The file's path inside its game, with forward slashes: the part after
    the last `!` of a disc address, or the path itself."""
    text = str(getattr(asset, "path", "") or "").replace("\\", "/")
    return text.rsplit("!", 1)[-1].split(":", 1)[-1] if "!" in text else text


def _place(asset):
    return "/" + _inner(asset).lower().lstrip("/")


_REGIONS = {"as": "Asia", "eu": "Europe", "us": "the USA"}


def _course(asset):
    """`the course Golden City Short, US C3` for a file in a course's folder,
    or ""."""
    m = re.search(r"/tracks/(as|eu|us|rk|b1|b2)/([a-z0-9]+)_(v\d+)/",
                  _place(asset))
    if not m:
        return ""
    code = "%s %s" % (m.group(1).upper(), m.group(2).upper())
    game = game_of(asset)
    name = game.name("track", code.replace(" ", "_"), m.group(3).upper()) \
        if game else ""
    region = _REGIONS.get(m.group(1))
    return "the course %s" % (
        "%s, %s" % (name, code) if name else
        "%s (%s)" % (code, region) if region else code)


def _car(asset, path):
    """`Muscle Type 1, MSCLCAR1` for a path under the folder of cars, or ""."""
    m = re.search(r"(?:^|/)(?:pveh|vehicles)/(.+)$",
                  os.path.splitext(path)[0], re.I)
    if not m:
        return ""
    code = m.group(1).upper()
    game = game_of(asset)
    # Revenge has a region between the class and the car; its Ginsu files add
    # a letter to the car's own name.
    parts = code.split("/")
    code = "/".join(parts) if len(parts) > 2 else "".join(parts)
    names = [code] + ([code[:-1]] if path.lower().endswith(".gin") else [])
    for one in names:
        name = game.name("car", one) if game else ""
        if name:
            return "%s, %s" % (name, one.replace("/", " "))
    return names[-1].replace("/", " ")


def _early_car(asset, code):
    game = game_of(asset)
    name = game.name("car", code.upper()) if game else ""
    return "%s, %s" % (name, code.upper()) if name else code.upper()


#: `(pattern over the path in lower case, what the file is)`. A callable gets
#: the match and the asset. The first that fits speaks.
def _car_bank(detail):
    def about(m, asset):
        car = _car(asset, _inner(asset))
        return "Engine sounds of the car %s: %s" % (car, detail) if car \
            else "Engine sounds of a car: %s" % detail
    return about


_HIGH = "the full set, which the game calls high detail."
_LOW = "the short set, which the game calls low detail."
_CRASH_SETS = "One of several sets of the same crash sounds."


def _on_course(what):
    def about(m, asset):
        return what % (_course(asset) or "one course")
    return about


_CAR_1 = (r"/(playcars/[a-z0-9]+(?:/aisfx)?|audio/sfx)/((?!ai|2p)[a-z]{3,}?)%s"
          r"(?:\.(?:iop|gcb)$|/(?:raws/)?[^/]+\.raw$)")


_FILES = (
    (r"/(pveh|vehicles)/.*\.(hwd|hdt|hwm|hwb)$", _car_bank(_HIGH)),
    (r"/(pveh|vehicles)/.*\.(lwd|ldt|lwb)$", _car_bank(_LOW)),
    (r"/pveh/.*a\.gin$", _car_bank(
        "one recording of the engine speeding up, which the game plays at any "
        "speed by choosing where in it to be.")),
    (r"/pveh/.*d\.gin$", _car_bank(
        "one recording of the engine slowing down, which the game plays at "
        "any speed by choosing where in it to be.")),
    (r"/racecars/([a-z0-9]+)/[a-z0-9]+e\.rws$", lambda m, a:
     "Engine sounds of the car %s, as its driver hears it." % _early_car(a, m[1])),
    (r"/racecars/([a-z0-9]+)/[a-z0-9]+a\.rws$", lambda m, a:
     "Engine sounds of the car %s, as a rival's car sounds." % _early_car(a, m[1])),
    # Burnout 1: a bank per car on PS2 and GameCube, a folder of loose sounds
    # on the Xbox, with one letter after the car.
    (_CAR_1 % "e", lambda m, a:
     "Engine sounds of the car %s, as its driver hears it." % _early_car(
         a, m[2])),
    (_CAR_1 % "a", lambda m, a:
     "Engine sounds of the car %s, as a rival's car sounds." % _early_car(
         a, m[2])),
    (_CAR_1 % "n", lambda m, a:
     "The other sounds of the car %s: the road under it, skids, and gear "
     "changes." % _early_car(a, m[2])),
    (r"/audio/sfx/(ai|2p)([en])[./]", lambda m, a:
     "%s sounds of the cars%s." % (
         "Engine" if m[2] == "e" else "Road, skid, and gear",
         " of the rivals" if m[1] == "ai" else " in a race of two players")),
    (r"/tracks/.*/[a-z]_djrace\.(rws|xwb)$|/tracks/.*/djrace\.rws$",
     _on_course("The commentator of Crash FM, the radio of Burnout 3, on %s. "
                "The disc has no text of what he says.")),
    (r"/([a-z]_)?dj[a-z]+\.(rws|xwb)$", lambda m, a:
     "The commentator of Crash FM, the radio of Burnout 3. The disc has no "
     "text of what he says."),
    (r"/ident\w*\.awd$", lambda m, a:
     "A station ident: the short sound the radio plays between songs."),
    (r"/_?eatrax[01]?\.(rws|xwb)$", lambda m, a:
     "Songs of EA Trax, the game's soundtrack."),
    (r"/eatrax\d+\.mus$|/eatrax/\d+\.wma$", lambda m, a:
     "A song of EA Trax, the game's soundtrack."),
    (r"/tracks/_femain\.rws$|/tracks/first\.rws$", lambda m, a:
     "The sound of the first menu."),
    (r"/(movie|movies)\.(rws|xwb)$", lambda m, a:
     "The sound of the game's movies: each movie has only its picture in its "
     "own file."),
    (r"/ovid/.*\.at3$", lambda m, a:
     "The sound of a movie. The picture is in the file of the same name "
     "beside it."),
    (r"/usrdir/(lemmings|mercury|locoroco|medievil)/", lambda m, a:
     "From %s, a demo of another game on this disc." % {
         "lemmings": "Lemmings", "mercury": "Mercury", "locoroco": "LocoRoco",
         "medievil": "MediEvil"}[m[1]]),
    (r"/netgui/eff\.[bh]d$", lambda m, a:
     "The four sounds of Sony's network setup screens. The bank has no names "
     "for them."),
    (r"/crowd\d*\.rws$|/crowd[a-z]?\.xwb$", lambda m, a:
     "The crowd of a crash junction: how it reacts to what the player does."),
    (r"/cratm\d+\.rws$", lambda m, a:
     "The air of a crash junction, during and after the crash."),
    (r"/tracks/crash\d+\.rws$|/streams/crash\d+\.rws$", lambda m, a:
     "The rumble under a crash, and the same in slow motion."),
    (r"/crash\d\.rws$", _on_course("The sound under a crash on %s.")),
    (r"/music\.rws$", _on_course("Music of %s.")),
    (r"/sound\.(awd|swd|sdt|swm)$|/sound\.xwb$", _on_course(
        "Sounds of %s: its road, the things a car can hit, and what passes "
        "by.")),
    (r"/crashmod\.\w+$", lambda m, a: "Crash sounds of Crash mode."),
    (r"/crsh_sml\.\w+$", lambda m, a: "A small set of crash sounds."),
    (r"/(\dp|g_)crsh\w*\.\w+$", lambda m, a: _CRASH_SETS),
    (r"/traffic\.(rws|xwb)$", lambda m, a: "Traffic."),
    (r"/(nonlit|glsimp|crshex|bassex|aggdrv|passes|traff|trafic)\w*\.\w+$",
     lambda m, a: ({
         "nonlit": "Lighter crash sounds. ", "glsimp": "Impacts and breaking "
         "glass. ", "crshex": "Explosions, hits on the scenery, and "
         "glass debris. ", "bassex": "Low hits under a "
         "crash. ", "aggdrv": "Contact between cars. ", "passes": "What a "
         "car passes. ", "traff": "Traffic. ", "trafic": "Traffic. "}[m[1]]
     + ("One of several such sets: the game changes them while it runs and "
        "calls them flip-flop banks." if m[1] != "bassex"
        and not m[0].endswith(".xwb") else ""))
     .strip()),
    # One bank for each of these on the Xbox 360 disc of Revenge.
    (r"/sound/(abstract|bodyparts|boost|crashstr|explosions|focus|glass|"
     r"impacts|props|surface)\.xwb$", lambda m, a: {
         "abstract": "Rumble and extra layers over a crash.",
         "bodyparts": "Hoods, doors, bumpers, and spoilers of a car, as they "
         "come off or hit something.",
         "boost": "Boost.",
         "crashstr": "One long recording for a crash.",
         "explosions": "Explosions of cars, trucks, and the Crashbreaker.",
         "focus": "Bouncing wheels and trucks that jackknife.",
         "glass": "Breaking windows and windshields.",
         "impacts": "Impacts of a car, on other cars and on the scenery.",
         "props": "What a car can knock over: barrels, boxes, fences, and "
         "logs from a truck.",
         "surface": "The noise of the road."}[m[1]]),
    # Burnout 2's bank of that name holds no message: 61 crashes.
    (r"/audio/crash\.rws$", lambda m, a:
     "Crashes: barriers, breaking glass, and tearing metal."),
    (r"/(single|roadrage|elim|revenge|reckless|zonemode|crash)\.\w+$",
     lambda m, a: "Messages of the race, for %s." % {
         "single": "races", "roadrage": "Road Rage", "elim": "Eliminator",
         "revenge": "Traffic Attack and Revenge events", "reckless":
         "Reckless events", "zonemode": "Maniac events", "crash":
         "Crash mode"}[m[1]]),
    (r"/generic\.\w+$", lambda m, a:
     "Sounds every race needs: boost, skids, traffic, and the player's car."),
    (r"/fe\.\w+$", lambda m, a: "Sounds of the menus."),
    (r"/(gen_hud|liverevg)\.xwb$", lambda m, a:
     "Messages of the race, for every kind of event."),
    (r"/audio/(.*/)?tracks/(forward|reverse)/([a-z0-9]+)\.rws$", lambda m, a:
     "What passes by on the course %s." % (_courses(
         game_of(a), "2", (m[3].upper(),)) or m[3].upper())),
    (r"/weather/(\w+)\.rws$", lambda m, a: "The road in %s weather." % (
        {"dry": "dry", "wet": "wet", "snow": "snowy"}.get(m[1], m[1]))),
    (r"/carext\.rws$", lambda m, a:
     "Sounds of the cars besides the engine: boost, gears, turbo, and skids."),
    (r"/modes/pursuit\.rws$", lambda m, a: "Sounds of Pursuit."),
    (r"/modes/smash\.rws$", lambda m, a: "Sounds of Crash mode."),
    (r"/modes/101\.rws$", lambda m, a: "Sounds of Driving 101."),
    (r"/fe_menu\.rws$|/(old)?fe(\.(iop|gcb)$|/[^/]+\.raw$)", lambda m, a:
     "Sounds of the menus."),
    (r"/in_menu\.rws$", lambda m, a:
     "Messages of the race, and the pause menu."),
    (r"/interhud(\.(iop|gcb)$|/[^/]+\.raw$)", lambda m, a: "Messages of the race."),
    (r"/speech(\.(iop|gcb)$|/[^/]+\.raw$)", lambda m, a: "The lines spoken during a race."),
    (r"/_?damage1?(\.(iop|gcb)$|/[^/]+\.raw$)", lambda m, a:
     "Crash sounds: cars, glass, curbs, and what stands beside the road."),
    (r"/npc(\.(iop|gcb)$|/[^/]+\.raw$)", lambda m, a: "Traffic."),
    (r"\.xmv$|/frontend/fmv\.ivs$", lambda m, a: "The sound of a movie."),
    (r"/streams/dnfsu2fl\.rws$", lambda m, a:
     "The sound of the movie DNFSU2FL."),
    (r"/music0/b1wma/\d+\.wma$", lambda m, a:
     "A song of Burnout 1, on the disc of Burnout 2."),
    (r"/scee_dd/music\.vag$", lambda m, a:
     "The music of the demo disc's own menu."),
    (r"/tracks/(countd|e3|inair\d+|sweet\d+)\.rws$|/audio/special\.rws$|"
     r"/streams/ea\.rws(\.old)?$", lambda m, a:
     "The disc does not say where the game plays this."),
    (r"/umd_audio/snd0\.at3$", lambda m, a:
     "What the console plays while the disc is chosen in its menu."),
    (r"/music\.dsxe$", lambda m, a:
     "The songs of the game and the samples of their instruments."),
    (r"/ingame\.dsxe$", lambda m, a: "Sounds of a race."),
    (r"/light\.dsxe$", lambda m, a:
     "Sounds of a race sent to a second console (DS Download Play)."),
    (r"/menu\.dsxe$", lambda m, a: "Sounds of the menus."),
    (r"/intro\.dsxe$", lambda m, a: "The sound of the two opening movies."),
)


#: A bank of the movies' sounds, in the order of the game's list of movies.
_MOVIE_BANK = re.compile(r"/movies?\.(rws|xwb)$")
#: Demos of other games on the disc of Burnout Legends (PSP).
_OTHER_GAMES = re.compile(r"/usrdir/(lemmings|mercury|wipeout\w*)/")


@functools.lru_cache(maxsize=1)
def _patterns():
    return [(re.compile(p), f) for p, f in _FILES]


def about(asset):
    """What the file is, in plain words, or ""."""
    low = _place(asset)
    for pattern, speak in _patterns():
        m = pattern.search(low)
        if m:
            return speak(m, asset)
    return ""


#: Files of the sound system that hold no sound, and why there is nothing to
#: play.
_SILENT = {
    "xactsb": "A list of cues with no sound in it. It is the template that a "
              "new project of Microsoft's XACT tool starts with, and the wave "
              "bank it names, sample, is not on the disc.",
    "xboxdsp": "A program for the Xbox's sound processor. It holds no sound.",
    "bsm": "The numbers of an engine's sound: which sample plays at which "
           "engine speed, and how loud. The samples are in the .RWS file of "
           "the same name beside it.",
}


def silent(asset):
    """Why a file of the sound system has nothing to play, or ""."""
    codec = _codec(asset)
    if codec == "rwstream":
        from ..codecs import rwaudio
        try:
            banks = [b for b in rwaudio.banks_in(asset.model) if not b.waves]
        except (AttributeError, ValueError):
            banks = []
        if banks:
            name = getattr(banks[0], "name", "") or ""
            return "A placeholder: the sound bank in it%s has no sounds." % (
                " is named %s and" % name if name else "")
    return _SILENT.get(codec, "")


# ------------------------------------------------------------- the rows ----
def _codec(asset):
    return getattr(getattr(asset, "codec", None), "name", "") or ""


def _sections(asset):
    codec, low = _codec(asset), _place(asset)
    if codec.startswith("b1sfxbank") or codec == "pcmraw":
        return ("1",)
    if codec == "dssdat":
        return ("ds",)
    if _OTHER_GAMES.search(low) or _MOVIE_BANK.search(low):
        return ()       # not Burnout's words, and a movie's name is no effect
    if "/audio/" in low or "/racecars/" in low:
        return ("2", "later", "1")
    return ("later", "2", "1")


def _natural(text):
    return [int(t) if t.isdigit() else t.casefold()
            for t in re.split(r"(\d+)", text)]


def _bare(track):
    """The part of a codec's label that is about the sound, not the file."""
    text = re.split(r" / | — ", track.label or "")[-1].strip()
    # A WAV with no speaker list: "channel 1 (front left (WAVE default ...))".
    m = re.match(r"channel \d+ \(([^()]+)", text)
    if m:
        text = "low bass" if m.group(1).strip() == "LFE" else m.group(1).strip()
    return text[:1].upper() + text[1:]


#: Formats that hold one sound per file. The file's name is the sound's name,
#: and rows for one channel are its parts.
_ONE_SOUND = {"asf", "ginsu", "iec61937", "ivs", "pcmraw", "riff", "ulaw",
              "vag"}
#: Rows that SRC makes to show what the game does with a recording.
RENDERED = "Made by SRC"
_CHANNEL = re.compile(r"(^|, )(left|right)$|^channel \d+( \(|$)", re.I)


def _one_sound(asset, tracks, game):
    """`(what the file is, [(name, words, group, witness of the words)])` for
    a format of `_ONE_SOUND`, or None."""
    if _codec(asset) not in _ONE_SOUND:
        return None
    low = _place(asset)
    stem, _dot, extension = _inner(asset).rsplit("/", 1)[-1].rpartition(".")
    stream = _early_stream(low, game)
    known = _early_song(stem.casefold(), extension.casefold(), game)
    m = re.search(r"/(b1wma|data)/(\d\d)\.wma$", low)
    if stream:
        known = stream + ("The words follow from where the file is on the "
                          "disc.",)
    elif m and int(m[2]) in _B1WMA:
        return "", [("Song %d of Burnout 1" % _B1WMA[int(m[2])],
                     "Dolby Surround", "Songs", BY_BURNOUT_1)] * len(tracks)
    out = []
    for t in tracks:
        part = (t.label or "").rsplit(" — ", 1)[-1]
        if len(tracks) > 1 and _CHANNEL.search(part):
            out.append(("", "", preview.HALVES, ""))
        elif part.startswith("sweep "):
            out.append(("", "The recording, played through its engine speeds",
                        RENDERED, ""))
        elif stream and part in ("Racing", "Boosting"):
            out.append((part, "While " + part.lower(), "Songs", known[2]))
        else:
            out.append((stem,) + ((known[1], "Songs", known[2]) if known
                                  else ("", "Whole sound", "")))
    return known[0] if known else "", out


def entry_for(asset):
    """This file's entry in `sound_names.json`, or None."""
    blob = getattr(asset, "blob", b"") or b""
    banks = _table("sound_names.json").get("banks") or {}
    if not blob or not banks:
        return None
    from .soundcarry import key_of
    return banks.get(key_of(blob, max(
        len(blob), int(getattr(asset, "source_size", 0) or 0))))


#: Why some sounds of a file have only a number, by format: said above a list
#: that has such a row.
_NAMELESS = {
    "xwb": "Where a sound has only a number, neither this bank nor another "
           "disc names it.",
    "pspbnk": "The bank keeps no names itself: they are in the wave directory "
              "beside it, a file of the same name, and it is not here or does "
              "not name every sound.",
    "dssdat": "The cartridge has no names for the samples of its instruments.",
    "mercurymsc": "The names are in a text file beside the bank, which is not "
                  "here.",
}
#: How the SDK grades a statement of its own, after the sentence: "[decoded]",
#: "[correlated]". For whoever maintains the codec, not for the list.
_EVIDENCE = re.compile(r" \[(?:decoded|correlated|inferred|observed|external|"
                       r"measured|proven|INF|OBS|SUP)\b[^\]]*\]")
#: Said with the songs of EA Trax when no game is around their file.
NO_TITLES = "The titles appear when the game's folder or disc is open."


def _songs(asset, tracks, entry):
    """`([title row or None], sentence)` of a file of EA Trax: `(number,
    artist, title, album, where it says so)` per sound."""
    from . import audionames
    path = str(getattr(asset, "path", "") or "")
    if not audionames.is_song_file(path):
        return [], ""
    numbers = audionames.numbers(path, tracks, entry.get("songs") or ())
    titles = audionames.titles(path)
    out = []
    for number in numbers:
        song = titles.get(number)
        out.append(None if number is None else (
            number, song["artist"], song["title"], song["album"],
            song["provenance"]) if song else (number, "", "", "", ""))
    return out, "" if titles else NO_TITLES


def about_the_name(row, track):
    """`row.note` without the codec's own words about how `track` is stored."""
    said = _EVIDENCE.sub("", track.note or "")
    note = row.note[:-len(said)] if said and row.note.endswith(said) else row.note
    return note.strip()


def listing(asset):
    """`Listing` of an open file's sounds."""
    tracks = getattr(asset, "audio", ()) or ()
    if not tracks:
        return Listing(silent(asset), [])
    sections = _sections(asset)
    from .soundcarry import BY_MOVIE, BY_RECORDING
    entry = entry_for(asset) or {}
    names, movies = entry.get("names") or [], entry.get("movies") or []
    many = len(tracks) > 1
    songs, no_titles = _songs(asset, tracks, entry)
    game = _LazyGame(asset)
    music, single = _one_sound(asset, tracks, game) or ("", None)
    movie_bank = bool(_MOVIE_BANK.search(_place(asset)))
    rows, ordered = [], bool(single) or movie_bank
    for i, track in enumerate(tracks):
        name, by = track.name, track.named_by
        said = part = why = ""
        compared = False
        song = songs[i] if i < len(songs) else None
        if single and not name:
            name, said, part, why = single[i]
            if why == BY_BURNOUT_1:
                by, compared = why, True
            elif name:
                by = "It is the only sound of its file, which gives it its " \
                    "name." if name not in ("Racing", "Boosting") else \
                    "The game fades from one to the other (CMusic::Update)."
        if not name or name.isdigit():
            for held, said_by in ((names, BY_RECORDING),
                                  (movies, BY_MOVIE)):
                if i < len(held) and held[i]:
                    number, name = name, held[i]
                    compared = held is names
                    by = said_by % name + (
                        " The file calls it %s." % number if number else "")
                    break
        # Two names for one recording ("a or b") mean the same kind of thing.
        group, words, witness = words_for(
            re.sub(r", \d+ of \d+$", "", name.partition(" or ")[0]),
            sections, game) if name else ("", "", "")
        if " or " in name:
            words = re.sub(r", line \d+", "", words)     # which of the two?
        if track.group != preview.HALVES:
            # A side with no other side is the whole sound (PSP, and some
            # sounds elsewhere).
            words = re.sub(r", (left|right)$", "", words)
        if single and not track.name:
            if single[i][1]:
                words, witness = said, why.rstrip(".")
                if why == BY_BURNOUT_1:
                    witness = "The mix is that of the file it matches there"
        elif group == "Songs" and not music:
            found = _early_song(name.casefold(), game=game)
            music = found[0] if found else ""
        group = track.group or group
        if single:
            group = group or (part if part != "Whole sound" or many else "")
        note = [by] if by else []
        if song:
            number, artist, title, album, source = song
            group, ordered = "Songs", True
            words = "from %s" % album if album else ""
            if title:
                name = "%s — %s" % (artist, title)
                note = ["The game's own list has it: %s." % source]
            else:
                name = "Song %d" % number
                note = ["%d is the game's number for the song."
                        % number] + ([no_titles] if no_titles else [])
        elif words:
            note.append("%s." % (witness[:1].upper() + witness[1:])
                        if witness else "The words are a reading of that name.")
        if name.casefold().startswith("dj_") \
                or group in ("Songs", "Speech", "Crowd"):
            ordered = True
        own = track.note
        if getattr(track, "cut", ""):       # that it is not all there is first
            note.insert(0, track.cut)
            own = own[len(track.cut):].lstrip()
        if own:
            note.append(_EVIDENCE.sub("", own))
        label = name or (_bare(track) if many else track.label)
        rows.append(Row(i, label, words, group, " ".join(n for n in note
                                                         if n),
                        "" if not name or name.isdigit()
                        or song and not song[2] else
                        BY_COMPARISON if compared else BY_DISC))
    groups = {r.group for r in rows}
    if len(groups) > 1:
        for r in rows:
            r.group = r.group or "Other"
        own = []
        for r in rows:
            if r.group not in own:
                own.append(r.group)
        own.sort(key=lambda g: GROUPS.index(g) if g in GROUPS
                 else len(GROUPS))
        rank = {g: n for n, g in enumerate(own)}
        if ordered:
            rows.sort(key=lambda r: rank[r.group])
        else:
            rows.sort(key=lambda r: (rank[r.group], _natural(r.label)))
    said = about(asset) or (music + "." if music else "")
    own = [r.named for r in rows if r.group not in (preview.HALVES, RENDERED)]
    if BY_COMPARISON in own and names:
        said = " ".join(t for t in (said, ALL_COMPARED if set(own) == {
            BY_COMPARISON} else COMPARED) if t)
    if "" in own and movie_bank:
        said += " Where a sound has only a number, no movie of the held " \
                "discs plays it."
    elif "" in own and not no_titles:
        said = " ".join(t for t in (said, _NAMELESS.get(_codec(asset), ""))
                        if t)
    if no_titles:
        said = (said + " " if said else "") + no_titles
    return Listing(said, rows)
