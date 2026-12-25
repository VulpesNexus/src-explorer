"""EXPLORE surface. Cars and tracks in an opened game, for the shell (redesign
2026-10-22).

The SDK's door is ``srcsdk.knowledge.entities.census``; this module turns its
answer into plain view models the shell can draw without importing the SDK
(architecture rule 3). Which files a car or a track gathers, what each file is
for, and what the grouping covers are the SDK's answers, passed through; the
sentence about names (``GameEntities.note``) is this module's.

A track is shown as one entity with its directions under it (product model
§6a), so ``TrackView`` carries a ``directions`` tuple rather than the census's
one entity per direction.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from functools import lru_cache
import os
import re

from . import bootstrap

bootstrap.ensure()

from srcsdk.core import discfs, title  # noqa: E402
from srcsdk.knowledge import entities as entities_mod, gamenames  # noqa: E402
from srcsdk.model import gamemode  # noqa: E402

from ..kindnames import plain  # noqa: E402
from ..words import in_order  # noqa: E402

#: Said on a list of cars or tracks: where the names come from, or why the
#: rows show folder names. ``{kind}`` is *car* or *track*.
NAMED = "The names are the game's own."
#: The same, for a list the game names most of.
PARTLY = ("The names are the game's own. A {kind} the disc has no name for "
          "shows the name of its {place}.")
UNNAMED = ("SRC can't read this game's {kind} names yet, so each {kind} shows "
           "the name of its {place}.")
#: The same, for the one row of such a list that has no name.
NO_NAME = ("The disc has no name for this {kind}. This is the name of its "
           "{place}.")
#: The two folders among the tracks that are the rooms of the car menus, in
#: ``STATIC.DAT`` alone (``tasks_track_scene`` draws them from inside).
ROOMS = ("US_C5", "US_S7")
ROOM = ("The menus show their cars in this place. It is not a track to race on. "
        "The disc has no name for it: Car select is SRC's.")
#: What the list calls it. No build names the place (searched 2026-12-25:
#: Dominator's program has *CarSelect* for the menu itself).
CAR_SELECT = "Car select"
#: Said after the sentence about the names of a list that holds it.
OURS = "Car select is SRC's name for the place where the menus show their cars."
#: The classes of the cars, by the folder of each, in the order and the words
#: of the game's own menus. Burnout 3 and Legends list *COMPACT*, *MUSCLE*,
#: *COUPE*, *SPORT*, *SUPER*, *RACE SPECIAL*, *HEAVYWEIGHT* in that order
#: (``GLOBALUS.BIN``), which is the order of the folders in their program.
#: Dominator's and Revenge's menus have no word for theirs; the folder has it.
CLASSES = {
    "COMP": "Compact", "MSCL": "Muscle", "CUPE": "Coupe", "SPRT": "Sports",
    "CLAS": "Classic", "FACT": "Factory", "TUNE": "Tuned", "HROD": "Hot rod",
    "HIGH": "High", "MEDI": "Medium", "LOWR": "Lower",
    "SUPR": "Super", "HSPC": "Race special", "SPEC": "Race special",
    "HEVY": "Heavyweight", "DOMI": "Dominator", "TRAF": "Traffic",
    "TSPC": "Traffic special",
}
#: The regions of the tracks, by the start of the code; Legends has tracks of
#: the first two games beside those of Burnout 3.
REGIONS = {"US": "USA", "EU": "Europe", "AS": "Far East",
           "B1": "From Burnout", "B2": "From Burnout 2"}
IN_THE_MENUS = "In the menus"
#: A track whose road file came out of the disc with nothing in it.
NO_ROAD = ("The file its road would be in is empty in this copy of the game, "
           "so there is no road to draw.")


@dataclass(frozen=True)
class MemberView:
    path: str
    role: str
    named: bool
    size: int


@dataclass(frozen=True)
class EntityView:
    id: str
    kind: str
    code: str
    direction: str
    folder: str
    name: str
    name_source: str
    members: tuple
    size: int
    #: What a person has to know of this one, or ``""``.
    note: str = ""


@dataclass(frozen=True)
class TrackView:
    """One track code, with each direction's entity."""

    code: str
    name: str
    directions: tuple
    #: What a person has to know of this one, or ``""``.
    note: str = ""


#: The vehicles of a game nobody drives, by the SDK's word, as the list calls
#: each group. They stand after the cars.
OTHERS = {entities_mod.RIVAL: "Rivals", entities_mod.TRAFFIC: "Traffic"}
#: Said on such a row: what its name is, or what its one file holds.
OF_A_FILE = "This is the name of its {place}."
OF_ALL = ("One file holds every vehicle of the traffic. They are shown side by "
          "side.")


@dataclass(frozen=True)
class GameEntities:
    root: str
    scope: str
    rule: str
    coverage: str
    cars: tuple
    tracks: tuple
    unclaimed: tuple
    #: The rivals and the traffic (:data:`OTHERS`), in the order of the list.
    others: tuple = ()

    def note(self, kind: str) -> str:
        rows = self._from_the_disc(kind)
        named = sum(1 for row in rows if row.name)
        said = (NAMED if named and named == len(rows)
                else self._said(PARTLY if named else UNNAMED, kind))
        return (said if kind == entities_mod.CAR or len(rows) == len(self.tracks)
                else "%s %s" % (said, OURS))

    def _from_the_disc(self, kind: str) -> tuple:
        """The rows whose names, or whose lack of one, are the disc's."""
        return self.cars if kind == entities_mod.CAR else tuple(
            track for track in self.tracks if track.name != CAR_SELECT)

    def unnamed(self, kind: str) -> str:
        """What a row without a name says of itself."""
        return self._said(NO_NAME if any(row.name for row in self._from_the_disc(kind))
                          else UNNAMED, kind)

    def _said(self, sentence: str, kind: str) -> str:
        flat = self.rule in ("classes", "flat") and kind == entities_mod.CAR
        return sentence.format(kind=kind, place="file" if flat else "folder")


def _view(entity) -> EntityView:
    return EntityView(
        entity.id, entity.kind, entity.code, entity.direction, entity.folder,
        entity.name, entity.name_source,
        tuple(MemberView(m.path, m.role, m.named, m.size)
              for m in entity.members),
        entity.size)


def _direction_order(by_dir: dict) -> list[str]:
    """Forward, then reverse, then any other word the census used as the
    folder spells it (a Burnout 3 track's ``V1``, ``V2``), in order. The
    list used to be the two known words only, so a track whose variants
    were not called *forward* or *reverse* lost every one of them."""
    known = [d for _f, d in entities_mod.DIRECTIONS if d in by_dir]
    return known + sorted(d for d in by_dir if d not in known)


def game_entities(root: str, scope: str | None = None) -> GameEntities:
    """Every car and track the SDK groups in a game folder or disc image."""
    try:
        stamp = os.stat(root).st_mtime_ns
    except OSError:
        stamp = 0
    return _entities(os.path.abspath(root), scope, stamp)


#: The games :func:`_entities` has listed in this session.
_listed: set[str] = set()


@lru_cache(maxsize=32)
def _entities(root: str, scope: str | None, _stamp: int) -> GameEntities:
    census = entities_mod.census(root, scope)
    _listed.add(root.replace("\\", "/").casefold())
    cars = tuple(sorted((_view(e) for e in census.by_kind(entities_mod.CAR)),
                        key=lambda car: in_order(car.code)))
    tracks = []
    order = tuple(OTHERS)
    others = tuple(replace(_view(e), note=OF_ALL if e.name else OF_A_FILE.format(
        place="folder" if census.rule == "playcars" else "file"))
        for e in sorted(census.others, key=lambda e: (
            order.index(e.kind), in_order(e.code))))
    for code, by_dir in entities_mod.tracks(census):
        ways = tuple(_view(by_dir[d]) for d in _direction_order(by_dir))
        worlds = [m for way in ways for m in _worlds(way)]
        tracks.append(TrackView(
            code, gamenames.common_title(way.name for way in ways)
            or (CAR_SELECT if code in ROOMS else ""), ways,
            ROOM if code in ROOMS else
            NO_ROAD if worlds and not any(m.size for m in worlds) else ""))
    tracks = tuple(tracks)
    return GameEntities(census.root, census.scope, census.rule,
                        census.coverage, cars, tracks, census.unclaimed,
                        others)


def groups(kind: str, views) -> list[tuple[str, list]]:
    """``views`` of one game under the class or the region of each, as
    ``(title, views)``: one group without a title where the game has none. The
    rivals and the traffic stand under their own words, after the cars."""
    apart = {title: [view for view in views
                     if getattr(view, "kind", "") == word]
             for word, title in OTHERS.items()}
    if any(apart.values()):
        return groups(kind, [view for view in views
                             if view.kind not in OTHERS]) + [
            (title, held) for title, held in apart.items() if held]
    names = CLASSES if kind == entities_mod.CAR else REGIONS
    found: dict[str, list] = {"": []}
    for view in views:
        code = view.code
        title = IN_THE_MENUS if code in ROOMS else names.get(
            code[:4] if kind == entities_mod.CAR else
            code.partition("_")[0] if "_" in code else "", "")
        found.setdefault(title, []).append(view)
    unnamed = found.pop("")
    order = [*dict.fromkeys(names.values()), IN_THE_MENUS]
    if unnamed or len(found) < 2:       # one heading over all says nothing
        rooms = found.get(IN_THE_MENUS, [])
        rest = [view for view in views if view not in rooms]
        return [("", rest)] * bool(rest) + [(IN_THE_MENUS, rooms)] * bool(rooms)
    return sorted(found.items(), key=lambda group: order.index(group[0]))


_LANES = "%s: lanes, starts, and checkpoints"


def _layer(m, _role: str) -> str:
    """``APTL3_01.BGD``: the digit is the kind of race, in the program's own
    order (``model.gamemode``), and a crash junction has a number."""
    digit = int(m[1])
    if digit == 5:
        return "Crash junction %d: lanes and traffic" % int(m[2], 16)
    if digit == 6:
        return _LANES % ("Driving lesson %d" % int(m[2], 16))
    return _LANES % gamemode.label(digit)


#: The language of a file of speech, by the letter its name begins with.
_SPOKEN = {"e": ", in English", "f": ", in French", "g": ", in German",
           "i": ", in Italian", "s": ", in Spanish"}


#: What tells one file of a car or a track from the others of its kind, by
#: the end of its path. Ten files of a Burnout 1 track were *Track: lanes,
#: starts, and checkpoints* and six of a Burnout 3 track *Sounds*
#: (2026-12-23). What each says is measured where the SDK says it: the kinds
#: of race and the replay cameras in ``model.gamemode``, the sounds in
#: ``tools.soundnames``. Which kind of race a number of Burnout 1 stands for
#: is not known, so there it is a number.
#:
#: Burnout 1's ``.p1w`` is not the track for one player, which its ``.psw``
#: is: ``CRenderWorld::Init`` opens the ``.p1w`` and the ``.p2w`` together for
#: the split screen, and the ``.psw`` alone for everything else (the
#: prototype of 2001-09-12, 0x1BF500).
_PURPOSES = tuple((re.compile(pattern), say) for pattern, say in (
    (r"/crash(\d+)\.(rws|xwb)$", lambda m, _role:
     "Sounds: under a crash, %s" % m[1]),
    (r"/(?:([a-z])_)?djrace\.\w+$", lambda m, _role:
     "Sounds: the commentator on the radio" + _SPOKEN.get(m[1], "")),
    (r"/music\.(rws|xwb)$", "Music"),
    (r"/sound\.(awd|swd|swm|xwb)$",
     "Sounds: the road, and what a car can hit"),
    (r"rpc(gcn)?\.sgd$", "Replay cameras"),
    (r"rpc\.sid$", "Replay cameras: the names"),
    (r"(\d)(gcn)?\.s(gd|id)$", lambda m, role: "%s, set %s" % (role, m[1])),
    (r"/tracks/(rev/)?([a-z0-9]{3,4})/\2\.p2w$", lambda _m, role:
     role + ", second file"),
    # The game's program names no ``.eds``: the lines are the makers' files.
    (r"/([^/]+)/(?!\1\.)([^/]+)\.eds$", lambda m, role:
     "%s, %s" % (role, m[2])),
    (r"/tracks/.*/chev\.dff$", "Track: arrows at the turns"),
    (r"/tracks/.*/sky\.dff$", "Track: sky"),
    (r"/tracks/.*/skys\.dff$", "Track: what stands in the distance"),
    (r"/tracks/.*/water\.dff$", "Track: water"),
    (r"/tracks/.*/shiny\.dic$", lambda _m, role:
     role + ": shiny surfaces"),
    (r"\.si2$", lambda _m, role: role + " (GameCube)"),
    (r"\.helpsri$", lambda _m, role: role + ", second file"),
    (r"_0\.nbg$", lambda _m, role: role + ", upper half"),
    (r"_1\.nbg$", lambda _m, role: role + ", lower half"),
    (r"/l1\.rgd$", "Track: what is drawn where (DS)"),
    (r"/l2\.rgd$", "Track: where the ground is (DS)"),
    (r"/[a-z0-9]{4}([1-6])_([0-9a-f]{2})\.bgd$", _layer),
    (r"/tracks\d?/.*/[a-z0-9]{4}\d\.bgd$", lambda m, role:
     "%s, an early version the game does not read" % role),
    (r"_(\d)\.bcd$", lambda m, role: {
        "0": role, "2": role + ": Crash", "3": role + ": Driving Lessons"}.get(
            m[1], "%s, set %d" % (role, int(m[1]) + 1))),
    (r"/(intro|music|replay)(pl)?\.ivs$", lambda m, _role: "Music%s, %s" % (
        {"intro": " before the start", "music": "",
         "replay": " in the replay"}[m[1]],
        "Dolby Pro Logic II" if m[2] else "stereo")),
    (r"/l(\d)([imr])(p?)\.ivs$", lambda m, _role:
     "Music of driving lesson %s%s, %s" % (m[1], {
         "i": " before the start", "m": "", "r": " in the replay"}[m[2]],
         "Dolby Pro Logic II" if m[3] else "stereo")),
    (r"/l(\d)(?:intro|replay)\w*?(xbox)?\.dat$", lambda m, role: "%s, %s%s" % (
        role, "lesson %s" % m[1] if m[1] != "0" else "start of the lessons",
        " (Xbox)" if m[2] else "")),
    (r"/dreplay\w*xbox\.dat$", lambda _m, role: role + " (Xbox)"),
    (r"/pveh/.*\.[hl]dt$", lambda _m, role: role + " (PSP)"),
    (r"/(track|stereo|mono|dolby)(\d+)\.(vag|wav|ac3)$", lambda m, _role:
     "Music: song %s, %s" % (m[2], {
         "stereo": "stereo", "mono": "mono", "dolby": "Dolby Surround"}.get(
             m[1]) or {"vag": "Dolby Surround", "wav": "six speakers",
                       "ac3": "Dolby Digital"}[m[3]])),
    (r"/racecars/([a-z0-9]+)/\1e\.rws$", "Engine, as its driver hears it"),
    (r"/racecars/([a-z0-9]+)/\1a\.rws$", "Engine, as a rival's car sounds"),
    (r"/playcars/([a-z0-9]+)/\1([aen])\.\w+$", lambda m, role: "%s of %s" % (
        role, {"a": "a rival's car", "e": "the driver's own car",
               "n": "the road, skids, and gears"}[m[2]])),
    (r"/playcars/([a-z0-9]+)/\1(ai|l|ail)\.\w+$", lambda m, role:
     role + (", low detail" if m[2] != "ai" else "") +
     (", for a rival's car" if m[2] != "l" else "")),
    (r"/playcars/luxury/lorryl\.dff$", lambda _m, role:
     role + ", low detail, of the tow truck"),
    (r"/playcars/luxury/lorryail\.dff$", lambda _m, role:
     role + ", low detail, of a rival's tow truck"),
    (r"/playcars/([^/]+)/(?!\1\.)[^/]+\.cfg$", lambda _m, role:
     role + ", a leftover the game does not read"),
    (r"_hd\.bgv$", lambda _m, role: role + ", larger pictures"),
    (r"/cars/.*_high\.eff$", "Car model (DS), up close"),
    (r"/cars/.*\.eff$", "Car model (DS), with its loose parts"),
    (r"/cars/.*\.4x4$", lambda _m, role: role + ", compressed"),
    (r"/cars/.*\.ttx$", lambda _m, role: role + ", 256 colors"),
    (r"/pveh/.*a\.gin$", "Engine, speeding up"),
    (r"/pveh/.*d\.gin$", "Engine, slowing down"),
))


def purpose(path: str, role: str) -> str:
    """What one file of a car or a track is for, in a player's words: its
    kind, and what tells it from the others."""
    low, kind = "/" + path.replace("\\", "/").lower(), plain(role)
    if "/copy of " in low:
        return purpose(low.replace("/copy of ", "/"), role) + ", a copy"
    for pattern, say in _PURPOSES:
        found = pattern.search(low)
        if found:
            return say if isinstance(say, str) else say(found, kind)
    return kind


def member_address(root: str, path: str) -> str:
    """The address that opens one of an entity's files: a path in a game
    folder, ``image!/path`` in a disc image."""
    if os.path.isfile(root):
        return discfs.locator(root, path)
    return os.path.normpath(os.path.join(root, path))


#: The file that *is* the car, by the role the SDK gives it, in the order
#: tried. The roles are ``core.formats``' own words, read off the member
#: (``knowledge.entities`` stores them), so this names no file extension:
#: Burnout 3, Revenge, and Dominator carry the vehicle in a *Vehicle
#: container*, Burnout 1 in a *Car model (Gen 0, play, detail 1)* on PS2.
MODEL_ROLES = ("Vehicle container (B3+)", "Car model (Gen 0, play, detail 1)",
               "Car model")
#: The traffic's: one vehicle, or every vehicle of Burnout 1 and 2.
TRAFFIC_MODELS = (".BTV", ".TRA")


#: Where several of a car's files have the model's role, the name says which:
#: Burnout 1 on Xbox (``bus.dff`` beside the rival's ``busai.dff``) and
#: Legends on DS (``classic_high.eff``, the model the race draws up close).
#: Its traffic and its rivals have no such model, only the plain one.
MODEL_NAMES = ("%s.dff", "%s_high.eff", "%s.eff")


def model_member(view) -> MemberView | None:
    """The file one car is drawn from, or ``None``."""
    race = next((m for m in view.members
                 if m.path.upper().endswith(".RCX")), None)
    if race is not None:
        return race
    if view.kind in OTHERS:
        for member in view.members:
            if member.path.upper().endswith(TRAFFIC_MODELS):
                return member
    for role in MODEL_ROLES:
        for member in view.members:
            if member.role == role or member.role.startswith(role + " ·"):
                return member
    held = {os.path.basename(m.path).lower(): m for m in view.members}
    names = (name % view.code.lower() for name in MODEL_NAMES)
    return next((held[name] for name in names if name in held), None)


@lru_cache(maxsize=32)
def _subjects(root: str, _stamp: int) -> dict[str, str]:
    """``{path in the game, lowered: name}`` of every file of a car or a track
    that has a name: *Island Paradise*, or *Big Surf Grove · reverse* where
    the two ways round have one name."""
    found, out = game_entities(root), {}

    def add(members, name):
        for member in members:
            key = member.path.lower()
            # A file of both ways round is the track's.
            out[key] = name.partition(" · ")[0] if key in out else name
    for car in found.cars:
        if car.name:
            add(car.members, car.name)
    for track in found.tracks:
        names = [way.name or track.name for way in track.directions]
        for way, name in zip(track.directions, names):
            if name:
                add(way.members, name if names.count(name) == 1 else
                    "%s · %s" % (name, way.direction))
    return out


def subject_of(address: str) -> str:
    """The name of the car or the track the file at ``address`` belongs to, or
    ``""``: in no game that is known, in none of its cars and tracks, or in one
    without a name. Lists the game the first time, so a worker asks."""
    return _of_file(address, _subjects) or ""


@lru_cache(maxsize=32)
def _kinds(root: str, _stamp: int) -> dict[str, str]:
    found = game_entities(root)
    out = {member.path.lower(): "track" for track in found.tracks
           for way in track.directions for member in way.members}
    out.update((member.path.lower(), "car")
               for car in found.cars + found.others for member in car.members)
    return out


#: The folders of a game that hold vehicles and nothing else: those of the
#: traffic and of the rivals too, which are no car a person can drive.
_VEHICLES = re.compile(r"/(playcars|racecars|cars|enemy|trafcars|traffic)/")


def kind_of(address: str) -> str:
    """*car* or *track* for a file of one, whatever its format is, or ``""``.
    A folder is listed the first time, in a tenth of a second; a disc image
    nobody has opened yet is not."""
    host, _sep, inner = str(address).partition("!")
    if inner and host.replace("\\", "/").casefold() not in _listed:
        return ""
    try:
        at = _in_game(address)
        if at is None:
            return ""
        root, path, stamp = at
        return _kinds(root, stamp).get(path, "") or (
            "car" if _VEHICLES.search("/" + path) else "")
    except OSError:
        return ""


def belongings(root: str, rows, game: str = "") -> dict[str, str]:
    """``{address: what its file belongs to}`` for listed files of the game at
    ``root``: its car or its track. With ``game`` its name follows, and a file
    of neither, or one listed under the name of its car, has its folder."""
    try:
        subjects = _subjects(os.path.abspath(root), os.stat(root).st_mtime_ns)
    except OSError:
        subjects = {}
    out = {}
    for row in rows:
        path = row.locator.partition("!")[2]
        if not path:
            try:
                path = os.path.relpath(row.locator, root)
            except ValueError:              # on another drive
                path = str(row.internal_path)
        path = path.replace("\\", "/").strip("/")
        subject = subjects.get(path.lower(), "")
        if game and (not subject or subject == row.display):
            subject = path.rpartition("/")[0]
        out[row.locator] = " · ".join(filter(None, (subject, game)))
    return out


def _of_file(address: str, table):
    """What ``table(root, stamp)`` holds for the file at ``address``."""
    at = _in_game(address)
    return at and table(at[0], at[2]).get(at[1])


def _in_game(address: str) -> tuple[str, str, int] | None:
    """``(the game's folder or image, the path in it, lowered, its stamp)``."""
    host, _sep, inner = str(address).partition("!")
    if "!" in inner:
        return None                       # a member of a file of the game
    root = host if inner else title.build_root_near(host)
    if not root:
        return None
    path = inner.strip("/") if inner else os.path.relpath(host, root)
    try:
        stamp = os.stat(root).st_mtime_ns
    except OSError:
        return None
    return os.path.abspath(root), path.replace("\\", "/").lower(), stamp


@lru_cache(maxsize=8)
def _exported(root: str, _stamp: int) -> dict[str, tuple[str, str, bool]]:
    """``{path in the game, lowered: (subject, file, main)}`` of every file of
    a car or a track, for the name of an export. ``main`` is the file the car
    or the track is drawn from; ``file`` tells the others apart."""
    found, out = game_entities(root), {}

    def add(subject, members, main):
        stems = Counter(os.path.splitext(os.path.basename(m.path))[0].lower()
                        for m in members)
        for member in members:
            name = os.path.basename(member.path)
            stem, role = os.path.splitext(name)[0], plain(member.role)
            key = member.path.lower()
            out[key] = (
                # A file of both ways round is the track's.
                out[key][0].partition(" · ")[0] if key in out else subject,
                role.lower() if role.startswith("Sounds, ") else
                stem if stems[stem.lower()] == 1 else name,
                main is not None and member.path == main.path)
    names = Counter(car.name for car in found.cars)
    for car in found.cars:
        add("%s %s" % (car.name, car.code) if car.name and names[car.name] > 1
            else car.name or car.code, car.members, model_member(car))
    for other in found.others:
        add(other.name or other.code, other.members, model_member(other))
    for track in found.tracks:
        ways = [way.name or track.name or track.code
                for way in track.directions]
        for way, name in zip(track.directions, ways):
            add(name if ways.count(name) == 1 else
                "%s · %s" % (name, way.direction), way.members,
                world_member(way, root))
    return out


@lru_cache(maxsize=32)
def _companions(root: str, _stamp: int) -> dict[str, int]:
    """``{path in the game, lowered: how many other files}`` its car, its
    track in one direction, or its vehicle of the traffic has."""
    found, out = game_entities(root), {}
    for members in [one.members for one in found.cars + found.others] + [
            way.members for track in found.tracks for way in track.directions]:
        for member in members:
            key = member.path.lower()
            out[key] = max(out.get(key, 0), len(members) - 1)
    return out


def companions(address: str) -> int:
    """How many other files make the car or the track the file at ``address``
    belongs to; 0 for a file of neither. Until 2026-12-25 the pages counted
    what the index of relations links to a file: its folder, its format, its
    decoder, and the name of each of its textures, all called *files*."""
    return _of_file(address, _companions) or 0


def way_word(track, way) -> str:
    """What tells one way round a track from the other on a button: *forward*,
    or for a folder called *V1* the word the game has, *Westbound*."""
    rest = way.name[len(track.name):].strip() \
        if track.name and way.name.startswith(track.name + " ") else ""
    known = [word for _folder, word in entities_mod.DIRECTIONS]
    return way.direction if way.direction in known or not rest else rest


def export_name(address: str, part: bool | None = None) -> str:
    """What an export of the file at ``address`` is called: *Compact Type 1*
    for the file a car or a track is drawn from, *River City · EU2.P1W* for
    the others, ``""`` for a file of neither. ``part`` true always names the
    file, and false never does."""
    subject, name, main = _of_file(address, _exported) or ("", "", False)
    return "%s · %s" % (subject, name) if subject and (
        part or part is None and not main) else subject


def _worlds(direction: EntityView) -> list[MemberView]:
    from . import tasks_track_scene
    return [m for m in direction.members if tasks_track_scene.is_primary_world(
        os.path.basename(m.path.replace("\\", "/")))]


def world_member(direction: EntityView, root: str) -> MemberView | None:
    """The world file one direction of a track is drawn from, or ``None``.

    Asked by name, as ``tasks_track_scene.offer`` does: the page of a track is
    built on the UI thread, and reading a world to classify it takes seconds.
    """
    held = _worlds(direction)
    full = next((m for m in held if m.size), None)
    if full is None and held and direction.code in ROOMS:
        return next((m for m in direction.members if m.size
                     and m.path.upper().endswith("STATIC.DAT")), None)
    return full
