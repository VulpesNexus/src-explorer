"""srcsdk.core.dstracklayout — which files make one Burnout Legends DS track.

    game_data/tracks/<name>/l1.lst    the world            the file it opens from
                            l1.4x4    its texture pages
                            l1.rgd    its map
                            l1.mut    its changing texture coordinates
                            l2.nob    the ground, and l2.rgd, the ground's map
                            <name>_0.nbg, <name>_1.nbg     the sky, two halves
                            <name>.ngp                     four race layouts
    game_data/effects/objects.eff, objects.4x4             the road objects

The names are the ones the executable spells (`%s1.lst` and its table of 72
paths at 02078C0C), and the 24 held tracks are laid out like this [observed].

A rule about names, applied to the address as text, so one call answers for a
folder and for a member of a cartridge image (`rom.nds!/game_data/tracks/...`).
Listing goes through `core.openable`. Opens no file.
"""
import collections
import posixpath

from . import openable

WORLD = "l1.lst"
PAGES, MAP, CHANGES = "l1.4x4", "l1.rgd", "l1.mut"
GROUND, GROUND_MAP = "l2.nob", "l2.rgd"
#: Endings of the files that carry the track's own name.
SKY_UPPER, SKY_LOWER, RACES = "_0.nbg", "_1.nbg", ".ngp"
FIXED = (WORLD, PAGES, MAP, CHANGES, GROUND, GROUND_MAP)
#: Beside `tracks`, and shared by all twelve.
OBJECTS_FOLDER = "effects"
OBJECTS, OBJECT_PAGE = "objects.eff", "objects.4x4"


def name_of(path):
    return str(path or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def is_world(name):
    return name_of(name).casefold() == WORLD


def is_member(name):
    """Whether a file of this name belongs to a DS track. By name only."""
    lower = name_of(name).casefold()
    return lower in FIXED or posixpath.splitext(lower)[1] in (".nbg", RACES)


def folder_of(path):
    """The folder part of a member's address."""
    return str(path).replace("\\", "/").rpartition("/")[0]


def world_in(files):
    """The world among a folder's `[(name, address)]`, or `""`."""
    return next((full for name, full in files if name.casefold() == WORLD), "")


def world(path):
    """The `l1.lst` of the track this file belongs to, or `""`.

    A world is its own answer, whatever stands beside it: a person may hold
    one file and no game.
    """
    if is_world(path):
        return str(path)
    if not is_member(path):
        return ""
    return world_in(openable.siblings(path))


Files = collections.namedtuple(
    "Files", "name world pages map changes ground ground_map sky_upper "
             "sky_lower races objects object_page")


def files(world_path):
    """The `Files` of a track, by role: an address, or `""` where it is not
    there. `name` is the track's own, from its folder."""
    beside = dict((name.casefold(), full)
                  for name, full in reversed(openable.siblings(world_path)))
    folder = folder_of(world_path)
    name = name_of(folder).casefold()

    def named(ending):
        own = beside.get(name + ending)
        if own:
            return own
        # A folder a person renamed still holds the files' own names.
        return next((beside[n] for n in sorted(beside) if n.endswith(ending)),
                    "")

    races = named(RACES)
    if name + RACES not in beside and races:
        name = posixpath.splitext(name_of(races))[0].casefold()
    shared = {}
    tracks = folder_of(folder)
    if name_of(tracks).casefold() == "tracks":
        shared = dict((n.casefold(), full) for n, full in openable.directory_files(
            folder_of(tracks) + "/" + OBJECTS_FOLDER))
    return Files(name, str(world_path), beside.get(PAGES, ""),
                 beside.get(MAP, ""), beside.get(CHANGES, ""),
                 beside.get(GROUND, ""), beside.get(GROUND_MAP, ""),
                 named(SKY_UPPER), named(SKY_LOWER), races,
                 shared.get(OBJECTS, ""), shared.get(OBJECT_PAGE, ""))


def components(world_path):
    """The addresses of every file that is there, the world first."""
    found = files(world_path)
    return tuple(dict.fromkeys(x for x in found[1:] if x))
