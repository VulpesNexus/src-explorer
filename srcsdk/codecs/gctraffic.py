"""srcsdk.codecs.gctraffic — Burnout 2's GameCube traffic library.

`codecs.tra` refused this file's records for years on one number. The header
is PS2's and so is every field of `TrafficCarStructure`, to the offset; the
record is **3,904 bytes instead of 3,840**, because the port appended 64
[observed: the vehicle id, the radius, and the counts of all 26 records match
PS2's at that stride, and 90% of every field that varies does].

::

    +16   u32[8]    wheel objects, by `mnWheelID`; PS2 has one and picks the
                    face with a sampler. The six that are not null are the six
                    ids the fleet uses, and object i's UVs lie in tile
                    (i & 3, i >> 2) of the atlas, PS2's rule
    +48   RwTexture *   the wheel atlas
    +64   record[26]    3,904 bytes each
          +20  mpLODObjects[3]      one object a tier, `mnNumLODObjects` draws
          +44  mpFlyingObjects[3]   an array of objects, one a piece
          +3840 u32[6]              a second object for each of the six, with
                                    positions alone; it is drawn by neither
                                    the viewer nor an export, and what the
                                    game draws with it is not established

The **object** is 72 bytes: a `model.gxworld` geometry header, a pointer to its
materials, and a word that is 1 on every object [observed, 251 of 251; it is
not the number of materials]. Positions are s16/512, normals s8/64, UVs
s16/1024, and each attribute has its own index size. An LOD object holds the
whole tier, one draw for each PS2 render object; a flying object holds one
piece. All 570 draws of the two retail files walk to their padding and submit
the count they declare.

The **material** is 28 bytes, one row a draw, the words PS2 keeps in its render
object at +16 to +43 [observed: the first six words equal PS2's on every draw
of all 65 LOD objects]::

    float[4] color    u32 ALPHA low word    u32 TEST    u32 mesh id

The mesh id is PS2's with its bits spread out: 1, 2, 4, and 0x100 become
0x10000, 0x20000, 0x40000, and 0x01000000 [observed, same draws]. 0x01000000 is
glass: PS2 clears the texture bit on exactly those draws, and they are a flat
color with the vehicle's opacity although they have UVs.

Skins and the atlas are CMPR, in the raster extension the tracks use
(`codecs.gcstatic`). Read-only: nothing here writes a library.
"""
import struct
import types

from ..core import preview
from ..model import gxworld, gsstate
from ..model import mesh as mesh_mod
from . import gcstatic

RECORD_SIZE = 3904
NUM_MODELS = 26
HEADER_SIZE = 64 + NUM_MODELS * RECORD_SIZE
WHEEL_TEXTURE = 48
OBJECT_SIZE = 72
MATERIALS = gxworld.HEADER_SIZE        # u32 pointer, then a word that is 1
MATERIAL_SIZE = 28
GLASS_ID = 0x01000000

#: The native raster extension, past the 52-byte `RwRaster`. Burnout 1's holds a
#: palette too: its format at +68 and its pointer at +84.
RASTER_FORMAT, RASTER_PALETTE, RASTER_PIXELS, RASTER_END = 64, 76, 80, 84
B1_PALETTE_FORMAT, B1_PALETTE = 68, 84


def attach_raster(lib, texture):
    """Give a `TrafficTexture` its GameCube raster, or the reason it has none."""
    at = texture.raster_offset
    if at + RASTER_END + 4 > len(lib.blob):
        texture.native_refusal = "the raster has no GameCube extension"
        return
    code, = struct.unpack_from(">I", lib.blob, at + RASTER_FORMAT)
    palette, pixels = struct.unpack_from(">2I", lib.blob, at + RASTER_PALETTE)
    palette_format = None
    if lib.generation == 0:
        palette, = struct.unpack_from(">I", lib.blob, at + B1_PALETTE)
        palette_format, = struct.unpack_from(">I", lib.blob,
                                             at + B1_PALETTE_FORMAT)
    raster = types.SimpleNamespace(
        width=texture.width, height=texture.height, gx_format=code,
        pixels_offset=lib.offset_of(pixels),
        palette_offset=lib.offset_of(palette),
        gx_palette_format=palette_format)
    if gcstatic.raster_loader(lib, raster) is None:
        texture.native_refusal = ("the raster's GX format 0x%02X or its pixels "
                                  "did not resolve" % code)
        return
    texture.native = raster


def image(lib, texture):
    from ..model import pixels as px
    raster = texture.native
    return preview.ImageTrack(
        label=texture.name, width=texture.width, height=texture.height,
        rgba=gcstatic.raster_loader(lib, raster), obj=texture,
        note="GameCube %s, tiled; %s"
             % (px.GX_FORMAT_NAME[raster.gx_format],
                "the shared wheel atlas" if texture.role == "wheel"
                else "this vehicle's own skin"))


def read_object(lib, offset):
    """`(Geometry, [(color, alpha, test, mesh id)])` of one object."""
    geometry = gxworld.read_geometry(lib.blob, offset, lib.offset_of, 0,
                                     len(lib.blob))
    pointer, = struct.unpack_from(">I", lib.blob, offset + MATERIALS)
    at, count = lib.offset_of(pointer), len(geometry.draws)
    if at is None or at + count * MATERIAL_SIZE > len(lib.blob):
        raise gxworld.GxWorldError("the material rows are outside the file")
    rows = []
    for i in range(count):
        f = struct.unpack_from(">4f3I", lib.blob, at + i * MATERIAL_SIZE)
        rows.append((f[:4], f[4], f[5], f[6]))
    return geometry, rows


def draws(lib, model, levels=(0,), include_flying=True, include_wheels=False):
    """`(kind, level, index, geometry, draw, material, transform)` per draw.

    The counterpart of `tra.render_blocks`, with its rules: a group whose count
    is zero draws nothing whatever its pointer holds, and an object that needs
    a placement the record does not give is left out.
    """
    from . import tra
    if lib.base is None:
        return
    for level in levels:
        if level >= tra.NUM_LOD_LEVELS:
            continue
        groups = [(tra.KIND_LOD, model.lod_objects[level],
                   1 if model.num_lod_objects[level] > 0 else 0)]
        if include_flying:
            groups.append((tra.KIND_FLYING, model.flying_objects[level],
                           model.num_flying_objects[level]))
        if include_wheels and 0 <= model.wheel_id < 8:
            groups.append((tra.KIND_WHEEL,
                           lib.header_pointers[model.wheel_id],
                           model.num_wheels))
        for kind, pointer, count in groups:
            base = lib.offset_of(pointer)
            for k in (tra.held(lib, kind, count) if base is not None else ()):
                transform = tra._placement(model, kind, k)
                if transform is False:
                    continue
                try:
                    geometry, materials = read_object(
                        lib, base + (k * OBJECT_SIZE
                                     if kind == tra.KIND_FLYING else 0))
                except (gxworld.GxWorldError, struct.error):
                    continue
                for draw, material in zip(geometry.draws, materials):
                    yield (kind, level, draw.index if kind == tra.KIND_LOD
                           else k, geometry, draw, material, transform)


def _state(kind, material):
    """What the viewer reads about one draw, under PS2's keys."""
    from . import rcx, tra
    color, alpha, test, mesh_id = material
    if kind == tra.KIND_WHEEL:
        return {}
    return {rcx.MATERIAL_COLOUR: tuple(color),
            rcx.TEXTURED: not mesh_id & GLASS_ID,
            "srcsdk.gs_alpha_1":
                alpha | max(0, min(255, int(color[3] * 128))) << 32,
            "srcsdk.gs_test_1": test}


def model_scene(lib, model, levels=(0,), include_flying=True,
                include_wheels=False):
    """One vehicle, labeled, tagged, and placed as `tra.model_scene` does it."""
    from . import tra
    scene = mesh_mod.Scene(name=model.short_name or "traffic")
    wheel = None
    for kind, level, index, geometry, draw, material, transform in draws(
            lib, model, levels, include_flying, include_wheels):
        role = kind if level == 0 else "%s%d" % (kind, level)
        label = "%s/%s[%d]%s" % (
            model.short_name, role, index,
            ".%d" % draw.index if kind != tra.KIND_LOD and draw.index else "")
        tag = tra._placement_identity(lib, model, kind, level, index)
        tag.update(_state(kind, material))
        tag.update(tra.paint_state(model, kind, index, material[3] >> 16))
        names = tra._mesh_materials(lib, model, kind)
        if tag.get("srcsdk.textured") and gsstate.transparency(
                tag["srcsdk.gs_alpha_1"], tag["srcsdk.gs_test_1"]) == "OPAQUE":
            for name in names:
                scene.material_alpha[name] = ("OPAQUE", .5)
        if kind == tra.KIND_WHEEL and wheel is not None:
            at = wheel
        else:
            try:
                mesh = gxworld.build_mesh(lib.blob, geometry, draw, label,
                                          names)
            except gxworld.GxWorldError:
                continue
            at = scene.add_mesh(mesh)
            if kind == tra.KIND_WHEEL:
                wheel = at
        scene.place(at, transform, label=label, mesh_extras=tag)
    return scene
