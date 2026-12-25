"""
srcsdk.knowledge.resolve — turn a relationship into the thing it points at.

`knowledge.relations` states that `KOJACK.DFF textured_by asset:kojak` and that
`GLOBAL.DIC contains asset:kojak`. Both are true, both are cheap, and neither
gives you the 64x64 pixels.

This module closes that last step, and it is deliberately the *only* place that
does. An exporter that walked the relation index itself would be re-deriving the
join; a codec that went looking for its own textures would be reading storage
from Layer 2. So: relations say what is connected, this says where it is, and
the callers — the exporter, the viewer, a future batch tool — ask.

It resolves nothing it was not told about. If the index holds no `contains`
edge naming a texture, the answer is None and the caller reports the material
without an image, which is what `model.export.mtl_bytes` does.
"""
import collections
import math
import os
import struct
import threading
import time

from ..core import openable
from ..model import enviro as enviro_mod


#: One material and what it resolved to. `state` is the vocabulary a view
#: renders and a migration reads, closed so it can be counted:
#:
#:   bound     the texture was found and decoded
#:   listed    a dictionary holds the name but its pixels did not decode
#:   missing   nothing beside this asset holds a texture of that name
#:   unnamed   the material carries no texture name at all
#:   untextured, collision, shadow
#:             the file says the game samples no texture there, and which of
#:             the three it is (`mesh.Scene.material_states`)
Binding = collections.namedtuple(
    "Binding", "material state source width height track why")

BOUND, LISTED, MISSING, UNNAMED = "bound", "listed", "missing", "unnamed"
UNTEXTURED, COLLISION, SHADOW = "untextured", "collision", "shadow"

#: What each of the three says to a person.
NO_TEXTURE = {
    UNTEXTURED: "The game draws this surface in its own color, with no texture.",
    COLLISION: "This surface is collision. The game draws no texture on it.",
    SHADOW: "This is the shape of the shadow. The game draws no texture on it.",
}

#: Where the engine keeps the textures its models share, under the game's
#: folder. Generation 0 reads `misc` and `playcars/global` at boot (and, on
#: PS2, single `.PNG` files from the second and from `trafcars`); Generation 2
#: and 3 read `data`.
SHARED_FOLDERS = ("", "data", "misc", "playcars/global", "trafcars")
#: The ones whose loose `.PNG` files are textures by the name of the file:
#: `CPowerPipe::Init` sets the image path to `playcars/global/`, and
#: `CTrafficSystem::Init` to `trafcars/`.
PICTURE_FOLDERS = ("playcars/global", "trafcars")

#: The shared file each of these names lives in, for the sentence that says
#: which file is needed when it is not there.
_GEN0_SHARED = ("playcars/global (a .PNG file on PS2, global.dic on Xbox) or "
                "misc/texture.dic")
_GEN0_TRAFFIC = ("trafcars (a .PNG file on PS2, trafcars.dic on Xbox) or "
                 "misc/texture.dic")
SHARED_HOLDERS = dict(
    [(name, _GEN0_SHARED) for name in ("carglass", "glass", "glassb")]
    + [(name, _GEN0_TRAFFIC) for name in ("shadow", "undersde", "wheels")]
    + [(name, "Data/Global.txd") for name in (
        "VehicleUnderside", "UnbrokenGlass", "BrokenGlass", "VehicleShadow")])


def _shared_folders(path):
    """Which of them the engine that reads this file has."""
    late = os.path.splitext(str(path))[1].lower() in (".bgv", ".btv")
    return SHARED_FOLDERS[:2] if late else SHARED_FOLDERS


def _picture_of(name):
    """The texture a material's own name states: the name, except where a track
    codec says that the PVS selects none (`psw.UNBOUND_PREFIX`) or that the
    file names none (`pss.UNTEXTURED_PREFIX`, answered with None)."""
    if name.startswith("untextured:"):
        return None
    return name[len("unbound:"):] if name.startswith("unbound:") else name


def _missing_why(name):
    if name == "no resolvable material":              # psw.unbound_material_name
        return "The file does not say which material this surface has."
    where = SHARED_HOLDERS.get(name)
    if where:
        return ("The game keeps this texture in %s, and that file was not found "
                "from here. Open the model inside its game folder, or from the "
                "game's disc image." % where)
    return ("No texture called %r was found in this file, beside it, or in the "
            "game's shared texture files." % name)


def material_bindings(index, scene, base_path, limit=512, embedded=None):
    """`[Binding]` for a scene's materials, in first-use order.

    The **semantic** answer to *"is this model textured?"*, and deliberately not
    a boolean: a material whose texture exists but will not decode is a
    different fact from one nothing holds, and a migration has to tell them
    apart. `why` carries the sentence a view shows when it cannot bind.

    The relationship index is optional. Without one, named materials can
    still resolve through bounded owning-build dictionary discovery; no
    relationship or cross-build alias is invented. Decoded shared bindings
    retain the actual dictionary locator as their source.

    ``embedded`` optionally supplies the opened asset's existing ImageTracks.
    Their exact material names take precedence over companion lookup. This
    neither reopens the asset nor decodes pixels again; a missing external
    material remains independently unresolved. Without it, the names nothing
    beside the asset answers are looked for in the asset itself: an Xbox 360
    vehicle holds its paint, and its relationships do not say so.
    """
    from ..model import export as export_mod
    if index is None:
        from .relations import RelationIndex
        index=RelationIndex()
    names = export_mod.material_names(scene)
    if not names:
        # **A scene with no material names is not necessarily an untextured
        # asset**, and treating it as one hid a whole subsystem. A streamed
        # world names no material per mesh — `GsPS2RenderObjectPSW` carries
        # none, and the field that was being used instead was render state --
        # yet the file states 103 textures through
        # `PSWStreamPVS.manMatIndices`, which the index holds as `textured_by`.
        #
        # So: ask the asset what it says it is textured by. These are real
        # bindings at the *asset* level; what is missing is only the
        # mesh-to-material assignment, which nothing states (Q12). Reporting
        # them is strictly more honest than "names no materials", which is a
        # claim about the file that the file contradicts.
        names = textures_used(index, _basename(base_path))
        if not names:
            return []
    own = {str(getattr(t, "key", None) or t.label): t
           for t in embedded or () if getattr(t, "key", None) or getattr(t, "label", "")}
    settled = dict(getattr(scene, "material_states", None) or {})
    settled.update((n, UNTEXTURED) for n in names if _picture_of(n) is None)
    # The collision readers name a kind of surface. No folder has to be
    # searched for a picture of it.
    settled.update((n, COLLISION) for n in names if n.startswith("collision_tag_"))
    # A mesh the PVS selects no material for still names its picture, and the
    # Blender bundle shows it (`trackexport._alias_unbound_materials`).
    picture = {n: _picture_of(n) or n for n in names}
    wanted = list(dict.fromkeys(picture[n] for n in names if n not in settled))
    outstanding = [n for n in wanted if n and n not in own]
    tracks = dict(own)
    dictionary_holders = {}
    joined, half = _joined_tracks(base_path, outstanding)
    tracks.update(joined)
    dictionary_holders.update(dict.fromkeys(joined, half))
    outstanding = [n for n in outstanding if n not in joined]
    if outstanding:
        tracks.update(texture_images(index, outstanding, base_path, limit=limit))
        if embedded is None and any(n not in tracks for n in outstanding):
            for t in _tracks(base_path):
                name = str(getattr(t, "key", None) or getattr(t, "label", ""))
                if name in outstanding and name not in tracks:
                    tracks[name] = t
                    dictionary_holders[name] = _basename(base_path)
    # **Then the whole build, for the names the file's own folder could not
    # answer.** `texture_images` looks beside the asset, which is right for a
    # car's own skin and wrong for every shared dictionary: `DATA/GLOBAL.TXD`
    # holds `VehicleUnderside` and a car lives in `PVEH/MSCL`, three folders
    # away. Without this the texture was reported as *not decoding* having
    # never been opened (S16, measured 2026-08-28).
    outstanding = [n for n in wanted if n and n not in tracks]
    sky, sky_holder = _sky_tracks(base_path, outstanding)
    tracks.update(sky)
    outstanding = [n for n in outstanding if n not in sky]
    if outstanding:
        try:
            dictionary_holders.update(texture_holders(base_path, outstanding))
            tracks.update(dictionary_images(base_path, outstanding,
                                            limit=limit))
        except Exception:                                   # noqa: BLE001
            pass
    out = []
    for material in names:
        name = picture[material]
        if material in settled and name not in own:
            out.append(Binding(material, settled[material], None, 0, 0, None,
                               NO_TEXTURE.get(settled[material], "")))
            continue
        if not name:
            out.append(Binding("", UNNAMED, None, 0, 0, None,
                               "this material names no texture"))
            continue
        sources = [] if name in own else texture_sources(index, name, prefer=_basename(base_path))
        holder = ("embedded in " + _basename(base_path) if name in own else
                  sky_holder if name in sky else
                  dictionary_holders.get(name) or (sources[0].key if sources else None))
        track = tracks.get(name)
        if track is not None and getattr(track, "viewable", False):
            out.append(Binding(material, BOUND, holder, track.width,
                               track.height, track, ""))
        elif holder:
            # **Three different "no"s, and they were one sentence.** A
            # dictionary that was opened and refused this record says so in
            # its own words — the txd reader's note names the depth and the
            # depths it implements — and one that was never opened must not
            # be reported as having failed to decode anything.
            out.append(Binding(material, LISTED, holder, 0, 0, track,
                               _listed_why(holder, name, track)))
        else:
            out.append(Binding(material, MISSING, None, 0, 0, None,
                               _missing_why(name)))
    return out


def _joined_tracks(base_path, names):
    """`({name: ImageTrack}, holder)` for the pictures among `names` that are in
    the file this one is joined to.

    A Burnout 1 or 2 world's are in its `.pss`. The index finds that file only
    among as many neighbors as it reads, and `FWYL` has 57 of them: the whole
    track came up untextured (2026-12-23).
    """
    if not names or not _basename(base_path).lower().endswith((".psw", ".p2w", ".p1w")):
        return {}, None
    half = _static_world_for(base_path, os.path.splitext(_basename(base_path))[0])
    found = {}
    for track in static_world_images(base_path) if half else ():
        name = str(getattr(track, "key", None) or track.label)
        if name in names:
            found.setdefault(name, track)
    return found, _basename(half) if half else None


def _sky_tracks(base_path, names):
    """`({name: ImageTrack}, holder)` for the sky textures among `names`.

    The sky of a Burnout 3 or later track is the one texture of its scene that
    neither half of the world holds: it is in the ENVIRO.DAT beside them, under
    a name `model.skydome` gives it.
    """
    from ..model import skydome
    wanted = skydome.NAMES.intersection(names)
    if not wanted:
        return {}, None
    return ({t.label: t for t in gen2_track_sky(base_path)[1] if t.label in wanted},
            "ENVIRO.DAT")


def _listed_why(holder, name, track):
    """Why a named texture has no pixels here. Never one sentence for two
    different events — see `material_bindings` (S16)."""
    note = (getattr(track, "note", "") or "").strip()
    if note:
        return "%s holds %s and this build does not decode it: %s" % (
            holder, name, note)
    if track is not None:
        return ("%s holds %s and it did not decode; the file gave no reason, "
                "which is itself worth reporting" % (holder, name))
    return ("%s is where %s lives and SRC could not open it from here. If "
            "that file is missing from your game folder, this material has "
            "nothing to draw; if it is present, this is an SRC defect worth "
            "a bug report." % (holder, name))


def _basename(path):
    return os.path.basename(path or "")


def textures_used(index, asset_name):
    """Texture names this asset states it is `textured_by`, sorted.

    The asset-level answer to "what is this painted with?", as distinct from
    the per-material one. A `.dff` states it per material and a `.psw` states
    it per *unit* — both arrive here as the same predicate, so a consumer does
    not have to know which.
    """
    from .model import Ref
    if not asset_name:
        return []
    out = set()
    for link in index.about(Ref("asset", asset_name)):
        if link.outgoing and link.predicate == "textured_by":
            out.add(link.ref.key)
    return sorted(out)


#: Full scale for one channel of `average_colour`'s answer.
#:
#: **The range is stated here because a consumer was guessing it** (register
#: row RC-V16). `average_colour` means the bytes of `preview.ImageTrack.rgba`,
#: which is RGBA8888, so its answer is three integers in `0..255` and always
#: has been -- but the function said so nowhere, and the Qt shell was reading
#: `c / 255 if c > 1.0 else c`, a per-channel guess that reports a texture
#: whose mean is 0 or 1 as full brightness. The Tk viewport divides
#: unconditionally (`tools/viewport.py:2768`), so the two shells disagreed
#: about one function's units.
#:
#: Measured 2026-09-06 over every raster the material bindings of retail
#: `PVEH/MSCL/CAR1.BGV` and retail `TRACKS/FORWARD/APTS/APTS.PSW` resolve --
#: **114 rasters, every channel mean an `int`, range 3..255**. The guess has
#: therefore never fired on this corpus, and its margin is two units.
AVERAGE_COLOUR_UNITY = 255


def average_colour(track):
    """The mean RGB of a decoded texture, or None.

    Used to tint a surface by what it is actually painted with. A mean is a
    poor thumbnail and an excellent *binding check*: a body panel that resolves
    to its own texture takes that texture's color, and one bound to the wrong
    image is obvious at a glance.

    **Three integers in `0..`:data:`AVERAGE_COLOUR_UNITY`**, never floats and
    never normalized: the input is `track.rgba`, RGBA8888, and the mean of a
    run of bytes is a byte-scaled number. A consumer that wants 0..1 divides
    by `AVERAGE_COLOUR_UNITY` unconditionally; there is no branch to take,
    because a channel mean of 1 means *almost black* and not *full*.
    """
    rgba = getattr(track, "rgba", None)
    if not rgba:
        return None
    n = len(rgba) // 4
    if not n:
        return None
    step = max(1, n // 4096)                 # sample; a mean needs no more
    r = g = b = c = 0
    for i in range(0, n, step):
        o = i * 4
        r += rgba[o]
        g += rgba[o + 1]
        b += rgba[o + 2]
        c += 1
    return (r // c, g // c, b // c) if c else None


def texture_sources(index, name, prefer=None):
    """Every asset the index says holds the texture `name`, strongest first.

    Strongest first means `contains` before anything else: a dictionary that
    states it holds this texture outranks a model that merely mentions it.
    """
    from .model import Ref
    out = []
    for link in index.about(Ref("asset", name)):
        if link.predicate == "contains" and not link.outgoing:
            out.append(link.ref)
    if prefer:
        # The file that is open wins when it holds the texture itself. A car
        # embeds its own skin *and* has a `.rcf` sibling holding the same one;
        # crediting the sibling is true and unhelpful.
        want = prefer.lower()
        out.sort(key=lambda r: r.key.lower() != want)
    return out


def texture_images(index, names, base_path, limit=512):
    """`{name: preview.ImageTrack}` for as many of `names` as resolve.

    One pass over the dictionaries rather than one per texture: a car names 30
    textures from one `.dic`, and opening that file 30 times would be the
    difference between an export that feels instant and one that does not.

    Never raises. A dictionary that will not open contributes nothing, and the
    caller learns that from the absent entry rather than from an exception in
    the middle of writing a file.
    """
    wanted = set(names or ())
    if not wanted or not base_path:
        return {}

    holders = {}
    for name in wanted:
        for ref in texture_sources(index, name):
            holders.setdefault(ref.key, set()).add(name)

    folder = os.path.dirname(os.path.abspath(base_path))
    out = {}
    for holder, names_here in sorted(holders.items()):
        path = _sibling(folder, holder)
        if path is None:
            continue
        for track in _tracks(path):
            key = getattr(track, "key", None) or getattr(track, "label", "")
            if key in names_here and key not in out:
                out[key] = track
                if len(out) >= limit:
                    return out
    return out


def _sibling(folder, name):
    for nm, path in openable.siblings(os.path.join(folder, "_")):
        if nm.lower() == name.lower():
            return path
    return None


def _tracks(path):
    """Every `ImageTrack` a file offers, or nothing."""
    from ..core import preview
    from ..codecs import base as codec_base
    got = openable.read(path)
    if got.problem or not got.blob:
        return ()
    codec = codec_base.identify(path=path, blob=got.blob)
    if codec is None:
        return ()
    try:
        model = codec.parse(got.blob, codec_base.Context(source=path))
        return tuple(codec.previews(model).get(preview.IMAGE) or ())
    except Exception:                                       # noqa: BLE001
        return ()


#: `{build root: {texture name: path of the dictionary holding it}}`. A build
#: ships at most a few dozen `.dic`, and every model in it asks the same
#: question, so the catalog is built once and reused.
_DICTIONARY_CACHE = {}
#: Held while a catalog is made, read, or dropped: a page and its connections
#: are worked on by two threads, and one must not see the other's half.
_DICTIONARY_LOCK = threading.RLock()


def build_dictionaries(base_path):
    with _DICTIONARY_LOCK:
        return _build_dictionaries(base_path)


def _build_dictionaries(base_path):
    """`{texture name: dictionary path}` for every `.dic` in `base_path`'s build.

    **The engine's own resolution order, and it is not the filesystem's.**
    A Generation 0 model names its textures and stores none: `BUS.DFF` asks
    for `pbus`, `glass` and `undersde`, its own `BUS.DIC` holds `pbus`, and
    the other two are in `Assets/MISC/TEXTURE.DIC` — a sibling subtree that
    neither `texture_images`' same-folder search nor a walk upward can reach.
    The engine loads shared dictionaries at boot and per-object ones over the
    top, so the answerable set is the whole build and nothing smaller.

    Nearest wins where two dictionaries hold the same name, measured by how
    much of the path they share with the asset — which reproduces "the
    per-object dictionary overrides the global one" without naming either.

    Returns `{}` for a path outside the corpus rather than scanning something
    unbounded, and never raises: a dictionary that will not open contributes
    nothing and the caller sees the absent entry.
    """
    if "!" in str(base_path):
        return _member_dictionaries(base_path)
    from ..core import title as title_mod
    # **The corpus first, then the layout.** `build_root_of` is the checkout's
    # answer and is `""` in a release by design, so a catalog gated on it
    # alone was a capability that existed only for developers — the third
    # instance of P-5's shape, and the reason `Data/Global.txd lists this
    # texture but its pixels did not decode` was shown for a texture that
    # decodes (S16).
    root = title_mod.build_root_of(base_path) \
        or title_mod.build_root_near(base_path)
    if not root:
        return _nearby_dictionaries(base_path)
    if root in _DICTIONARY_CACHE:
        return _catalogue_for(root, base_path)
    look = _Search(lambda: _build_files(root),
                   lambda path: _inside(path, root))
    catalogue = {}
    for path in _build_files(root):
        for label in _dictionary_names(path):
            if label:
                catalogue.setdefault(label, []).append(path)
    _DICTIONARY_CACHE[root], _DICTIONARY_SEEN[root] = catalogue, look
    return _catalogue_for(root, base_path)


def _inside(path, folder):
    path, folder = (os.path.normcase(os.path.abspath(str(p)))
                    for p in (path, folder))
    return path.startswith(folder.rstrip(os.sep) + os.sep)


def _build_files(root):
    """Every file under `root` that can hold a texture other files use."""
    found = []
    for folder, _dirs, files in os.walk(root):
        for name in sorted(files):
            if os.path.splitext(name)[1].lower() in (".dic", ".txd"):
                found.append(os.path.join(folder, name))
    for shared in PICTURE_FOLDERS:
        found.extend(path for name, path in openable.directory_files(
                         os.path.join(root, *shared.split("/")))
                     if name.lower().endswith(".png"))
    return found


def texture_holders(base_path, names):
    """`{name: dictionary path}` for as many of `names` as the build answers.

    The model's own folders and the shared ones first. Cataloging every
    dictionary of a build reads all of them, 23 seconds for the first car of a
    Burnout 1 Xbox disc, and is only needed for a name those do not have.
    """
    wanted = set(n for n in names if n)
    with _DICTIONARY_LOCK:
        out = _held_by(base_path, wanted)
        if len(out) < len(wanted) and _forget_changed(base_path):
            out = _held_by(base_path, wanted)
    return out


def _held_by(base_path, wanted):
    out = {}

    def take(catalogue):
        for name in wanted:
            label = "" if name in out else label_in(catalogue, name)
            if label:
                out[name] = catalogue[label]

    if "!" not in str(base_path):
        take(_nearby_dictionaries(base_path))
    if len(out) < len(wanted):
        take(build_dictionaries(base_path))
    return out


def label_in(labels, name):
    """The one of `labels` that is `name`, or `""`.

    A label that differs in case alone counts when it is the only one. The
    Xbox 360's programs ask for `Generic_4x4_Underside`, and `Data/Global.txd`
    on every one of its discs holds `Generic_4x4_underside`.
    """
    if name in labels:
        return name
    same = [n for n in labels if n.casefold() == name.casefold()]
    return same[0] if len(same) == 1 else ""


#: `{key of _DICTIONARY_CACHE: _Search}`: what the search for it saw.
_DICTIONARY_SEEN = {}
#: Seconds a search is trusted before a missing texture makes it look again.
#: One page asks several times, and looking walks the game's folders.
LOOK_AGAIN = 3.0


def _seen(paths):
    out = []
    for path in paths:
        try:
            now = os.stat(path)
        except OSError:
            continue
        out.append((path, now.st_size, now.st_mtime_ns))
    return tuple(out)


def _forget_changed(base_path):
    """Drop the catalogs that answer for `base_path` when the files they were
    made from are not those that are there now. True when one was dropped.

    Asked only when a texture is missing. The page names the file it needs, a
    person puts it there and opens the car again, and the catalog made before
    it came said *missing* until the program was closed.
    """
    dropped = False
    for key, look in list(_DICTIONARY_SEEN.items()):
        if key not in _DICTIONARY_CACHE:
            del _DICTIONARY_SEEN[key]
            continue
        if not look.answers(base_path) or not look.changed():
            continue
        del _DICTIONARY_CACHE[key], _DICTIONARY_SEEN[key]
        dropped = True
    return dropped


class _Search(object):
    """One catalog's search: where it looked, and what was there."""

    def __init__(self, find, answers):
        self._find, self.answers = find, answers
        self._saw, self._at = _seen(find()), time.monotonic()

    def changed(self):
        """Whether other files are there now, asked no oftener than useful."""
        if time.monotonic() - self._at < LOOK_AGAIN:
            return False
        self._at = time.monotonic()
        return _seen(self._find()) != self._saw


def _nearby_dictionaries(base_path, depth=5):
    """What the folders the engine shares textures from hold, near this file.

    It is also the whole answer for a folder with no boot file to call it a
    game by. Somebody who copied only `PVEH` and `DATA` out of a disc, or
    renamed the folder above them, still has the files; they are where the
    engine expects them relative to one of the model's own folders.
    """
    from ..core import title as title_mod
    root = os.path.normcase(title_mod.build_root_near(base_path) or "")
    folder = os.path.dirname(os.path.abspath(base_path))
    key = "near " + os.path.normcase(folder)
    if key not in _DICTIONARY_CACHE:
        def find():
            found, above = [], folder
            for _ in range(depth):
                for shared in _shared_folders(base_path):
                    here = os.path.join(above, *shared.split("/")) \
                        if shared else above
                    found += [path for name, path
                              in openable.directory_files(here)
                              if _holds_textures(name, shared)
                              and path not in found]
                parent = os.path.dirname(above)
                if parent == above or os.path.normcase(above) == root:
                    break
                above = parent
            return found

        look = _Search(find, lambda path: os.path.normcase(os.path.dirname(
            os.path.abspath(str(path)))) == os.path.normcase(folder))
        catalogue = {}
        for path in find():
            for label in _dictionary_names(path):
                if label:
                    catalogue.setdefault(label, []).append(path)
        _DICTIONARY_CACHE[key], _DICTIONARY_SEEN[key] = catalogue, look
    return _catalogue_for(key, base_path)


def _holds_textures(name, shared):
    ext = os.path.splitext(name)[1].lower()
    return ext in (".dic", ".txd") or (ext == ".png"
                                       and shared in PICTURE_FOLDERS)


def _member_dictionaries(base_path):
    """Catalog local/ancestor DATA dictionaries without walking a disc.

    A disc member is not a host directory. Each candidate directory is read
    through openable's bounded ISO directory contract; only declared native
    texture names are matched, so this does not invent material aliases.
    """
    import posixpath
    from ..core import locator
    try:
        loc=locator.parse(str(base_path))
        if len(loc.segments)!=1 or loc.last.resolver!=locator.DISC:return {}
        folder=posixpath.dirname(loc.last.key.replace("\\","/"))
        if len(folder.split('/'))>16:return {}
        # The image's size and time are part of it: another disc under the
        # same name is another answer.
        cache_key="%s %s"%(loc.parent.child(locator.DISC,folder),_seen([loc.host]))
        if cache_key in _DICTIONARY_CACHE:return _member_catalogue_for(cache_key,base_path)
        candidates=[]
        while True:
            for shared in _shared_folders(base_path):
                directory=posixpath.join(folder,shared) if shared else folder
                address=str(loc.parent.child(locator.DISC,directory or '/'))
                if (address,shared) not in candidates:candidates.append((address,shared))
            parent=posixpath.dirname(folder)
            if parent==folder or not folder:break
            folder=parent
        found={}
        for directory,shared in candidates:
            for name,path in openable.directory_files(directory):
                if not _holds_textures(name,shared):continue
                for texture in _dictionary_names(path):
                    if texture:found.setdefault(texture,[]).append(path)
        _DICTIONARY_CACHE[cache_key]=found
        return _member_catalogue_for(cache_key,base_path)
    except (OSError,ValueError):
        return {}

def _member_catalogue_for(cache_key,base_path):
    """Rank cached holders per member, just as host same-stem dictionaries."""
    import posixpath
    from ..core import locator
    key=locator.parse(str(base_path)).last.key.replace('\\','/')
    here=posixpath.dirname(key).casefold()
    stem=posixpath.splitext(posixpath.basename(key))[0].casefold()
    def rank(path):
        member=locator.parse(path).last.key.replace('\\','/')
        folder=posixpath.dirname(member).casefold()
        own=posixpath.splitext(posixpath.basename(member))[0].casefold()==stem
        return (not own,folder!=here,-len(posixpath.commonprefix((folder,here))),path.casefold())
    return {name:min(paths,key=rank) for name,paths in (_DICTIONARY_CACHE.get(cache_key) or {}).items() if paths}

def _picture_name(path):
    """The texture a loose picture is: its file name, in the lower case every
    Generation 0 material asks for it in."""
    return os.path.splitext(path.replace("\\", "/").rsplit("/", 1)[-1])[0].lower()


def _dictionary_names(path):
    """Just the names in one dictionary. **No pixels.**

    `_tracks` decodes every raster, which is right when the caller wants
    images and ruinous when it wants a catalog: cataloging one Burnout 1
    Xbox build's 46 dictionaries through it decoded all 2,342 rasters and took
    **15.8 seconds**, for an answer that is a list of strings. `texture_names`
    exists precisely because a name needs no pixels on either platform, and
    reading it here is the difference between an Explorer that opens a model
    instantly and one that stalls the first time.
    """
    from ..codecs import base as codec_base
    if path.lower().endswith(".png"):
        return (_picture_name(path),)
    got = openable.read(path)
    if got.problem or not got.blob:
        return ()
    codec = codec_base.identify(path=path, blob=got.blob)
    if codec is None or not hasattr(codec, "parse"):
        return ()
    try:
        model = codec.parse(got.blob, codec_base.Context(source=path))
    except Exception:                                           # noqa: BLE001
        return ()
    names = getattr(model, "texture_names", None)
    if names is None:
        return ()
    try:
        return tuple(names())
    except Exception:                                           # noqa: BLE001
        return ()


def _catalogue_for(root, base_path):
    """The cached catalog, with each name resolved to its *nearest* holder."""
    catalogue = _DICTIONARY_CACHE.get(root) or {}
    here = os.path.dirname(os.path.abspath(base_path))
    stem = os.path.splitext(os.path.basename(base_path))[0].lower()

    def rank(path):
        folder = os.path.dirname(path)
        # A same-stem dictionary is the model's own and outranks everything;
        # then the closest folder; then a stable alphabetical tiebreak.
        own = 0 if os.path.splitext(os.path.basename(path))[0].lower() == stem \
            else 1
        return (own, 0 if folder == here else 1,
                -len(os.path.commonprefix([folder, here])), path.lower())

    return {name: sorted(paths, key=rank)[0]
            for name, paths in catalogue.items() if paths}


def _world_images_beside(base_path, names):
    """`{name: ImageTrack}` out of the world a `.sr2` or `.si2` belongs to.

    Those files name the textures their geometry draws with and hold none; the
    `.psw` they were compiled into streams them.
    """
    folder, _sep, name = str(base_path).replace("\\", "/").rpartition("/")
    stem, ext = os.path.splitext(name)
    if ext.lower() not in (".sr2", ".si2"):
        return {}
    world = _sibling(folder, stem + ".psw")
    return {t.label: t for t in (_tracks(world) if world else ())
            if t.label in names}


def dictionary_images(base_path, names, limit=512):
    """`{name: ImageTrack}` for as many of `names` as the build's `.dic` hold.

    One pass per dictionary rather than one per texture, for the reason
    `texture_images` gives: a model naming thirty textures from one file must
    not open it thirty times.
    """
    wanted = set(n for n in (names or ()) if n)
    if not wanted:
        return {}
    out = _world_images_beside(base_path, wanted)
    wanted.difference_update(out)
    if not wanted:
        return out
    catalogue = texture_holders(base_path, wanted)
    by_holder = {}
    for name in wanted:
        holder = catalogue.get(name)
        if holder:
            by_holder.setdefault(holder, set()).add(name)
    for holder, here in sorted(by_holder.items()):
        held = {}
        for track in _tracks(holder):
            held.setdefault(_picture_name(holder)
                            if holder.lower().endswith(".png")
                            else getattr(track, "label", ""), track)
        for name in sorted(here):
            label = label_in(held, name)
            if label:
                out[name] = held[label]
                if holder.lower().endswith(".png"):
                    out[name].label = name       # the file holds no name
                if len(out) >= limit:
                    return out
    return out


# ---------------------------------------------------------------------------
# The streamed-world material join.
# ---------------------------------------------------------------------------

def world_material_names(path, world):
    """Positional material names for a `.psw`, read from its sibling `.pss`.

    **This is the join that was missing from the export path, and its absence
    is why a fully decoded track exported with no textured materials.**

    Every piece was already working. `psw.mesh_materials()` assigns 2,226 of
    APTL's 2,244 meshes a material slot; the `.pss` holds 149 `PSSMaterial`
    records of which 147 name an `RwTexture`; all 160 rasters decode. What
    nothing did was put the two halves together *for the scene*:
    `PswCodec.previews()` calls `scene(world)` with no `materials` argument, and
    `scene()` deliberately refuses to invent a name from a slot number — so
    every mesh went out with an empty material list, and the exporter had
    nothing to bind a texture to.

    The join lives here rather than in `codecs/psw.py` because it crosses a
    file boundary: a codec that opened its sibling would be reading storage
    from Layer 2, and the two world codecs are deliberately kept ignorant of
    each other. `relations_asset` already performs this same join to *state*
    the relation; this returns the positional list a scene needs.

    Returns None when there is no sibling, it will not parse, or the model is
    not a streamed world — never a partial list, because a short list would
    silently mis-name every material after the gap.

    **The naming rule itself lives in `codecs.pss.material_names` and this
    calls it.** This function used to carry its own copy of the same
    `texture_by_pointer` loop, and the two then disagreed about what to call a
    material with a null `mpTexture`: fixing one would have left `.pss`
    resident objects — and `static_world_declared_alpha`, which reads the
    codec's list — still naming it `""`. The copies were compared over all 30
    Burnout 2 NTSC-U retail worlds and agreed 30/30 before this delegation
    replaced one with the other, so no name moved with the merge. What crosses
    a file boundary here is *finding the sibling*, which is this layer's job;
    what a material is called is the codec's.
    """
    names, _properties = _world_material_join(path, world)
    return names


def _world_material_join(path, world):
    """`(names, properties)` from a `.psw`'s sibling `.pss`, or `(None, None)`.

    `properties` is each `PSSMaterial.mxProperties`, positional like the
    names. It is what selects a Burnout 2 Xbox world mesh's vertex element
    (`model.xboxmesh.WORLD_PIPELINES`, 2026-10-11), so the one parse serves
    both halves of the join.
    """
    names, properties, _alpha = _world_material_details(path, world)
    return names, properties


#: The static world parsed last: `((path, size, hash), codec, model)`. One
#: opened track asks for its materials, its objects, and its pictures, and each
#: is a separate call here. The model is only read, and a changed file is a
#: changed key.
_LAST_STATIC = [None, None, None]


def _parsed_static(static, blob):
    """`(codec, model)` of a `.pss`. Raises what the codec raises."""
    from ..codecs import base as codec_base
    key = (static, len(blob), hash(blob))
    if _LAST_STATIC[0] != key:
        codec = codec_base.get_codec("pss")
        model = codec.parse(blob, codec_base.Context(source=static))
        _LAST_STATIC[:] = key, codec, model
    return _LAST_STATIC[1], _LAST_STATIC[2]


def static_world_images(path, world=None):
    """The decoded pictures of a streamed world's sibling `.pss`, or `[]`.

    For a world whose sibling is not beside it. The retail Xbox discs keep the
    two halves in different folders, where the relationship index, which reads
    one folder, finds no holder for any of the world's textures.
    """
    static = _static_world_for(path, os.path.splitext(os.path.basename(path))[0])
    got = openable.read(static) if static is not None else None
    if got is None or got.problem or not got.blob:
        return []
    from . import trackcompanion
    try:
        codec, model = _parsed_static(static, got.blob)
        if not trackcompanion.belongs(world, static, model):
            return []
        return [t for t in codec.images(model) if t.viewable]
    except Exception:                                       # noqa: BLE001
        return []


def _world_material_bundle(path, world):
    """The same single static parse, retaining its declared material alpha."""
    from ..codecs.psw import require_world_operation
    require_world_operation(world, 'material-join')
    if not callable(getattr(world, "mesh_materials", None)):
        return None, None, {}, {}
    stem = os.path.splitext(os.path.basename(path))[0]
    static = _static_world_for(path, stem)
    if static is None:
        return None, None, {}, {}
    got = openable.read(static)
    if got.problem or not got.blob:
        return None, None, {}, {}
    from . import trackcompanion
    try:
        codec, model = _parsed_static(static, got.blob)
        if not trackcompanion.belongs(world, static, model):
            return None, None, {}, {}
        names = codec.material_names(model)
        properties = [m.properties for m in getattr(model, "materials", ())]
    except Exception:                                       # noqa: BLE001
        return None, None, {}, {}
    from ..model.drawstate import from_pss
    states = {m.index: from_pss(m, static) for m in getattr(model, "materials", ())}
    return names or None, properties or None, static_world_declared_alpha(model, codec), states


def _world_material_details(path, world):
    """Compatibility summary; per-draw state is in the shared bundle."""
    return _world_material_bundle(path, world)[:3]


#: BLEND beats MASK beats OPAQUE when one texture name is claimed by several
#: materials that disagree. Same rule and the same reason as the Generation 2/3
#: `claim()` above: drawing a surface the engine draws matters more than the
#: mode being exact, and the failure this exists to prevent is a surface
#: vanishing.
_ALPHA_RANK = {"OPAQUE": 0, "MASK": 1, "BLEND": 2}


def static_world_declared_alpha(static, codec):
    """`{texture name: (alphaMode, alphaCutoff)}` from a `.pss`'s own registers.

    **Generation 1 on PS2 declares its render state and the exporter inferred
    it from the picture.** `PSSMaterial` opens with `mlAlpha1` (+0) and
    `mlTest1` (+8) — the GS `ALPHA_1` and `TEST_1` registers, by Criterion's
    own names in the Aug 5 DWARF — and `codecs.pss.Material.blend()`/`test()`
    have split them since the class was written. Nothing consumed either, so
    `model.gltf.alpha_mode` guessed from each raster's alpha histogram, and its
    docstring recorded the guess as unavoidable: *"Generation 0 and 1 worlds
    ... none of which serialise a render state beside the raster."* **That
    sentence was corrected in place on 2026-09-03** and is kept there as
    superseded wording, with the populations this function does and does not
    speak for.

    **The platform is half of the claim.** The same 15 tracks carry 2,225
    GameCube (`GB4E`) and 2,224 Xbox (`AC-025`) materials (1,991 before
    2026-11-12; `tests.test_gsstate` has the note). Off PS2 the +0/+8 pair is
    not a GS register. GameCube states the same thing in `mxProperties` and a
    constant alpha, and so does Xbox; `Material.transparency()` reads both
    since 2026-12-23 (`codecs.gcstatic`, `model.xboxmaterial`), so all 2,225
    and all 2,224 declare. The histogram disagrees on 641 and 864 of them.

    Measured over the 15 Burnout 2 retail NTSC-U **PS2** forward tracks, 2,228
    materials: the histogram disagrees with the declaration on **922 --
    41.38%**, against the 39.25% the same comparison gave on Generation 2/3.
    The largest single class is **338 materials the file declares OPAQUE and
    the histogram calls BLEND**, and `APT_Rib_Cnc_Wall` — the ribbed concrete
    wall along APTL's approach road, bound by 21 streamed meshes — is one of
    them. That is the see-through wall: `mlAlpha1 = 0x8000000064` is
    `(Cs - Cd) * FIX + Cd` with FIX at unity, which is exactly `Cs`.

    Keyed by **texture name** because that is what `Mesh.materials` carries and
    therefore what `model.gltf` binds by. A material whose texture does not
    resolve is skipped rather than claimed under a made-up label.

    A Burnout 1 `.pss` has no material table. Its renderer blends by the
    picture's alpha, so the picture answers (`codecs.b1blend.scenery_alpha`).
    """
    from ..codecs import b1blend
    if getattr(static, "scenery_is_clumps", False):
        return b1blend.scenery_alpha(codec.images(static))
    declared = {}
    names = codec.material_names(static)
    for material in getattr(static, "materials", None) or ():
        mode = material.transparency()
        if mode is None:                     # no rule states this one
            continue
        index = getattr(material, "index", None)
        if index is None or not 0 <= index < len(names):
            continue
        label = names[index]
        if not label:
            continue
        if label not in declared \
                or _ALPHA_RANK[mode] > _ALPHA_RANK[declared[label][0]]:
            declared[label] = (mode, material.alpha_cutoff())
    return declared


#: What Burnout 1 draws as RenderWare clumps (`codecs.b1blend.scenery_alpha`).
SHEET_ROLES = frozenset(("sky", "sky_s", "water", "chevron"))


def sheets(scene, world):
    """The pictures only the sky, the skyline, the water, or the chevrons of a
    Burnout 1 track wear, for its parsed `world` or static world; else none.

    The game blends them by their alpha and writes their depth
    (`CSky::RenderAfterWorld` turns the depth write on, 0x164184 in the
    prototype of 2001-09-12). No word of glTF says both. A viewer that calls
    the sea of `EU3` blended leaves its depth out: the floor grid of SRC's view
    showed through the water, and two sheets that overlap were brighter.
    """
    if not getattr(world, "scenery_is_clumps", False):
        return frozenset()
    alone, shared = set(), set()
    for at, (index, _transform, _label) in enumerate(scene.placements()):
        role = (scene.mesh_extras_for(at) or {}).get("srcsdk.object_role")
        (alone if role in SHEET_ROLES else shared).update(
            scene.meshes[index].materials or ())
    return frozenset(alone - shared)


def textured_world_scene(path, world, codec):
    """A streamed world's scene **with its material names**, or the bare one.

    The `.psw` half of a track and nothing else. It degrades to the unnamed
    scene rather than failing, because a track whose `.pss` is absent still has
    geometry worth showing — but it never invents a name, so a scene that
    comes back unnamed is telling the truth.

    **A track is two files and this is one of them.** The sky, the backdrops,
    the water, the chevrons, the instanced scenery and the props are in the
    sibling `.pss`; `track_world_scene` is the call that returns both, and it
    is the one an exporter or a viewer should make.
    """
    from ..codecs.psw import require_world_operation
    require_world_operation(world, 'material-join')
    names, properties, declared, states = _world_material_bundle(path, world)
    # The materials' mxProperties also bind each Xbox indexed mesh's vertex
    # element; without them its buffer says which one fits, or it is refused.
    if properties is None and getattr(world, "indexed_records", False):
        from ..codecs import pswxbox
        pswxbox.bind_by_extent(world)
    if not names:
        scene = codec.scene(world, material_properties=properties, draw_states=states)
    else:
        scene = codec.scene(world, materials=names, material_properties=properties, draw_states=states)
    # A Burnout 1 GameCube world declares its own (`codecs.b1gcworld`).
    declared = dict(scene.material_alpha, **declared)
    for mesh in scene.meshes:
        for name in mesh.materials:
            if name not in declared and _picture_of(name) in declared:
                declared[name] = declared[_picture_of(name)]
    scene.material_alpha = declared
    return scene


# ---------------------------------------------------------------------------
# The resident half: what a `.pss` draws.
# ---------------------------------------------------------------------------

#: **Where a resident object's vertices already are, by the kind its own codec
#: gave it.** Three answers, and the file does not label which — so this was
#: measured, over every `.pss` in the Burnout 1 September 2001 PS2 build and
#: the Burnout 2 NTSC-U PS2 retail disc, as the largest absolute vertex
#: coordinate any object of that kind reaches:
#:
#: | kind | files | smallest max\|v\| | largest max\|v\| |
#: |---|---:|---:|---:|
#: | `backdrop` | 30 | 2612.48 | 3713.45 |
#: | `backdrop_alpha` | 14 | 2753.41 | 3966.53 |
#: | `chevron` | 46 | 857.81 | 3234.46 |
#: | `water` | 15 | 1308.31 | 3605.73 |
#: | `sky_s` | 16 | 1295.30 | 3776.46 |
#: | `instance` | 30 | 18.90 | 43.84 |
#: | `lit_instance` | 18 | 1.29 | 34.51 |
#: | `prop` | 26 | 0.90 | 16.14 |
#: | **`sky`** | **46** | **0.50** | **1.00** |
#:
#: The separation is absolute and needs no threshold: world-space scenery
#: spans the track, a placed object spans the object, and **the sky is a unit
#: dome on all 46 files of both generations** — it is drawn around the camera
#: and the file states no world position for it at all.
RESIDENT_WORLD_SPACE = frozenset(("backdrop", "backdrop_alpha", "water",
                                  "chevron", "sky_s"))
RESIDENT_PLACED = frozenset(("instance", "lit_instance", "prop"))
RESIDENT_CAMERA_RELATIVE = frozenset(("sky",))

#: The roles a bundle carries and an importer must not draw as world geometry.
#: Read by `blender.scenebuild._hide_non_render` out of the manifest, so the
#: add-on never restates it.
RESIDENT_NON_RENDER_ROLES = tuple(sorted(RESIDENT_CAMERA_RELATIVE))

#: What a bundle calls a piece of far scenery that stands where the track
#: itself does (`set_far_copies_apart`), and how much of its area has to.
#: Over the 415 backdrops and 102 sky stream pieces of the 46 PlayStation 2
#: NTSC-U tracks of Burnout 1 and 2, no piece with less than this inside the
#: units' own boxes lies on the real surface by half [measured 2026-12-23].
FAR_COPY = "far_copy"
FAR_COPY_COLLECTION = "Far copies"
#: What stands beside the track in the place of a piece that lies over it.
LAID = "laid"
FAR_COPY_SHARE = 0.6

#: Every role a `.pss` contributes, for a caller counting what came
#: from which half of the track.
RESIDENT_ROLES = (RESIDENT_WORLD_SPACE | RESIDENT_PLACED
                  | RESIDENT_CAMERA_RELATIVE)

#: One resident role's place in an authoring hierarchy.
#:
#: * `container` — the master group it belongs under. Only two exist and the
#:   distinction is what the object *is to a modder*: `Geometry` is the track
#:   -- the things you drive on, past and into — and `Environment` is what
#:   surrounds it.
#: * `collection` — what its own collection is called inside that container.
#: * `space` — which coordinate space the placement is in. Measured, not
#:   asserted; the three values are the three `RESIDENT_*` sets above.
ResidentLayout = collections.namedtuple(
    "ResidentLayout", "role container collection space")

#: **Where each `.pss` array goes, and the whole of that decision.** Every row
#: names one of Criterion's own arrays — `mpInstanced`, `mpLitInstanced`,
#: `mpProps`, `mpaChevrons`, `mpaBackdrops`, `mpaWater`, the sky clumps — so
#: no category here is invented; what is chosen is which of two containers each
#: belongs in, and that is a presentation decision stated once.
#:
#: **A chevron is `Geometry`, not `Environment`.** It is a road-surface marking
#: whose vertices are on the track; grouping it with the horizon because both
#: happen to be world-space would file track furniture under scenery.
#:
#: **`sky` and `sky_s` share a collection and not a space.** Generation 0's
#: second sky clump is real world-space scenery; Generation 1's `sky` is a unit
#: dome the engine draws around the camera. Both are the sky to a modder, and
#: only the second is outside the authoring frame — which is why `space` is a
#: separate field rather than something a reader infers from the collection.
#:
#: Ordered, so the outliner reads the same way on every track.
RESIDENT_LAYOUT = (
    ResidentLayout("instance", "Geometry", "Instances", "placed"),
    ResidentLayout("lit_instance", "Geometry", "Instances", "placed"),
    ResidentLayout("prop", "Geometry", "Props", "placed"),
    ResidentLayout("chevron", "Geometry", "Chevrons", "world-space"),
    ResidentLayout("backdrop", "Environment", "Backdrops", "world-space"),
    ResidentLayout("backdrop_alpha", "Environment", "Backdrops", "world-space"),
    ResidentLayout("water", "Environment", "Water", "world-space"),
    ResidentLayout("sky_s", "Environment", "Sky", "world-space"),
    ResidentLayout("sky", "Environment", "Sky", "camera-relative"),
)


def resident_layout():
    """`RESIDENT_LAYOUT` as plain dicts, for a manifest.

    **Projected rather than restated on the Blender side.** The add-on is
    copied out of the checkout and cannot import `srcsdk`, so a second copy of
    this table would go stale the first time a `.pss` array changed container
    -- the same reason `model.bundle.label_for` and `non_render_roles` travel
    in the manifest instead of being spelled twice.

    Two rows more than the table: `FAR_COPY` and `LAID` are no `.pss` arrays
    but names a bundle gives to pieces of the backdrop ones, so they sit
    beside them.
    """
    rows = [{"role": r.role, "container": r.container,
             "collection": r.collection, "space": r.space}
            for r in RESIDENT_LAYOUT]
    after = max(i for i, r in enumerate(rows)
                if r["collection"] == "Backdrops") + 1
    rows[after:after] = [dict(rows[after - 1], role=LAID),
                         dict(rows[after - 1], role=FAR_COPY,
                              collection=FAR_COPY_COLLECTION)]
    return rows


def role_of(name):
    """`(role, index)` from a decoder's own `role[index] ...` label.

    The same convention `model.gltf._role` reads, and for the same reason: the
    prefix is the codec's own statement of what the object is, so parsing it
    consumes a decoded fact rather than inventing a classifier.
    """
    head, sep, rest = name.partition("[")
    if not sep:
        return name, None
    digits = rest.split("]", 1)[0]
    try:
        return head, int(digits)
    except ValueError:
        return head, None


def resident_world_scene(psw_path, world=None, static=None):
    """`(Scene, notes)` — the sibling `.pss`'s renderables, each where it goes.

    **This is the largest thing the Burnout 1/2 pipeline decoded and never
    exported.** `PssCodec.scene()` has yielded the sky, the backdrops, the
    water, the chevrons, the instanced scenery and the props for as long as it
    has existed; `tools.trackexport` parsed the same file, took its rasters and
    called `scene()` nowhere, so no Burnout 1 or Burnout 2 track has ever had a
    horizon in Blender.

    Three kinds of object come out of that scene and they are not
    interchangeable (`RESIDENT_WORLD_SPACE`):

    * **world space** — backdrops, water, chevrons, Burnout 1's second sky
      clump. Their vertices are already where the track is, so they are placed
      at the identity and nothing is invented.
    * **placed** — instances, lit instances and props are authored about their
      own origin and drawn once per transform. The transforms are real: an
      instance's are in the *streamed* world (`world.instance_placements`) and
      a prop's are in this file (`mpProps`). Where `world` is None, or the
      count that sizes the instance array is unavailable, they are **left
      out with a note** rather than stacked on the origin.
    * **camera relative** — the sky is a unit dome the engine draws around the
      camera. It is carried, at the identity, and named in
      `RESIDENT_NON_RENDER_ROLES` so an importer hides it: a two-unit dome
      dropped at the world origin three kilometers from the track is worse
      than no sky, and deleting it would lose decoded data.

    `notes` is `{subsystem: sentence}` for anything the caller should declare
    absent, in the shape `model.bundle.unavailable_entry` wants a reason in.

    `static` is the **path** to the sibling static world, for a caller that has
    already located it; the model is parsed here either way, because this is
    the layer allowed to open a second file and the codec is not.
    """
    from ..codecs.psw import require_world_operation
    require_world_operation(world, 'resident-join')
    from ..codecs import psw as psw_mod
    from ..model import mesh as mesh_mod, xboxmesh

    scene = mesh_mod.Scene(name="resident world")
    notes = collections.OrderedDict()
    stem = os.path.splitext(os.path.basename(psw_path))[0]
    if static is None:
        static = _static_world_for(psw_path, stem)
    if static is None:
        return scene, notes
    got = openable.read(static)
    if got.problem or not got.blob:
        return scene, notes
    try:
        codec, model = _parsed_static(static, got.blob)
        resident = codec.scene(model, source=static)
    except Exception as exc:                                # noqa: BLE001
        notes["resident world"] = (
            "%s holds this track's sky, backdrops, water and chevrons and did "
            "not read: %s" % (os.path.basename(static), str(exc)[:120]))
        return scene, notes
    from . import trackcompanion
    if world is not None and not trackcompanion.belongs(
            world, static, model):
        notes["resident world"] = (
            "%s belongs to another track, or to this one driven the other way, "
            "so none of it is shown here" % os.path.basename(static))
        return scene, notes

    scene.environment = static_world_environment(
        model, os.path.basename(static))
    scene.material_alpha = static_world_declared_alpha(model, codec)
    counts = getattr(model, "counts", None) or {}
    placements = collections.defaultdict(list)
    colours, intensities = {}, {}
    if world is not None and callable(getattr(world, "instance_placements",
                                              None)):
        # **An instance states its identity now, and this comment used to say
        # the opposite.** It read *"an instance states no identity of its own
        # … a moved one has nowhere to be written back to"*, and the `None`
        # below was what made `scenebuild` tag every placement read-only. That
        # was true until `pswwrite.apply_instance` existed: the record is a
        # 64-byte matrix at an offset the unit states, addressed by
        # `(kind, unit, slot, index)`, and `trackimport` routes it.
        #
        # `srcsdk.index` is the **bundle row**, not the slot — the same
        # mistake that once made all 91 of a track's props claim row 0,
        # because `sceneread` keys on it. The row is the position in
        # `world.instance_placements(counts)`, which is the identical
        # enumeration `trackexport._instance_rows` uses, so the two agree by
        # construction rather than by coincidence.
        for row, placement in enumerate(world.instance_placements(counts)):
            if placement.colour is not None:
                colours[row] = placement.colour
            elif placement.kind == "lit_instance":
                intensities["lit_instance", row] = struct.unpack_from(
                    world.endian + "f", world.blob,
                    placement.offset + 4 * psw_mod.LIT_INTENSITY_SLOT)[0]
            placements[(placement.kind, placement.slot)].append(
                (placement.transform,
                 {"srcsdk.group": "instance",
                  "srcsdk.index": row,
                  "srcsdk.instance_kind": placement.kind,
                  "srcsdk.instance_unit": placement.unit,
                  "srcsdk.instance_slot": placement.slot,
                  "srcsdk.instance_copy": placement.index}))
    # **A prop's identity is three numbers the record states about itself, and
    # its position in this list is not one of them.** `mnPropObjectID` and
    # `mnPropLTMArrayIndex` are in the 64 bytes — exact on 2,441 of 2,441 --
    # and the hull is which per-hull run the record was walked out of. They
    # travel as `extras`, which glTF keeps and Blender turns into object custom
    # properties, so `sceneread` can address the record a user moved without
    # counting objects. Ordering would have been an identity that changes the
    # moment a prop type places one more copy.
    for row, placement in enumerate(getattr(model, "prop_matrices", None)
                                    or ()):
        intensities["prop", row] = placement.intensity
        placements[("prop", placement.index)].append(
            (placement.transform,
             {"srcsdk.group": "prop",
              # **`srcsdk.index` is the BUNDLE ROW, not the prop type**, and
              # getting that wrong made every one of a track's 91 placements
              # claim row 0 — `sceneread._by_index` keys on `row["index"]`,
              # so 90 of them wrote into the first prop's record and an
              # unedited scene read back as 89 moved props. The type has its
              # own property below; the row is the position in
              # `prop_matrices`, which is the same enumeration
              # `trackexport._prop_rows` uses, so the two agree by
              # construction rather than by coincidence.
              "srcsdk.index": row,
              "srcsdk.prop_type": placement.index,
              "srcsdk.prop_hull": placement.hull,
              "srcsdk.prop_slot": placement.slot,
              # Carried so the viewport can state it and nobody can edit it.
              # `psswrite.PROP_REFUSALS` says why both are read-only.
              "srcsdk.collision_world_intensity": round(
                  float(placement.intensity), 6),
              "srcsdk.matrix_flags": "0x%08X" % placement.flags}))

    # **The role the codec attached travels with the mesh, and it did not**
    # (register row RC-V25). `PssCodec.scene()` tags every object it decodes
    # with `srcsdk.object_role` — `obj.kind` for Generation 1, the normalized
    # clump word for Generation 0 — and it rides on `mesh_extras`, which is
    # the *placement's* record of the mesh drawn there. This function does not
    # absorb that scene: it takes the meshes out of it and places them again,
    # under the track's own transforms, so every one of those tags was decoded,
    # written into the resident scene and dropped one call later. Measured on
    # the eight retail streamed worlds, 5,861 resident placements reached a
    # consumer unroled, and nothing could see it while every `.psw` placement
    # was unroled too (RC-V24 is why they are).
    #
    # **The role is minted nowhere here.** This reads what the `.pss` codec
    # attached and carries it; a mesh whose object had no tag still gets none,
    # which is the honest answer and is what `role_of(mesh.name)` — a *name* --
    # would have quietly replaced with a guess.
    mesh_roles = {}
    for at, (mesh_index, _transform, _label) in \
            enumerate(resident.placements()):
        tag = resident.mesh_extras_for(at)
        if tag:
            mesh_roles.setdefault(mesh_index, tag)

    unity = xboxmesh.COLOUR_UNITY if model.platform == "xbox" else 128.0
    unplaced = collections.Counter()
    for mesh_index, mesh in enumerate(resident.meshes):
        role, index = role_of(mesh.name)
        if role == "chevron" and model.chevron_picture:
            mesh.materials = [model.chevron_picture
                              if name.startswith(codec.UNTEXTURED)
                              else name for name in mesh.materials]
        tag = mesh_roles.get(mesh_index)
        if role in RESIDENT_PLACED:
            found = placements.get((role, index)) or ()
            if not found:
                unplaced[role] += 1
                continue
            slots = {}
            for k, (transform, extras) in enumerate(found):
                # A placed object has no vertex colors on any console. A plain
                # instance states one color for the whole copy; a lit one and
                # a prop take the scene's ambient and directional light, by
                # their own intensity. Copies lit alike share a mesh; only the
                # color list differs between the rest.
                row = extras["srcsdk.index"]
                light = (colours.get(row) if role == "instance" else
                         _scene_light(mesh, transform, scene.environment,
                                      intensities.get((role, row)), unity))
                if light not in slots:
                    slots[light] = scene.add_mesh(
                        mesh if light is None or mesh.colors
                        else mesh_mod.lit(mesh, light, unity))
                slot = slots[light]
                # **The label still counts and the identity does not.** `k` is
                # a name a human reads in the outliner; `extras` is what
                # `sceneread` matches on, and a prop carries its own three
                # numbers there. Renaming the object in Blender is an ordinary
                # thing to do and must not re-target the edit.
                scene.place(slot, transform, "%s.%d" % (mesh.name, k),
                            extras=extras, mesh_extras=tag)
            continue
        slot = scene.add_mesh(mesh)
        scene.place(slot, None, mesh.name, mesh_extras=tag)
    if world is not None:
        name_viewpoints(scene, world)
    if unplaced:
        # **The key names its subject, not the subsystem it belongs to.** This
        # said `resident placements`, which is also the name of a *count* --
        # so P2P1, whose `.pss` declares one instance object the track never
        # places, produced a bundle declaring "resident placements:
        # unavailable" beside a contents table reading "resident placements
        # 1,490". The note's own text was precise throughout; only its title
        # claimed the whole subsystem. Found by sweeping 150 corpus tracks and
        # comparing every absence against every count, on the one track in the
        # corpus that has an unplaced object.
        notes["unplaced resident objects"] = (
            "%s declares %s that the track places zero times, so they are not "
            "drawn. This is the author's decision, not a gap in the reader: a "
            "prop's placements are PSSInstanceInfo.mnNumLTMs, and where that "
            "count is zero the 64 bytes at mpLTM are **all zeros** -- basis "
            "magnitudes 0.000, position (0,0,0) -- while every non-zero count "
            "gives a perfect orthonormal basis at a real track position. "
            "mpPropsBackup, the engine's restore copy, agrees exactly. The "
            "geometry is decoded and carried; what the track states is that "
            "nothing places it." % (
                os.path.basename(static),
                ", ".join("%d %s object%s" % (n, role,
                                              "" if n == 1 else "s")
                          for role, n in sorted(unplaced.items()))))
    return scene, notes


def name_viewpoints(scene, world):
    """Tag every piece of far scenery with the units the game shows it from.

    `srcsdk.seen_from` is a list of unit indices, on the mesh's own extras so
    it reaches a Blender object too. A piece no unit names is never drawn by
    the game and gets an empty list: `CSky::RenderBeforeWorld` (0x164340 in the
    Burnout 1 prototype of 2001-09-12), `CStreamedWorld::RenderWorld` (0x245100
    in the Burnout 2 one of 2002-08-05), and `CB4StreamedTrack::
    RenderBeforeVehicles` (`model.gen2scenery`) reach a piece through the
    current unit's list alone, and only the front end's room is drawn whole.

    **A list that is empty in every unit says nothing.** It was never filled in
    (Burnout 1's GameCube `eu4.p1w`, whose `eu4.psw` names three pieces, and
    Revenge's `EU/K2_V2` on Xbox 360), and a track must not lose its whole
    skyline by it, so its pieces are left untagged.
    """
    ask = getattr(world, "backdrops_of", None)
    if ask is None:
        return
    seen = collections.defaultdict(list)
    roles = set()
    for unit in world.places():
        for role, pieces in ask(unit).items():
            roles.add(role)
            for piece in dict.fromkeys(pieces):
                seen[role, piece].append(unit.index)
    if not seen:
        return
    for tag in scene.instance_mesh_extras or ():
        if tag and "srcsdk.backdrop" in tag and tag["srcsdk.object_role"] in roles:
            tag["srcsdk.seen_from"] = list(
                seen[tag["srcsdk.object_role"], tag["srcsdk.backdrop"]])


def set_far_copies_apart(scene, world):
    """Rename the far scenery that repeats the track; returns how many.

    For a still scene. The game draws each piece only from the units that name
    it, which a viewer with an eye can do and a Blender collection cannot, so
    there the pieces that mostly fill the space of units that do not show them
    get a layer of their own that starts hidden: one covers a road otherwise.
    So do the pieces no unit names, which the game draws from nowhere. A piece
    that lies over the track in part goes there too, and what is left of it
    beside the track stands in for it (`stillscene.laid_under`), so the piece
    itself stays as the file has it.
    """
    from . import stillscene
    from ..model import mesh as mesh_mod
    places = [(unit.index, unit.hull() if callable(unit.hull)
               else unit.prism()) for unit in world.places()]
    changed, ground = 0, None
    for at, (index, transform, label) in enumerate(list(scene.placements())):
        tag = scene.mesh_extras_for(at) or {}
        role, seen = tag.get("srcsdk.object_role"), tag.get("srcsdk.seen_from")
        if role == "reflection" or seen is None \
                and role not in stillscene.LAID_ROLES:
            continue
        others = [hull for unit, hull in places if seen is not None
                  and hull is not None and unit not in seen]
        mesh = scene.meshes[index]
        area = covered = 0.0
        for t in mesh.triangles:
            a, b, c = (mesh.vertices[i] for i in (t.a, t.b, t.c))
            u = [b[i] - a[i] for i in range(3)]
            v = [c[i] - a[i] for i in range(3)]
            size = math.hypot(u[1] * v[2] - u[2] * v[1],
                              u[2] * v[0] - u[0] * v[2],
                              u[0] * v[1] - u[1] * v[0])
            middle = tuple((a[i] + b[i] + c[i]) / 3.0 for i in range(3))
            area += size
            if any(hull.contains(middle) for hull in others):
                covered += size
        if seen == [] or area and covered >= FAR_COPY_SHARE * area:
            name = FAR_COPY + label[label.index("["):] if "[" in label else FAR_COPY
            mesh.name = name
            scene.instances[at] = (index, scene.instances[at][1], name)
            changed += 1
        elif role in stillscene.LAID_ROLES \
                and transform in (None, mesh_mod.IDENTITY):
            if ground is None:
                ground = stillscene.track_ground(scene)
            laid = stillscene.laid_under(mesh, ground, others)
            if laid is not None:
                laid.name = LAID + label[label.index("["):] \
                    if "[" in label else LAID
                scene.place(scene.add_mesh(laid), None, laid.name,
                            mesh_extras={k: tag[k] for k in (
                                "srcsdk.object_role", "srcsdk.seen_from")
                                if k in tag})
                tag["srcsdk.stood_in"] = True
                changed += 1
    return changed


def _scene_light(mesh, transform, environment, intensity, unity):
    """One color per vertex for a copy the scene's own light falls on, or None
    where the file states no such light or the object has no normals."""
    from ..model import b2lighting
    if intensity is None or not environment:
        return None
    lit = b2lighting.lit_colours(mesh, transform, environment, intensity,
                                 state=DEFAULT_WEATHER_STATE, unity=unity)
    return None if lit is None else tuple(lit)


#: Which of the three `PSSSceneInformation` rows is which. The enumerator is
#: `ePSS_WEATHER_OFF / _ON_MIN / _ON_MAX`, so these are **lighting states**, not
#: precipitation — no field in either generation's track formats declares rain
#: or snow, and naming them after weather is Criterion's own choice, not a
#: statement that the track has any.
WEATHER_STATES = ("off", "min", "max")

#: The state a viewer should light the scene by when it has to pick one.
#: `ePSS_WEATHER_OFF` is the default condition; the engine chooses between the
#: three at run time and the file states no preference, so this is a *stated*
#: choice by the exporter rather than a fact about the track, and it travels
#: with the value in `fog_from`.
DEFAULT_WEATHER_STATE = 0


def static_world_environment(model, source=""):
    """A Generation 0 or 1 `.pss`'s atmosphere, as one dict for both.

    **Ninth instance of a fact the SDK holds with no reporting path, and by
    visible area the largest on these two titles.** `codecs.pss` has read
    Burnout 1's eleven-field `atmosphere` and Burnout 2's three
    `PSSSceneInformation` rows for as long as it has parsed those files, and no
    exporter, viewer or bundle has ever asked for either — so every Burnout 1
    and Burnout 2 track reached Blender with clear air, whatever its fog says.

    The **shared** keys are the ones whose meaning is genuinely the same across
    the two generations — `fog_colour`, `fog_start`, `fog_end` — and they are
    marked with `fog_from`, naming which record they were taken out of, because
    a Generation 1 track states three of them and choosing one is the reader's
    decision rather than the file's. Everything else keeps **its own
    generation's structure and Criterion's own field names**: an eleven-field
    `atmosphere` and a three-row `states` list are not two spellings of one
    thing, and flattening them into a shared shape would have to invent a
    correspondence no measurement supports.

    Returns None when the model carries no atmosphere at all.
    """
    out = collections.OrderedDict()
    if source:
        out["source"] = source
    # The file's own statement of which document this is, not a guess from
    # which member came back populated.
    out["generation"] = getattr(model, "generation", None)
    atmosphere = getattr(model, "atmosphere", None) or None
    weather = getattr(model, "weather", None) or None
    if atmosphere:
        out["atmosphere"] = collections.OrderedDict(atmosphere)
        out["fog_colour"] = list(atmosphere.get("fog_colour") or ())
        out["fog_start"] = atmosphere.get("fog_start")
        out["fog_end"] = atmosphere.get("fog_end")
        out["fog_from"] = "PSSHeaderTag"
    elif weather:
        out["states"] = [
            dict([("name", WEATHER_STATES[i] if i < len(WEATHER_STATES)
                   else "state%d" % i)]
                 + [(k, list(v) if isinstance(v, tuple) else v)
                    for k, v in sorted(row.items())])
            for i, row in enumerate(weather)]
        chosen = weather[DEFAULT_WEATHER_STATE]
        # The state's fog color is its bytes +48 to +51, red first: the Xbox
        # code sends them to the fog color render state (0x0008E614). Until
        # 2026-12-23 this said the record holds none.
        out["fog_colour"] = list(chosen.get("fog_colour") or ())
        out["fog_start"] = chosen.get("fog_start")
        out["fog_end"] = chosen.get("fog_end")
        out["fog_from"] = "PSSSceneInformation[%d] (%s)" % (
            DEFAULT_WEATHER_STATE, WEATHER_STATES[DEFAULT_WEATHER_STATE])
        light = getattr(model, "light", None) or None
        if light:
            out["light_direction"] = list(light.get("light_direction") or ())
            out["sun_properties"] = light.get("sun_properties")
            out["sun_radius"] = light.get("sun_radius")
    else:
        return None
    return out


#: **Which `.sgd` blocks a `.sid` names, in the order it names them.**
#:
#: `codecs/sid.py` established that the two files are index-parallel and that
#: `.sid` names a *subset* — its total is less than the sum of the twelve
#: block counts on 159 of 159 files — and stopped there, because joining a
#: slot to a record crosses two formats and is the knowledge layer's job. This
#: is that join, and the file states it exactly:
#:
#:     EU21.SID   6,956 slots
#:     EU21.SGD   splines 77 + nodes 6,790 + triggers 51
#:                + hotspots 10 + traffic lights 28  =  6,956
#:
#: The slot run is those five blocks concatenated in this order, and the
#: exporter's own naming convention corroborates the boundaries: the 6,790
#: slots that follow the splines all begin `Node `, the ten before the last
#: run all begin `Hotspot `, and the last 28 all begin `TrafficLight `.
#:
#: **Block 7 is in the run too, and its names are what it is.** A `<track>RPC`
#: pair is the other shape this join takes — there the trigger, hotspot and
#: traffic-light counts are all zero and block 7 is not:
#:
#:     EU3RPC.SID   491 slots
#:     EU3RPC.SGD   splines 1 + nodes 452 + block 7 38  =  491
#:
#: and the 38 names Criterion's exporter wrote there are
#: `ReplayCamera0EU3/30`, `ReplayCamera1E3R/36`, … `ReplayCamera37E3R/23`.
#: **That is a fourth independent witness that block 7 is the replay camera
#: table**, after the unit-length vector at +12 (4,738 of 4,738), the position
#: at +0 inside the node box (4,733 of 4,738) and the `RPC` filename — and it
#: is a *name*, not a field, so it types nothing and T333 is untouched. The
#: trailing `/NNN` rises monotonically inside that file's own node range,
#: which is worth recording and is not decoded here.
#:
#: Traffic generators (block 3) and blocks 5 and 8–11 are **not** named. So a
#: `.sid` gives a designer's own word for a spline, a node, a trigger, a
#: hotspot, a traffic light and a replay camera, and for nothing else.
SID_BLOCK_ORDER = ("splines", "node_positions", "triggers", "hotspots",
                   "traffic_lights", "block_7")

#: Which header count sizes each of those blocks, in the same order. Kept
#: beside the names rather than looked up per call, because the pairing *is*
#: the claim.
SID_COUNT_INDEX = (0, 1, 2, 4, 6, 7)

#: The blocks whose position in the run the corpus can separate. Block 7 and
#: blocks 2/4/6 **never co-occur in a file that ships a `.sid`** — a gameplay
#: layer has no camera records and a camera reel has no triggers — so where
#: block 7 sits relative to them is unmeasured, and `legacy_names` refuses
#: rather than choosing. See there.
SID_UNORDERED = ((2, 4, 6), (7,))

#: The exporter's own class word for a block, where it has one. Used as a
#: corroboration: the count identity fixes the *set* of blocks, and this fixes
#: where the largest of them sits. `triggers` deliberately has no entry --
#: 23 of `EU21.SID`'s 51 trigger names begin `Trigger`, the rest are
#: checkpoints and things a designer typed, which is the measurement worth
#: keeping rather than a rule to test against.
SID_CLASS_WORD = {"node_positions": "Node "}

#: How much of a checked segment must carry its class word. Not 100%: a
#: designer renaming one node must not cost a track every name it has.
SID_CLASS_AGREEMENT = 0.9


def legacy_names(game, symbols):
    """`{block key: [name]}` joining a `.sid`'s slots to a `.sgd`'s records.

    **Refuses rather than guesses.** The slot run carries no count and no
    delimiter, so the only thing that says where one block's names stop is the
    sibling `.sgd`'s own header counts — and if their total does not equal the
    number of slots exactly, this file pair is not the one the join was
    measured on and nothing is returned. A near miss would silently shift every
    name after the gap onto the wrong record, which is worse than no names at
    all: a mislabeled trigger reads exactly like a labeled one.

    It also refuses a file whose block set the corpus cannot order. The count
    identity fixes *which* blocks are named and not the sequence they are
    named in; two groups never appear together in any `.sid`-bearing file held
    here (`SID_UNORDERED`), so a file that did carry both would be the first
    of its kind and this would be guessing at it.

    Returns `{}` for a `.sgd` with no `.sid`, for a count mismatch, for an
    unorderable block set, and for a run whose class words do not land where
    the order puts them.
    """
    if game is None or symbols is None:
        return {}
    slots = list(getattr(symbols, "slots", ()) or ())
    counts = [game.count(i) for i in SID_COUNT_INDEX]
    if not slots or sum(counts) != len(slots):
        return {}
    if all(any(game.count(i) for i in group) for group in SID_UNORDERED):
        return {}
    out = {}
    at = 0
    for key, count in zip(SID_BLOCK_ORDER, counts):
        segment = [s.name for s in slots[at:at + count]]
        word = SID_CLASS_WORD.get(key)
        if word and segment:
            agree = sum(1 for n in segment if n.startswith(word))
            if agree < SID_CLASS_AGREEMENT * len(segment):
                return {}
        out[key] = segment
        at += count
    return out


def track_world_scene(path, world, codec):
    """`(Scene, notes)` — the whole track, streamed half and resident half.

    **The one call an exporter, a viewer or the Blender bundle should make.**
    A Burnout 1 or Burnout 2 track is two files: the `.psw` is the road and the
    buildings you drive past, and the `.pss` is everything behind them. Asking
    only the first is what left every track in this pipeline with no horizon.

    The resident half is merged rather than returned beside it, because a
    consumer that had to know there were two scenes would be the place the two
    could disagree — and `model.mesh.Scene` already expresses exactly this:
    one mesh, many placements.
    """
    from ..codecs.psw import require_world_operation
    require_world_operation(world, 'full-track-join')
    scene = textured_world_scene(path, world, codec)
    resident, notes = resident_world_scene(path, world)
    if resident.meshes:
        scene.absorb(resident)
        # A picture the streamed world draws too keeps what the world states.
        scene.material_alpha = dict(resident.material_alpha,
                                    **scene.material_alpha)
    if scene.environment is None:
        scene.environment = resident.environment
    return scene, notes


#: What `track_world_scene` brought back, counted. `arrived` is the decision a
#: shell makes on it; the three counts are what its developer log then says.
#: `streamed` is the streamed half — every mesh that is not resident — so a
#: caller never has to subtract one count from another to describe the join.
WorldJoin = collections.namedtuple(
    "WorldJoin", "arrived with_material resident streamed")


def world_join_arrived(scene):
    """Did the world join bring anything back? `WorldJoin`.

    **The test is "did anything arrive", not "were materials named".** It was
    the second, written when `track_world_scene` only ever added names; the
    resident half arrives with no material of its own — a `GsPS2RenderObject`
    names neither a texture nor a slot — so a world whose own materials did
    not resolve would have had its sky and its backdrops discarded by a
    condition about something else.

    **It lives here, beside `track_world_scene`, because two shells make it.**
    It was a decision inside one Tk window's asset class, which meant the
    second shell either re-derived it or inherited it by importing a window;
    a join has one answer and this is where the join is (register row RC-V19).
    As written, `tools.openasset` is its only caller — the Qt shell's adapter
    lives in another tree and reaching it is Stage 3's work, so this is one
    owner and one caller, not yet one owner and two.

    Given a `None` scene, or one with no meshes, nothing arrived.
    """
    meshes = list(getattr(scene, "meshes", ()) or ())
    resident = sum(1 for m in meshes
                   if role_of(m.name)[0] in RESIDENT_ROLES)
    with_material = sum(1 for m in meshes if m.materials)
    return WorldJoin(bool(with_material or resident), with_material,
                     resident, len(meshes) - resident)


def gen2_static_for(path):
    """`STATIC.DAT` for a `STREAMED.DAT`, or None.

    The Generation 2/3 pair is always in one directory — unlike Burnout 2's
    `.psw`/`.pss`, which Xbox splits across two subtrees — so this is a
    sibling lookup and deliberately does not walk upward. Every
    `STREAMED.DAT` in the corpus that has a static half has it beside itself;
    searching further would invent a pairing the container does not make.
    """
    return _sibling(os.path.dirname(path), "STATIC.DAT")


def gen2_room_world(path):
    """The empty world of the front end's room (`model.gen2scenery`), whose
    `STREAMED.DAT` has no byte on Burnout 3, Legends, and Dominator, or None:
    the same file of any other track is a copy that failed."""
    from ..model import gen2scenery, gen2track
    try:
        static = gen2_track_textures(path)[0]
    except Exception:                                       # noqa: BLE001
        return None
    return (gen2track.StreamedFile(b"", be=static.be)
            if gen2scenery.is_room(static) else None)


def gen2_track_textures(path):
    """`(Track, {material index: label}, [ImageTrack], {material index: shader
    name}, {blended labels}, {label: (alpha mode, cutoff)})` for a streamed
    world.

    The Generation 2/3 counterpart of `world_material_names`, and the same
    argument for living here: joining a `STREAMED.DAT` to its `STATIC.DAT`
    crosses a file boundary, so a codec may not do it.

    **The labels are the ones `gen2static.previews` uses**, because the
    viewport keys its material colors by `preview.ImageTrack.label` — so a
    name invented here would silently fail to bind and the world would draw in
    fabricated hues beside an Image tab listing the real rasters. That is the
    exact defect a Generation 0 world had, and it is avoided by deriving both
    from one place rather than by matching two conventions.

    Returns the same six with nothing in them, rather than a partial answer,
    whenever the static half is absent or will not parse.
    """
    nothing = (None, {}, [], {}, set(), {})
    static = gen2_static_for(path)
    if static is None:
        return nothing
    got = openable.read(static)
    if got.problem or not got.blob:
        return nothing
    from ..codecs import base as codec_base
    from ..core import preview as preview_mod
    try:
        codec = codec_base.get_codec("gen2static")
        track = codec.parse(got.blob, codec_base.Context(source=static))
    except Exception:                                       # noqa: BLE001
        return nothing

    tracks, by_offset = [], {}
    for texture in track.textures():
        try:
            rgba = texture.rgba(track.static)
        except Exception:                                   # noqa: BLE001
            rgba = None
        label = "texture %d" % texture.index
        by_offset[texture.offset] = label
        if rgba is not None:
            # A native Xbox, Xbox 360 or PSP record (`model.gen23raster`,
            # 2026-10-23) says which platform it is; only a PS2 one is
            # "indexed" in the sense the PS2 note means.
            family = getattr(texture, "family", None)
            tracks.append(preview_mod.ImageTrack(
                label=label, width=texture.width, height=texture.height,
                rgba=rgba,
                note=("%s texture, from this track's STATIC.DAT "
                      "(model.gen23raster)" % family) if family else
                     "PS2 %d-bit indexed%s, from this track's STATIC.DAT"
                     % (texture.depth,
                        ", mipmapped" if texture.mipmapped else "")))
    shaders, blended = {}, set()
    for material in track.materials():
        shaders[material.index] = material.shader_name
    names = {}
    #: `{label: (alphaMode, alphaCutoff or None)}` — **what the material's own
    #: `TEST_1` and `ALPHA_1` registers declare**, carried by label because
    #: that is the key `model.gltf` binds a material by. This is the
    #: declaration; `gltf.alpha_mode` is the fallback inference for the
    #: generations and asset kinds that state nothing.
    declared = {}
    rank = {"OPAQUE": 0, "MASK": 1, "BLEND": 2}

    def claim(label, material):
        """Record `material`'s declaration under `label`, most permissive wins.

        **A label may be shared by several materials**, and they can disagree.
        BLEND beats MASK beats OPAQUE, because drawing a surface the engine
        draws matters more than the mode being exact, and dropping one is the
        failure this whole sprint is about.
        """
        mode, cut = material.transparency, material.alpha_cutoff
        if label not in declared or rank[mode] > rank[declared[label][0]]:
            declared[label] = (mode, cut)

    for material in track.materials():
        for offset in track.material_textures(material):
            if offset in by_offset:
                # A material may cycle several rasters; the scene can show one,
                # and `mn8CurrentTexture` says which the engine starts on.
                label = by_offset[offset]
                names[material.index] = label
                if not material.opaque:
                    blended.add(label)
                claim(label, material)
                break
        # **A material with no raster still declares how it draws**, and the
        # scene names it `material N` — `codecs.gen2streamed.scene` falls back
        # to the index when nothing binds a picture to it. Claiming only the
        # texture label left every one of those on the inference, which is how
        # `eTS_LineList` — 139 of 139 of which declare a *subtractive* blend
        # and no alpha test — exported as OPAQUE.
        claim("material %d" % material.index, material)
    return track, names, tracks, shaders, blended, declared


def gen2_texture_names(static_path):
    """`({material index: label}, {label: (w, h, depth)})` for a `STATIC.DAT`.

    The **pixel-free** sibling of `gen2_track_textures`, and it exists for the
    reason `_dictionary_names` exists beside `_tracks`: the relationship layer
    wants a *catalog of names*, and decoding every raster to produce a list
    of strings is what made cataloging one Burnout 1 build take 15.8 seconds.
    A Generation 2/3 track carries up to 180 rasters and every world beside it
    asks the same question.

    The labels are computed by the **same rule from the same field** as
    `gen2_track_textures`, deliberately rather than by a second convention: the
    viewport, the exporter and now the relationship layer all key a Generation
    2/3 material by `"texture %d" % CGtTexture.index`, and a name invented here
    would resolve against nothing. That is the failure `gen2_track_textures`'
    own docstring warns about, one layer up.

    `held` carries only the textures whose pixels are **in this file**, the
    same discipline `relations_asset._world_textures` applies to a `.pss`:
    claiming a container *contains* a raster it does not hold makes a binding
    read `listed` when the honest answer is that the platform stores it
    elsewhere. Returns `({}, {})` for a static half that will not parse.
    """
    if not static_path:
        return {}, {}
    got = openable.read(static_path)
    if got.problem or not got.blob:
        return {}, {}
    from ..codecs import base as codec_base
    try:
        codec = codec_base.get_codec("gen2static")
        track = codec.parse(got.blob, codec_base.Context(source=static_path))
    except Exception:                                           # noqa: BLE001
        return {}, {}
    held, by_offset = {}, {}
    try:
        textures = track.textures()
    except Exception:                                           # noqa: BLE001
        return {}, {}
    for texture in textures:
        label = "texture %d" % texture.index
        by_offset[texture.offset] = label
        if texture.pixels:
            held[label] = (texture.width, texture.height, texture.depth)
    used = {}
    try:
        materials = track.materials()
    except Exception:                                           # noqa: BLE001
        materials = ()
    for material in materials:
        # A material may cycle several rasters; the scene shows the first that
        # resolves, which is the rule `gen2_track_textures` applies.
        try:
            offsets = track.material_textures(material)
        except Exception:                                       # noqa: BLE001
            continue
        for offset in offsets:
            if offset in by_offset:
                used[material.index] = by_offset[offset]
                break
    return used, held


def gen2_track_instances(track, names, draw_states=None):
    """`{instance index: (Mesh, material label, shader name)}` — T302.

    The resident instanced props: `CB4StaticTrackInstance` names the geometry
    and the material, and each streamed LOD unit says where the copies go.
    This is the *what*; `gen2units.instance_placements` is the *where*.

    Lives here rather than in the codec because it reads `STATIC.DAT` — the
    same boundary `gen2_track_textures` respects. Returns `{}` for a build
    whose instance records do not bind, so a track with an unreadable resident
    half still exports its streamed world.
    """
    if track is None:
        return {}
    out = {}
    endian = ">" if track.be else "<"
    try:
        meshes = track.instance_meshes(0)
        instances = dict((i.index, i) for i in track.instances())
    except Exception:                                       # noqa: BLE001
        return {}
    # **Every declared record gets a key, even when its geometry does not
    # resolve.** The placement reader needs `mn16NumInstances` to size the
    # manager's two parallel arrays, and the caller derives it from this
    # mapping — so a record missing from it would silently shorten the count
    # array and drop every placement after it. `None` means *declared, no
    # geometry*, which is also the honest thing for a caller to see.
    for index in range(max(track.n_instances, 0)):
        out[index] = None
    for index, tm in meshes.items():
        ins = instances.get(index)
        if ins is None:
            continue
        try:
            geometry = tm.build(endian)
        except Exception:                                   # noqa: BLE001
            continue
        if not geometry.vertices or not geometry.triangles:
            continue
        material = track.instance_material(ins)
        label = names.get(ins.material) if names else None
        if label is None and material is not None:
            label = "material %d" % ins.material
        shader = material.shader_name if material is not None else None
        geometry.draw_state = (draw_states or {}).get(ins.material)
        out[index] = (geometry, label, shader)
    return out


def gen2_track_props(path, track, names, draw_states=None):
    """`[(type index, Mesh, material label, shader name, [(transform, extras)],
    role word)]`.

    The breakable scenery of a Generation 2/3 track, joined (T307): the shape
    of each prop type is in `STATIC.DAT` and the copies are in the sibling
    `PROPINST.DAT`, except on Burnout 3 and Legends, whose `STATIC.DAT` holds
    both (`model.gen2b3props`). Until 2026-12-23 the two halves were decoded
    and never joined, so a track drew without its barriers, bins, and signs.

    **Two rows for a type that can break.** The intact shape is `mpaMesh1`,
    role `prop`; `mpaMesh2`, role `prop-broken`, is what the game draws in the
    same place once the prop has been hit, so it stands at every copy of the
    type behind a switch of its own. A copy carries its own color in the
    matrix's fourth lanes, like a `CB4StaticTrackInstance` copy
    (`instance_colour`, 1.0 is GS unity). A copy past `mu16NumTrackProps`
    belongs to a detour the game swaps in; it is left out here, because it
    stands where the track's own copy stands.

    `[]` where the track declares none or the halves do not read.
    """
    if track is None:
        return []
    from ..model import gen2staticnative, mesh as mesh_mod
    copies = collections.defaultdict(list)
    try:
        shapes = gen2staticnative.prop_shapes(track)
        for p in gen2staticnative.prop_placements(track, _prop_instances(path)):
            if not p.detour:
                m = p.matrix
                copies[p.type_index].append((
                    mesh_mod.from_rw_basis(m[0:3], m[4:7], m[8:11], m[12:15]),
                    {"srcsdk.prop_index": p.index,
                     "srcsdk.prop_type": p.type_index,
                     "instance_colour": p.colour}))
        materials = track.materials()
    except Exception:                                       # noqa: BLE001
        return []
    out = []
    for type_index in sorted(copies):
        found = shapes.get(type_index)
        for shape, role in ((found.intact, "prop"),
                            (found.broken, "prop-broken")) if found else ():
            if shape is None:
                continue
            geometry, index = shape
            material = materials[index] if 0 <= index < len(materials) else None
            label = (names or {}).get(index, "material %d" % index)
            geometry.draw_state = (draw_states or {}).get(index)
            out.append((type_index, geometry, label,
                        material.shader_name if material is not None else None,
                        copies[type_index], role))
    return out


def gen2_unplaced_props(static_path, track):
    """`(prop types, how many of them the track itself never places)`, or None
    where the copies do not read. A track carries types a detour, a crash
    event, or an exploding vehicle's load uses, which nothing on the track
    shows."""
    from ..model import gen2staticnative
    try:
        types = set(gen2staticnative.prop_shapes(track))
        placed = {p.type_index for p in gen2staticnative.prop_placements(
            track, _prop_instances(static_path)) if not p.detour}
    except Exception:                                       # noqa: BLE001
        return None
    if types and not placed and not gen2staticnative.types_are_instances(track):
        return None                     # no PROPINST.DAT beside it
    return len(types), len(types - placed)


def gen2_track_sky(path):
    """`([Mesh], [ImageTrack])`: the dome a Generation 2/3 track is under,
    or the box on PSP.

    `model.skydome` states what comes from the executable and what from the
    track. `([], [])` where `ENVIRO.DAT` is absent or holds no sky texture.
    """
    from ..core import preview as preview_mod
    from ..model import enviro as enviro_mod, skydome
    hit = _sibling(os.path.dirname(path), "ENVIRO.DAT")
    got = openable.read(hit) if hit else None
    if got is None or got.problem or not got.blob:
        return [], []
    try:
        environment = enviro_mod.solve(got.blob)
        if environment.is_box:
            meshes, held = skydome.box_sky(got.blob, environment)
            return meshes, [preview_mod.ImageTrack(
                label=name, width=width, height=height, rgba=rgba,
                note="the color the game gives the ground under its sky"
                if name == skydome.GROUND else
                "one side of the sky, from this track's ENVIRO.DAT")
                for name, (width, height, rgba) in held.items()]
        held = skydome.textures(got.blob, environment)
        sheet = held.get(skydome.GRADIENT)
        if sheet and tuple(sheet[:2]) == skydome.SHEET:
            held[skydome.GRADIENT] = skydome.painted_gradient(
                sheet[2], environment.direction)
    except enviro_mod.EnviroError:
        return [], []
    if not held:
        return [], []
    tints = _first_slice_tints(path) or skydome.UNTINTED
    images = []
    for name, (width, height, rgba) in held.items():
        if name == skydome.CLOUDS:
            rgba = skydome.faded(rgba, tints[2])
        images.append(preview_mod.ImageTrack(
            label=name, width=width, height=height, rgba=rgba,
            note="the sky dome's texture, from this track's ENVIRO.DAT"))
    return (skydome.meshes(tints, gradient=skydome.GRADIENT in held,
                           clouds=skydome.CLOUDS in held), images)


def _first_slice_tints(path):
    """The sky and cloud color of the track's first slice, or None."""
    from ..model import gamedata as gamedata_mod, gameplay, skydome
    hit = _sibling(os.path.dirname(path), "GAMEDATA.BGD")
    got = openable.read(hit) if hit else None
    if got is None or got.problem or not got.blob:
        return None
    try:
        g = gamedata_mod.solve(got.blob)
        read = gameplay.read(g, g.stages[0] if g.stages else None)
        for layer in read.layers:
            if layer.record == "CB4SliceEnvironmentStruct" and layer.count:
                return skydome.slice_tints(read.records(layer, g.blob, g.endian, 1)[0])
    except Exception:                                       # noqa: BLE001
        return None
    return None


def _prop_instances(path):
    """The bytes of the `PROPINST.DAT` beside a streamed world, or None."""
    hit = _sibling(os.path.dirname(path), "PROPINST.DAT")
    got = openable.read(hit) if hit else None
    return None if got is None or got.problem else got.blob


def gen2_track_resident(track, names, draw_states=None):
    """`[(label, Mesh, material label, shader name, kind, record)]` — T306/T308.

    The four resident renderable arrays `CB4StaticTrackData` declares and this
    project read none of: backdrops, chevrons, water and reflection planes.
    All four hold `CB4BackdropObject`, so one record solved four subsystems --
    see `model.gen2track.StaticTrackObject` for every base and its measurement.

    Lives here rather than in the codec for the same reason
    `gen2_track_instances` does: it reads `STATIC.DAT`, and a codec may not
    read storage. Returns `[]` for a build whose resident half does not read,
    so a track with an unreadable `STATIC.DAT` still exports its streamed
    world.

    **Unlike an instance, a resident object carries no transform.** Its
    geometry is world-space — every one of 1,210,793 decoded vertices lies
    inside the record's own `mBoundingBox` — so it is placed once at identity
    and there is no placement array to find.
    """
    if track is None:
        return []
    out = []
    endian = ">" if track.be else "<"
    try:
        objects = track.resident_objects()
        materials = track.materials()
    except Exception:                                       # noqa: BLE001
        return []
    for obj in objects:
        try:
            meshes = track.resident_meshes(obj)
        except Exception:                                   # noqa: BLE001
            continue
        for tm, index in meshes:
            try:
                geometry = tm.build(endian)
            except Exception:                               # noqa: BLE001
                continue
            if not geometry.vertices:
                continue
            material = (materials[index]
                        if index is not None and index < len(materials)
                        else None)
            label = names.get(index) if (names and index is not None) else None
            if label is None and index is not None:
                label = "material %d" % index
            shader = material.shader_name if material is not None else None
            geometry.draw_state = (draw_states or {}).get(index)
            out.append(("%s/mesh%d" % (obj.label, tm.index), geometry,
                        label, shader, obj.kind, obj.backdrop))
    return out


def gen2_track_environment(path):
    """The track's `ENVIRO.DAT` as a plain dict, or `None`.

    **Phase 8's largest exploitation gap, and it needed no archaeology.**
    `codecs.gen2enviro` has read `CB4EnvironmentData` byte-exactly for
    sprints — fog color and distance, sun color and direction, specular,
    corona radius, overall brightness, and the **four texture offsets the sky
    dome renderer takes** — and no render surface consumed a single field of
    it. `GEN23_RENDER_FIDELITY.md` carried it as *"separate codec, not joined
    to the render scene"*.

    Measured: an `ENVIRO.DAT` sits beside **569 of 569** Generation 2/3 PS2
    track directories across Burnout 3, Revenge and Dominator, and 66 of 66
    parse in the deduplicated census. Fog distance ranges 300 to 1500 world
    units, so on a short track the fog is not a subtlety — it is most of what
    the far half of the frame looks like.

    Returned as a dict rather than the codec's object because this crosses into
    the scene, and a scene holding a codec's model would make every consumer
    import a codec. The keys are Criterion's field names.
    """
    from ..codecs import base as codec_base
    hit = _sibling(os.path.dirname(path), "ENVIRO.DAT")
    if hit is None:
        return None
    got = openable.read(hit)
    if got.problem or not got.blob:
        return None
    env = codec_base.attempt(codec_base.get_codec("gen2enviro"), "parse",
                             got.blob, codec_base.Context(source=hit)).value
    if env is None:
        return None
    out = {"source": os.path.basename(hit),
           "time_of_day": env.time_of_day,
           "is_moon": bool(env.is_moon),
           "sun_colour": list(env.sun[:3]),
           "specular_colour": list(env.specular[:3]),
           "sun_direction": list(env.direction[:3]),
           "corona_radius": env.corona_radius,
           "textures": dict(env.textures)}
    # **Two environments, interpolated by time of day.** A track states a
    # minimum and a maximum and the engine blends between them; carrying only
    # one would pick a time of day this reader has no business choosing.
    for label, info in (("minimum", env.minimum), ("maximum", env.maximum)):
        row = {"fog_colour": list(info.colour)}
        for field in enviro_mod.INFO_FIELDS:
            row[field] = getattr(info, field)
        out[label] = row
    return out


def gen2_draw_states(track, source="", *, ps2=False):
    """Material indices retain their own state even when they share a raster."""
    from ..model.drawstate import from_gen2
    return {m.index: from_gen2(m, source, ps2=ps2) for m in track.materials()} if track is not None else {}


def gen2_untextured(track):
    """`{"material N": UNTEXTURED}` for the materials that state no texture.

    `mn8NumTextures` is 0 on them and `mpapTextures` null: the wires of every
    track, and a few walls in one baked color (Burnout 3 `AS/M1_V1` 93, 102,
    and 139). They were searched for as textures of that name and reported
    missing.
    """
    return {"material %d" % m.index: UNTEXTURED
            for m in (track.materials() if track is not None else ())
            if not m.n_textures}


def gen2_textured_scene(path, streamed, codec):
    """A Generation 2/3 streamed world's scene **named by its own rasters**.

    Returns `(scene, [ImageTrack], declared)`, where `declared` maps a
    material label to the `(alphaMode, alphaCutoff)` its own GS registers
    state. An empty mapping means the static half did not read, and the writer
    falls back to inferring the mode from each raster's alpha channel.

    **The two halves degrade independently, and that matters.** A build whose
    PVS layout this reader has no `sizeof` for — Burnout 3 v33, and every
    version outside the two a symbol witness covers — binds no material and
    still has **157 decodable rasters** in the file next to it. Returning no
    images because no mesh could be named would hide a whole subsystem behind
    an unrelated gap, which is the shape of failure this project keeps finding.
    So the rasters come back either way, and only the naming falls through.
    """
    try:
        track, names, images, shaders, _bl, declared = gen2_track_textures(path)
    except Exception:                                       # noqa: BLE001
        track, names, images, shaders, declared = None, {}, [], {}, {}
    # The front end's room may have no streamed byte to tell by.
    ps2 = (streamed.carries_dma_payload is True if streamed.offsets
           else track is not None and track.platform == "ps2")
    states = gen2_draw_states(track, gen2_static_for(path) or "", ps2=ps2)
    instances = gen2_track_instances(track, names, draw_states=states)
    resident = gen2_track_resident(track, names, draw_states=states)
    props = gen2_track_props(path, track, names, draw_states=states)
    if not names:
        scene = codec.scene(streamed, shader_names=shaders,
                            instances=instances, resident=resident, draw_states=states,
                            props=props)
    else:
        scene = codec.scene(streamed, material_names=names,
                            shader_names=shaders, instances=instances,
                            resident=resident, draw_states=states, props=props)
    # **The frame's atmosphere, attached here rather than inside the codec**,
    # for the reason every other cross-file join in this path is: `ENVIRO.DAT`
    # is a sibling file and a codec may not read storage. It degrades on its
    # own — a track with no readable environment still exports its geometry,
    # and `Scene.environment` stays `None`, which says *unknown* rather than
    # *clear air*.
    if track is not None:
        # The whole-track collision of a crash junction is in STATIC.DAT
        # where a race's is in the streamed units.
        from ..codecs import base as codec_base
        from ..model import gen2scenery
        scene.absorb(codec_base.get_codec("gen2static").scene(
            track, catalogue=False))
        scene.room = gen2scenery.is_room(track)
        if scene.room:
            # Not far scenery there: it is the floor, the walls, and the lamps.
            scene.instance_mesh_extras = [
                None if tag and "srcsdk.backdrop" in tag else tag
                for tag in scene.instance_mesh_extras or ()]
        else:
            name_viewpoints(scene, streamed)
    scene.environment = gen2_track_environment(path)
    sky, sky_images = gen2_track_sky(path)
    if sky:
        from ..model import skydome
        declared = dict(declared)
        for image in sky_images:
            declared[image.label] = (skydome.mode(image.label, image.rgba),
                                     None)
        for mesh in sky:
            scene.place(scene.add_mesh(mesh), None, "sky[%s]" % mesh.name,
                        mesh_extras={"srcsdk.object_role": "sky"})
        scene.material_wrap = dict(
            (image.label, skydome.wrap(image.label)) for image in sky_images
            if skydome.wrap(image.label) != ("repeat", "repeat"))
        images = list(images) + sky_images
    scene.material_alpha = declared
    scene.material_states.update(gen2_untextured(track))
    scene.gaps = _gen2_gaps(path, track, streamed, props, sky)
    return (scene, images, declared)


def _gen2_gaps(path, track, streamed, props, sky):
    """What the files beside a streamed world did not give, one sentence each.

    A track folder with a file missing or damaged still draws what it can, and
    a person looking at bare gray streets has to be told which file is why.
    """
    from ..model import gen2scenery, gen2staticnative
    out = []
    if track is None or (track.n_materials > 0 and not track.materials()):
        out.append("STATIC.DAT is %s, so the track has no textures, no "
                   "scenery behind it, and no props."
                   % ("not beside this file" if gen2_static_for(path) is None
                      else "empty or damaged"))
    else:
        short = ["%d of its %d %s" % (len(got), said, word)
                 for word, said, got in (
                     ("materials", track.n_materials, track.materials()),
                     ("textures", track.n_textures, track.textures()),
                     ("instanced shapes", track.n_instances,
                      track.instance_meshes(0))) if len(got) < said]
        if short:
            out.append("STATIC.DAT is damaged: only %s could be read."
                       % " and ".join(short))
        elif track.native is not None and track.native.refused:
            out.append("STATIC.DAT is damaged: %d of its shapes could not be "
                       "read." % len(track.native.refused))
        want, have = 2 * max(track.hull_count, 0), len(streamed.offsets)
        if have < want and not gen2scenery.is_room(track):
            out.append("STREAMED.DAT is cut short: it holds %d of the %d "
                       "units STATIC.DAT lists." % (have, want))
        if not props and not gen2staticnative.types_are_instances(track):
            placed = _prop_instances(path)
            if placed is None:
                out.append("PROPINST.DAT is not beside this file, so no prop "
                           "is placed.")
            elif not placed or not _props_read(placed):
                out.append("PROPINST.DAT is empty or damaged, so no prop is "
                           "placed.")
    if not sky:
        hit = _sibling(os.path.dirname(path), "ENVIRO.DAT")
        out.append("ENVIRO.DAT is %s, so there is no sky."
                   % ("not beside this file" if hit is None
                      else "empty or damaged, or holds no sky texture"))
    return tuple(out)


def _props_read(blob):
    from ..model import props as props_mod
    try:
        props_mod.solve(blob)
    except props_mod.PropError:
        return False
    return True


#: How far above a world file to look for its static half before giving up.
#: Three levels reaches `Assets/` from `Assets/tracks0/forward/aptl/`, which is
#: the deepest layout in the corpus, and stops well short of scanning a disc.
_STATIC_SEARCH_DEPTH = 4


def _static_world_for(path, stem):
    """Find `<stem>.pss` for a `.psw`. **It is not always a sibling.**

    PS2 and GameCube put a track's two halves in one directory, so the obvious
    lookup worked and hid the fact that it was an assumption. **Xbox splits
    them**: the world is `Assets/tracks0/forward/aptl/aptl.psw` and the static
    half is `Assets/trackpss/forward/aptl.pss`, a different subtree entirely.
    A same-folder lookup silently returns nothing there, which reads exactly
    like a track with no materials.

    Try the sibling first, then ancestors inside a positive build or explicit
    Xbox layout boundary. Unknown standalone outputs stay local. A limit on
    ancestor count alone does not bound the recursively searched area.
    """
    direct = _sibling(os.path.dirname(path), stem + ".pss")
    if direct is not None:
        return direct
    from ..core import title, xboxtracklayout
    # The retail Xbox layout is a rule about names, so it is asked before any
    # walk, and it is the only answer for a disc member, which has no folder.
    split = xboxtracklayout.static_world(path)
    if split is not None or "!" in str(path):
        return split
    wanted = (stem + ".pss").lower()
    boundary = title.companion_search_root(path)
    direction = _track_direction(path)
    for folder in title.companion_search_folders(path, boundary, _STATIC_SEARCH_DEPTH):
        found = _find_under(folder, wanted, boundary, direction)
        if found is not None:
            return found
    return None


#: **A reverse world is not the forward track's twin** (2026-10-11, lane
#: b2xworld). Xbox keeps `trackpss/forward/<stem>.pss` and
#: `trackpss/reverse/<stem>.pss` as different files, and the first-hit walk
#: below joined `tracks0/reverse/aptl/aptl.psw` to the FORWARD `aptl.pss`: wrong
#: names, and -- once the materials select each Xbox mesh's vertex element --
#: wrong elements, which `validate()` reported as POSITION_NOT_A_COORDINATE on
#: every reverse Xbox world. A candidate under the world's own direction folder
#: is preferred; without one the first hit stands, as before.
_DIRECTIONS = ("forward", "reverse")


def _track_direction(path):
    parts = [p.lower() for p in os.path.normpath(path).split(os.sep)]
    hits = [p for p in parts if p in _DIRECTIONS]
    return hits[-1] if hits else None


#: `{(directory, filename, boundary, direction): path or None}`. A world open asks for
#: its static half every time, and on Xbox that means walking a subtree; doing it once
#: per directory keeps opening thirty tracks from being thirty tree walks.
_STATIC_CACHE = {}


def _find_under(folder, wanted, boundary, direction=None):
    from ..core import title
    key = (folder, wanted, boundary, direction)
    if key in _STATIC_CACHE:
        return _STATIC_CACHE[key]
    first = hit = None
    for root, _dirs, files in title.walk_companion_tree(folder, boundary):
        for name in files:
            if name.lower() == wanted:
                here = os.path.join(root, name)
                first = first or here
                if direction is None or _track_direction(here) == direction:
                    hit = here
                break
        if hit:
            break
    hit = hit or first
    _STATIC_CACHE[key] = hit
    return hit
