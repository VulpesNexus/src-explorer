"""srcsdk.knowledge.trackcompanion — whether the `.pss` found for a Burnout 2
Xbox world is that world's own, and what to say, on every console, when a
Burnout 1 or Burnout 2 track's `.pss` is missing, damaged, or another track's.

An Xbox world cannot be drawn through another track's `.pss`: the materials
choose each mesh's vertex element as well as its picture, so the wrong file
gives surfaces that look like a track and are not one. The same fact tells the
right file from a wrong one. Each vertex buffer has room for one element, and in
the world's own `.pss` every material selects that one (`pswxbox.agreement`).

The list of units a `.pss` carries does not tell them apart. It holds slots of
one size, so it states little more than how many there are: 8 pairs of different
tracks have the same list, and so do most tracks and their reverse [observed,
retail NTSC-U]. It does say when a world ends early.

Damage is measured against what a file declares, never guessed. A Burnout 2
`.pss` counts its materials, textures, and objects, and all of them are read on
240 of 240 worlds of PlayStation 2 and GameCube; the units its stream table
lists are all in the `.psw` on the same 240. A Burnout 1 `.pss` states its own
size at +8, equal to the file's on 111 of 111 (63 GameCube, 48 PlayStation 2)
[observed, 2026-12-23]. A Burnout 1 world holds its own textures, so what it
loses without a `.pss` is the sky, the water, and the chevrons.

`knowledge.resolve` asks `belongs` before it joins, and `tools.openasset` shows
`gaps`.
"""
import os

#: Between the 1.0 of a right pair and the 0.931 of the closest wrong one.
FIT = 0.97


def belongs(world, static_path, static):
    """Whether `static`, read from `static_path`, is the other half of `world`.

    Only an Xbox world can be refused here.
    """
    if not getattr(world, "indexed_records", False):
        return True
    known = getattr(world, "companion_fit", None)
    if known is None or known[0] != str(static_path):
        from ..codecs import pswxbox
        share = pswxbox.agreement(world,
                                  [m.properties for m in static.materials])
        known = world.companion_fit = (str(static_path),
                                       share is None or share >= FIT)
    return known[1]


def _name(path):
    return str(path).replace("\\", "/").rsplit("/", 1)[-1]


def gaps(path, world, pictures=None):
    """Sentences for what a person will not see, and why. Empty when whole.

    `pictures` is how many of the `.pss`'s textures the caller could show.
    """
    from ..codecs import psw
    from ..core import openable
    from . import resolve
    own_textures = psw.world_generation(world) == "0"
    stem = os.path.splitext(_name(path))[0]
    static_path = resolve._static_world_for(path, stem)
    shown = ("The track is shown with its shapes and its painted light only: "
             "no textures, sky, water, or props.")
    if own_textures:
        shown = "The track is shown without its sky, water, and chevrons."
    if static_path is None:
        if own_textures:
            return ["%s.pss was not found. %s" % (stem, shown)]
        return ["%s.pss, which holds this track's textures, sky, water, and "
                "props, was not found. %s" % (stem, shown)]
    name = _name(static_path)
    got = openable.read(static_path)
    if got.problem or not got.blob:
        return ["%s is empty or could not be read. %s" % (name, shown)]
    try:
        _codec, static = resolve._parsed_static(static_path, got.blob)
    except Exception:                                       # noqa: BLE001
        return ["%s is damaged. %s" % (name, shown)]
    if own_textures:
        if static.declared_size > len(got.blob):
            return ["%s ends early: it holds %d of its %d bytes, so part of "
                    "the sky, water, or chevrons can be missing."
                    % (name, len(got.blob), static.declared_size)]
        return []
    if len(static.materials) < static.counts.get("materials", 0):
        return ["%s is damaged. %s" % (name, shown)]
    if not belongs(world, static_path, static):
        return ["The %s that was found belongs to another track, or to this "
                "track driven the other way. %s" % (name, shown)]
    out = []
    listed = len(static.stream_table(str(path).lower().endswith(".p2w")))
    held = len(world.units)
    if held < listed:
        out.append("%s ends early: it holds %d of the track's %d sections."
                   % (_name(path), held, listed))
    objects = len(static.objects)
    whole = sum(1 for _ in static.decoded_objects())
    if whole < objects or not objects:
        out.append("%s is damaged: %s sky, water, and scenery could not be "
                   "read." % (name, "its" if not whole else "part of its"))
    textures = static.counts.get("textures", 0)
    if pictures is not None and pictures < textures:
        out.append("%s is damaged: %d of its %d textures could not be read."
                   % (name, textures - pictures, textures))
    return out
