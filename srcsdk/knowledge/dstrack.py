"""srcsdk.knowledge.dstrack — one whole Burnout Legends DS track.

`l1.lst` is the drawn world and nothing around it. `track` puts the rest of the
folder with it, once, for the window and the Blender bundle alike
(`core.dstracklayout` names the files, `model.dstrack` reads them, and says what
each is and in which code of the game)::

    the world          one mesh per map cell, in its texture pages and its
                       baked light; translucent runs in their own pages
    the road objects   `effects/objects.eff` where the race puts them  `prop`
    the sky            the panorama around the camera                  `sky`
    the ground         one mesh per map cell, by surface kind          `collision`
    the race layouts   routes, paths, and places, as lines and points  `logical`

The world is drawn as a race's first lap shows it. The game hides the *Finish*
sign until the last lap and the *Checkpoint* sign on it (`l1.mut`, one row
each, on 12 of 12 tracks); they stand within 1.2 meters of each other, on five
tracks in the same place, and the *Finish* sign is left out here and named in
the notes. No other polygon wears its page, on 12 of 12.

Every file is optional but the world. A missing or damaged one leaves its part
out and says so in the notes. Everything goes through `core.openable`, so a
member of a cartridge image opens like a file.
"""
import collections
import struct

from ..core import dstracklayout as layout
from ..core import decodecontrol, openable, preview
from ..model import dslistgeometry, dsraces, dstrack
from ..model import mesh as mesh_mod

#: `scene`, `images` (`[ImageTrack]`, labelled by the materials the scene
#: names), `races` (`[model.dsraces.Layout]`), `notes` (`{subject: sentence}`),
#: `files` (the addresses that were read), and `name`.
Track = collections.namedtuple("Track", "scene images races notes files name")

LOGICAL = "logical"
#: The note's name for the sign left out on purpose: the game shows one of two.
LEFT_OUT = "last-lap sign"
NOT_DRAWN = ("fog", "Not drawn: the fade of distant ground into the sky, and "
                    "the moving texture coordinates of the arrows and the "
                    "water, which the game changes while it runs.")


def _payload(path, ext):
    """The decompressed bytes of one member, or `ValueError`."""
    from ..codecs import dscontainer
    got = openable.read(path, limit=openable.WHOLE_FILE)
    if got.problem:
        raise ValueError("%s could not be read: %s"
                         % (layout.name_of(path), got.problem))
    if got.blob[:4] != dscontainer.MAGIC_PACKED:
        return got.blob
    # No extension: the container's own checks, and no second decode of what
    # the caller is about to read.
    return dscontainer.parse_packed(got.blob).payload.data


def _part(notes, files, path, subject, missing, read):
    """`read(path)`, or None with the reason in `notes`."""
    if not path:
        notes[subject] = missing
        return None
    try:
        out = read(path)
    except (ValueError, IndexError, struct.error) as exc:
        notes[subject] = "%s did not read, so its part is left out: %s" % (
            layout.name_of(path), exc)
        return None
    files.append(path)
    return out


# --------------------------------------------------------------- the world --
def _cells(geometry, hidden, cells, name):
    """The lists as one mesh per map cell: `(Scene, triangles left out)`.

    The directory holds one record per cell and a record holds several lists;
    the cell is what the game loads and draws, so it is one object here.
    """
    built = dslistgeometry.world_page_scene(geometry, name, world=True).scene
    grouped = collections.OrderedDict()
    for item, mesh in zip(geometry.lists, built.meshes):
        grouped.setdefault(item.record, []).append(mesh)
    scene = mesh_mod.Scene(name=name)
    left_out = 0
    for record, meshes in grouped.items():
        decodecontrol.poll()
        # A cell with a list that has no texture coordinates (none is held)
        # keeps that list apart, because a mesh has them for all or for none.
        for textured in (True, False):
            part = [m for m in meshes if bool(m.uvs) is textured]
            joined, dropped = _join(part, hidden)
            left_out += dropped
            if joined is None:
                continue
            at = cells.get(record)
            joined.name = ("cell %d,%d" % at if at else "cell %d" % record) \
                + ("" if textured else " untextured")
            scene.place(scene.add_mesh(joined), None, joined.name)
    scene.material_wrap = {k: v for k, v in built.material_wrap.items()
                           if k not in hidden}
    return scene, left_out


def _join(meshes, hidden):
    """Several meshes of one frame as one, each material's triangles together."""
    vertices, uvs, colors, by_material = [], [], [], collections.OrderedDict()
    prelit = bool(meshes) and all(m.colors for m in meshes)
    dropped = 0
    for mesh in meshes:
        base = len(vertices)
        vertices.extend(mesh.vertices)
        uvs.extend(mesh.uvs[0] if mesh.uvs else ())
        colors.extend(mesh.colors if prelit else ())
        for t in mesh.triangles:
            label = None if t.material is None else mesh.materials[t.material]
            if label in hidden:
                dropped += 1
                continue
            by_material.setdefault(label, []).append(
                (base + t.a, base + t.b, base + t.c))
    if not by_material:
        return None, dropped
    materials = sorted(x for x in by_material if x is not None)
    slot = {label: i for i, label in enumerate(materials)}
    slot[None] = None
    order = materials + ([None] if None in by_material else [])
    used, triangles = {}, []
    for label in order:
        for corners in by_material[label]:
            triangles.append(mesh_mod.Triangle(
                *(used.setdefault(k, len(used)) for k in corners), slot[label]))
    keep = sorted(used, key=used.get)
    return mesh_mod.Mesh(
        vertices=[vertices[k] for k in keep], triangles=triangles,
        uvs=[[uvs[k] for k in keep]] if uvs else [],
        colors=[colors[k] for k in keep] if prelit else [],
        materials=materials,
        color_unity=dslistgeometry.COLOR_UNITY if prelit else None,
        draw_state=dslistgeometry.FRONT_FACES
        if all(m.draw_state is dslistgeometry.FRONT_FACES for m in meshes)
        else None), dropped


def _last_lap(data, path):
    """The materials of the signs only the last lap shows, by page label."""
    words = [w for row in dstrack.parse_changes(_payload(path, ".mut"))
             if row.kind == dstrack.LAST_LAP for w in row.words]
    return frozenset(dslistgeometry.pages_at(data, words).values())


def _map(path):
    from ..codecs import dsdata
    return dstrack.cells_of(dsdata.parse_grid(_payload(path, ".rgd")))


# ----------------------------------------------------------------- the sky --
def panorama_track(path, own=None):
    """The whole panorama for either half's address, or None without the pair."""
    name = layout.name_of(path)
    upper = name.casefold().endswith(layout.SKY_UPPER)
    ending = layout.SKY_LOWER if upper else layout.SKY_UPPER
    if not upper and not name.casefold().endswith(layout.SKY_LOWER):
        return None
    wanted = name[:-len(ending)].casefold() + ending
    other = next((full for n, full in openable.siblings(path)
                  if n.casefold() == wanted), None)
    if other is None:
        return None
    try:
        mine = own if own is not None else _payload(path, ".nbg")
        both = (mine, _payload(other, ".nbg"))
        return _panorama(*(both if upper else both[::-1]))
    except ValueError:
        return None


def _panorama(upper, lower):
    from ..codecs import dscontainer
    if len(upper) != dscontainer.NBG_SIZE or len(lower) != dscontainer.NBG_SIZE:
        raise ValueError("a sky half is %d bytes; these are %d and %d"
                         % (dscontainer.NBG_SIZE, len(upper), len(lower)))
    return preview.ImageTrack(
        dstrack.SKY_PANORAMA, dstrack.SKY_WIDTH, dstrack.SKY_HEIGHT,
        dscontainer.sky_pixels(upper, lower),
        "both halves, _0 over _1, in the colors of _1, as the game shows them")


def _sky(found, notes, files):
    """`(meshes, images)` of the sky, or two empty lists."""
    from ..codecs import dscontainer
    if not found.sky_upper and not found.sky_lower:
        notes["sky"] = ("Neither half of the sky (*_0.nbg and *_1.nbg) is "
                        "beside this world, so no sky is drawn.")
        return [], []
    halves = [_part(notes, files, path, "sky",
                    "The %s half of the sky (*%s) is not beside this world, so "
                    "no sky is drawn." % (word, ending),
                    lambda p: _payload(p, ".nbg"))
              for path, word, ending in (
                  (found.sky_upper, "upper", layout.SKY_UPPER),
                  (found.sky_lower, "lower", layout.SKY_LOWER))]
    if None in halves:
        return [], []
    try:
        picture = _panorama(*halves)
    except ValueError as exc:
        notes["sky"] = "The sky is left out: %s." % exc
        return [], []
    backdrop = dscontainer.palette(halves[1], 0, 1)[0]
    return dstrack.sky_meshes(), [
        picture,
        preview.ImageTrack(dstrack.SKY_CAP, dstrack.SKY_WIDTH, dstrack.CAP_ROWS,
                           dstrack.sky_cap_pixels(picture.rgba),
                           "made here, not in the game: the panorama's top row "
                           "fading to its mean, over what the game never shows"),
        preview.ImageTrack(dstrack.SKY_BACKDROP, 8, 8, backdrop * 64,
                           "the color the game shows where nothing is drawn"),
    ]


# ------------------------------------------------------------ road objects --
def _objects(found, races, notes, files):
    """`(meshes, placements, image)` of the road objects of a race."""
    rows = next((x.objects for x in races if x.is_race and x.objects), [])
    # The reverse race lists the same places in another order, on 8 of 8.
    if not rows:
        return [], [], None
    missing = ("This track's race places %d road objects. Their shapes are in "
               "game_data/effects/%s and %s, which are not here, so they are "
               "not drawn." % (len(rows), layout.OBJECTS, layout.OBJECT_PAGE))
    data = _part(notes, files, found.objects, "road objects", missing,
                 lambda p: _payload(p, ".eff"))
    page = _part(notes, files, found.object_page, "road objects", missing,
                 lambda p: _payload(p, ".4x4")) if data is not None else None
    if page is None:
        return [], [], None
    try:
        return _object_meshes(rows, data, page)
    except (ValueError, IndexError, struct.error) as exc:
        notes["road objects"] = "The road objects did not read: %s" % exc
        return [], [], None


def _object_meshes(rows, data, page):
    from ..model import ds4x4, dsgeometry
    lists = {item.offset: item
             for item in dsgeometry.decode_payload(data, "objects").lists}
    table = dstrack.list_table(data)
    rgba, width, height, _count = ds4x4.decode_page(page, 128, 128)
    label = "road objects — %d×%d" % (width, height)
    meshes, slot = [], {}
    for kind in sorted({kind for kind, _place in rows}):
        if kind >= len(table) or table[kind] not in lists:
            raise ValueError("%s has no list %d" % (layout.OBJECTS, kind))
        source = lists[table[kind]].mesh
        slot[kind] = len(meshes)
        meshes.append(dstrack.unlit(mesh_mod.Mesh(
            name="road object %d" % kind,
            vertices=[dstrack.object_vertex(v) for v in source.vertices],
            triangles=[mesh_mod.Triangle(t.a, t.b, t.c, 0)
                       for t in source.triangles],
            uvs=[[(u / width, v / height) for u, v in source.uvs[0]]],
            materials=[label], draw_state=dslistgeometry.FRONT_FACES)))
    placed = [(slot[kind], (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
               + dstrack.from_world(*place)) for kind, place in rows]
    return meshes, placed, preview.ImageTrack(
        label, width, height, rgba,
        "effects/%s, a 128 x 128 page as the game binds it"
        % layout.OBJECT_PAGE)


# ----------------------------------------------------------- the whole one --
def _coverage(images):
    """`{material: (alphaMode, cutoff)}`. A page has one bit of alpha, or a
    polygon alpha over it, and the hardware blends only the second."""
    out = {}
    for track in images:
        alphas = set(track.rgba[3::4])
        out[track.label] = (("OPAQUE", None) if alphas == {255} else
                            ("MASK", 0.5) if alphas <= {0, 255} else
                            ("BLEND", None))
    return out


def _single_sided(scene):
    """The materials only front faces wear, which a glTF material can state."""
    one, both = set(), set()
    for mesh in scene.meshes:
        (one if mesh.draw_state is dslistgeometry.FRONT_FACES
         else both).update(mesh.materials)
    return frozenset(one - both)


def track(world_path, model=None):
    """The whole `Track` of the `l1.lst` at `world_path`.

    `model` is that file already parsed (`codecs.dscontainer.DsPacked`), which
    saves decoding it again. Raises `ValueError` when the world itself does not
    read; everything beside it is optional.
    """
    from ..codecs import dscontainer
    from ..tools import dspages
    found = layout.files(world_path)
    notes, files = collections.OrderedDict(), [str(world_path)]
    payload = getattr(model, "payload", None)
    if payload is None or payload.geometry is None:
        data = _payload(world_path, ".lst")
        payload = dscontainer.Payload("geometry", data)
        payload.geometry = dslistgeometry.decode_directory(data)
    cells = _part(notes, files, found.map, "map",
                  "No l1.rgd is beside this world, so its cells are numbered "
                  "and not placed on the map by name.", _map) or {}
    hidden = _part(notes, files, found.changes, "signs",
                   "No l1.mut is beside this world, so the Finish sign of the "
                   "last lap is drawn over the Checkpoint sign.",
                   lambda p: _last_lap(payload.data, p)) or frozenset()
    scene, left_out = _cells(payload.geometry, hidden, cells, found.name)
    if left_out:
        notes[LEFT_OUT] = ("The Finish sign (%d triangles) is not drawn: the "
                           "game shows it in place of the Checkpoint sign on "
                           "the last lap. Show only l1.lst to see it."
                           % left_out)

    images = []
    if not found.pages:
        notes["textures"] = ("No l1.4x4 is beside this world, so its surfaces "
                             "have their baked light and no picture.")
    else:
        pages = dspages.pages_for(world_path, payload)
        images.extend(pages.tracks)
        if pages.tracks:
            files.append(found.pages)
        else:
            notes["textures"] = "l1.4x4 did not read: %s" % pages.reason

    races = _part(notes, files, found.races, "race layouts",
                  "No .ngp is beside this world, so there are no routes, "
                  "traffic paths, or start positions.",
                  lambda p: dsraces.parse(_payload(p, ".ngp"))) or []
    meshes, placed, picture = _objects(found, races, notes, files)
    base = len(scene.meshes)
    for mesh in meshes:
        scene.add_mesh(mesh)
    for i, (index, matrix) in enumerate(placed):
        scene.place(base + index, matrix, "prop[%d]" % i,
                    mesh_extras={"srcsdk.object_role": "prop"})
    if picture is not None:
        images.append(picture)
        scene.material_wrap[picture.label] = ("clamp", "clamp")

    sky, pictures = _sky(found, notes, files)
    for mesh in sky:
        scene.place(scene.add_mesh(mesh), None, "sky[%s]" % mesh.name,
                    mesh_extras={"srcsdk.object_role": "sky"})
    images.extend(pictures)
    if sky:
        scene.material_wrap[dstrack.SKY_PANORAMA] = ("repeat", "clamp")
        scene.material_wrap[dstrack.SKY_CAP] = ("repeat", "clamp")

    ground = _part(notes, files, found.ground, "ground",
                   "No l2.nob is beside this world, so its collision cannot "
                   "be shown.",
                   lambda p: dstrack.parse_ground(_payload(p, ".nob"))) or []
    places = _part(notes, files, found.ground_map, "ground map",
                   "No l2.rgd is beside this world, so the cells of its "
                   "collision are numbered.", _map) if ground else None
    for record in ground:
        at = (places or {}).get(record.index)
        label = "%d,%d" % at if at else "%d" % record.index
        mesh = dstrack.ground_mesh(record, "ground " + label)
        if mesh.triangles:
            scene.place(scene.add_mesh(mesh), None, "collision[%s]" % label,
                        mesh_extras={"srcsdk.object_role": "collision"})
    scene.absorb(dsraces.scene(found.name, races))
    scene.material_alpha = _coverage(images)
    scene.single_sided = _single_sided(scene)
    notes[NOT_DRAWN[0]] = NOT_DRAWN[1]
    return Track(scene, images, races, notes, files, found.name)


def without_logical(scene):
    """A copy without the lines and points, for a bundle that states them as
    records (`logical`) instead."""
    out = mesh_mod.Scene(name=scene.name)
    slots = {}
    for i, (index, matrix, label) in enumerate(scene.placements()):
        extras = scene.mesh_extras_for(i) or {}
        if extras.get("srcsdk.object_role") == LOGICAL:
            continue
        if index not in slots:
            slots[index] = out.add_mesh(scene.meshes[index])
        out.place(slots[index], matrix, label, extras=scene.extras_for(i),
                  mesh_extras=extras)
    for name in ("material_wrap", "material_alpha"):
        setattr(out, name, dict(getattr(scene, name, None) or {}))
    out.single_sided = getattr(scene, "single_sided", frozenset())
    return out
