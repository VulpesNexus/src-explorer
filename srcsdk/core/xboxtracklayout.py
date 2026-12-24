"""srcsdk.core.xboxtracklayout — where a retail Xbox Burnout 2 keeps the files
of one track.

Every other build puts a track's files in one folder, and so does the Xbox
prototype of 2003-03-28. The two retail Xbox discs do not [observed, on both
discs, 30 tracks each]::

    tracks0/<direction>/<track>/<track>.psw, .p2w     15 of the streamed worlds
    tracks1/<direction>/<track>/<track>.psw, .p2w     the other 15
    trackpss/<direction>/<track>.pss                  every static world
    tracks/<direction>/<track>/                       every .bgd and .bcd

`<direction>` is `forward` or `reverse`, and the two are different files, so it
is part of the address and never searched around.

The rule is a statement about names, so it is applied to the address as text:
the same call answers for a folder and for a member of a disc image
(`image.iso!/tracks0/forward/aptl/aptl.psw`), where there is no folder to walk.
Listing goes through `core.openable`, which knows both.

Stdlib-only. Opens no file.
"""
import collections
import os
import posixpath

from . import openable

WORLD_FOLDERS = ("tracks0", "tracks1")
STATIC_FOLDER = "trackpss"
DATA_FOLDER = "tracks"
DIRECTIONS = ("forward", "reverse")

#: `root` is everything above the four folders, `!/` included for a disc member.
Place = collections.namedtuple("Place", "root folder direction track")


def place_of(path):
    """The `Place` this address states, or None when it is not in the layout."""
    parts = str(path or "").replace("\\", "/").split("/")
    for i in range(len(parts) - 3, -1, -1):
        folder = parts[i].casefold()
        if parts[i + 1].casefold() not in DIRECTIONS:
            continue
        if folder == STATIC_FOLDER and len(parts) == i + 3:
            track = posixpath.splitext(parts[i + 2])[0]
        elif folder in WORLD_FOLDERS + (DATA_FOLDER,) and len(parts) == i + 4:
            track = parts[i + 2]
        else:
            continue
        return Place("/".join(parts[:i]), folder, parts[i + 1], track)
    return None


def _files(place, *parts):
    address = "/".join((place.root,) + parts)
    if "!" not in address:
        address = os.path.normpath(address)
    return openable.directory_files(address)


def static_world(path):
    """The `.pss` of the track this address belongs to, or None."""
    place = place_of(path)
    if place is None:
        return None
    wanted = place.track.casefold() + ".pss"
    return next((full for name, full in
                 _files(place, STATIC_FOLDER, place.direction)
                 if name.casefold() == wanted), None)


def worlds(path):
    """Every streamed world of this track, one player before two."""
    place = place_of(path)
    if place is None:
        return ()
    found = []
    for folder in WORLD_FOLDERS:
        for name, full in _files(place, folder, place.direction, place.track):
            stem, ext = posixpath.splitext(name.casefold())
            if stem == place.track.casefold() and ext in (".psw", ".p2w"):
                found.append((ext != ".psw", full))
    return tuple(full for _late, full in sorted(found))


def gameplay(path):
    """`[(name, address)]` of this track's gameplay and camera files."""
    place = place_of(path)
    if place is None:
        return ()
    return _files(place, DATA_FOLDER, place.direction, place.track)


def companions(path):
    """`[(name, address)]` of every file of this track except `path` itself.

    Empty for a track kept in one folder, where the files beside it are the
    answer already.
    """
    static = static_world(path)
    if static is None:
        return ()
    me = str(path).replace("\\", "/").casefold()
    rows = [(full.replace("\\", "/").rsplit("/", 1)[-1], full)
            for full in worlds(path) + (static,)]
    return tuple(row for row in tuple(rows) + tuple(gameplay(path))
                 if row[1].replace("\\", "/").casefold() != me)
