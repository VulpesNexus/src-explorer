"""srcsdk.model.b2reflection — how Burnout 2 draws its reflective materials.

A material with `mxProperties` 0x00080000 wears a picture of the sky that no
vertex says how to lay out: the PlayStation 2 and Xbox meshes hold a position, a
normal, and a color. The game works the coordinate out for every vertex and
every frame. With ``D`` the unit vector from the camera to the vertex and ``R``
the direction it leaves in::

    R = D - 2 (N . D) N
    c = the cosine between R and the camera's right axis, seen from above
    u = 0.5 + a c
    v = 0.5 - 0.5 R.y

Everything is in world space. The picture repeats in both directions. Turning
the camera moves it, not only driving.

PlayStation 2 takes its square roots with an approximation that runs up to 8.9
percent long, so its picture stretches a little at the edges; the exact root is
used here. With the approximation put in, this is the program's own answer on
3,200 vertices to four places [decoded].

The consoles differ in ``a`` and in ``c`` [decoded]:

* PlayStation 2: ``a`` is 0.25, and ``c`` is a true cosine, so the picture's
  middle half is all that is seen.
* Xbox: ``a`` is 0.5. The shader takes both of its two-part dot products with
  the z part counted twice (``.xz`` in a three-part instruction), so ``c`` is
  (x X + 2 z Z) / sqrt(x x + 2 z z) and can pass 1.

`highlight` is the light the same pass adds where the material's specularity is
above zero. It shows through the picture's alpha::

    color = 2 texture vertex + 2 texture.alpha highlight          0 to 1

with `highlight` = scene specular color * specularity * max(D . M, 0) ^
glossiness, and ``M = 2 (N . L) N - L`` for the light's direction ``L``. The
Xbox takes ``L`` from the `.pss` as stored; PlayStation 2 first halves its
height and brings it back to unit length (`krLightYScale`).

Where such a material is also see-through, the highlight closes it: opacity is
FIX + (1 - FIX) * amount * texture.alpha on Xbox, with `amount` the highlight
before its color [decoded]. PlayStation 2 stores the amount, doubled, in the
vertex alpha; the later pass that turns it into a color was not traced.

**PlayStation 2 kept the rule to the end.** `eTS_Reflective`, shader 2 of
Burnout 3, Revenge, and Dominator, is the same calculation in a new program:
instructions 109 to 178 of the one at 0x00481DD0 in Burnout 3 retail NTSC-U
(SLUS-21050), and of its culling twin at 0x004803F0. The first 46 of them, up
to the two square roots, are byte for byte in all 27 PlayStation 2 executables
of those games that hold a track renderer. `CB3TrackRenderer::ReallySetMaterial`
(0x0026B2F0) picks the program from a table by shader and sends it the camera's
position and the x and z of its right axis [decoded 2026-12-23]. Such a mesh
holds no coordinates, and until then it was drawn in one point of its picture.

**Xbox kept it with one change.** The program at 0x003E8B10 of Burnout 3 retail
NTSC-U, whole in all 14 Xbox executables of Burnout 3 and Revenge that hold a
track renderer, divides the camera's axis by the same weighted length as ``R``::

    c = (x X + 2 z Z) / (sqrt(x x + 2 z z) sqrt(X X + 2 Z Z))

so ``c`` stays within 1 [decoded 2026-12-23]. The code at 0x00039874, shader 2
of the table at 0x00039D34, sends 0.5 and 1 for the two constants. The meshes do
hold coordinates there, for every Xbox track mesh is of one vertex format, and
this program does not read them.

**The Xbox 360 works it out at every pixel**, with ``a`` 0.5 and ``c`` the plain
cosine, z counted once [decoded 2026-12-23]. It is the pixel program at file
offset 0x21928 of the Revenge prototype's `B4Extern.pe`, the one of the world's
that takes `gCameraRight`, and case 2 of `CB4TrackRenderer::SetMaterial` sends it
0.5 and 1. Its meshes hold coordinates that are not read, as on Xbox.

A GameCube mesh does carry coordinates. They are an artist's: steps of 1/256
that repeat panel by panel, and neither the position nor the normal explains
them [observed, APTL, 45 meshes]. Its renderer uses them as they are:
of the 31 calls of `GXSetTexCoordGen2` in the retail NTSC-U executable
(0x801293C4), one asks for the normal, at 0x800FC990, and only the two functions
that draw cars call that; every other one takes the stored coordinates
[decoded 2026-12-23].

Read from both [decoded]:

* Xbox, retail NTSC-U: vertex shader 0x0033F798, pixel shader 0x0033F970, and
  the constants uploaded at 0x000C53C0.
* PlayStation 2: `G3_Gen_ADC_G`, instructions 57 to 254, the same in all 13
  builds held (five retail, three demos, and five prototypes), and
  `SetCurrentMaterial` in the prototype of 2002-08-05 (0x002412C8), which sends
  the camera's position, its right axis, and the light.
"""
import math

PS2, XBOX = "ps2", "xbox"
#: Burnout 3 and Revenge on Xbox.
XBOX_LATER = "xbox 2004"
X360 = "x360"
#: Half the width of the picture a turn through 180 degrees covers.
SPREAD = {PS2: 0.25, XBOX: 0.5, XBOX_LATER: 0.5, X360: 0.5}


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _unit(v):
    length = math.sqrt(_dot(v, v))
    return tuple(c / length for c in v) if length else tuple(v)


def _away(vector, normal):
    """`vector` mirrored by the surface: it arrives, and this is how it goes."""
    twice = 2.0 * _dot(vector, normal)
    return tuple(c - twice * n for c, n in zip(vector, normal))


def texture_coordinate(position, normal, eye, right, console=PS2):
    """`(u, v)` of one vertex.

    `right` is the camera's right axis; its height is dropped, as the game
    drops it.
    """
    away = _away(_unit(tuple(p - e for p, e in zip(position, eye))), normal)
    x, z = _unit((right[0], right[2]))
    depth = 1.0 if console in (PS2, X360) else 2.0
    across = math.sqrt(away[0] ** 2 + depth * away[2] ** 2)
    if console == XBOX_LATER:
        across *= math.sqrt(x * x + depth * z * z)
    turn = (away[0] * x + depth * away[2] * z) / across if across else 0.0
    return 0.5 + SPREAD[console] * turn, 0.5 - 0.5 * away[1]


def highlight(position, normal, eye, light_direction, specular, specularity,
              glossiness, console=PS2):
    """`(r, g, b)`, 0 to 1, before the picture's alpha and the doubling."""
    if specularity <= 0.0:
        return 0.0, 0.0, 0.0
    light = tuple(light_direction[:3])
    if console == PS2:
        light = _unit((light[0], light[1] * 0.5, light[2]))
    mirrored = tuple(-c for c in _away(light, normal))
    facing = _dot(_unit(tuple(p - e for p, e in zip(position, eye))), mirrored)
    amount = specularity * max(facing, 0.0) ** glossiness
    return tuple(c * amount for c in specular[:3])
