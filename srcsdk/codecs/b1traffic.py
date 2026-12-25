"""srcsdk.codecs.b1traffic — the vehicles of a Burnout 1 traffic library.

`codecs.tra` finds the clumps of a PlayStation 2 library and `codecs.gctra`
those of the GameCube one. This module says which vehicle each clump is, puts
its wheels on, and names what every mesh wears.

Which vehicle
-------------
Both executables hold one table of 34 names, 256 bytes apart, and the index is
the vehicle id [decoded: `SLUS_203.07` file offset 0x1FE030, GBOE `main.dol`
0x8017B0C0; the 2001-09-12 PlayStation 2 prototype has the same 34].

* **PlayStation 2** indexes by that id: high clumps at +20, low ones at +156,
  boxes at +292. The word before each table is not part of it, and +16 is the
  shadow [observed: the box of every vehicle held is its geometry's].
* **GameCube** keeps the 17 the game draws, high clumps in slots 2 to 18 and
  low ones in 19 to 35, in the order of a table at 0x801B1390 that sends an id
  to its slot and every other id to the sedan [decoded: the loader at
  0x8008B4A0]. Slot 0 is the shadow and slot 1 an `RwTexDictionary` of 48
  textures. Boxes are at +0x90 and radii at +0x228.

PlayStation 2 has 18 because `pickup` is there twice, with the same geometry.
Near and far, 33 of the 34 models GameCube keeps have PlayStation 2's
triangles, material for material; `tk_en` differs by a sliver in two meshes.
A far model wears a 64-pixel copy of its skin on PlayStation 2, named with the
first letter replaced (`_axi` for `taxi`); GameCube holds those copies as well
and its far materials name the near skin [observed].

What a mesh wears
-----------------
A material with a texture inside the file names it. PlayStation 2 keeps every
one inside. GameCube's wheels and undersides point past the end of the file,
at `misc/texture.dic`: the game unpacks that dictionary into an
arena at 0x81333000 before anything else, so the first texture is at
0x813430B0 and the third at 0x81345AD0, and reproducing the allocator from the
dictionary's own sizes gives both [decoded: the call at 0x800ADBA0, 65
textures; the names match what PlayStation 2 states for the same meshes]. The
shadow's texture is null there; it wears `shadow` of the same dictionary, which
PlayStation 2 states and the GameCube executable looks up [inferred].

Glass (kind 7 at `RpMaterial` +28) names no texture. The game puts its own
`carglass` on it [decoded: `CTrafficSystem::InitFromTRAFile` of the 2001-09-12
prototype], and GameCube's loader sets it to white at alpha 64 whatever the
material says (0x80086614), which is what PlayStation 2 stores. Kind 5 is the
pipeline that multiplies the vehicle's own color in. The car pipeline takes alpha from the vertex and
not from the texture for everything else, so nothing but glass is see-through
[decoded: 0x800BF764 against 0x800BFBA0].

Read-only: nothing here writes.
"""
import struct

from ..model import mesh as mesh_mod
from ..model import rwgcinstance
from . import rwgeometry

VEHICLES = (
    "", "mbike", "scooter", "coma", "comold", "sedan", "taxie", "taxius",
    "taxio", "pol_e", "pol_us", "pol_o", "pickup", "pickup", "pick_ti",
    "farm_tk", "van", "minibus", "luton1", "luton2", "vaneuro", "busus",
    "buse", "buso", "winebag", "tk_usn", "tk_en", "tk_on", "cablong",
    "cabover", "flatbed", "payload", "contain", "tanker")
#: The vehicle ids of GameCube's 17 slots, in slot order.
GC_ORDER = (3, 5, 6, 7, 12, 16, 20, 21, 22, 25, 26, 28, 29, 30, 31, 32, 33)
GC_HIGH, GC_LOW, GC_BOXES, GC_RADII = 2, 19, 0x90, 0x228
GC_DICTIONARY = 1
#: Textures of `misc/texture.dic`, by their address in the game's arena.
GC_SHARED = {0x813430B0: "wheels", 0x81345AD0: "undersde"}

MATERIAL_COLOR, MATERIAL_KIND = 4, 28
KIND_PAINTED, KIND_GLASS = rwgeometry.PIPELINE_PAINTED_TRAFFIC, 7
GLASS = (255, 255, 255, 64)
WHEELS, SHADOW = "wheels", "shadow"


def model_name(index):
    """`03 coma`: the id keeps the two pickups apart."""
    name = VEHICLES[index] if 0 <= index < len(VEHICLES) else ""
    return ("%02d %s" % (index, name)).strip()


def gamecube_slot(slot):
    """Which vehicle one of the 36 slots of a GameCube library is of."""
    if slot in (0, GC_DICTIONARY):
        return SHADOW if not slot else "textures"
    far = slot >= GC_LOW
    return model_name(GC_ORDER[slot - (GC_LOW if far else GC_HIGH)]) + (
        ", distant model" if far else "")


def attach_gamecube(lib):
    """Fill `lib` with the vehicles and textures of `lib.gc_native`."""
    from . import tra
    pointers = lib.gc_native["container"]["pointers"]
    lib.models = []
    for k, index in enumerate(GC_ORDER):
        model = tra.Gen0TrafficModel(index, pointers[GC_HIGH + k],
                                     pointers[GC_LOW + k],
                                     4 * (GC_HIGH + k), 4 * (GC_LOW + k))
        model.name = model_name(index)
        model.box_offset = GC_BOXES + 24 * k
        model.radius, = struct.unpack_from(">f", lib.blob, GC_RADII + 4 * k)
        lib.models.append(model)
    lib.gen0_shadow = pointers[0]
    atomics = {}
    for item in lib.gc_native["atomics"]:
        atomics.setdefault(item["slot"], []).append(item["local"])
    lib.gc_atomics = {model.high: atomics.get(GC_HIGH + k, [])
                      for k, model in enumerate(lib.models)}
    lib.gc_atomics.update((model.low, atomics.get(GC_LOW + k, []))
                          for k, model in enumerate(lib.models))
    lib.gc_atomics[lib.gen0_shadow] = atomics.get(0, [])
    for model in lib.models:
        model.atomics = lib.gc_atomics[model.high]
    for texture in _dictionary(lib, pointers[GC_DICTIONARY]):
        lib.textures.setdefault(texture.name, texture)


def _dictionary(lib, pointer):
    """The `RwTexture`s of an `RwTexDictionary`, in list order."""
    from . import tra
    head = lib.offset_of(pointer)
    if head is None or lib.blob[head] != 6:
        return
    head += 8
    link, seen = _word(lib, head), set()
    while lib.offset_of(link) not in (None, head) and link not in seen:
        seen.add(link)
        texture = tra._texture_at(lib, link - 8, "skin")
        if texture is not None:
            yield texture
        link = _word(lib, lib.offset_of(link))


def attach_station(lib):
    """Collect the textures the clumps of a PlayStation 2 library name."""
    from . import tra
    from ..model import rwinstance
    roles = {"mpWheelsTexture": "wheel", "mpUndersideTexture": "underside"}
    for field, pointer in lib.gen0_textures.items():
        ref = tra._texture_at(lib, pointer, roles.get(field, "gloss"))
        if ref is not None and not ref.name.strip():
            # The two gloss rasters carry a blank name; the header's own field
            # name (`mpNormalGlossRaster`) is what they are called.
            ref.name = field[2:].replace("Raster", "")
        if ref is not None:
            lib.textures.setdefault(ref.name, ref)
    clumps = [(p, m.index) for m in lib.populated_models
              for p in (m.high, m.low)] + [(lib.gen0_shadow, None)]
    for pointer, owner in clumps:
        for atomic in rwinstance.walk_clump(lib.blob, lib.endian,
                                            lib.offset_of, pointer):
            for material in _station_materials(lib, atomic):
                texture = tra._texture_at(
                    lib, _word(lib, lib.offset_of(material)), "skin")
                if texture is None:
                    continue
                held = lib.textures.setdefault(texture.name, texture)
                if owner is not None and owner not in held.owners:
                    held.owners.append(owner)


def _station_materials(lib, atomic):
    from ..model import rwinstance
    if atomic.geometry is None:
        return []
    return rwinstance.mesh_materials(lib.blob, lib.endian, atomic.geometry,
                                     lib.rel)


def _word(lib, at):
    return struct.unpack_from(lib.endian + "I", lib.blob, at)[0] \
        if at is not None and 0 <= at <= len(lib.blob) - 4 else 0


def material_state(lib, material):
    """`(texture name, (r, g, b, a), kind)` of an `RpMaterial` pointer."""
    from . import tra
    at = lib.offset_of(material)
    if at is None or at + MATERIAL_KIND + 4 > len(lib.blob):
        return "", (255, 255, 255, 255), 0
    color = tuple(lib.blob[at + MATERIAL_COLOR:at + MATERIAL_COLOR + 4])
    kind = _word(lib, at + MATERIAL_KIND)
    if kind == KIND_GLASS:
        return (rwgeometry.GLASS_TEXTURE,
                GLASS if lib.family == tra.FAMILY_GEN0_GC else color, kind)
    shared = (GC_SHARED.get(_word(lib, at))
              if lib.family == tra.FAMILY_GEN0_GC else None)
    if shared:
        return shared, color, kind
    texture = lib.offset_of(_word(lib, at))
    if texture is None or texture + 48 > len(lib.blob):
        return "", color, kind
    name = lib.blob[texture + 16:texture + 48].split(b"\0")[0]
    return name.decode("ascii", "replace"), color, kind


def is_painted(lib, model):
    """True when a material of the vehicle takes the vehicle's own color."""
    from . import tra
    pointers = (
        [r["material_pointer"] for local in lib.gc_atomics.get(model.high, ())
         for r in local["records"]] if lib.family == tra.FAMILY_GEN0_GC else
        [p for atomic in model.atomics for p in _station_materials(lib, atomic)])
    return any(material_state(lib, p)[2] == KIND_PAINTED for p in pointers)


def _station_meshes(lib, clump):
    """`(atomic index, transform, [(Mesh, material pointer)])` per atomic."""
    from . import tra
    from ..bin import ps2dma
    from ..model import ps2mesh, rwinstance
    for atomic in rwinstance.walk_clump(lib.blob, lib.endian, lib.offset_of,
                                        clump):
        if atomic.geometry is None or not rwinstance.is_persistent(
                lib.blob, lib.endian, atomic.geometry):
            continue
        materials, found = _station_materials(lib, atomic), []
        for entry in rwinstance.entries(
                lib.blob, lib.endian, atomic.geometry,
                atomic.geometry + lib.base, lib.rel, len(lib.blob)):
            try:
                mesh = ps2mesh.build_mesh(
                    lib.blob, ps2dma.walk(lib.blob, entry.data, entry.span,
                                          path="tra/clump",
                                          resolve=lib.offset_of),
                    lib.endian, colour_carries_adc=False, lit=True)
            except (tra.OutOfBounds, tra.BinaryError):
                continue
            if mesh.vertices:
                found.append((mesh, materials[entry.index]
                              if entry.index < len(materials) else 0))
        yield atomic.index, _placement(lib, atomic.atomic), found


def _cube_meshes(lib, clump):
    for index, local in enumerate(lib.gc_atomics.get(clump, ())):
        found = []
        for record in local["records"]:
            keys, faces = {}, []
            for command in record["commands"]:
                rows = [keys.setdefault(tuple(i), len(keys))
                        for i in command["indices"]]
                faces += [mesh_mod.Triangle(*(rows[i] for i in t), 0)
                          for t in command["triangles"]]
            found.append((mesh_mod.Mesh(
                vertices=[tuple(local["positions"][k[0]]) for k in keys],
                normals=[tuple(local["normals"][k[1]]) for k in keys],
                uvs=[[tuple(local["uvs"][k[2]]) for k in keys]],
                triangles=faces), record["material_pointer"]))
        yield index, _placement(lib, lib.offset_of(local["atomic"])), found


def _placement(lib, atomic):
    """The atomic's frame, composed up its parents, or None if it has none."""
    from ..bin.binio import BinaryError
    try:
        return rwgcinstance.frame_transform(lib.blob, atomic, lib.offset_of,
                                            lib.endian)
    except BinaryError:
        return None


def clump_scene(lib, clump, name, tag=None):
    """One clump with every atomic where its frame puts it."""
    from . import rcx, tra
    scene = mesh_mod.Scene(name=name)
    if lib.base is None or not clump:
        return scene
    far = "1" if (tag or {}).get("srcsdk.lod_level") else ""
    reader = (_cube_meshes if lib.family == tra.FAMILY_GEN0_GC
              else _station_meshes)
    for atomic, transform, found in reader(lib, clump):
        states = [material_state(lib, pointer) for _mesh, pointer in found]
        wheel = bool(states) and all(s[0] == WHEELS for s in states)
        for k, ((mesh, _pointer), (texture, color, kind)) in enumerate(
                zip(found, states)):
            if clump == lib.gen0_shadow:
                texture = SHADOW
            role = tra.KIND_WHEEL if wheel else tra.KIND_LOD
            mesh.name = "%s/%s%s[%d]%s" % (name, role, far, atomic,
                                           ".%d" % k if k else "")
            mesh.materials = [texture] if texture else []
            extras = {"srcsdk.object_role": role, "srcsdk.object_slot": atomic,
                      "srcsdk.texture": texture,
                      rcx.MATERIAL_COLOUR: tuple(c / 255 for c in color),
                      rcx.TEXTURED: bool(texture)}
            if kind == KIND_PAINTED:
                extras[mesh_mod.PAINTED] = True
            if kind == KIND_GLASS:
                extras[rwgeometry.MESH_ROLE] = "glass"
            extras.update(tag or {})
            scene.place(scene.add_mesh(mesh), transform, label=mesh.name,
                        mesh_extras=extras)
            # A wheel's faces are squares and its picture's alpha is the round
            # tire, so that one keeps its alpha, as a race car's wheels do.
            if texture not in ("", SHADOW, WHEELS, rwgeometry.GLASS_TEXTURE):
                scene.material_alpha[texture] = ("OPAQUE", .5)
    return scene


def fleet_scene(lib):
    """Every vehicle where its own clump puts it, and the shared shadow.

    They all stand on the origin, as a Burnout 2 library's do: the file states
    no place for a vehicle, because the game spawns them. `codecs.tra` parks
    them side by side (`model.lineup`). Each one's distant
    model comes with it, marked as an alternate: the game draws one or the
    other.
    """
    scene = mesh_mod.Scene(name="traffic fleet")
    parts = [model_scene(lib, model, low) for model in lib.populated_models
             for low in ((False, True) if model.low else (False,))]
    parts.append(clump_scene(
        lib, lib.gen0_shadow, SHADOW,
        {"srcsdk.asset_kind": "traffic-library", "srcsdk.model": SHADOW,
         "srcsdk.object_role": SHADOW, "srcsdk.lod_level": 0}))
    for part in parts:
        scene.absorb(part)
        scene.material_alpha.update(part.material_alpha)
    return scene


def model_scene(lib, model, low=False):
    """One vehicle: its near clump, or the far one."""
    return clump_scene(lib, model.low if low else model.high, model.short_name,
                       dict({"srcsdk.asset_kind": "traffic-library",
                             "srcsdk.model": model.short_name,
                             "srcsdk.model_index": model.index,
                             "srcsdk.lod_level": int(low)},
                            **({mesh_mod.ALTERNATE: mesh_mod.DISTANT}
                               if low else {})))
