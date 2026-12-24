"""srcsdk.codecs.gcstatic — the GameCube half of Burnout 2's `.pss`.

`PSSStaticWorld`, its tables, its textures, and its prop placements are the
structure `codecs.pss` reads on every platform. Two things are GameCube's own,
and both are here: the **resident render object**, and the **material's draw
state with its second texture**. Counts are over the 60 `.pss` of the two
retail builds, forward and reverse, unless a line says otherwise.

The resident render object
--------------------------
The record *is* a `model.gxworld` geometry header, with its center zero and
its positions in floats, followed by what the array it sits in adds
[observed]::

    sky, backdrop, water   64 bytes   the header alone
    chevron                72 bytes   + RwBool mabChevronExists[2]
    instance, lit, prop   128 bytes   +64 radius, +68 fade start, +72 fade end,
                                      +76 a second size, +80 center[3],
                                      +92 rotation speed, 32 unread zero bytes

The stride is the only one that lets every record of the array read, on every
array longer than one (200 arrays). A chevron is one header with one draw
record per slot that exists, where PS2 keeps two render objects: 56 of them
draw two, 8 draw one, and the flags agree on all 64. The values at +64 to +76
are PS2's, object for object [decoded, APTL].

Every object decodes: 60 sky, 830 backdrops, 32 transparent backdrops, 16
water, 120 chevron draws, 866 instances, 84 lit instances, 228 props.
Instanced objects carry no color array; the instance's own color lights them.

What a material states
----------------------
`PSSMaterial` is 64 bytes here as on PS2, but its first three words are not GS
registers [observed on all 4,448 materials of the NTSC-U build]::

    +0   u64   zero
    +8   u8    constant alpha, 0xFF = opaque     PS2's `ALPHA_1.FIX` doubled
    +52  u32   RwTexture *, the alpha plane      `Alpha_<name of mpTexture>`
    +60  u32   RwTexture *, an environment map   specular, water, reflective

**The alpha plane.** World textures are CMPR, which has one bit of alpha, so a
texture that needs more ships a second I4 raster named `Alpha_` plus its own
name, and the material names both. 1,478 materials do, every pointer resolves,
and every name matches. The planes are often half the color's size.

**The blend state is `mxProperties` and the constant alpha**, and the retail
NTSC-U executable states the rule: the material setter that ends at 0x800F797C
tests these masks in this order and sets blending and `GXSetAlphaCompare`
[observed in the instructions; the GX and RenderWare names are inferred from
the argument patterns]::

    0x00000040                    blending off
    0x70E40080                    source alpha, alpha GREATER a threshold:
                                  64 with 0x08000000, else 250/255 of the
                                  constant alpha
    constant alpha below 0xFF     source alpha, no test
    0x08000A00                    source alpha, alpha GREATER 0
    anything else                 blending off
    0x08008000 also turns depth writes off, as on PS2

The alpha being tested and blended comes out of the material's pipeline, and
half of the pipelines never look at the picture (`reads_texture_alpha`).

PS2 writes `ALPHA_1` and `TEST_1` beside the same properties word, so the two
can be compared: 4,413 of the 4,446 materials that pair by name over the 30
NTSC-U tracks blend the same way. The other 33 are 23 wires (0x8000), drawn
with blending off here, and ten materials the discs flag differently.
The bloom class 0x4000 is drawn by another routine that was
not read; it is called blended here because PS2's registers are [inferred].

Read-only.
"""
import struct

from ..model import gxworld

PLACED_STRIDE = 128
CHEVRON_STRIDE = 72
CHEVRON_EXISTS = 64
MATERIAL_ALPHA_TEXTURE = 52
MATERIAL_ENVIRONMENT = 60

#: The masks of the material setter, in its order (module docstring).
FORCED_OPAQUE_BIT = 0x00000040
TESTED_BITS = 0x70E40080
LOW_THRESHOLD_BIT = 0x08000000
BLENDED_BITS = 0x08000A00
#: Not one of them: drawn in the post-specular pass, blended on PS2.
BLOOM_BIT = 0x00004000


def constant_alpha(state_word):
    """The material's constant alpha, 0..255, from the word at +8."""
    return (state_word >> 24) & 0xFF


def reads_texture_alpha(properties):
    """Whether the material's pipeline takes any alpha from its picture.

    The loader picks one of fourteen pipelines from the properties, asking in
    this order (0x800FA91C), and each sets its own TEV stages. These end on
    the constant alpha alone: the water and specular worlds, whose pictures use
    alpha as the mask of the highlight, the reflective glass, the lit copies,
    and anything forced opaque. The rest multiply the constant by the
    texture's alpha.
    """
    if properties & BLENDED_BITS:
        return True
    if properties & 0xF4004000:
        return not properties & FORCED_OPAQUE_BIT
    if properties & 0x03E00000:             # water, specular
        return False
    if properties & 0x00100000:             # glass
        return True
    if properties & 0x00080000:             # reflective
        return False
    if properties & 0x00040000:             # prelit copies
        return not properties & FORCED_OPAQUE_BIT
    return not properties & 0x00002000      # lit copies


def alpha_state(properties, state_word):
    """`("BLEND" | "MASK" | "OPAQUE", cutoff)` for one GameCube material.

    A tested material whose constant alpha is below full is both, tested and
    see-through: `"BLEND"` with a cutoff. Both the test and its reference are
    scaled by the constant, so the cutoff is the texture's own alpha either
    way. The cutoff is the smallest texture alpha that passes, as 0..1. Where
    the pipeline reads no texture alpha the constant passes its own test, and
    nothing is cut out.
    """
    alpha = constant_alpha(state_word)
    if properties & FORCED_OPAQUE_BIT:
        return "OPAQUE", None
    if properties & TESTED_BITS and reads_texture_alpha(properties):
        threshold = 64 if properties & LOW_THRESHOLD_BIT else 250
        return ("BLEND" if alpha < 0xFF else "MASK"), (threshold + 1) / 255.0
    if alpha < 0xFF or properties & (BLENDED_BITS | BLOOM_BIT):
        return "BLEND", None
    return "OPAQUE", None


def alpha_textures(w):
    """`{RwTexture file pointer: alpha plane's Texture}` the materials state.

    Keyed by the color texture's own pointer. A texture two materials pair
    differently is left out; the corpus holds none.
    """
    if w.endian != ">" or w.base is None:
        return {}
    by_pointer = dict((w.base + t.offset, t) for t in w.rw_textures)
    out, clash = {}, set()
    for material in getattr(w, "materials", None) or ():
        pointer, = struct.unpack_from(
            ">I", w.blob, material.offset + MATERIAL_ALPHA_TEXTURE)
        plane = by_pointer.get(pointer)
        if plane is None or not material.texture:
            continue
        if out.setdefault(material.texture, plane) is not plane:
            clash.add(material.texture)
    for pointer in clash:
        del out[pointer]
    return out


def _array(w, pointer, count, stride):
    """`[(record offset, Geometry)]`, or None when any record is not one."""
    offset = w.offset_of(pointer)
    if offset is None or count <= 0:
        return []
    out = []
    for i in range(count):
        at = offset + i * stride
        try:
            out.append((at, gxworld.read_geometry(w.blob, at, w.offset_of, 0,
                                                  len(w.blob))))
        except gxworld.GxWorldError:
            return None
    return out


def read_objects(w, make, arrays):
    """Fill `w.objects` from the GameCube records. True when they were read.

    `make(kind, index, record_offset)` builds a `codecs.pss.RenderObject`;
    `arrays` is `(kind, pointer, count, placed)` per table, in the order the
    PS2 reader walks them. Nothing is kept unless every table reads, because a
    layout that fits some arrays and not others is not this layout.
    """
    if w.endian != ">":
        return False
    objects = []
    for kind, pointer, count, placed in arrays:
        stride = (PLACED_STRIDE if placed else CHEVRON_STRIDE
                  if kind == "chevron" else gxworld.HEADER_SIZE)
        found = _array(w, pointer, count, stride)
        if found is None:
            return False
        for i, (at, geometry) in enumerate(found):
            for draw in geometry.draws:
                index = i * 2 + draw.index if kind == "chevron" else i
                obj = make(kind, index, at)
                obj.gx = (geometry, draw)
                obj.nice_number = draw.material
                obj.data_offset = draw.list_offset
                obj.pipeline = None
                if draw.material < len(w.materials):
                    obj.gx_pipeline = w.materials[draw.material].pipeline_name()
                if placed:
                    obj.radius, obj.fade_start, obj.fade_end = \
                        struct.unpack_from(">3f", w.blob, at + 64)
                    obj.rotation_speed, = struct.unpack_from(">f", w.blob,
                                                             at + 92)
                objects.append(obj)
    w.objects.extend(objects)
    return bool(objects)


def object_mesh(w, obj, name, texture=""):
    """One resident object's mesh, or None when no attribute layout fits."""
    geometry, draw = obj.gx
    try:
        mesh = gxworld.build_mesh(w.blob, geometry, draw, name=name,
                                  materials=[texture] if texture else [])
    except gxworld.GxWorldError as exc:
        obj.undecoded_reason = str(exc)
        return None
    finally:
        geometry.release()
    return mesh


def raster_loader(w, raster, plane=None):
    """A callable that decodes one GX raster, or None where none can be.

    `preview.ImageTrack` calls it when the picture is looked at: a track holds
    two hundred rasters, and a third of them are planes nothing draws alone.
    """
    from ..model import pixels as px

    def readable(r):
        kind = px.GX_KIND.get(r.gx_format) if r is not None else None
        return bool(kind and r.pixels_offset) and r.pixels_offset \
            + px.gx_payload_size(r.width, r.height, kind) <= len(w.blob)

    def pixels(r):
        return px.gx_rgba(w.blob, r.pixels_offset, r.width, r.height,
                          r.gx_format, palette_offset=r.palette_offset,
                          palette_format=r.gx_palette_format)

    if not readable(raster):
        return None
    if plane is None or not readable(plane.raster):
        return lambda: pixels(raster)
    q = plane.raster
    return lambda: with_alpha_plane(pixels(raster), raster.width,
                                    raster.height, pixels(q), q.width, q.height)


def plane_note(plane):
    from ..model import pixels as px
    q = plane.raster
    if q is None or q.gx_format not in px.GX_KIND:
        return (" Its alpha plane %s has no raster to read, so the alpha here "
                "is the color raster's own." % plane.name)
    return (" Alpha from %s (%s, %dx%d), which the material names beside it."
            % (plane.name, px.GX_FORMAT_NAME[q.gx_format], q.width, q.height))


def with_alpha_plane(rgba, width, height, plane, plane_width, plane_height):
    """`rgba` with its alpha replaced by an intensity plane of any size.

    The two rasters are sampled separately by the console, each filtered at
    its own resolution, so a smaller plane is stretched with the same bilinear
    weights and a wrapping edge rather than by repeating its texels.
    """
    out = bytearray(rgba)
    if (plane_width, plane_height) == (width, height):
        out[3::4] = plane[0::4]
        return bytes(out)
    values = plane[0::4]
    columns = [_taps(x, width, plane_width) for x in range(width)]
    rows = {}
    for y in range(height):
        y0, y1, fy = _taps(y, height, plane_height)
        for r in (y0, y1):
            if r not in rows:
                line = values[r * plane_width:(r + 1) * plane_width]
                rows[r] = [line[a] * (1.0 - f) + line[b] * f
                           for a, b, f in columns]
        top, low, g = rows[y0], rows[y1], 1.0 - fy
        out[(y * width) * 4 + 3:((y + 1) * width) * 4:4] = bytes(
            [int(a * g + b * fy + 0.5) for a, b in zip(top, low)])
    return bytes(out)


def _taps(i, size, source):
    """`(texel, next texel, weight)` for output `i` of `size` over `source`."""
    at = (i + 0.5) * source / size - 0.5
    low = int(at // 1)
    return low % source, (low + 1) % source, at - low
