"""srcsdk.model.skydome — the sky a Generation 2/3 track is drawn under.

No track file holds a sky mesh. `CB4SkyDomeRenderer` builds a unit dome around
the camera from seven definitions compiled into the executable and draws it
with the gradient and cloud textures of the track's `ENVIRO.DAT`
(`Reversing/Documentation/RENDERER_GAP_MATRIX.md`, section 2). This module
puts those pieces together as ordinary meshes.

* **The definitions** are `maDefinitions`, *observed*: 32 bytes each,
  byte-identical in the July 2005 Revenge prototype and the January 2007
  Dominator prototype. Components 0 to 2 (lower and upper backdrop, clouds)
  are the sky a player sees; 3 to 5 are the environment map's copy and 6 is
  empty.
* **The geometry** is `skylighting.initialize_sky_component` and
  `sky_component_strips`, *decoded* from the sky VU1 program and held to
  native captures there.
* **The gradient's picture is not the track's own**, it is painted from it
  (`painted_gradient`). The 32 by 32 sheet in `ENVIRO.DAT` holds the sky's
  colors from top to bottom twice, away from the sun in its left half and
  toward it in its right, and a round glow in its alpha.
* **The color** is the track's: `CB4SliceEnvironmentStruct` (Revenge and
  Dominator, in `GAMEDATA.BGD`) states a sky and a cloud color and intensity
  per track slice, and `skylighting.prepare_sky_submission` gives the
  arithmetic, `texel * color/128 * (intensity >> 1)/128`. Slices blend as the
  car drives; the first one is used here. A track that states none (Burnout 3
  and Legends) is drawn untinted.

**PSP has a box instead** (`box`, 2026-12-23): Legends and Dominator draw a
lid and four sides from five pictures of their own, below.

The dome is **camera relative**, like a Burnout 2 track's own sky object: it
has no place in the world, and a viewer draws it around the eye.
"""
import math
import struct

from . import mesh as mesh_mod
from . import skylighting

#: `maDefinitions[0..2]`: start, end, (opaque word), pole, U span, top V,
#: bottom V, then the strip and band counts, the UV mode, and the blend flag.
DEFINITIONS = (
    ("lower", bytes.fromhex("000000000000803f00000000000080bf0000803f0000443f0000823f200c0000")),
    ("upper", bytes.fromhex("000000000000803f000000000000803f0000803f0000443f0000803c200c0000")),
    ("clouds", bytes.fromhex("000000000000403f010000000000803f000000400000803f00000000400c0001")),
)
GRADIENT, CLOUDS = "sky gradient", "sky clouds"
UNITY = 128.0


def dome(component):
    """One component as a `Mesh`: the inside of the dome, world axes, y up."""
    name, record = DEFINITIONS[component]
    packet = skylighting.initialize_sky_component(
        record, component=component, retained_binding=bytes(16))
    vertices, uvs, triangles = [], [], []
    for strip in skylighting.sky_component_strips(packet):
        base = len(vertices)
        # The selected camera columns, with the camera's axes the world's: which
        # world axis each of the strip's own x and z runs along.
        (ax, sx), (az, sz) = strip.camera_xz_columns
        for (x, y, z), uv in zip(strip.positions, strip.uv):
            point = [0.0, y * strip.y_scale, 0.0]
            point[ax] += sx * x
            point[az] += sz * z
            vertices.append(tuple(point))
            uvs.append(uv)
        for i in range(len(strip.positions) - 2):
            a, b, c = base + i, base + i + 1, base + i + 2
            if len({vertices[a], vertices[b], vertices[c]}) == 3:
                triangles.append(_inward(vertices, a, b, c))
    return mesh_mod.Mesh(name="sky %s" % name, vertices=vertices, uvs=[uvs],
                         triangles=triangles,
                         materials=[CLOUDS if name == "clouds" else GRADIENT],
                         color_unity=UNITY)


#: The game's own size for the painted sky, and the sheet it paints from.
PAINTED, SHEET = (64, 32), (32, 32)
#: `initial_player_environment`: where the game holds the sheet's columns
#: still. It is the middle of the first one; the sunward half is 0.5 on.
STILL_PHASE = 1.0 / 64.0


def painted_gradient(rgba, direction):
    """The 64 by 32 sky the dome wears, from the track's sheet and sun.

    `RenderBackdropTexture` (July 2005 Revenge prototype, 0x002A75B8), through
    `skylighting.backdrop_sprite_plan`, in three steps: the column away from
    the sun over everything, the sheet's alpha as a mask with its glow moved to
    the sun's bearing and height, then the column toward the sun blended by
    that mask. The GS states are `ALPHA_1` 0x2A, 0x6A, and 0x54
    (`srcexplorer.view3d.backdropmap`), sampled bilinearly and repeated.
    Wrapped around the dome as it is, the sheet put a hard edge down the sky.
    """
    width, height = SHEET
    prepared = tuple(-c for c in direction[:3])
    if prepared[0] == 0.0 and prepared[2] == 0.0:
        prepared = (0.0, prepared[1], 1.0)      # a sun straight up has no bearing
    u, v = skylighting.sky_lookup_coordinates(prepared)
    row = [0.0] * 20
    row[16], row[17], row[18] = u, v, STILL_PHASE

    def sample(s, t, channels):
        x, y = s * width - 0.5, t * height - 0.5
        x0, y0 = math.floor(x), math.floor(y)
        fx, fy = x - x0, y - y0
        out = []
        for c in channels:
            at = [rgba[((y0 + j) % height * width + (x0 + i) % width) * 4 + c]
                  for j in (0, 1) for i in (0, 1)]
            out.append((at[0] * (1 - fx) + at[1] * fx) * (1 - fy)
                       + (at[2] * (1 - fx) + at[3] * fx) * fy)
        return out

    plain, glow, sunward = skylighting.backdrop_sprite_plan(row)
    across, down = PAINTED
    out = bytearray(across * down * 4)
    for (corners, uv) in zip(glow.corners, glow.uv):
        (_x0, y0), (_x1, y1) = corners
        (u0, v0), (u1, v1) = uv
        for y in range(int(y0), int(y1)):
            base_v = plain.uv[0][0][1] + y / float(down)
            far = sample(plain.uv[0][0][0], base_v, (0, 1, 2))
            near = sample(sunward.uv[0][0][0], base_v, (0, 1, 2))
            t = v0 + (v1 - v0) * (y - y0) / (y1 - y0)
            for x in range(across):
                mask = sample(u0 + (u1 - u0) * x / across, t, (3,))[0] / 255.0
                at = (y * across + x) * 4
                for c in range(3):
                    out[at + c] = int(far[c] + (near[c] - far[c]) * mask + 0.5)
                out[at + 3] = 255
    return across, down, bytes(out)


def _inward(vertices, a, b, c):
    """The triangle wound so that its face looks at the camera."""
    p, q, r = vertices[a], vertices[b], vertices[c]
    u = [q[i] - p[i] for i in range(3)]
    v = [r[i] - p[i] for i in range(3)]
    normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
              u[0] * v[1] - u[1] * v[0])
    middle = [p[i] + q[i] + r[i] for i in range(3)]
    outward = sum(normal[i] * middle[i] for i in range(3)) > 0
    return mesh_mod.Triangle(a, c, b, 0) if outward else mesh_mod.Triangle(a, b, c, 0)


def tint(colour, intensity):
    """`color/128 * (intensity >> 1)/128`, the solid sky's modulation."""
    return tuple(c / UNITY * ((int(intensity) >> 1) / UNITY) for c in colour)


def slice_tints(row):
    """`(sky rgb, cloud rgb, cloud alpha)` of one `CB4SliceEnvironmentStruct`."""
    return (tint(row["mau8SkyBloomColourRGB"], row["mu8SkyColourIntensity"]),
            tuple(c / UNITY for c in row["mau8CloudColourRGB"]),
            (int(row["mu8CloudIntensity"]) >> 1) / UNITY)


#: What a track that states no slice environment is drawn with. The cloud
#: alpha is the intensity both held defaults give (`prepare_sky_bloom`: 128).
UNTINTED = ((1.0, 1.0, 1.0), (1.0, 1.0, 1.0), 0.5)


def faded(rgba, alpha):
    """RGBA bytes with their alpha scaled: the clouds' own coverage."""
    out = bytearray(rgba)
    out[3::4] = bytes(min(255, int(a * alpha + 0.5)) for a in out[3::4])
    return bytes(out)


def meshes(tints=UNTINTED, gradient=True, clouds=True):
    """The components whose texture the track has, painted with its color."""
    sky, cloud, _alpha = tints
    out = []
    for component in range(len(DEFINITIONS)):
        is_cloud = component == 2
        if not (clouds if is_cloud else gradient):
            continue
        mesh = dome(component)
        paint = tuple(c * UNITY for c in (cloud if is_cloud else sky))
        mesh.colors = [paint] * len(mesh.vertices)
        out.append(mesh)
    return out


# ------------------------------------------------------------- the PSP box --
#: **The sky of Legends and Dominator is a box**, 10 units across, from 5 above
#: the camera to 0.5 below it, its sides square to the world's axes. *Decoded*
#: from the Legends prototype of 2005-06-06: 72 vertices of u, v, x, y, z at
#: BOOT.BIN 0x427AD0, a model matrix of three unit rows and the camera's
#: position (0x55000), and five slots that take the file's pictures 0, 3, 2, 4,
#: 1 (0x54B88). The vertices are the same bytes in the 13 plain executables
#: held of both titles, and Dominator's own constructor (PAL, 0xA610C) fills
#: its slots in the same order. It cuts each triangle in four first, which
#: moves nothing. No fog falls on it: the prototype's camera setup writes fog
#: off (0x6B02C) before the sky, the track turns it on after, and
#: `mrSkyFogIntensity` is 0 in all 481 PSP files.
#:
#: `side: ((x, z) at u 0, (x, z) at u 1)`; v runs from the top down. The right
#: edge of each picture continues in the next one's left edge: of the 27 files
#: whose edges tell the 12 arrangements apart, this one fits best on 27.
BOX_SIDES = (("sky side -x", (-5.0, -5.0), (-5.0, 5.0)),
             ("sky side +z", (-5.0, 5.0), (5.0, 5.0)),
             ("sky side +x", (5.0, 5.0), (5.0, -5.0)),
             ("sky side -z", (5.0, -5.0), (-5.0, -5.0)))
BOX_TOP = "sky top"
BOX_HIGH, BOX_LOW, BOX_FLOOR = 5.0, -0.5, -5.0
#: What closes the box below its pictures: 72 more vertices, drawn without one
#: (they wear the five pictures only while the game takes its environment map).
GROUND = "sky ground"
#: Legends paints the ground flat, material color 0x404040, and shows the
#: pictures as they are (texture function 0x103, replace). Dominator halves
#: what is behind the ground (blend, source by 0 and destination by 0x7F7F7F)
#: and multiplies the pictures by a material color of 0x7F7F7F (0x100).
LEGENDS_GROUND, LEGENDS_PAINT = (64, 64, 64, 255), 1.0
DOMINATOR_GROUND, DOMINATOR_PAINT = (0, 0, 0, 128), 127.0 / 255.0


def box_point(side, u, v):
    """Where the texture coordinate (u, v) of one picture stands."""
    if side == BOX_TOP:
        return (-5.0 + 10.0 * u, BOX_HIGH, -5.0 + 10.0 * v)
    a, b = next(row[1:] for row in BOX_SIDES if row[0] == side)
    return (a[0] + (b[0] - a[0]) * u,
            BOX_HIGH + (BOX_LOW - BOX_HIGH) * v,
            a[1] + (b[1] - a[1]) * u)


def _quad(name, material, corners, uv, paint):
    # At a unit half-width, like the dome: around the eye a size shows
    # nothing, and a viewer draws every sky at one scale.
    corners = [tuple(c / BOX_HIGH for c in corner) for corner in corners]
    mesh = mesh_mod.Mesh(name=name, vertices=corners, uvs=[uv],
                         materials=[material], color_unity=UNITY)
    mesh.triangles = [_inward(corners, 0, 1, 2), _inward(corners, 0, 2, 3)]
    mesh.colors = [(paint * UNITY,) * 3] * 4
    return mesh


def box(names, paint=1.0):
    """The `Mesh`es of the PSP sky whose pictures are in `names`, and the
    ground under them."""
    uv = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    out = [_quad(side, side, [box_point(side, *c) for c in uv], uv, paint)
           for side in [BOX_TOP] + [row[0] for row in BOX_SIDES]
           if side in names]
    if not out:
        return []
    ground = [[(x, BOX_FLOOR, z) for x, z in
               ((-5.0, -5.0), (5.0, -5.0), (5.0, 5.0), (-5.0, 5.0))]] + [
        [(a[0], BOX_LOW, a[1]), (b[0], BOX_LOW, b[1]),
         (b[0], BOX_FLOOR, b[1]), (a[0], BOX_FLOOR, a[1])]
        for _side, a, b in BOX_SIDES]
    out += [_quad("%s %d" % (GROUND, i), GROUND, corners, uv, 1.0)
            for i, corners in enumerate(ground)]
    return out


def box_sky(blob, env):
    """`([Mesh], {material: (width, height, rgba)})` of a PSP file."""
    from . import enviro
    # Only the later layout holds a sixth picture, and its game paints both
    # the ground and the sides another way (above).
    flares = enviro.PSP_TEXTURES[-1] in env.textures
    held = textures(blob, env, [(side, side) for side in
                                [BOX_TOP] + [row[0] for row in BOX_SIDES]])
    meshes_ = box(held, DOMINATOR_PAINT if flares else LEGENDS_PAINT)
    if meshes_:
        held[GROUND] = (1, 1, bytes(DOMINATOR_GROUND if flares
                                    else LEGENDS_GROUND))
    return meshes_, held


#: Every material a sky's meshes name, on any platform.
NAMES = frozenset((GRADIENT, CLOUDS, BOX_TOP, GROUND)
                  + tuple(row[0] for row in BOX_SIDES))


def mode(name, rgba):
    """How a sky's material meets what is behind it: `OPAQUE` or `BLEND`."""
    if name == CLOUDS:
        return "BLEND"
    return "BLEND" if name == GROUND and rgba[3] < 255 else "OPAQUE"


def wrap(name):
    """`(s, t)`: the dome's gradient goes around, a box side ends at its
    edges (texture wrap 0x101), and the clouds repeat."""
    return {GRADIENT: ("repeat", "clamp"),
            CLOUDS: ("repeat", "repeat")}.get(name, ("clamp", "clamp"))


#: The `CGtTexture` members of `ENVIRO.DAT` the visible dome samples.
MEMBERS = (("mpGradientTexture", GRADIENT), ("mpCloudTexture", CLOUDS))


def textures(blob, env, members=MEMBERS):
    """`{material: (width, height, rgba)}` of the visible sky's textures."""
    from . import gen2track
    out = {}
    for index, (member, name) in enumerate(members):
        at = env.textures.get(member)
        if not at:
            continue
        try:
            texture = gen2track.Texture(index, at, blob, be=env.big_endian, native=True)
            rgba = texture.rgba(blob)
        except (ValueError, struct.error, IndexError):
            continue
        if rgba:
            out[name] = (texture.width, texture.height, bytes(rgba))
    return out
