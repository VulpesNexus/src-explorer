"""srcsdk.model.b2lighting — how Burnout 2 lights the copies that store no color.

Most of a Burnout 2 track is prelit: a world vertex and an `mpInstanced`
placement each carry their own color. Two kinds of copy do not. `mpLitInstanced`
and `mpPropObjects` place meshes with normals and no color, and give each copy
one float instead, its intensity. The game lights them by vertex::

    color = ambient + directional * intensity * max(-(L . N), 0)

* ``ambient`` and ``directional`` come from the current `PSSSceneInformation`,
  unscaled. With the weather off that is state 0. With it on, the game blends
  states 1 and 2 by the amount of rain.
* ``L`` is `light_direction` of the static world's header, the way the light
  travels, as stored.
* ``N`` turns with the copy: the game projects ``L`` on the copy's three axes,
  each brought to unit length, and takes the dot product in the mesh's space.
* ``intensity`` scales the directional term only. The ambient term is the floor.
* The specular color plays no part.

1.0 is the texture as painted, so the result is in the world's own unity: 128 on
PlayStation 2.

Read from two executables that agree [decoded]:

* Xbox, retail NTSC-U. The vertex shader at 0x0033E238 computes it. The code at
  0x000C3180 uploads its constants: it takes the intensity from byte 28 of the
  record (0x000C335B) and halves both colors, which the stage's MODULATE2X
  doubles back. The callers for lit instances (0x000912E3 and 0x00091D68) and
  for props (0x00091448) all ask for the intensity. 0x0008CD50 copies the colors
  out of the header and 0x0008BF2A the direction.
* PlayStation 2, prototype of 2002-08-05. The microprogram `ilxform2` computes it
  (instructions 90 to 112). `_IL2UpdateCode` takes the intensity from the same
  byte, and `_IL2DispatchCode` sends the two colors as stored. The microprogram
  adds 65536 to the color, which leaves 1/128 in the lowest bit. Retail changes
  six of its instructions, all of them which normals are loaded for a batch's
  third and fourth groups, which the prototype read from the second.

The Xbox code, run on records drawn from the 30 NTSC-U tracks, gives this
function's answer to within rounding: on 720 of their 4,284 lit instances, which
18 of the tracks have, and on 608 of their 2,441 props. Every lit object (42)
and prop (114) of a build has normals and no colors, in all 180 `.pss` of six
builds on three consoles [observed].

`krLightYScale`, which halves the direction's height, belongs to the specular
pass of the world and not to these copies [decoded].
"""
import math

#: The scene state in force while the weather is off.
CLEAR_WEATHER = 0
#: What 1.0 is in a PlayStation 2 color.
UNITY = 128.0


def _unit(axis):
    length = math.sqrt(sum(c * c for c in axis))
    return tuple(c / length for c in axis) if length > 0 else tuple(axis)


def local_light(transform, light_direction):
    """`light_direction` in the space of a mesh placed by `transform`."""
    return tuple(sum(a * b for a, b in zip(_unit(transform[i:i + 3]),
                                           light_direction))
                 for i in (0, 3, 6))


def lit_colours(mesh, transform, environment, intensity=1.0,
                state=CLEAR_WEATHER, unity=UNITY):
    """`[(r, g, b)]`, one per vertex, in the world's unity.

    `transform` is the placement's twelve floats: three axes, then the position.
    `environment` is `knowledge.resolve.static_world_environment`'s answer.
    None when the mesh has no normals or the environment states no such light:
    the game has no path for either, so there is no color to give.
    """
    environment = environment or {}
    states = environment.get("states") or ()
    direction = environment.get("light_direction") or ()
    if not mesh.normals or len(direction) < 3 or state >= len(states):
        return None
    ambient = states[state]["ambient"][:3]
    directional = [c * intensity for c in states[state]["directional"][:3]]
    x, y, z = local_light(transform, direction[:3])
    out = []
    for n in mesh.normals:
        facing = max(-(x * n[0] + y * n[1] + z * n[2]), 0.0)
        out.append(tuple(
            max(0, min(255, int((a + d * facing) * unity + 0.5)))
            for a, d in zip(ambient, directional)))
    return out
