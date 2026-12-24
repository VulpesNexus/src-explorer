"""srcsdk.codecs.b1blend — how Burnout 1 on PlayStation 2 draws its track.

A `.psw` of Burnout 1 names a texture for each draw and no material, so nothing
beside the picture says whether it is solid, cut out, or see-through. The
renderer does, and it does so once for everything [decoded: `CRenderWorld::
Render`, 0x1BDF40 in the 2001-09-12 prototype, which kept its names; the retail
NTSC-U one at 0x27C000 runs the same loops with the same constant]:

* A unit's `StreamPVS` lists its draws in two runs, `numVisibleMaterialsOpaque`
  from slot 0 and `numVisibleMaterialsAlpha` from `alphaMaterialOffset`, and
  the second is drawn after the first. The shared objects come last.
* `PRIM` has blending on for all three, and `ALPHA_1` is 0x44, source alpha
  over destination: the value `setInitialRenderState` picks, which every other
  routine that changes it puts back.
* `TEST_1` is 0x5140B for all three: alpha at least 64 of 128, and a texel that
  fails still writes its color but not its depth.

So the texture's own alpha does the rest. Where it is full, blending changes
nothing. Where it is at least half, the surface hides what is behind it, and
below that it only tints. A viewer draws a surface one way or the other, so
`material_alpha` answers the nearest:

    OPAQUE       no texel of the picture is clearer than 224 of 255, or the
                 first run draws it and nothing falls below half
    MASK, half   some texels fall below half and enough of the rest are solid,
                 or the first run draws it
    BLEND        anything else: a pane or a shadow

GameCube sorts the same pictures into named groups (`codecs.b1gcworld`), which
settled the share. Of the second run's 63 pictures on seven tracks that are not
solid, its 45 cut-outs have 44% to 100% solid texels among the visible. The
seven panes and shadows among its 18 others have no solid texel, or none below
half; the last eleven are signs and road markings, cut out here.

**The sky, the skyline, the water, and the chevrons blend by their picture too**
(`scenery_alpha`). They are RenderWare clumps from the `.pss`, and the game sets
only their fog, depth, and culling (`CSky::RenderAfterWorld`, 0x164130 in the
prototype, 0x164F10 in the retail NTSC-U program). Blending is RenderWare's own
choice, made for each material [decoded]:

* PlayStation 2: `_rwRabinsBridgeNodeCode` (0x24BE40 in the prototype) turns it
  on where the picture's raster format holds alpha, or the material's color is
  not solid. The same 75 instructions stand in all six held programs, at
  0x245400 in the retail NTSC-U one. All 571 rasters of the `.pss` files are of
  format 5, which holds alpha, and every scenery material is solid.
* Xbox: setting a texture turns it on by the picture's own alpha flag
  (0x2446C in the retail NTSC-U program), which the water states.
* GameCube: RenderWare's start turns it on (0x8010ACF8 in the retail NTSC-U
  program), and its state routine only changes the factors.

So the sea of `EU2` and `EU3`, an even 57% to 83%, is see-through on all three.
It also hides what is behind it: the same routine turns the depth test and the
depth write on before the water (render states 6 and 8, at 0x164174).

**A mesh that names no texture is never drawn.** No draw list of any unit of
the 16 NTSC-U tracks names one of the 261, while all 22,425 that wear a texture
are in their own unit's list [observed]. GameCube skips the same records.
"""
FIRST, SECOND = 1, 2
#: `AREF` 64 on a scale where 128 is full.
CUTOFF = 64 / 128.0
FULL, CLEAR = 224, 24
#: The least share of solid texels among the visible ones of a cut-out.
SOLID_SHARE = 0.4
#: The most soft texels of a cut-out that nothing tests (`scenery_alpha`).
SOFT_SHARE = 0.1


def draw_runs(world, unit):
    """`{mesh index: {FIRST, SECOND}}` of the unit's own row, the last one."""
    from . import psw
    if not unit.pvs_rows:
        return {}
    at = unit.offset + world.layout.pvs
    opaque = world.blob[at + psw.B1_PVS_NUM_OPAQUE]
    alpha = world.blob[at + psw.B1_PVS_NUM_ALPHA]
    start = world.blob[at + psw.B1_PVS_ALPHA_OFFSET]
    runs = {}
    for slot, mesh in unit.pvs_rows[-1][1].items():
        if slot < opaque:
            runs.setdefault(mesh, set()).add(FIRST)
        if start <= slot < start + alpha:
            runs.setdefault(mesh, set()).add(SECOND)
    return runs


def is_drawn(world, unit, mesh):
    """Whether the game can draw `mesh`: it wears a texture or a list has it."""
    return bool(mesh.material_name) or not unit.pvs_rows \
        or mesh.index in draw_runs(world, unit)


def declare(alpha, run):
    """`(mode, cutoff)` for a picture's alpha bytes, 0 to 255, and its run."""
    if not alpha or min(alpha) >= FULL:
        return "OPAQUE", None
    below = min(alpha) < 255 * CUTOFF
    if run == FIRST:
        return ("MASK", CUTOFF) if below else ("OPAQUE", None)
    clear = sum(1 for a in alpha if a < CLEAR)
    solid = sum(1 for a in alpha if a >= FULL)
    seen = len(alpha) - clear
    if below and solid >= SOLID_SHARE * seen > 0:
        return "MASK", CUTOFF
    return "BLEND", None


def scenery_alpha(images):
    """`{picture name: (mode, cutoff)}` for the pictures of the clumps, which
    RenderWare blends by their alpha on all three consoles. One is a cut-out
    only where that alpha is on or off: a third of the billboards behind `USA4`
    (`ecbackg2`) is haze."""
    out = {}
    for track in images:
        if not track.rgba:
            continue
        alpha = bytes(track.rgba[3::4])
        said = declare(alpha, SECOND)
        soft = sum(1 for a in alpha if CLEAR <= a < FULL)
        out[track.label] = (("BLEND", None) if said[0] == "MASK"
                            and soft > SOFT_SHARE * len(alpha) else said)
    return out


def material_alpha(world, shared=()):
    """`{texture name: (mode, cutoff)}` for a PlayStation 2 world.

    `shared` names the textures of the shared objects, which are drawn last. A
    picture both runs draw counts as the second's, where it can be seen through.
    """
    runs = dict.fromkeys(shared, SECOND)
    for unit in world.places():
        named = draw_runs(world, unit)
        for mesh in unit.meshes:
            if mesh.material_name and mesh.index in named:
                runs[mesh.material_name] = max(
                    runs.get(mesh.material_name, FIRST), *named[mesh.index])
    out = {}
    for name, run in runs.items():
        track = world.world_textures.get(name)
        rgba = track.rgba if track is not None else None
        if rgba:
            out[name] = declare(rgba[3::4], run)
    return out
