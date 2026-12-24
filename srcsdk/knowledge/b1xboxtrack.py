"""srcsdk.knowledge.b1xboxtrack — one whole Burnout 1 Xbox track.

A `.xbw` is the world and nothing around it. The rest of the track sits in the
same folder, and `track_scene` puts it together, once, for the window and the
Blender bundle alike::

    <track>.xbw     the world, the placed trees and lamps, the atmosphere
    <track>.dic     every texture the world and the clumps name
    sky.dff         the sky dome, drawn around the camera      role `sky`
    skys.dff        the skyline and the ground behind it       role `sky_s`
    water.dff       the water, on the tracks that have any     role `water`
    chev.dff        the corner chevrons                        role `chevron`
    shiny.dic       normal maps, not pictures; never bound     (see below)
    ../../misc/texture.dic   the chevrons' five animation frames

The roles are the PlayStation 2 header's own words for the same four clumps
(`codecs.pss.B1_CLUMPS`), and the file names are the ones the executable builds.

What was measured [observed unless marked]
------------------------------------------
* All 7,016 texture names of the 64 held worlds are in the same-stem `.dic`,
  7,012 exactly and 4 but for letter case. RenderWare's lookup ignores case, and
  so does this one.
* `shiny.dic` repeats the names of the road textures, and its rasters are
  tangent-space normal maps with a gloss map in alpha. The world loader looks a
  mesh's texture up in `<track>.dic` for every mesh and in `shiny.dic` as well
  when the mesh's vertex format is 1 (retail NTSC-U 0x0009DFF0..0x0009E00D), and
  its names cover every texture a format 1 mesh uses, on 64 of 64. Binding one
  as a color would paint the road blue.
* The chevron clump names `d_arrws` or `u3arrw`, and the executable replaces
  the texture of every chevron with `d_arrws1` to `d_arrws5` in turn
  (0x000AEB36, the name built at 0x000AECB0). The first frame is shown here.
* A unit draws two runs of meshes. The first is drawn with blending off and an
  alpha test against 0x40, the second with blending on
  (0x0009E53C..0x0009E6F9). No texture appears in both runs of a world, on 64 of
  64, so the run decides each texture's transparency. A tested texture with no
  texel at or under the reference cannot lose one, and is called opaque.
* Vertex colors are the PlayStation 2's bytes, vertex for vertex: on USA2,
  129,536 vertices share a position with the PlayStation 2 world and the ratio
  of their colors is 1.0 from the 5th to the 95th percentile. The first texture
  stage doubles them (MODULATE2X, 0x0009D855), so unity is 127.5.
* That the clumps are doubled too is [inferred]: they carry the same bytes as
  the PlayStation 2 clumps, and the executable has a prelit clump pipeline that
  sets the same operation (0x000712D3). Which clumps it serves was not traced.

Everything goes through `core.openable`, so a member of a disc image opens the
same way as a file.
"""
import collections
import copy
import posixpath
import re
import struct

from ..core import openable, preview
from ..model import mesh as mesh_mod
from ..model import xboxmesh

#: `(file, role)`, in the order the executable loads them.
CLUMPS = (("sky.dff", "sky"), ("skys.dff", "sky_s"), ("water.dff", "water"),
          ("chev.dff", "chevron"))
UNNAMED = re.compile(r"material\d+$")
ATOMIC_LABEL = re.compile(r"atomic(\d+)(/\d+)?$")
CHEVRON_FRAMES = tuple("d_arrws%d" % n for n in range(1, 6))
CYCLED = ("The game cycles the chevrons through d_arrws1 to d_arrws5; the first "
          "of the five is shown.")
#: What each clump is to a person. Every one of the 64 tracks has its two skies
#: and its chevrons; 20 have no `water.dff` because they have no water.
LABELS = {"sky": "sky", "sky_s": "skyline", "water": "water",
          "chevron": "chevrons"}
OPTIONAL = ("water",)
SHARED_FOLDER, SHARED_DICTIONARY = "misc", "texture.dic"

#: The alpha test's reference (0x0009E560). The comparison is RenderWare's
#: default, which was not read; "greater" is assumed, one step of 255 from the
#: alternative.
ALPHA_REFERENCE = 0x40

#: `scene`, `images` (`[ImageTrack]`, labelled by the names the scene uses),
#: `notes` (`{subject: sentence}`), and `files`, the addresses that were read.
#: `gaps` holds the notes that name something missing, for a person to read.
Track = collections.namedtuple("Track", "scene images notes files gaps")


def _name(path):
    return str(path).replace("\\", "/").rsplit("/", 1)[-1]


def _open(path):
    """`(codec, model)` of one companion, or `(None, None)`."""
    from ..codecs import base as codec_base
    got = openable.read(path, limit=openable.WHOLE_FILE)
    if got.problem or not got.blob:
        return None, None
    codec = codec_base.identify(path=path, blob=got.blob)
    if codec is None:
        return None, None
    try:
        return codec, codec.parse(got.blob, codec_base.Context(source=path))
    except Exception:                                       # noqa: BLE001
        return None, None


def _pictures(path):
    """`{name, case folded: ImageTrack}` of one dictionary."""
    codec, model = _open(path)
    if codec is None:
        return {}
    return {t.label.casefold(): t
            for t in codec.previews(model).get(preview.IMAGE) or ()}


def shared_dictionary(path):
    """`misc/texture.dic` of the build that holds this track, or None."""
    parts = str(path).replace("\\", "/").split("/")
    for i in range(len(parts) - 2, 0, -1):
        if parts[i].casefold() != "tracks":
            continue
        folder = "/".join(parts[:i] + [SHARED_FOLDER])
        return next((full for name, full in openable.directory_files(folder)
                     if name.casefold() == SHARED_DICTIONARY), None)
    return None


def companions(path):
    """`{role or "dictionary": address}` of the files this track is made of."""
    beside = {name.casefold(): full for name, full in openable.siblings(path)}
    stem = posixpath.splitext(_name(path))[0].casefold()
    out = collections.OrderedDict()
    if stem + ".dic" in beside:
        out["dictionary"] = beside[stem + ".dic"]
    for name, role in CLUMPS:
        if name in beside:
            out[role] = beside[name]
    return out


def _labelled(track, name):
    if track.label == name:
        return track
    return preview.ImageTrack(name, track.width, track.height, track.rgba,
                              track.note, track.obj)


def _tested(track):
    """Whether the alpha test can drop a texel of this raster."""
    return bool(track.rgba) and min(track.rgba[3::4]) <= ALPHA_REFERENCE


#: RenderWare chunk types: a clump's frame list and atomics, an extension, and
#: Criterion's frame label, which `pss.piece_number` reads.
FRAME_LIST, ATOMIC, EXTENSION, FRAME_LABEL = 0x0E, 0x14, 0x03, 0x117


def _pieces(model):
    """Each atomic's `pss.piece_number`, from its frame's label."""
    from ..codecs.pss import piece_number
    clump = model.chunks[0]
    frames = next((c for c in clump.children if c.type_id == FRAME_LIST), None)
    labels = []
    for extension in (frames.children if frames is not None else ()):
        if extension.type_id == EXTENSION:
            text = next((c.payload for c in extension.children
                         if c.type_id == FRAME_LABEL), b"")
            labels.append(bytes(text).split(b"\0", 1)[0].decode("latin-1"))
    out = []
    for atomic in clump.children:
        if atomic.type_id == ATOMIC:
            frame, = struct.unpack_from("<I", bytes(atomic.children[0].payload))
            out.append(piece_number(labels[frame] if frame < len(labels) else ""))
    return out


def _clump(path, role):
    """The meshes of one `.dff`, tagged, or None when it does not read."""
    codec, model = _open(path)
    scene = codec.scene(model) if codec is not None \
        and hasattr(codec, "scene") else None
    if scene is None or not scene.meshes:
        return None
    from ..codecs.pss import untextured_material_name
    out = mesh_mod.Scene(name=role)
    for mesh in scene.meshes:
        # The geometry codec numbers a material without a texture, by its place
        # in the geometry. Its material color is left out: the game draws the
        # vertex colors alone, as PlayStation 2 does with the same triangles.
        mesh.materials = [untextured_material_name(int(n[8:]))
                          if UNNAMED.match(n) else n for n in mesh.materials]
        if mesh.colors:
            mesh.color_unity = xboxmesh.COLOUR_UNITY
            mesh.color_interpolation = "perspective"
        out.add_mesh(mesh)
    pieces = _pieces(model) if role == "sky_s" else ()
    for i, (index, transform, placed) in enumerate(scene.placements()):
        extras = {"srcsdk.object_role": role}
        # An object whose materials are drawn differently is placed in parts,
        # `atomic3/0`, `atomic3/1`: each has the piece number of the object.
        atomic = ATOMIC_LABEL.match(placed or "")
        at = int(atomic.group(1)) if atomic else i
        if at < len(pieces):
            extras["srcsdk.backdrop"] = pieces[at]
        label = "%s[%d]" % (role, i)
        mesh = out.meshes[index]
        # One mesh per picture where a piece wears several, as the other two
        # consoles store them: a skyline and the copy of a quay share a piece,
        # and only the copy hides the road.
        slots = sorted({t.material for t in mesh.triangles})
        if role != "sky_s" or len(slots) < 2:
            out.place(index, transform, label, mesh_extras=extras)
            continue
        for n, slot in enumerate(slots):
            part = copy.copy(mesh)
            part.triangles = [mesh_mod.Triangle(t.a, t.b, t.c, 0)
                              for t in mesh.triangles if t.material == slot]
            part.materials = [mesh.materials[slot]]
            part.name = "%s.%d" % (label, n)
            out.place(out.add_mesh(part), transform, part.name, mesh_extras=extras)
    for index, mesh in enumerate(out.meshes[:len(scene.meshes)]):
        mesh.name = "%s[%d]" % (role, index)
    used = {index for index, _t, _l in out.placements()}
    if len(used) < len(out.meshes):
        kept = [i for i in range(len(out.meshes)) if i in used]
        at = {old: new for new, old in enumerate(kept)}
        out.meshes = [out.meshes[i] for i in kept]
        out.instances = [(at[i], t, l) for i, t, l in out.instances]
    return out


def track_scene(path, world, name=""):
    """The `Track` for the parsed `.xbw` at `path`."""
    from ..codecs import b1blend, b1xbox
    from . import resolve
    found = companions(path)
    notes, files, gaps = collections.OrderedDict(), [str(path)], []
    scene = b1xbox.xbw_scene(world, name=name or _name(path))

    broken = sum(1 for u in world.units if getattr(u, "refusal", None))
    lost = len(getattr(world, "lost", ()))
    if broken or lost:
        notes["world"] = "%s is damaged: %s could not be read." % (
            _name(path), " and ".join(
                "%d of its %d %s" % (n, of, what) for n, of, what in (
                    (broken, len(world.units), "sections"),
                    (lost, len(world.meshes), "surfaces")) if n))
        gaps.append(notes["world"])

    pictures = {}
    if "dictionary" in found:
        pictures = _pictures(found["dictionary"])
        files.append(found["dictionary"])
    wanted = [t for t in world.textures if t]
    lost = [t for t in wanted if t.casefold() not in pictures]
    if not pictures:
        notes["textures"] = ("No %s.dic that reads sits beside this world, so "
                             "its surfaces keep their names and no picture."
                             % posixpath.splitext(_name(path))[0])
        gaps.append(notes["textures"])
    elif lost:
        notes["textures"] = ("%s holds %d of the %d textures this world names."
                             % (_name(found["dictionary"]),
                                len(wanted) - len(lost), len(wanted)))
        gaps.append(notes["textures"])

    for file, role in CLUMPS:
        if role not in found:
            if role not in OPTIONAL:
                notes[role] = ("%s, which every track has, was not found. The "
                               "track is shown without its %s."
                               % (file, LABELS[role]))
                gaps.append(notes[role])
            continue
        clump = _clump(found[role], role)
        if clump is None:
            notes[role] = ("%s is empty or damaged. The track is shown "
                           "without its %s."
                           % (_name(found[role]), LABELS[role]))
            gaps.append(notes[role])
            continue
        files.append(found[role])
        if role == "chevron":
            _dress_chevrons(path, clump, pictures, notes, files)
        scene.absorb(clump)
    resolve.name_viewpoints(scene, world)

    images = collections.OrderedDict()
    for mesh in scene.meshes:
        for material in mesh.materials:
            track = pictures.get(material.casefold())
            if track is not None and material not in images:
                images[material] = _labelled(track, material)
    for index, blended in b1xbox.material_runs(world).items():
        track = images.get(world.textures[index])
        if track is None:
            continue
        if blended:
            scene.material_alpha[track.label] = ("BLEND", None)
        elif _tested(track):
            scene.material_alpha[track.label] = (
                "MASK", (ALPHA_REFERENCE + 1) / 255.0)
        else:
            scene.material_alpha[track.label] = ("OPAQUE", None)
    # What is left is the sky's, the water's, and the chevrons'.
    scene.material_alpha = dict(b1blend.scenery_alpha(images.values()),
                                **scene.material_alpha)

    environment = resolve.static_world_environment(world, _name(path))
    if environment:
        environment["generation"] = "gen0"
        environment["fog_from"] = "the .xbw header"
        scene.environment = environment
    if CHEVRON_FRAMES[0] in images:
        notes["chevrons"] = CYCLED
    elif "chevrons" in notes:
        gaps.append(notes["chevrons"])
    return Track(scene, list(images.values()), notes, tuple(files),
                 tuple(gaps))


def _dress_chevrons(path, clump, pictures, notes, files):
    """Give the chevrons their first animation frame, as the game does."""
    named = set(m for mesh in clump.meshes for m in mesh.materials)
    if all(n.casefold() in pictures for n in named):
        return
    shared = shared_dictionary(path)
    frames = _pictures(shared) if shared else {}
    first = frames.get(CHEVRON_FRAMES[0])
    if first is None:
        notes["chevrons"] = ("The build's misc/texture.dic, which holds the "
                             "chevrons' picture, is not beside this track.")
        return
    files.append(shared)
    pictures[CHEVRON_FRAMES[0]] = first
    for mesh in clump.meshes:
        mesh.materials = [CHEVRON_FRAMES[0]] * len(mesh.materials)
    notes["chevrons"] = CYCLED
