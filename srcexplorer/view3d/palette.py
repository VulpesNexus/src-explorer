"""EXPLORE surface. Colors and default visibility for a drawn scene — one
owner, both renderers.

Two renderers draw the same scene (a GPU one and a software fallback), and the
fastest way to get a viewport that lies is to let each pick its own colors.
So the mapping from *what the SDK says a surface is* to *what it looks like*
lives here once, takes a :class:`SceneData` and returns plain numbers.

Three rules, all of them taken from the incumbent rather than invented:

**A material's fallback color is its texture's mean, when it has one.** That is
``knowledge.resolve.average_colour``. The textured viewport samples decoded
pixels wherever UV0 and a raster are both available; the mean keeps surfaces
readable while pixels load or when a mesh has no UV0. A material that resolved
nothing gets a *deliberately
fabricated* hue instead, and the difference is reported rather than hidden --
the current Explorer prints "*N of M faces from their own texture … the rest
wear a placeholder hue*" and so does this one.

**A shadow proxy is hidden by default.** ``semantics.explorer.roles`` marks the
``shadow`` role hidden with the reason recorded, because on 16 of 22 Burnout 2
cars the shadow shell is *wider than the body* — so a viewport that draws it
in body color shows a silhouette that is not the car's. The first proof of
concept drew it, in the same gray, with no way to switch it off.

**And a surface's opacity is the file's byte.** Not a legibility floor over
it: a viewport that changes a value it displays is a MOCK by this package's
own vocabulary, and the clamp this module used to apply overrode 114 of the
268 glass placements in the retail Burnout 3 corpus (register row RC-V5).

**A detachable part is dimmed, not recolored.** ``roles.DETACHABLE`` maps to a
dim style whose stated purpose is that "dimming says *this comes off*".
"""
from __future__ import annotations

import colorsys
import math

#: Materials that resolved no raster take a hue from this ring. It is
#: deliberately not a gradient of the surface color: a placeholder must look
#: like a placeholder, and two adjacent panels wearing invented colors should
#: be obviously distinct so a person can see the *assignment* even when the
#: paint is unknown.
#:
#: **The intent is the incumbent's; none of the numbers is** (register row
#: RC-V11). The ring these were written beside is
#: ``srcsdk/tools/viewport.py`` ``_MAT_HUES``, which holds **six RGB tuples**
#: -- these are **eight HSV hue scalars**, and no value is carried across, so
#: the sentence that said "reproduced from" was a citation its own source did
#: not support. Nothing supports the eight. They were chosen here, and a
#: chosen placeholder needs no evidence, only the admission that it is one.
#:
#: The saturation is held low. A fully saturated placeholder on a 30-triangle
#: indicator lens is the brightest thing on screen, which inverts the
#: emphasis: the eye goes to the one surface the tool knows *least* about.
PLACEHOLDER_HUES = (0.58, 0.09, 0.33, 0.78, 0.47, 0.16, 0.66, 0.02)
PLACEHOLDER_SATURATION = 0.26
PLACEHOLDER_VALUE = 0.70

#: How far a dimmed (detachable) surface is blended toward the background.
#: 0.62 in the incumbent, kept.
DIM_BLEND = 0.62


def collision_rgb(material: str) -> tuple:
    """``tasks_scene.collision_rgb``: one owner for the view and the glTF
    export."""
    from srcexplorer.adapter import tasks_scene                # noqa: PLC0415
    return tasks_scene.collision_rgb(material)


def material_colors(data) -> dict[str, tuple[float, float, float]]:
    """``{material name: (r, g, b)}`` in 0..1.

    A material whose ``rgb`` came from a real raster keeps it. One that bound
    nothing takes a placeholder hue keyed on its position, so the same file
    always produces the same colors and a screenshot is reproducible.

    A surface the game draws without a texture is the light baked into it and
    nothing else, so its material is white: 396,000 triangles of Burnout 3 and
    later wore a placeholder's tint until 2026-12-23, whole houses among them.
    """
    out: dict[str, tuple[float, float, float]] = {}
    placeholder = 0
    bare = {row.name for row in data.materials if row.state == "untextured"}
    if bare:
        baked = {p.index for p in data.parts if getattr(p, "prelit", False)}
        bare -= {b.material for b in data.batches
                 if b.kind == "tri" and b.part not in baked}
    for row in data.materials:
        if row.state == "bound" and row.has_raster:
            out[row.name] = row.rgb
        elif row.name in bare:
            out[row.name] = (1.0, 1.0, 1.0)
        elif row.name.startswith("collision"):
            out[row.name] = collision_rgb(row.name)
        else:
            hue = PLACEHOLDER_HUES[placeholder % len(PLACEHOLDER_HUES)]
            placeholder += 1
            out[row.name] = colorsys.hsv_to_rgb(
                hue, PLACEHOLDER_SATURATION, PLACEHOLDER_VALUE)
    return out


def paint_report(data) -> tuple[int, int]:
    """``(faces wearing a real texture colour, faces total)``.

    The number behind the incumbent's status sentence. It is a *binding check*:
    a body panel that resolves to its own texture takes that texture's color,
    and one bound to the wrong image is obvious at a glance — but only if the
    view says how much of what you are looking at is real.
    """
    bound = {r.name for r in data.materials
             if r.state == "bound" and r.has_raster}
    painted = total = 0
    for b in data.batches:
        if b.kind != "tri":
            continue
        faces = b.count // 3
        total += faces
        if b.material in bound:
            painted += faces
    return painted, total


def default_visible(data) -> set[int]:
    """Every placement — the renderer's seed before the filter is applied.

    **This used to be the filter**, and it was the wrong owner and the wrong
    rule. It returned everything whose ``role`` or ``mesh_role`` was not in
    ``HIDDEN_BY_DEFAULT = {"shadow"}``, and an audit measured that **no SDK
    producer emitted that string**: ``srcsdk.object_role`` took
    ``body``/``bodypart``/``wheel`` (`codecs.bgvmodel`) and
    ``lod``/``flying``/``wheel`` (`codecs.tra`), and ``srcsdk.mesh_role`` comes
    from ``model.carbuild.MESH_ROLES``, which has no ``shadow`` key. The only
    place the value ever appeared was a hand-built test fixture. So the rule
    matched nothing on any real asset and reported that nothing was hidden --
    right, for a reason that was not true.

    Register row RC-V2 made the data answer: `codecs.rcx` states ``shadow`` on
    5 of retail ``CLASSIC.RCX``'s 34 placements and `codecs.pss` names its
    eight arrays, so the string is now one a real file carries. The owner is
    still not this function -- one vocabulary, in
    ``semantics.explorer.classify``, reached through the layer model.

    The filter is now ``adapter.tasks_layers``, which maps each part's role
    onto the SDK's own taxonomy and takes the default state and its reason from
    ``semantics.explorer.roles.DEFAULTS``. This stays as the renderer's seed so
    a renderer handed a scene with no viewport draws it, and the viewport
    overrides it with the role model on the next line.
    """
    return {p.index for p in data.parts}


def part_opacity(part) -> float:
    """Authored opacity, with a half-opacity collision inspection overlay.

    Register row RC-V5. This used to clamp anything whose ``mesh_role`` was
    ``glass`` to 0.55, described as a floor so *"a windscreen never draws
    fully opaque even if a file states 128"*. Three things were wrong with it
    and only the third is about wording.

    ``min`` is a **ceiling**, not a floor: it could only ever make glass more
    transparent, never less. It was not inactive: measured over the 67 retail
    Burnout 3 NTSC-U cars, 268 placements carry ``mesh_role`` ``glass`` and
    **114 of them state an opacity the clamp overrode** (bytes 77 to 102 of
    128, i.e. 0.60 to 0.80 drawn at 0.55) — the same 114 on the PAL disc. And
    the case it was written for does not occur: **0 of 268** state 128, the
    highest byte in the population being 102.

    So the viewport was changing a value it displays, which its own vocabulary
    calls a MOCK, on 43% of the glass in the corpus, to guard against a state
    no file is in. ``srcsdk.source_opacity`` is carried *"absent rather than
    zero"* by `codecs.bgvmodel` precisely so a consumer can tell the file's
    word from a default; substituting for it threw that away — and made an
    opacity decode regression that read glass as 128 invisible to the test
    below, which asserted only ``< 0.6``.

    Retail ``CAR1.BGV`` states 37 of 128 on its glass, which is 0.289, and
    that is what is drawn. Collision surfaces are an explicit neutral-gray
    inspection overlay at at most 0.5 opacity; source data remains unchanged.
    """
    opacity = float(getattr(part, "opacity", 1.0))
    if getattr(part, "role", "") == "collision":
        return min(0.5, opacity)
    return opacity


def equation(part) -> str:
    """``"add"``, ``"subtract"``, or ``""`` for the ordinary mix."""
    word = getattr(getattr(part, "draw_state", None), "equation", "")
    return word if word in ("add", "subtract") else ""


def reflects(part) -> float:
    """Which rule lays the picture out by the eye and not by the mesh
    (``srcsdk.model.b2reflection``): ``1.0`` PlayStation 2's, ``2.0`` Burnout
    2's on Xbox, ``3.0`` that of the later games there, ``4.0`` the Xbox
    360's; else ``0.0``."""
    word = getattr(getattr(part, "draw_state", None), "reflects", "")
    return {"ps2": 1.0, "xbox": 2.0, "xbox 2004": 3.0, "x360": 4.0}.get(word, 0.0)


#: How far away one of a track's own wires is still a pixel wide, in units.
#: A line is one pixel at any distance and a cable is a few centimeters: from
#: the air the wires of a whole street ran together into a black band
#: (Dominator ``RK/27_V1``). Farther than this it fades as its width would.
WIRE_REACH = 120.0


def is_wire(part, batch) -> bool:
    """A line the file draws and lights, and not one of inspection."""
    return batch.kind == "line" and bool(getattr(part, "prelit", False))


def line_rgb(part, material_rgb) -> tuple:
    """The color of a file's own wire: its vertices' light alone where it
    wears no picture; an inspection line keeps the material fallback."""
    return (1.0, 1.0, 1.0) if getattr(part, "prelit", False) else tuple(material_rgb[:3])


def part_tint(part) -> tuple[float, float, float] | None:
    """The file's own colour for one placement, as the renderers draw it, or
    ``None`` where the file states none. **Both renderers read it here.**

    It multiplies what is drawn: the texel on a textured surface, the whole
    colour on an untextured one — the GS's modulate, which is how Burnout 2
    paints a car (``CRaceCar::SetAndRebuildColour`` writes the chosen colour
    into ``mMaterialColour``) and why its glass, ``(0, 0, 0)``, is dark.

    **Clamped to 0..1, and that is a stated limitation, not a choice about
    the file.** Burnout 2's body panels carry 1.1 — the paint constant ``k``
    times white (``Reversing/Documentation/VEHICLE_DESIGN_LANGUAGE.md``
    §12) — and the software
    renderer multiplies through a composition mode that cannot exceed 1.0, so
    an unclamped GPU path would draw every untouched car 10% brighter than
    the fallback does. The two renderers agreeing is the property kept; the
    value the file states is still on the placement row.
    """
    tint = getattr(part, "tint", None) if part is not None else None
    if tint is None:
        return None
    return tuple(max(0.0, min(1.0, float(c))) for c in tint[:3])


def samples_texture(part) -> bool:
    """Whether a placement's triangles may sample their raster at all.

    ``False`` for the neutral collision inspection overlay, or where the file
    says the surface is drawn untextured
    (``PartRow.textured``) — Burnout 2's glass and lamp lenses, whose UVs span
    whatever the art left there. A part with no row samples, as before.
    """
    return (part is None or (getattr(part, "role", "") != "collision"
                            and bool(getattr(part, "textured", True))))


def surface_rgb(part, textured: bool, material_rgb, material: str = "") -> tuple:
    """The colour one batch is drawn in — multiplied by its texel when
    ``textured``. One function so the two renderers cannot disagree.

    * collision inspection uses neutral gray, or one muted color per surface
      kind where ``material`` names one (:func:`collision_rgb`), and never the
      color of a texture the collision shares its material with;
    * the file says the surface is untextured and states a colour: that
      colour (Burnout 2 glass, black; a lamp lens, white);
    * otherwise the texel (``(1, 1, 1)`` here) or, untextured, the material's
      fallback colour — times the file's tint where it states one.
    """
    if getattr(part, "role", "") == "collision":
        return collision_rgb(material)
    tint = part_tint(part)
    if tint is not None and not samples_texture(part):
        return tint
    base = (1.0, 1.0, 1.0) if textured else tuple(material_rgb[:3])
    if tint is None:
        return base
    return tuple(base[i] * tint[i] for i in range(3))


def drawn_rasters(rasters: dict, materials, parts=(), batches=()) -> dict:
    """The rasters the renderers sample: ``rasters`` with every material whose
    alpha byte is **not coverage** given an opaque copy.

    ``MaterialRow.alpha_is_coverage`` decides (a Generation 2/3 vehicle's own
    atlas, ``tasks_scene.VEHICLE_ATLAS_CONTAINERS``). The surface's opacity
    is then the mesh's own byte alone — :func:`part_opacity` — rather than
    that byte times an alpha the game does not use as transparency, which is
    what made a Revenge car see-through. The picture a person edits and
    exports keeps its alpha: only the copy handed to a renderer changes.
    """
    opaque = {m.name for m in (materials or ())
              if not getattr(m, "alpha_is_coverage", True) or getattr(m,"alpha_mode","")=="OPAQUE"}
    masks = {m.name: max(0,min(255,round(getattr(m,"alpha_cutoff",.5)*255)))
             for m in (materials or ()) if getattr(m,"alpha_mode","")=="MASK"}
    native_parts = set()
    for part in parts:
        state = getattr(part, "draw_state", None)
        if state is not None and state.alpha1 is not None and state.test1 is not None:
            native_parts.add(part.index)
    native_names = {b.material for b in batches if b.part in native_parts}
    opaque.difference_update(native_names)
    masks = {name: value for name, value in masks.items() if name not in native_names}
    modulate = {m.name for m in (materials or ())
                if getattr(m, "doubled", False)}
    if not opaque and not modulate and not masks:
        return dict(rasters)
    out = {}
    for name, value in rasters.items():
        if name in opaque or name in modulate or name in masks:
            width, height, rgba = value
            buf = bytearray(rgba)
            if name in modulate:
                # The GS's modulate path draws a PS2 vehicle texel at twice
                # its stored RGB (clamped). Both the base bank and a selected
                # paint bank pass through here; ImageTrack stays byte-exact.
                for channel in (0, 1, 2):
                    buf[channel::4] = bytes(buf[channel::4]).translate(
                        bytes(min(255, i * 2) for i in range(256)))
            if name in opaque:
                buf[3::4] = b"\xff" * (len(buf) // 4)
            elif name in masks:
                cutoff=masks[name]
                buf[3::4]=bytes(buf[3::4]).translate(bytes(255 if i>=cutoff else 0 for i in range(256)))
            value = (width, height, bytes(buf))
        out[name] = value
    return out


#: The addressing modes both renderers implement (:func:`address_texel`).
def premultiplied(data, rasters) -> frozenset:
    """The rasters whose alpha says where the picture is, by material name.

    A cut-out leaf stores a color in its empty texels too, often white, and
    filtering a texel at the edge mixes it in: a pale line around every tree.
    Filtering colors already multiplied by their alpha leaves the empty ones
    out. A raster whose alpha is not coverage (a vehicle atlas) or whose
    material is drawn opaque keeps its colors as they are, because there the
    alpha says nothing about them.
    """
    rows = {row.name: row for row in getattr(data, "materials", ()) or ()}
    parts = {p.index: p for p in getattr(data, "parts", ()) or ()}
    # What a surface's own state says outranks its material's row.
    opaque = {b.material for b in getattr(data, "batches", ()) or ()
              if draw_alpha(parts.get(b.part), rows.get(b.material)) == ("OPAQUE", None)}
    out = set()
    for name, (_width, _height, rgba) in rasters.items():
        row = rows.get(name)
        if name in opaque or (row is not None and not row.alpha_is_coverage):
            continue
        if min(rgba[3::4], default=255) < 255:
            out.add(name)
    return frozenset(out)


def cutouts(data) -> dict:
    """``{material: cutoff}`` for every picture that is only ever cut out.

    A cut-out draws a texel whole or not at all, so its alpha is a shape. The
    consoles decide the shape on the picture at full size; a smaller mip level
    mixes a little of the frame into the glass beside it, and a test against
    nearly zero then draws the glass: far fences, railings, and doors filled
    up with dark panes. The renderer keeps the shape (0 or 1 per texel) and
    lets the threshold rise to one half as the picture shrinks, which keeps
    the drawn area what it is. A picture that also blends by its alpha
    anywhere, or is tested against two references, keeps its alpha.
    """
    rows = {row.name: row for row in getattr(data, "materials", ()) or ()}
    parts = {p.index: p for p in getattr(data, "parts", ()) or ()}
    found, mixed = {}, set()
    for b in getattr(data, "batches", ()) or ():
        if b.kind != "tri" or not b.has_uvs:
            continue
        mode, cutoff = draw_alpha(parts.get(b.part), rows.get(b.material))
        if mode not in ("OPAQUE", "MASK"):
            mixed.add(b.material)
        elif cutoff is not None and found.setdefault(b.material, cutoff) != cutoff:
            mixed.add(b.material)
    return {name: cutoff for name, cutoff in found.items() if name not in mixed}


def cut_alpha(rgba, cutoff: float) -> bytes:
    """``rgba`` with every texel's alpha 255 where it is drawn and 0 where not."""
    least = max(0, min(256, math.ceil(cutoff * 255.0 - 1e-6)))
    out = bytearray(rgba)
    out[3::4] = bytes(out[3::4]).translate(bytes(255 if i >= least else 0 for i in range(256)))
    return bytes(out)


WRAP_MODES = ("repeat", "mirror", "clamp")


def texture_wrap(data, material: str) -> tuple:
    """``(s_mode, t_mode)`` for one material: the scene's declared
    ``material_wrap`` (``repeat``, ``mirror`` or ``clamp`` per axis), else
    repeat on both axes, as both renderers always sampled.

    Validated here as well as in ``tasks_scene.material_wrap``, because a
    ``SceneData`` can be built another way and this runs inside paintGL: an
    unknown mode falls back to repeat on that axis, and an entry that is not
    a pair (wrong length, not a sequence) falls back to repeat on both.
    """
    try:
        declared = (getattr(data, "material_wrap", None) or {}).get(material)
    except AttributeError:
        return ("repeat", "repeat")
    if isinstance(declared, (str, bytes)):
        return ("repeat", "repeat")
    try:
        s, t = declared
    except (TypeError, ValueError):
        return ("repeat", "repeat")
    return (s if s in WRAP_MODES else "repeat", t if t in WRAP_MODES else "repeat")


def address_texel(index: int, size: int, mode: str) -> int:
    """One integer texel coordinate addressed into ``0..size-1``.

    ``repeat`` wraps, ``mirror`` reflects every other period (the DS flip
    flag: texels ``size..2size-1`` read ``size-1..0``), ``clamp`` holds the
    edge texel. The software renderer's single source of the rule; the GPU
    path gets the same from GL_REPEAT, GL_MIRRORED_REPEAT and
    GL_CLAMP_TO_EDGE.
    """
    if mode == "clamp":
        return min(max(index, 0), size - 1)
    if mode == "mirror":
        m = index % (2 * size)
        return m if m < size else 2 * size - 1 - m
    return index % size


def is_dimmed(index: int, dimmed) -> bool:
    """Whether placement ``index`` draws dimmed. **The model decides.**

    Register rows RC-V7 and RC-V12, which are one change and one sentence
    about the same thing.

    *RC-V7.* This module used to answer the question itself, from a list of
    three raw names — ``is_detachable(part)`` matched ``bodypart``,
    ``detachable`` and ``flying``, mixing two codecs' array names
    (``bodypart``, ``flying``) with a taxonomy role (``detachable``) in one
    tuple. That was a **second role vocabulary** beside
    ``semantics.explorer.roles``, and it happened to agree with the first on
    every file the corpus holds, which is the most dangerous state a duplicate
    can be in. ``adapter.tasks_layers.LayerModel.dimmed_parts`` is the
    taxonomy's own answer — the placements whose role is DIMMED right now,
    switches included — and it had no consumer. It has one now: the viewport
    hands the set down and both renderers read it, so switching a role changes
    what is dimmed as well as what is drawn.

    *RC-V12.* The sentence here used to say dimming is *"off by default, and
    that is a change from the incumbent"*. It was true when it was written and
    ``fb8e428`` superseded it: ``viewport._build_roles`` switches *Mark
    detachable* **on** wherever the taxonomy dims by default, which is a change
    back **toward** the incumbent and for the incumbent's own reason — a
    detachable part is on the car when the car is intact, so hiding it would
    show a car with holes and dimming says *this comes off*. The live default
    is the taxonomy's; this function is a rendering predicate and states no
    default of its own.
    """
    return index in (dimmed or ())


def blend(rgb, toward, amount: float):
    return tuple(rgb[i] * (1.0 - amount) + toward[i] * amount for i in range(3))


def draw_alpha(part, material=None):
    """``(mode, cutoff)`` of one draw: :func:`tasks_scene.draw_alpha`."""
    from srcexplorer.adapter import tasks_scene                # noqa: PLC0415
    return tasks_scene.draw_alpha(part, material)


#: How far the stand-in for a vehicle's reflection image is lightened from
#: the viewport's own clear color toward white: 0.5, a chosen presentation
#: value, not one the file states. The pane then reflects a slightly lighter
#: version of the stage it stands on, on the dark and the light theme alike.
#: (A plain white stand-in read as frosted glass on the dark stage; review of
#: 2026-12-11.)
REFLECTION_LIGHTEN = 0.5


def reflection_stand_in(background) -> tuple:
    """The neutral stand-in for the undecoded environment image: the clear
    color moved :data:`REFLECTION_LIGHTEN` of the way to white."""
    return tuple(float(c) + (1.0 - float(c)) * REFLECTION_LIGHTEN for c in background[:3])


def reflection_pass(part, mode: str, background=(0.0, 0.0, 0.0)):
    """``(facing, grazing, (r, g, b))`` for the vehicle reflection overlay of
    one placement in this view mode, or ``None``.

    Drawn only in the textured and shaded modes, where the base pass is the
    authored texture too; solid, wireframe and points stay one pass. The
    color is the decoded reflection vertex color times the stand-in made
    from ``background``, the renderer's clear color.
    """
    row = getattr(part, "reflection", None)
    if not row or mode not in ("textured", "shaded"):
        return None
    facing, grazing, r, g, b = row
    stand = reflection_stand_in(background)
    return facing, grazing, (r * stand[0], g * stand[1], b * stand[2])


def reflection_eye(part, eye) -> tuple:
    """Unit direction from a placement's own origin to the camera eye.

    VU1 forms one eye direction per vehicle from the vehicle-minus-camera
    delta (``BeginRenderingSingleVehicle``; ``model.vehiclelighting.
    object_vehicle_uniforms``' eye delta), not per vertex and not from the
    world origin. The origin is the translation of the placement's SDK
    matrix (``PartRow.object_transform`` elements 9..11; the world origin
    when the row carries none). A vehicle file places its body at the
    identity, where this equals the direction from the world origin.
    """
    m = tuple(getattr(part, "object_transform", ()) or ())
    origin = (float(m[9]), float(m[10]), float(m[11])) if len(m) >= 12 else (0.0, 0.0, 0.0)
    d = tuple(float(eye[i]) - origin[i] for i in range(3))
    length = max(1e-9, sum(c * c for c in d) ** 0.5)
    return tuple(c / length for c in d)


def reflection_alpha(row, normal, eye_direction) -> float:
    """The reflection coverage at one vertex, as VU1 writes it.

    ``grazing - (grazing - facing) * (2c - c*c)`` with
    ``c = |normal . eye direction|``; the shader evaluates the same
    expression per vertex. Kept here so tests and the software renderer use
    one formula.
    """
    facing, grazing = row[0], row[1]
    c = abs(sum(normal[i] * eye_direction[i] for i in range(3)))
    c = min(1.0, c)
    return max(0.0, min(1.0, grazing - (grazing - facing) * (2.0 * c - c * c)))


def reflection_note(data, visible=None) -> str:
    """What the scene details say when a visible placement draws a reflection
    overlay: the term that is drawn and the one that is not.

    ``visible`` is the set of drawn placement indices; ``None`` counts every
    placement. A hidden glass placement draws nothing and is not counted.
    """
    count = sum(1 for part in getattr(data, "parts", ())
                if getattr(part, "reflection", None) and (visible is None or part.index in visible))
    if not count:
        return ""
    if count == 1:
        return ("1 glass placement draws the game's reflection coverage over a "
                "neutral stand-in (the background lightened halfway to white); the "
                "environment reflection image is not applied")
    return ("%d glass placements draw the game's reflection coverage over a "
            "neutral stand-in (the background lightened halfway to white); the "
            "environment reflection image is not applied" % count)


#: What the scene details add when the software renderer draws a scene with
#: visible logical layers: it has no depth buffer for the logical depth bias
#: (:func:`is_inspection_overlay`), so it paints them over faces.
SOFTWARE_LOGICAL_NOTE = "the software renderer paints logical layers over faces"

#: What the scene details add when the software renderer draws a world with
#: a visible ranked blended batch that is authored not to write depth: it
#: paints faces back to front, so where the GPU path (as the game) draws a
#: later, farther blended surface over such a nearer one, it shows the
#: nearer one in front (:func:`blended_depth_write`).
SOFTWARE_BLEND_NOTE = ("the software renderer paints blended surfaces back to front, so a nearer one "
                       "drawn without a depth write stays in front of a later, farther one")


def unwritten_ranked_blend(data, visible) -> bool:
    """Whether a visible ranked blended batch is authored not to write depth
    (the case :data:`SOFTWARE_BLEND_NOTE` describes)."""
    ranks = getattr(data, "submission_order", None)
    if ranks is None or len(ranks) != len(data.batches):
        return False
    positions = {id(b): i for i, b in enumerate(data.batches)}
    _opaque, clear = draw_lists(data, visible, (0.0, 0.0, 0.0))
    return any(ranks[positions[id(b)]] is not None and b.kind == "tri"
               and not blended_depth_write(data, positions[id(b)], part)
               for _ph, b, part, _a in clear)


#: The producer role (``srcsdk.object_role``) of BGD/BGDstage inspection
#: points and lines (``codecs.bgdstage._logical_scene``).
LOGICAL_ROLE = "logical"
#: The role of a light glow: three short lines that cross where it stands.
CORONA_ROLE = "corona"
#: The role of a place smoke or sparks come from, drawn as a corona is.
EMITTER_ROLE = "particle-emitter"
MARK_ROLES = (LOGICAL_ROLE, CORONA_ROLE, EMITTER_ROLE)
#: How a mark is drawn, in pixels of the screen. A point has no size of its
#: own, and at one pixel each a whole track's lanes, starts, and lights changed
#: 47 to 1,351 of 383,000 pixels: the switches seemed to do nothing
#: (2026-12-24). ``MARK_FEW`` tells a start line or a pickup, a handful to a
#: track, from the thousands of nodes of its lanes, which would cover it.
#: ``MARK_REACH`` is what a mark measures in the world between its two sizes.
MARK_FEW = 400
MARK_MANY_SIZE, MARK_FEW_SIZE = (3.0, 8.0), (10.0, 16.0)
MARK_REACH = 1.5
#: Half the width of a line, and the length it is given where it has less.
MARK_LINE, MARK_LEAST = 1.5, 9.0
#: The dark edge around a mark, which holds it on a bright road.
MARK_RIM, MARK_EDGE = 1.5, (0.04, 0.05, 0.07)
_LANES, _PLACES, _LIGHTS = ((0.25, 0.78, 1.0), (1.0, 0.63, 0.12),
                            (1.0, 0.93, 0.35))
#: The effect points of a car (``SceneData.markers``) and of a track.
EFFECT_POINTS = (1.0, 0.48, 0.86)


def mark_rgb(part, batch) -> tuple:
    """The color of an inspection mark: the lights, the lanes, and what a
    track has few of."""
    if getattr(part, "role", "") == CORONA_ROLE:
        return _LIGHTS
    if getattr(part, "role", "") == EMITTER_ROLE:
        return EFFECT_POINTS
    return _LANES if batch.count > MARK_FEW else _PLACES


def mark_size(batch) -> tuple:
    """The least and the most a point is across, in pixels."""
    return MARK_MANY_SIZE if batch.count > MARK_FEW else MARK_FEW_SIZE


def world_pixels(camera, height: float) -> float:
    """How many pixels one unit is across, one unit from the eye."""
    return camera.projection_matrix(1.0)[5] * height / 2.0


#: The clip-space depth bias toward the camera for logical inspection lines
#: and points, as a fraction of clip w (a constant shift of NDC depth).
#: Measured, not chosen: the smallest value of the sweep 0, 1e-4, 3e-4, 1e-3,
#: 2e-3, 3e-3, 5e-3, 1e-2 at which each of the 15 non-empty capture cameras
#: of Revenge ``K1_V1`` and ``K2_V1`` (distances 60, 120 and 300) shows at
#: least 98% (lowest 0.981) of the lane footprint a reference shows with the
#: lane vertices moved 0.1 world units toward the eye; at 2e-3 the nearest K1
#: camera shows 0.978. The cost of a constant NDC step: with those tracks'
#: near plane (about 15.8) it is about 0.34 world units at distance 60, 1.4 at
#: 120 and 8.6 at 300, so a lane that close behind a surface shows. Receipt:
#: ``LOGICAL_BIAS_SWEEP_r2c.json`` in the lane folder.
LOGICAL_DEPTH_BIAS = 3e-3


def logical_bias(camera) -> float:
    """The clip-space step that is the same length in the world whatever the
    near plane is: it was measured with one at 2% of the scene's radius, and
    the plane follows the eye now (``camera.Camera.near``)."""
    from .camera import NEAR_FACTOR                            # noqa: PLC0415
    if camera.ortho:
        return LOGICAL_DEPTH_BIAS
    return LOGICAL_DEPTH_BIAS * camera.near / max(1e-4, camera.radius * NEAR_FACTOR)


#: How far a backdrop's depth is moved away from the eye: as far as a surface
#: this many units behind it lies along the line of sight, and a length. Burnout 2 draws each backdrop only from the units
#: that name it (``PSWStreamPVS``), where the real part of the track it stands
#: for is not loaded; a whole track draws both, and 70 of the 415 backdrops of
#: the 30 NTSC-U PlayStation 2 tracks lie within two units of the real surface
#: on nine tenths of their area, 89 more on part of it (Airport's distant view
#: covers its apron half a unit up). Moved back, a backdrop yields to any real surface just behind it
#: and still hides nothing it did not hide; the horizon, which has nothing
#: behind it, is unchanged.
#:
#: Along the line of sight, two units behind a face are ``2 / plane`` of its
#: distance, with ``plane`` how far the eye is from the plane it lies in: a lot
#: for ground seen from the street, and next to nothing for a wall in front of
#: the eye or for ground seen from the air. One share for every face, a tenth
#: until 2026-12-23, sank the rails of Dominator's ``RK/27_V1`` into the ground
#: from the air and let the trees behind its towers through.
BACKDROP_REACH = 2.0
BACKDROP_PUSH = (0.25, 2.0)
#: The far scenery of Burnout 2, and Burnout 1's sky stream.
BACKDROP_ROLES = frozenset(("backdrop", "backdrop_alpha", "sky_s"))


def depth_push(part, plane: float = 0.0) -> tuple[float, float]:
    """``(share, length)`` a face of this part moves away from the eye in
    depth, at most, or for a face whose plane is ``plane`` units from the eye."""
    if getattr(part, "role", "") not in BACKDROP_ROLES:
        return 0.0, 0.0
    share, length = BACKDROP_PUSH
    return (min(share, BACKDROP_REACH / plane) if plane > 0.0 else share), length


def unseen_backdrops(data, visible, eye) -> frozenset:
    """The far scenery the game does not draw from where the eye is.

    Each unit of a Burnout 1 or 2 track names the few pieces seen from it
    (``SceneData.viewpoints``); the others stand for parts of the track that
    are real and near there, and would cover the road. Outside every unit
    there is no such list: everything is drawn but what repeats the track
    itself (``SceneData.far_twins``), moved back by :func:`depth_push`. Where
    a person has left only far scenery visible,
    nothing is held back: they are looking for it.
    """
    rows = getattr(data, "viewpoints", ()) or ()
    if not rows:
        return frozenset()
    named = frozenset().union(*(parts for _prism, parts in rows))
    if not set(visible) - named:
        return frozenset()
    here = [parts for prism, parts in rows if prism.contains(eye)]
    return (named - frozenset().union(*here) if here
            else frozenset(getattr(data, "far_twins", ())))


def is_inspection_overlay(part, batch) -> bool:
    """Whether a batch is a set of inspection lines or points, the lanes and
    starts of a track or its light glows, drawn as marks last of all with
    :data:`LOGICAL_DEPTH_BIAS` and an ordinary depth test.

    Measured 2026-12-11: the traffic node pool's median height above the
    rendered road is 0.00 (within 0.05) on 54 of 54 tracks in seven held
    Generation 3 builds and the AI pool's on 52 of 54; Revenge ``EU/K2``'s AI
    pool alone sits 36 units below, as authored. A GL line or point at the
    depth of the triangle it lies on passes the depth test only part of the
    time: in a whole track, 27% to 97% of the logical footprint of Revenge
    ``K1_V1`` and ``K2_V1`` was hidden, and lanes read as dashed lines under
    the road. Drawing them untested showed lanes behind buildings and under
    bridges (review of 2026-12-11), so the depth test stays and the lines
    move toward the camera by a constant fraction of clip w that covers the
    road they lie on and nothing much thicker. Positions are not moved.

    **The software renderer cannot follow this rule**: it paints faces back
    to front and has no depth buffer to test a line against, so it keeps
    painting every line and point after its faces.
    """
    return (getattr(batch, "kind", "tri") in ("line", "point")
            and getattr(part, "role", "") in MARK_ROLES)


def overlay_batches(data, visible):
    """The visible inspection-overlay batches, in batch order, the lanes
    before what lies on them: a start line is one point among thousands."""
    parts = {p.index: p for p in data.parts}
    return marks_in_order((b, parts.get(b.part)) for b in data.batches
                           if b.part in visible and is_inspection_overlay(parts.get(b.part), b))


def marks_in_order(rows) -> list:
    return sorted(rows, key=lambda row: row[0].count <= MARK_FEW)


def mark_runs(rows, selected=(), dimmed=()) -> list[tuple]:
    """``[(kind, start, count, color, size, alpha)]`` for the rows of
    :func:`overlay_batches`. Marks that look the same and lie side by side in
    the buffer are one: the lanes of a Burnout 1 track are 1,570 pieces."""
    runs = []
    for b, part in rows:
        look = (b.kind, (1.0, 1.0, 1.0) if b.part in selected else mark_rgb(part, b),
                mark_size(b), 0.4 if is_dimmed(b.part, dimmed) else 1.0)
        if runs and runs[-1][0] == look and runs[-1][1] + runs[-1][2] == b.start:
            runs[-1][2] += b.count
        else:
            runs.append([look, b.start, b.count])
    return [(kind, start, count, color, size, alpha)
            for (kind, color, size, alpha), start, count in runs]


def draw_lists(data, visible, eye, materials=None):
    """``(opaque, clear)``: the rows both renderers' GPU drawing and picking
    walk, in drawing order, as ``(phase, batch, part, alpha)``.

    Inside a phase the opaque list keeps batch order and the blended list is
    sorted back to front by placement center, **unless the scene carries an
    authored submission order** (``SceneData.submission_order``). Then every
    ranked batch is drawn in that order, ahead of the unranked ones, in both
    lists. A track's streamed world is submitted material by material in
    the order its PVS states (``Reversing/Documentation/PSW_RENDER_SUBMISSION_PATH.md``), not by
    distance, and sorting two coplanar blended layers by the distance of
    their placement centers is what swapped a road marking and the wet layer
    under it as the camera moved. Equal ranks keep batch order.

    A ranked blended batch the scene names in ``SceneData.submission_early``
    (it repeats triangles of a later-ranked opaque batch) goes in the opaque
    list at its rank instead: drawn before that base and, as its own
    authored state says, writing depth (:func:`early_depth_write`), so the
    base passes on equality and the later authored material wins, as the
    game's GEQUAL-with-write overlays do.
    """
    return DrawOrder(data, materials).lists(visible, eye)


class DrawOrder:
    """The order :func:`draw_lists` and :func:`draw_passes` state, worked out
    once for a scene and asked for each picture.

    While a camera turns, two things of it change: which far scenery is held
    back (:func:`unseen_backdrops`), and the place of the see-through pieces
    that no file ranks, which stand by their distance. All the rest was worked
    out again for every piece of every picture until 2026-12-25, and that was
    most of the time a whole track took.

    ``batches`` are the scene's own, in their order, where a renderer has laid
    its buffer out anew and they start elsewhere in it (:meth:`sequence`).
    """

    def __init__(self, data, materials=None, batches=None) -> None:
        self.data = data
        self.batches = data.batches if batches is None else batches
        self.parts = {p.index: p for p in data.parts}
        self.materials = (materials if materials is not None
                          else {m.name: m for m in data.materials})
        self._alphas: dict = {}
        self._sky = frozenset(getattr(data, "sky_parts", None) or ())
        ranks = getattr(data, "submission_order", None)
        if ranks is not None and len(ranks) != len(self.batches):
            ranks = None
        early = getattr(data, "submission_early", None) or ()
        opaque, ranked, self._loose, self.marks = [], [], [], []
        for position, b in enumerate(self.batches):
            part = self.parts.get(b.part)
            if is_inspection_overlay(part, b):
                self.marks.append((b, part))
                continue                # drawn last, over the scene (overlay_batches)
            alpha = part_opacity(part) if part else 1.0
            material = self.materials.get(b.material)
            blend = (bool(equation(part)) or
                     (self.alpha_of(part, material)[0]
                      or getattr(material, "alpha_mode", "")) == "BLEND")
            phase = getattr(getattr(part, "draw_state", None), "render_pass", None) or 0
            rank = ranks[position] if ranks is not None else None
            if is_wire(part, b) or (
                    (b.kind == "tri" or equation(part)) and (alpha < 0.999 or blend)
                    and not (rank is not None and position in early)):
                own = b.kind == "tri" and blended_depth_write(data, position, part)
                single = own and BLEND_DEPTH_OFFSET is None
                row = (phase, b, part, alpha, single, own and not single, False)
                if rank is not None:
                    ranked.append(((phase, rank, position), row))
                else:
                    self._loose.append((position, part.center if part else (0, 0, 0), row))
            else:
                own = early_depth_write(data, position, part)
                row = (phase, b, part, alpha, True if own is None else own, False, False)
                opaque.append(((phase, 0, rank, position) if rank is not None
                               else (phase, 1, 0, position), row))
        opaque.sort(key=lambda entry: entry[0])
        ranked.sort(key=lambda entry: entry[0])
        self._opaque = [row for _key, row in opaque]
        self._ranked = [row for _key, row in ranked]
        self._phases = sorted({row[0] for row in self._opaque + self._ranked}
                              | {row[0] for _at, _center, row in self._loose})
        self._shown = None
        self._fixed: dict = {}

    def alpha_of(self, part, material) -> tuple:
        """:func:`draw_alpha`, which reads two things of a piece and no more:
        a track has thousands of pieces and a few hundred such pairs."""
        key = id(getattr(part, "draw_state", None)), id(material)
        got = self._alphas.get(key)
        if got is None:
            got = self._alphas[key] = draw_alpha(part, material)
        return got

    def _drawn(self, visible, eye):
        """The parts to draw. The sky is not in the world: it is drawn first,
        around the eye (:func:`sky_batches`), and a click never lands on it."""
        held = unseen_backdrops(self.data, visible, eye)
        if self._shown is None or self._shown[0] is not visible or self._shown[1] != held:
            self._shown = visible, held, frozenset(visible) - self._sky - held
            self._fixed = {}
        return self._shown[2]

    def _by_distance(self, shown, eye) -> list:
        """The see-through rows without a rank, the farthest first."""
        x, y, z = eye
        rows = [(row[0], -((c[0] - x) ** 2 + (c[1] - y) ** 2 + (c[2] - z) ** 2), at, row)
                for at, c, row in self._loose if row[1].part in shown]
        rows.sort(key=lambda entry: entry[:3])
        return [row for _phase, _distance, _at, row in rows]

    def lists(self, visible, eye) -> tuple[list, list]:
        """:func:`draw_lists`."""
        shown = self._drawn(visible, eye)
        clear = [row for row in self._ranked if row[1].part in shown] + self._by_distance(shown, eye)
        clear.sort(key=lambda row: row[0])
        return ([row[:4] for row in self._opaque if row[1].part in shown],
                [row[:4] for row in clear])

    def phases(self, visible, eye, shapes=()) -> list[tuple[int, list, list]]:
        """The rows of :func:`draw_passes`, ``(phase, fixed, loose)``: those of
        a phase whose order no camera changes, and after them the others.
        ``fixed`` is one and the same list until something else is shown."""
        shown = self._drawn(visible, eye)
        fixed = self._fixed.get(id(shapes))
        if fixed is None or fixed[0] is not shapes:
            rows = {phase: ([], [], []) for phase in self._phases}
            for row in self._opaque:
                b = row[1]
                if b.part in shown:
                    rows[row[0]][0].append(row)
                    if b.kind == "tri" and b.material in shapes:
                        rows[row[0]][1].append(row[:4] + (False, False, True))
            for row in self._ranked:
                if row[1].part in shown:
                    rows[row[0]][2].append(row)
            fixed = self._fixed[id(shapes)] = shapes, {
                phase: core + fringe + ranked
                for phase, (core, fringe, ranked) in rows.items()}
        loose: dict = {}
        for row in self._by_distance(shown, eye):
            loose.setdefault(row[0], []).append(row)
        return [(phase, fixed[1][phase], loose.get(phase, [])) for phase in self._phases]

    def sequence(self) -> list[int]:
        """The positions of the triangle pieces as they are drawn, with all of
        them shown: in a buffer laid out like this, pieces that follow each
        other in the picture lie side by side."""
        place = {id(b): at for at, b in enumerate(self.batches)}
        rows = {phase: [] for phase in self._phases}
        for row in self._opaque + self._ranked + [row for _at, _c, row in self._loose]:
            rows[row[0]].append(place[id(row[1])])
        listed = [at for phase in self._phases for at in rows[phase]]
        return [at for at in listed if self.batches[at].kind == "tri"]


#: ``glPolygonOffset(factor, units)`` of the depth-only pass that gives a
#: ranked blended batch its authored depth write (:func:`blended_depth_write`).
#: The pass writes the batch's depth slightly behind its surface, so a later
#: coplanar layer (APTL's markings over the wet lane) still passes LEQUAL
#: where interpolation of two different triangulations of one plane differs
#: in the last depth bits, while a surface farther by any visible amount is
#: rejected. ``None`` writes depth in the color pass itself.
BLEND_DEPTH_OFFSET = (1.0 / 16.0, 16.0)


#: ``glPolygonOffset(factor, units)`` of the color draw of an authored
#: overlay (:func:`coplanar_overlays`): its depth is compared slightly
#: nearer the eye than its surface, so it passes LEQUAL against the base it
#: lies on where the two triangulations of one plane interpolate to depths
#: that differ in the last bits. Measured, not chosen: with only the road
#: and its marking layers of Burnout 3 ``AS/C1_V1`` drawn, at 15 cameras
#: (distances 45, 110 and 4,235), the markings' pixels over the road against
#: their pixels drawn alone are 80.8% to 100% with no offset, 99.4% to 100%
#: at (-1, -4), and 100% at (-2, -16) in 14 cameras and 99.93% in one, which
#: only (-8, -256) completes.
#:
#: **The slope's share is a sixteenth since 2026-12-23.** Two pixels of slope
#: is nothing on a road looked down on and a whole unit on a wall seen along
#: its length: the lit room behind the glass of Revenge ``AS/S3_V1``, 0.3
#: units back, came out in front of it. What has to be covered is the snapping
#: of corners to a fraction of a pixel. Over the flat layers of Burnout 3
#: ``US/C1_V1`` and ``EU/C3_V1`` at 14 cameras with markings in the picture,
#: (-1/16, -16) draws what (-2, -16) draws to within 0.3% of their pixels.
OVERLAY_DEPTH_OFFSET = (-1.0 / 16.0, -16.0)


def coplanar_overlays(data) -> frozenset:
    """Positions of the batches drawn with :data:`OVERLAY_DEPTH_OFFSET`.

    Review of 2026-12-13: road markings, and the faces of some signs,
    flickered on Burnout 3 and later tracks as the camera moved. Measured on
    Burnout 3 ``AS/C1_V1`` (retail NTSC-U): 4,711 pairs of overlapping
    triangles on one plane where an opaque base (``TEST_1`` alpha test
    ALWAYS, depth written) is followed by a blended layer that writes no
    depth, 4,163 of them the road under one marking material, and 345
    where an opaque base is followed by an opaque layer whose alpha test
    rejects. The later layer is a different triangulation of the same
    plane, so its interpolated depth equals the base's only to within the
    last bits and LEQUAL passed on some pixels and failed on their
    neighbors, differently at each camera.

    The class is read from the file, not from the geometry: a ranked batch
    of a world with an authored submission order whose ``TEST_1`` enables an
    alpha test that can reject (``GREATER``, ``GEQUAL`` above 0,
    ``NOTEQUAL``). Every layer in the measured pairs has it and no base
    does. It is a presentation rule of this viewer, not the game's depth
    arithmetic: what the console does at these pixels is unmeasured.
    Batches of one material that overlap each other (327 pairs) are not
    separated by it and draw the same texture either way.
    """
    ranks = getattr(data, "submission_order", None)
    if ranks is None or len(ranks) != len(data.batches):
        return frozenset()
    from srcexplorer.adapter import nativegraphics as gsstate
    parts = {p.index: p for p in data.parts}
    out = set()
    for position, b in enumerate(data.batches):
        if b.kind != "tri" or ranks[position] is None:
            continue
        state = getattr(parts.get(b.part), "draw_state", None)
        if state is None or state.test1 is None:
            continue
        enabled, compare, reference = gsstate.alpha_test(state.test1)
        if enabled and (compare in ("GREATER", "NOTEQUAL")
                        or compare == "GEQUAL" and reference > 0):
            out.add(position)
    return frozenset(out)


def blended_depth_write(data, batch_position: int, part) -> bool:
    """Whether a ranked blended batch writes depth: its authored ZMSK says
    so (``mask_z_write`` False), as the game draws it.

    Sorting a world's blended batches by authored rank alone, with depth
    writes off, let a farther blended surface with a later rank paint over a
    nearer one (review of 2026-12-11). Measured on Burnout 2 APTL and Revenge
    K1 (``BLEND_PAIRS_aptl/k1.json``): the authored write orders every such
    pair except those whose nearer surface is authored not to write, and
    those the game's own unit lists submit the same way in every unit that
    holds both (``APT_BoardWin`` before ``APT_GY_lght`` in 33 of 33 units,
    ``APT_T1_Windows`` before it in 70 of 70). Unranked blended batches (a
    car's glass) write nothing, as before.
    """
    ranks = getattr(data, "submission_order", None)
    if (ranks is None or len(ranks) != len(data.batches)
            or not 0 <= batch_position < len(ranks) or ranks[batch_position] is None):
        return False
    return getattr(getattr(part, "draw_state", None), "mask_z_write", None) is False


def display(c: float) -> float:
    """Linear light as the value a screen is sent (the sRGB curve)."""
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1.0 / 2.4) - 0.055


def lifted(rgb, lift: bool) -> tuple:
    """Baked light, brightened for viewing where ``lift`` says so.

    A Burnout 3 or later world stores its light around 0.3 of unity (median 41
    of 128 over ``US/C1_V1``, a day track) and never above 1.0. The game
    multiplies texel and color as they are and then adds fog, a full-screen
    specular pass, and bloom, none of which is drawn here, so the plain product
    leaves a day track in the dark. Blender multiplies the same two in linear
    light and shows the result through the display curve, and ``glview`` does
    so per pixel; a track then looks here as it does after an import. A painter
    that multiplies stored values has this, the same product on a white texel.
    A power of 1/2.2 stood for the curve until 2026-12-23, which begins as a
    straight line: unlit walls were up to eight steps too bright. 1.0 stays 1.0
    and black stays black. *View options* turns it off, for the colors exactly
    as submitted.
    """
    return tuple(display(max(0.0, c)) for c in rgb) if lift else tuple(rgb)


def sky_scale(camera) -> float:
    """How large a unit sky dome is drawn: well inside the far plane, and far
    enough that the near plane never reaches it."""
    return camera.far * 0.5


def sky_batches(data, visible, camera) -> list:
    """The batches of the dome around the eye, in file order, or ``[]``.

    A flat projection has no eye to stand around, so an orthographic view
    draws none. Nor does an eye well above the track, which looks down on it
    as on a model: the dome was then a strip across the top of the picture
    with an edge under it, or a ceiling of cloud below the ground.
    """
    sky = getattr(data, "sky_parts", None) or ()
    if not sky or camera.ortho:
        return []
    if camera.eye[1] > (data.home or (data.lo, data.hi))[1][1] + 0.3 * camera.radius:
        return []
    return [b for b in data.batches
            if b.kind == "tri" and b.part in sky and b.part in visible]


def draw_rows(data, visible, eye, materials=None):
    """``[(phase, batch, part, alpha, write, depth_pass)]``: every row in
    drawing order with the depth mask its color draw uses (``write``) and
    whether a depth-only pass follows it (``depth_pass``,
    :data:`BLEND_DEPTH_OFFSET`). The one sequence display and picking walk,
    so a click returns the batch painted on top.

    Per phase: the opaque list writes depth, except a ``submission_early``
    batch, which writes as its own ZMSK says (:func:`early_depth_write`);
    then the blended list writes none in its color pass and, where a ranked
    batch's ZMSK says write, writes its depth after (:func:`blended_depth_write`).
    """
    return [row[:6] for row in draw_passes(data, visible, eye, materials) if not row[6]]


def draw_passes(data, visible, eye, materials=None, shapes=()):
    """:func:`draw_rows` with a seventh word, ``fringe``.

    A cut-out whose picture is in ``shapes`` (:func:`cutouts`) is drawn twice:
    with the solid surfaces, where at least half of a pixel is covered, and
    once more after them, at its real coverage, where less is. A window frame
    thinner than a pixel is neither lost nor a solid bar then. The second time
    writes no depth, so nothing behind it goes missing.
    """
    return [row for _phase, fixed, loose
            in DrawOrder(data, materials).phases(visible, eye, shapes)
            for row in fixed + loose]


def early_depth_write(data, batch_position: int, part) -> bool | None:
    """Depth write for a ``submission_early`` batch, or None for any other.

    Its own ZMSK says: the wet layers of Burnout 2 APTL declare depth writes
    on (``mask_z_write`` False). An unknown mask writes nothing extra.
    """
    if batch_position not in (getattr(data, "submission_early", None) or ()):
        return None
    mask = getattr(getattr(part, "draw_state", None), "mask_z_write", None)
    return mask is False


def draw_depth(part):
    """Declared depth for the supported opaque PS2 preview subset.

    Return (native comparison, write), or None for incumbent viewer policy.
    Source GS depth increases toward the eye; the GPU consumer reverses the
    comparison for its conventional depth projection. This is not native
    depth quantization. Destination-alpha tests, depth-writing transparent
    passes, and alpha-failure writes cannot be represented by this preview.
    Collision remains an explicit inspection overlay.
    """
    if getattr(part, 'role', '') == 'collision' or part_opacity(part) != 1.0:
        return None
    state = getattr(part, 'draw_state', None)
    if (state is None or state.alpha1 is None or state.test1 is None
            or type(state.mask_z_write) is not bool):
        return None
    from srcexplorer.adapter import nativegraphics as gsstate
    if state.test1 & (1 << 14):
        return None
    mode = gsstate.transparency(state.alpha1, state.test1)
    if mode == 'BLEND':
        return None
    enabled, compare, reference = gsstate.alpha_test(state.test1)
    all_pass = (not enabled or compare == 'ALWAYS'
                or compare == 'GEQUAL' and reference == 0
                or compare == 'LEQUAL' and reference == 255)
    if not all_pass:
        # Picking currently tests geometry, not texture-alpha coverage. Only
        # all-accepting alpha admits identical color/pick depth behavior.
        return None
    enabled, compare = gsstate.depth_test(state.test1)
    return (compare if enabled else 'ALWAYS', enabled and not state.mask_z_write)


def native_depth_batches(data):
    """Validate an explicit complete opaque draw-sequence request.

    This headless validation is shared with GPU setup. Source importers do
    not opt in from phase numbers or material state alone. The caller must
    already own actual order; this function establishes no runtime ordering.
    Refuse unsupported state before replacing a retained scene.
    """
    order = getattr(data, 'native_depth_order', None)
    if order is None:
        return None
    try:
        order = tuple(order)
    except TypeError as error:
        raise ValueError('Native depth requires an explicit complete batch order') from error
    batches = data.batches
    if (len(order) != len(batches) or any(type(i) is not int for i in order)
            or set(order) != set(range(len(batches)))):
        raise ValueError('Native depth order must contain every batch exactly once')
    parts = {part.index: part for part in data.parts}
    result = tuple(batches[i] for i in order)
    if any(batch.kind != 'tri' or draw_depth(parts.get(batch.part)) is None
           for batch in result):
        raise ValueError('Native depth sequence contains unsupported material or primitive state')
    return result
