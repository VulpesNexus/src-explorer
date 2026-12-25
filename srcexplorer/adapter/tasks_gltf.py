"""EXPLORE surface. The 3D view's scene as one ``.glb`` an ordinary Blender opens.

*Export 3D scene (glTF)…* writes what the view shows: every drawn copy where
the SDK places it, wearing the raster, the opacity, the color, and the vertex
lighting the view gives it. Nothing repairs the file afterwards — no SRC
add-on is needed or expected — so whatever a stock glTF reader must know is
stated in glTF's own terms (``srcsdk.model.gltf.standalone_glb``).

**The look is the view's, read from the same services.** The geometry comes
from the SDK's ``Scene``; what each copy looks like comes from the rows the
view draws from: :class:`tasks_scene.PartRow` (opacity, tint, textured,
prelit), :class:`tasks_scene.MaterialRow` with its raster
(:func:`tasks_scene.appearance_for`), the layer model
(:mod:`tasks_layers`), and :func:`tasks_track_scene.prepare` for a track with
its sidecars. The three rules that live beside the renderers, in
``view3d.palette`` — the drawn raster, the surface color, and the opacity —
are restated here because that package loads Qt and an adapter does not;
``tests/test_gltf_export.py`` holds the two to one answer.

**The light is the view's too.** *Brighten baked light* starts on for a track
of Burnout 3 or later: the view then multiplies the texel's linear light by the
stored color (``palette.lifted``), which is what glTF does with ``COLOR_0``, so
the stored color is written as it is. With the switch off the view shows the
product of the stored values, as the game multiplies them, and the vertex
lighting is written as the linear multiplier that lands on it
(``gltf.linear_shade``). Every track was written the second way until
2026-12-24, and one of Burnout 3 or later came out half as bright as its view.

One conversion is the reader's. ``COLOR_0`` ends at 1.0 in Blender 5.2, which
keeps every vertex color in bytes, also one a file states as a float of 1.5
(measured). Burnout 1 and 2 light up to 1.99, and some later tracks go above
1.0, so a face lit past full wears a brighter copy of the texture and a color
that is as much darker (:meth:`_Looks._pick`). The brighter copies have the hue
of the light, or a white wall in warm light is cream (:meth:`_Looks._hue`), and
a face that reaches from shade into such light is cut along lines of equal
light, or a white line across it is gray (:meth:`_Looks.cut`). On the faces of
two tracks where that showed most, the mean difference from the view fell from
15.2 to 8.9 of 255 in Blender 5.2 [measured 2026-12-25].

Two conversions more are in the pictures (``srcsdk.knowledge.filepictures``). A
reader mixes linear light, and the game what a display shows, so a see-through
picture states the alpha that comes out right over what stands around it. And a
reader has one cutoff for a cut-out near and far, so the alpha around its edges
is changed until one cutoff draws what the game does.

Three things of a track cannot be the view's, because a file has no eye. The
sky stands around the eye and the far scenery is shown from where the eye is:
the first and the copies that lie over the track itself are written as hidden
layers. What the sky then no longer does behind a wet road or a sea is worked
into their pictures, and a far piece gives way where it lies over the track
(``srcsdk.knowledge.stillscene``). And where the view draws what is see-through
from the farthest to the nearest, each such part stands at its middle, the
point by which Blender sorts it (:meth:`_Looks._middle`).

Follows Part 1's rules: no Qt, no widget assumptions, frozen values out.
"""
from __future__ import annotations

import os
import time
from collections import Counter
from copy import copy
from types import SimpleNamespace
from typing import Any

from ..words import counted, listed
from . import bootstrap, nativegraphics, tasks_inview, tasks_preview
from . import tasks_scene, tasks_track_scene, vocab

bootstrap.import_sdk()

from srcsdk.knowledge import filepictures, materialstates  # noqa: E402
from srcsdk.model import gltf                              # noqa: E402

EXPORT_LABEL = "Export 3D scene (glTF)…"

#: What a surface with no raster wears: the view's own neutral
#: (``tasks_scene.MaterialRow.rgb``). The view draws a placeholder hue there
#: instead, so that two unresolved materials can be told apart while looking;
#: in a file that hue would read as the game's color.
NEUTRAL = tasks_scene.MaterialRow("").rgb

#: The view's collision overlay (``palette.part_opacity``).
COLLISION_OPACITY = 0.5

#: Track members every track has under the same name. Their export carries the
#: folder's name too, or the second track would replace the first.
SHARED_STEMS = ("streamed", "static", "enviro", "propinst", "gamedata")

#: How much brighter than the game's a texture is made for the faces that are
#: lit past full, and the steps lighting and texels are counted in.
#: The steps are alike, for two faces that wear neighboring ones show it.
GAINS = tuple(round(2.0 ** (k / 7.0), 3) for k in range(8))
#: The gain of each channel of a picture that stays as it is. Light has a hue:
#: a white wall in light of 1.9, 1.6, and 1.5 is white in the game, and was
#: cream while one gain served the three (Burnout 1 ``USA2``, 2026-12-24). So
#: the brighter copies of a picture have the hue of the strong light on it
#: (:meth:`_Looks._hue`), one hue for all of them: with a gain of its own for
#: each channel of a face, a wall was made of pink and green ones.
PLAIN = (1.0,) * 3
SHADE_STEPS, TEXEL_STEPS = 16, 48

#: How far off a face may be on the mean, 0 to 1, before it is cut along its
#: light: one step of 255. The mean hides much: at three steps the bright
#: tiles of a red roof were green (Burnout 1 ``USA2``).
CUT_LOSS = 0.004

#: The least and the most a flat overlay is raised, in the game's units (a
#: car is about 4.5 long, so meters), and the cosine a face is flat above.
LIFT = (0.02, 0.08)
FLAT = 0.9

NO_OWN_GEOMETRY = ("This file has no shapes of its own. Turn off Only this "
                   "file to export the track it belongs to.")
NO_WORLD_GEOMETRY = ("SRC can't read the shapes of this track yet, so there "
                     "is no scene to export.")


def state(asset: Any, sidecars: bool = False) -> tasks_preview.ExportState:
    """Can *Export 3D scene (glTF)…* write anything for this file?

    Read off the scene the open asset already holds; nothing is decoded. A
    track component with no geometry of its own (a ``STATIC.DAT``) has a
    scene once its sidecars are on, so there the verb applies and is off
    with the reason until they are. A streamed world with none has nothing
    for its sidecars to join.
    """
    if _drawable(tasks_scene.scene_of(asset)):
        return tasks_preview.ExportState(True)
    path = str(getattr(asset, "path", "") or "")
    offer = tasks_track_scene.offer(path)
    if offer.supported and offer.world != path:
        return tasks_preview.ExportState(bool(sidecars),
                                         "" if sidecars else NO_OWN_GEOMETRY)
    return tasks_preview.ExportState(
        False, vocab.sentence("asset", "NO_GEOMETRY"), applies=False)


def _drawable(scene: Any) -> bool:
    return any(mesh.vertices for mesh in getattr(scene, "meshes", None) or ())


def export_scene(asset: Any, outdir: str, content: Any = None,
                 sidecars: bool = False, surface: Any = None,
                 paint: str | None = None, stem: str = "",
                 brighten: bool | None = None,
                 left: Any = None) -> tasks_preview.ExportResult:
    """Write ``<stem>.glb`` for what the 3D view shows of this file; ``stem``
    is the file's own name where the caller has no better one.

    ``sidecars`` composes a track component with its companions exactly as
    the view's own switch does. ``paint`` names one of
    :func:`tasks_scene.paints`; None is the paint the view opens
    with. ``brighten`` is the view's *Brighten baked light*, and None is how
    it starts for this file. ``left`` is what a person changed in the view
    (``tasks_export.LeftOut``): what they took out is not written, and what
    they switched on is seen (:class:`tasks_inview.InView`).
    ``surface`` is polled for cancellation once per placement, and a
    canceled or failed export leaves no file (``core.atomicwrite``).
    """
    ready = state(asset, sidecars)
    if not ready.ok:
        raise ValueError(ready.reason)
    path = str(getattr(asset, "path", "") or "")
    _report(surface, "reading the scene")
    held = tasks_inview.read(asset, content, sidecars, surface, paint)
    scene, data = held.scene, held.data
    if not _drawable(scene):
        raise ValueError(NO_WORLD_GEOMETRY if sidecars else NO_OWN_GEOMETRY)
    if not stem:
        stem = _stem(path)
        if held.paint is not None and not held.paint.default:
            stem = "%s (%s)" % (stem, held.paint.name)
    lifted = data.lift_light if brighten is None else brighten
    looks = _Looks(scene, data, held.materials, held.rasters, lifted, left)
    if not looks.shown:
        raise ValueError(tasks_preview.NOTHING_SHOWN)
    looks.by_distance = held.track and all(
        rank is None for rank in data.submission_order or ())
    cut = looks.cut()
    if cut is not None:
        scene, looks = cut, looks.wearing(cut)
    scene, laid = tasks_inview.laid_out(scene, looks.view)
    blob = gltf.standalone_glb(scene, looks.images, looks.of,
                               source_name=stem,
                               hidden_name=lambda layer: "%s (hidden)"
                               % tasks_inview.called(layer),
                               step=_step(surface))
    from srcsdk.core import atomicwrite as atomic_mod          # noqa: PLC0415
    os.makedirs(outdir, exist_ok=True)
    target = os.path.join(outdir, tasks_preview.safe_name(stem) + ".glb")
    atomic_mod.write_bytes(target, blob)
    return tasks_preview.ExportResult("scene", (target,), outdir,
                                      " ".join(looks.notes(laid)))


# ------------------------------------------------------------- the caller --
def _report(surface: Any, stage: str, *amount, **total) -> None:
    if surface is None:
        return
    if hasattr(surface, "raise_if_cancelled"):
        surface.raise_if_cancelled()
    if hasattr(surface, "report"):
        surface.report(stage, *amount, **total)


def _step(surface: Any):
    """One placement written: poll for *Stop* every time, report at the pace
    the window can absorb (``tasks_scene.REPORT_INTERVAL``)."""
    last = [0.0]

    def step(done: int, total: int) -> None:
        if hasattr(surface, "raise_if_cancelled"):
            surface.raise_if_cancelled()
        now = time.perf_counter()
        if now - last[0] >= tasks_scene.REPORT_INTERVAL:
            last[0] = now
            _report(surface, "writing %d of %d" % (done + 1, total),
                    done + 1, total=total)
    return None if surface is None else step


def _stem(path: str) -> str:
    """The file's own name, with its folder's where every track shares it."""
    name = tasks_preview.as_is_name(path) if path else "scene"
    stem = os.path.splitext(name)[0]
    if stem.casefold() in SHARED_STEMS:
        folders = [p for p in path.replace("!", "/").replace("\\", "/")
                   .split("/")[:-1] if p]
        if folders:
            return "%s_%s" % (folders[-1], stem)
    return stem


# --------------------------------------------------------------- the look --
#: The view's own rule; its owner is an adapter too, so nothing is restated.
draw_alpha = tasks_scene.draw_alpha


def _undeclared(alphas: Counter) -> str:
    """The ``alphaMode`` of a raster whose material declares none.

    The view blends such a surface by its texels and writes its depth. glTF
    offers no such pair, and a blended surface in Blender writes none, so a
    fence or a car body said to blend shows what stands behind it. It is a
    cut-out, then, unless most of what can be seen of it is translucent.
    Alpha of 224 and up counts as solid, as it does on a Burnout 2 skin
    (``tasks_scene.VEHICLE_ATLAS_CONTAINERS``).
    """
    clear = sum(n for a, n in alphas.items() if a < 8)
    solid = sum(n for a, n in alphas.items() if a >= 224)
    if sum(alphas.values()) - clear - solid > solid:
        return "BLEND"
    return "MASK" if clear else "OPAQUE"


#: How far above the solid share of a cut-out its cutoff stays (:func:`_cutoff_for`).
ABOVE_SHARE = 0.05


def _cutoff_for(alphas: Counter, cutoff: float | None) -> float:
    """The ``alphaCutoff`` of a cut-out whose alpha is on or off.

    The consoles test the picture at full size, nearly all against 64 of 255
    or less. A reader tests it shrunk for distance, where every texel nears the
    share of the picture that is solid: below that share a far fence is a wall,
    and far above it thin strokes are lost, such as the needles of a pine and
    the bars of a far railing. So the cutoff goes just above the share, between
    the console's own and one half.
    """
    if cutoff is None:
        return gltf.ALPHA_CUTOFF
    share = sum(a * n for a, n in alphas.items()) / (255.0 * sum(alphas.values()))
    return round(min(gltf.ALPHA_CUTOFF, max(cutoff, share + ABOVE_SHARE)), 4)


def _lit(data: Any, corners) -> float:
    """The mean baked light on a face, up to 1.0."""
    return min(1.0, sum(data.colors[3 * i + k] for i in corners
                        for k in range(3)) / 9.0)


def _gain(shades: tuple, texels: Any, brighten: bool = False,
          hue: tuple = PLAIN, known: dict | None = None) -> tuple:
    """``(gain, loss)``: how far each channel of the texture of a face is
    brightened to make room for lighting above 1.0, which glTF's vertex color
    cannot state, and how far off the face still is on the mean, 0 to 1.

    ``shades`` counts the lighting of its corners in sixteenths, one count a
    channel, and ``texels`` samples its raster, 0..1. Brightening past white
    loses the brightest texels as clamping loses the brightest light, so the
    gain is the one of :data:`GAINS`, in the ``hue`` of the light, that loses
    the least of the two together. With ``brighten`` both multiply linear light
    and not display values. ``known`` keeps what one light loses at one gain,
    for the next face that wears the picture.
    """
    if max(max(row, default=0) for row in shades) <= SHADE_STEPS:
        return PLAIN, 0.0
    show = gltf.to_display if brighten else float
    known = {} if known is None else known
    if None not in known:
        known[None] = [(gltf.to_linear(t) if brighten else t, n)
                       for t, n in Counter(texels).items()]
    texels = known[None]

    def one(step: int, gain: float) -> float:
        if (step, gain) not in known:
            shade = step / SHADE_STEPS
            lit = min(1.0, shade / gain)
            known[step, gain] = sum(
                n * abs(show(min(1.0, t * shade))
                        - show(min(1.0, t * gain) * lit)) for t, n in texels)
        return known[step, gain]

    def lost(gains: tuple) -> float:
        return sum(count * one(step, gain) for row, gain in zip(shades, gains)
                   for step, count in row.items())
    best = min((tuple(max(1.0, round(g * h, 3)) for h in hue)
                for g in GAINS), key=lost)
    return best, lost(best) / max(1, sum(sum(row.values()) for row in shades)
                                  * sum(n for _t, n in texels))


def _lifts(data: Any) -> dict[int, float]:
    """How far each flat overlay is raised, by placement.

    A road marking lies in the plane of the road, and the game tells the two
    apart by the order it draws them in. glTF has no such order, and in
    Blender the markings of Burnout 3 ``AS/C1_V1`` vanished into the road. So
    a layer the game draws over another — it blends, or its alpha test can
    reject — is raised a few centimeters where it lies flat, later layers
    higher. A layer the view hides under a later one
    (``SceneData.submission_early``) goes down instead.

    Only flat ones: those are seen from above, whatever their winding, and
    the winding cannot be asked (24% of the flat overlay area of that track
    is wound downward). Where the game culls the back the winding is an
    answer, and a layer that faces down, on a ceiling, is lowered. A sign on
    a wall has two sides to be raised toward and stays where it is. Each
    raised object says by how much (``gltf.RAISED``).
    """
    ranks = data.submission_order
    if ranks is None:
        return {}
    parts = {part.index: part for part in data.parts}
    layers = {}
    for position, batch in enumerate(data.batches):
        state_ = getattr(parts.get(batch.part), "draw_state", None)
        if (batch.kind != "tri" or ranks[position] is None or state_ is None
                or state_.alpha1 is None or state_.test1 is None):
            continue
        early = position in data.submission_early
        if not early and not _is_overlay(state_):
            continue
        side = _flat_side(data, batch, state_.cull_backfaces is True)
        if side:
            layers[batch.part] = side, None if early else ranks[position]
    order = {rank: k for k, rank in enumerate(sorted(
        {rank for _side, rank in layers.values() if rank is not None}))}
    step = (LIFT[1] - LIFT[0]) / max(1, len(order) - 1)
    return {part: side * (-LIFT[0] if rank is None
                          else LIFT[0] + step * order[rank])
            for part, (side, rank) in layers.items()}


def _is_overlay(state_: Any) -> bool:
    """Whether a world draw leaves something of what is under it: it blends,
    or it is one of ``view3d.palette.coplanar_overlays``."""
    if nativegraphics.transparency(state_.alpha1, state_.test1) == "BLEND":
        return True
    on, compare, reference = nativegraphics.alpha_test(state_.test1)
    return on and (compare in ("GREATER", "NOTEQUAL")
                   or compare == "GEQUAL" and reference > 0)


def _flat_side(data: Any, batch: Any, culled: bool) -> int:
    """1 or -1 for a batch most of whose area lies flat, by the side it is
    seen from; 0 for any other. Only a ``culled`` batch is asked its winding.
    """
    points, indices = data.positions, data.indices
    flat = whole = up = 0.0
    for k in range(batch.start, batch.start + batch.count, 3):
        a, b, c = (points[i * 3:i * 3 + 3] for i in indices[k:k + 3])
        u = [b[i] - a[i] for i in range(3)]
        v = [c[i] - a[i] for i in range(3)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
             u[0] * v[1] - u[1] * v[0])
        area = sum(x * x for x in n) ** 0.5
        whole += area
        if abs(n[1]) > FLAT * area:
            flat += area
            up += n[1]
    if flat <= whole / 2.0:
        return 0
    return -1 if culled and up < 0.0 else 1


def glowing(rgba: bytes, equation: str, reads_alpha: bool,
            bright=range(256)) -> bytes:
    """A picture that adds light, or takes it away, as one that covers: each
    texel as opaque as its brightest channel, in its own hue (black for a
    shade). ``bright`` is what each texel value is drawn as."""
    out = bytearray(len(rgba))
    for i in range(0, len(rgba), 4):
        share = rgba[i + 3] / 255.0 if reads_alpha else 1.0
        light = [min(255.0, bright[c] * share) for c in rgba[i:i + 3]]
        top = max(light)
        if equation == "add" and top:
            out[i:i + 3] = bytes(int(c * 255.0 / top) for c in light)
        out[i + 3] = int(top)
    return bytes(out)


class _Looks:
    """The ``gltf.Look`` of every placement, and the images they name."""

    #: The ground that lets the sky through, and the color of that sky.
    ground, below = frozenset(), None
    #: Whether the view draws what is see-through from the farthest to the
    #: nearest: a track of which no part has a rank, as those of Burnout 1.
    by_distance = False

    def __init__(self, scene, data, materials, rasters,
                 brighten: bool = False, left: Any = None) -> None:
        self.scene, self.data = scene, data
        self.view = tasks_inview.InView(data, left)
        self.parts, self.shown = self.view.parts, self.view.shown
        #: The view's *Brighten baked light*.
        self.brighten = bool(brighten)
        self.rows = {row.name: row for row in materials}
        self.rasters = rasters
        self.textured = {(b.part, b.material) for b in data.batches
                         if b.kind == "tri" and b.has_uvs}
        self.images: dict[str, Any] = {}
        self.plain: set[str] = set()
        self.beyond = self.lit = 0
        #: The materials that mirror a picture.
        self.mirrors: set[str] = set()
        self.lifts = _lifts(data)
        self._facts: dict[str, Any] = {}
        self._needed: dict[tuple, dict] = {}
        self._picked: dict[tuple, float] = {}
        self._steps: dict[tuple, Counter] = {}
        self._shapes: dict[tuple, tuple] = {}
        self._losses: dict[str, dict] = {}
        self._gain_of: dict[tuple, tuple] = {}
        self._places: dict[tuple, tuple] = {}
        self._batches: dict | None = None
        self._behind: Any = None
        self._shades = self._lighting()
        self.ground, self.below = tasks_inview.sky_ground(
            scene, self.view, self.rows, rasters)

    # -- one placement -----------------------------------------------------
    def of(self, index: int):
        part = self.parts.get(index)
        if part is None:
            return None
        mesh = self.scene.meshes[part.mesh_index]
        layer = self.view.layer(index)
        prelit = part.prelit and part.role != "collision"
        surfaces, shade, bright = {}, {}, {}
        needed = self._gains(part) if prelit else {}
        for name in tuple(mesh.materials or ()) + ("",):
            if name in surfaces:
                continue
            gains = needed.get(name) or [PLAIN]
            surfaces[name], fact = self._surface(part, name, prelit, not layer,
                                                 gains[0])
            if prelit:
                shade[name] = fact
            for gain in gains[1:]:
                surface, (got, base) = self._surface(part, name, prelit,
                                                     not layer, gain)
                if got == gain:                 # else no picture to brighten
                    bright.setdefault(name, []).append((gain, base, surface))
        paint = self._paint(part) if prelit else None
        if prelit:
            self._count(mesh, shade, bright, paint)
        stand = None
        if part.vehicle:
            stand = ((0.0,) * 3 if self.view.vehicle else
                     self.data.lineup[part.vehicle],
                     self.scene.stored[index][1])
        return gltf.Look(name=part.label or mesh.name, group=_group(part),
                         stand=stand, part=part.part_type, layer=layer, surfaces=surfaces,
                         shade=shade or None, lift=self.lifts.get(index, 0.0),
                         paint=paint, bright={name: tuple(rows) for name, rows
                                              in bright.items()} or None,
                         pick=lambda name, t: self._pick(part, name, t),
                         middle=self._middle(part, surfaces))

    def _middle(self, part, surfaces: dict) -> tuple | None:
        """Where the node of a see-through part stands, or None for the origin
        of the world: the center that the view sorts it by.

        Blender draws see-through objects by their origins. The parts of a
        track all had theirs in one place, and a wall far away was painted
        over a near one (2026-12-25). In quarters: Qt's importer keeps six
        digits of a place, and 1500.5078 was 1500.51. A part with a damaged
        corner far out stays as it is: the rest of it would lose digits.
        """
        if not self.by_distance or not any(
                surface.mode == "BLEND" for surface in surfaces.values()):
            return None
        if not all(abs(edge - at) < 4096.0 for end in (part.lo, part.hi)
                   for edge, at in zip(end, part.center)):
            return None
        return tuple(round(c * 4.0) / 4.0 for c in part.center)

    def _paint(self, part) -> tuple | None:
        """The one color a copy wears in full where its shape has none, as in
        the view (``tasks_scene.scene_data``): placed objects of Burnout 3 and
        later."""
        if self.scene.meshes[part.mesh_index].colors:
            return None
        color = (self.scene.extras_for(part.index) or {}).get("instance_colour")
        return tuple(float(c) for c in color[:3]) if color else None

    def _surface(self, part, name: str, prelit: bool, shown: bool,
                 bright: tuple = PLAIN):
        """``(gltf.Surface, (gain, base))`` for one material on one copy, with
        its picture made ``bright`` times as bright, channel by channel.
        ``gain`` is :data:`PLAIN` where there is no picture."""
        row = self.rows.get(name)
        collision = part.role == "collision"
        raster = (self.rasters.get(name) if part.textured and not collision
                  and (part.index, name) in self.textured else None)
        mirrors = (not collision and row is not None and row.has_raster
                   and bool(getattr(part.draw_state, "reflects", "")))
        if mirrors:
            # Where the picture lies depends on where one stands, and the mesh
            # holds one point of it, or coordinates the game never reads.
            raster = None
            self.mirrors.add(name)
        opacity = (min(COLLISION_OPACITY, part.opacity) if collision
                   else part.opacity)
        tint = (None if part.tint is None or collision else
                tuple(max(0.0, min(1.0, float(c))) for c in part.tint[:3]))
        gain, words = PLAIN, []
        if raster is not None:
            fact = self._fact(name, row, raster)
            gain = bright if prelit else PLAIN
            base = tuple(min(1.0, fact.light * g) for g in gain)
            key, mode, cutoff = self._image(part, name, row, raster, gain,
                                            opacity)
            rgb = tuple(gltf.linear_shade(c, at) for c, at
                        in zip(tint or (1.0,) * 3, base))
        else:
            key, mode, cutoff = None, "OPAQUE", None
            if collision:
                rgb = tasks_scene.collision_rgb(name)
            elif tint is not None and not part.textured:
                rgb = tint
            else:
                # What the game draws with no texture is the light baked into
                # it and nothing else, as in the view (`palette.material_colors`).
                rgb = (row.rgb if row is not None and row.has_raster else
                       (1.0, 1.0, 1.0) if prelit and row is not None
                       and row.state == "untextured" else NEUTRAL)
                rgb = tuple(c * t for c, t in zip(rgb, tint or (1.0,) * 3))
                if (name and shown and part.triangles
                        and not (row is not None and (
                            row.has_raster or
                            not tasks_scene.lacks_texture(row.state)))
                        and name in (self.scene.meshes[part.mesh_index]
                                     .materials or ())):
                    self.plain.add(name)
            base = sum(rgb) / 3.0
            words.append("average of its picture" if mirrors else "no texture")
        if name in self.ground and raster is not None:
            opacity = 1.0                       # worked into its picture
        if gain != PLAIN:
            words.append("lit %.3g" % max(gain))
        solid = 1.0
        if opacity < 0.999:
            words.append("%d%% opaque" % round(opacity * 100))
            mode, cutoff = "BLEND", None
            if raster is None:              # else it is in its picture
                solid = opacity
                if not collision:
                    made = filepictures.mixed(
                        bytes(round(255.0 * min(1.0, c)) for c in rgb)
                        + b"\xff", "over", (opacity,) * 256,
                        *self._place(part, name), self.brighten)
                    rgb, solid = (tuple(c / 255.0 for c in made[:3]),
                                  made[3] / 255.0)
        if raster is None:
            rgb = tuple(gltf.to_linear(c) for c in rgb)
        title = name or "no material"
        return (gltf.Surface(
            name="%s (%s)" % (title, ", ".join(words)) if words and name
            else title,
            texture=key, factor=rgb + (solid,), mode=mode, cutoff=cutoff,
            unlit=prelit, double_sided=getattr(part.draw_state,
                                               "cull_backfaces", None) is not True,
            wrap=self.data.material_wrap.get(name, ("repeat", "repeat"))),
            (gain, None if self.brighten else base))

    def _image(self, part, name: str, row, raster, gain: tuple,
               opacity: float) -> tuple:
        """``(image key, alphaMode, alphaCutoff)`` for one textured draw.

        ``view3d``'s coverage rule: a texel below the draw's cutoff is not
        drawn, an opaque or cut-out draw paints the rest solid, and what is
        left of the alpha is multiplied by the copy's opacity. glTF says the
        first two with ``MASK``; where opacity or a blend has to be stated as
        well, they are worked into the picture (``filepictures.mixed``).
        """
        fact = self._fact(name, row, raster)
        mode, cutoff = draw_alpha(part, row)
        state_ = getattr(part, "draw_state", None)
        equation = getattr(state_, "equation", "")
        if equation in ("add", "subtract"):
            return self._mixed(part, name, raster, gain, equation, [
                opacity * (a / 255.0 if state_.reads_texture_alpha else 1.0)
                for a in range(256)]), "BLEND", None
        if row is not None and not row.alpha_is_coverage:
            mode, cutoff = "OPAQUE", None
        elif not mode:
            mode = _undeclared(fact.alphas)
            cutoff = gltf.ALPHA_CUTOFF if mode == "MASK" else None
        if name in self.ground:
            return self._over(name, raster, gain, opacity,
                              mode == "BLEND"), "OPAQUE", None
        if opacity >= 0.999 and mode != "BLEND":
            if mode == "MASK" and materialstates.is_shape(raster[2]):
                shape, cutoff = self._shape(name, raster, fact.alphas, cutoff)
                return self._keep(name, raster, gain, None, shape), mode, cutoff
            return self._keep(name, raster, gain, None), mode, cutoff
        cut = 0 if cutoff is None else cutoff * 255.0
        table = bytes(0 if a < cut else a if mode == "BLEND" else 255
                      for a in range(256))
        if opacity >= 0.999 and all(table[a] == 255 for a in fact.alphas):
            return self._keep(name, raster, gain, b"\xff" * 256), "OPAQUE", None
        return self._mixed(part, name, raster, gain, "over", [
            opacity * a / 255.0 for a in table]), "BLEND", None

    def _mixed(self, part, name: str, raster, gain: tuple, equation: str,
               shares: list) -> str:
        """The key of a picture that is mixed with what is behind it, adds to
        it, or takes from it, made for a reader that mixes linear light."""
        light, ground = self._place(part, name)
        if gain != PLAIN:
            light = gain
        used = self._fact(name, self.rows.get(name), raster).alphas
        key = (name, gain, equation, light, ground,
               tuple(round(shares[a], 4) for a in sorted(used)))
        if key not in self.images:
            width, height, rgba = raster
            row = self.rows.get(name)
            if row is not None and row.doubled:
                rgba, twice = bytearray(rgba), bytes(
                    min(255, 2 * c) for c in range(256))
                for channel in range(3):
                    rgba[channel::4] = bytes(rgba[channel::4]).translate(twice)
            word = {"over": "see-through", "add": "glow"}.get(equation, "shade")
            made = sum(k[0] == name for k in self.images if type(k) is tuple)
            self.images[key] = SimpleNamespace(
                label="%s (%s%s)" % (
                    (row.texture if row is not None else "") or name, word,
                    " %d" % (made + 1) if made else ""),
                width=width, height=height, rgba=filepictures.mixed(
                    bytes(rgba), equation, shares, light, ground,
                    self.brighten, gain))
        return key

    def _place(self, part, name: str) -> tuple:
        """``(light, ground)`` of what wears a material on one mesh: the baked
        light on it, up to 1.0, and how bright what stands around it is as the
        view shows it. All copies of a mesh share one answer, for they share
        the mesh in the file."""
        key = part.mesh_index, self._paint(part), name
        if key not in self._places:
            data, lit = self.data, part.prelit and part.role != "collision"
            light = faces = 0
            places = []
            for batch in self._worn().get(key[:1] + key[2:], ()):
                other = self.parts[batch.part]
                if self._paint(other) != key[1]:
                    continue
                run = data.indices[batch.start:batch.start + batch.count]
                step = 3 * (len(run) // 3 // 64 | 1)
                for k in range(0, len(run) - 2, step):
                    corners = run[k:k + 3]
                    places.append(tuple(sum(
                        data.positions[3 * i + axis] for i in corners) / 3.0
                        for axis in range(3)))
                    if lit:
                        light += _lit(data, corners)
                        faces += 1
            behind = self._solid().at(places)
            self._places[key] = (
                filepictures.stepped(light / faces if faces else 1.0),
                filepictures.stepped(filepictures.ANYTHING if behind is None
                                     else behind))
        return self._places[key]

    def _worn(self) -> dict:
        """The batches of triangles by mesh and material."""
        if self._batches is None:
            self._batches = {}
            for batch in self.data.batches:
                part = self.parts.get(batch.part)
                if batch.kind == "tri" and part is not None:
                    self._batches.setdefault(
                        (part.mesh_index, batch.material), []).append(batch)
        return self._batches

    def _solid(self) -> Any:
        """How bright the solid, shown parts of the scene are, by place."""
        if self._behind is None:
            data, self._behind = self.data, filepictures.Behind()
            points = data.positions
            for batch in data.batches:
                part, name = self.parts.get(batch.part), batch.material
                raster = self.rasters.get(name)
                if (batch.kind != "tri" or part is None or raster is None
                        or part.role in ("collision", "sky")
                        or part.opacity < 0.999
                        or part.index not in self.shown
                        or getattr(getattr(part, "draw_state", None),
                                   "equation", "") not in ("", "replace")):
                    continue
                texels = self._fact(name, self.rows.get(name), raster).texels
                mean = (sum(t * n for t, n in texels.items())
                        / max(1, sum(texels.values())))
                run = data.indices[batch.start:batch.start + batch.count]
                step = len(run) // 3 // 48 | 1
                for k in range(0, len(run) - 2, 3 * step):
                    corners = run[k:k + 3]
                    light = _lit(data, corners) if part.prelit else 1.0
                    self._behind.add(
                        [points[3 * i:3 * i + 3] for i in corners],
                        gltf.to_display(light * gltf.to_linear(mean))
                        if self.brighten else light * mean, step)
        return self._behind

    def _over(self, name: str, raster, gain: tuple, opacity: float,
              reads_alpha: bool) -> str:
        """The key of the picture of a wet road or a sea: solid, over what the
        sky shows below the horizon. That color is not lit by the lighting of
        the surface, which the reader multiplies in, so it is divided by it."""
        key = "%s · over the sky %d%% %s" % (name, round(opacity * 100), gain)
        if key not in self.images:
            width, height, rgba = raster
            shades = self._shades.get(name)
            light = (sum(k * n for k, n in shades.items())
                     / SHADE_STEPS / sum(shades.values()) if shades else 1.0)
            behind = [c * 255.0 / max(light, 1.0 / SHADE_STEPS)
                      for c in self.below]
            bright = [self._brighter(1.0, g) for g in gain]
            out, made = bytearray(len(rgba)), {}
            for i in range(0, len(rgba), 4):
                texel = rgba[i:i + 4]
                if texel not in made:
                    share = opacity * (texel[3] / 255.0 if reads_alpha else 1.0)
                    made[texel] = bytes(min(255, int(bright[k][min(255, int(
                        texel[k] * share + behind[k] * (1.0 - share)
                        + 0.5))] + 0.5)) for k in range(3)) + b"\xff"
                out[i:i + 4] = made[texel]
            row = self.rows.get(name)
            label = (row.texture if row is not None else "") or name
            self.images[key] = SimpleNamespace(
                label="%s (over the sky)" % label,
                width=width, height=height, rgba=bytes(out))
        return key

    def _brighter(self, scale: float, gain: float) -> list[float]:
        """Every texel value 0 to 255 as ``scale`` and then ``gain`` leave it:
        the first multiplies stored values, the second what the light does."""
        if not self.brighten:
            return [c * scale * gain for c in range(256)]
        return [255.0 * gltf.to_display(gain * gltf.to_linear(
            c * scale / 255.0)) for c in range(256)]

    def _shape(self, name: str, raster, alphas: Counter, cutoff) -> tuple:
        """``(alpha, cutoff)`` of a cut-out whose alpha is on or off; the
        first is None where the picture stays as it is."""
        far = _cutoff_for(alphas, cutoff)
        key = name, cutoff
        if key not in self._shapes:
            width, height, rgba = raster
            alpha = bytes(rgba[3::4])
            wrap = self.data.material_wrap.get(name, ("repeat", "repeat"))
            made, at = filepictures.cut_shape(
                width, height, alpha, far if cutoff is None else cutoff, far,
                tuple(way == "repeat" for way in wrap))
            self._shapes[key] = (None if made == alpha else made, round(at, 4))
        return self._shapes[key]

    def _keep(self, name: str, raster, gain: tuple, alpha, shape=None) -> str:
        """The key of this raster drawn this way, made on first use. ``alpha``
        changes its alpha value by value, and ``shape`` is a whole one."""
        row = self.rows.get(name)
        double = bool(row is not None and row.doubled)
        words = []
        if alpha is not None and all(alpha[a] == a for a
                                     in self._fact(name, row, raster).alphas):
            alpha = None
        if alpha is not None:
            words.append("opaque" if alpha == b"\xff" * 256 else "cut out")
        if shape is not None:
            words.append("edges for one cutoff")
        if gain != PLAIN:
            words.append("brightened " + ", ".join(
                "%.3g" % g for g in (gain if len(set(gain)) > 1 else gain[:1])))
        key = " · ".join([name] + words)
        if key not in self.images:
            width, height, rgba = raster
            if (double or gain != PLAIN or alpha is not None
                    or shape is not None):
                rgba = bytearray(rgba)
                for channel in range(3):
                    light = bytes(min(255, int(round(c))) for c in
                                  self._brighter(2.0 if double else 1.0,
                                                 gain[channel]))
                    rgba[channel::4] = bytes(rgba[channel::4]).translate(light)
                if alpha is not None:
                    rgba[3::4] = bytes(rgba[3::4]).translate(alpha)
                if shape is not None:
                    rgba[3::4] = shape
            label = (row.texture if row is not None else "") or name
            self.images[key] = SimpleNamespace(
                label=" ".join([label] + ["(%s)" % w for w in words]),
                width=width, height=height, rgba=bytes(rgba))
        return key

    # -- facts about the rasters and the lighting --------------------------
    def _fact(self, name: str, row, raster):
        """What one raster holds: how often each alpha value occurs, the
        display value its light sits at, and a sample of its texels.

        The value is the mean of the texels weighted by themselves, over the
        ones that can be seen: an error in a bright texel shows and one in a
        dark texel does not. One value for the three channels, so that an
        error stays one of brightness and never of hue.
        """
        got = self._facts.get(name)
        if got is None:
            rgba = raster[2]
            solid = row is not None and not row.alpha_is_coverage
            scale = (2.0 if row is not None and row.doubled
                     else 1.0) / 255.0
            # Odd, so that it goes through every column of a picture: an even
            # step saw two of the 128 of a sheet of road markings, both dark,
            # and the white lines came out gray.
            step = 4 * (len(rgba) // 4 // 256 | 1)
            texels = [min(1.0, c * scale) for i in range(0, len(rgba), step)
                      if solid or rgba[i + 3] >= 8 for c in rgba[i:i + 3]]
            whole = sum(texels)
            got = self._facts[name] = SimpleNamespace(
                alphas=Counter(rgba[3::4]),
                light=sum(t * t for t in texels) / whole if whole else 1.0,
                texels=Counter(round(t * TEXEL_STEPS) / TEXEL_STEPS
                               for t in texels))
        return got

    def _gains(self, part) -> dict[str, list[tuple]]:
        """The :data:`GAINS` the faces of one copy call for, by material,
        rising."""
        key = part.mesh_index, self._paint(part)
        if key not in self._needed:
            mesh, needed = self.scene.meshes[key[0]], {}
            if max(self._steps_of(part), default=0) > SHADE_STEPS:
                for t in mesh.triangles:
                    slot = t.material
                    name = (mesh.materials[slot] if isinstance(slot, int)
                            and 0 <= slot < len(mesh.materials) else "")
                    needed.setdefault(name, set()).add(
                        self._pick(part, name, t))
                    if key[1] is not None and len(needed) == len(
                            mesh.materials or ()):
                        break                   # one light on every face
            self._needed[key] = {name: sorted(gains)
                                 for name, gains in needed.items()}
        return self._needed[key]

    def _pick(self, part, name: str, t) -> tuple:
        """The gain of one face, channel by channel.

        By face, and not one for a whole texture: lamps light a few meters of
        Airport's road at 1.9, and brightened for those its white lines were
        gray everywhere, 144 of 255 where the view shows 224.
        """
        mesh, paint = self.scene.meshes[part.mesh_index], self._paint(part)
        if paint is not None:
            lights, unity = [paint], 1.0
        elif max(t[:3]) < len(mesh.colors):
            lights, unity = [mesh.colors[i] for i in t[:3]], mesh.color_unity
        else:
            return PLAIN
        key = name, unity, *map(tuple, lights)
        if key not in self._gain_of:
            self._gain_of[key] = self._picking(name, lights, unity)[0]
        return self._gain_of[key]

    def _picking(self, name: str, lights, unity: float) -> tuple:
        """``(gain, loss)`` of a face whose corners are lit so."""
        raster = self.rasters.get(name)
        if raster is None or max(max(c[:3]) for c in lights) <= unity:
            return PLAIN, 0.0
        steps = tuple(tuple(sorted(
            round(max(0.0, c[k]) * SHADE_STEPS / unity) for c in lights))
            for k in range(3))
        if (name, steps) not in self._picked:
            self._picked[name, steps] = _gain(
                tuple(Counter(row) for row in steps),
                self._fact(name, self.rows.get(name), raster).texels,
                self.brighten, self._hue(name),
                self._losses.setdefault(name, {}))
        return self._picked[name, steps]

    def _hue(self, name: str) -> tuple:
        """The hue of the light above 1.0 on what wears a material: how strong
        each channel is, the strongest being 1.0."""
        total = self._strong.get(name)
        most = max(total) if total else 0.0
        return tuple(v / most for v in total) if most else PLAIN

    def wearing(self, scene: Any) -> "_Looks":
        """The same looks for ``scene``, the one :meth:`cut` answered: only
        its faces are others."""
        looks = copy(self)
        looks.scene, looks._needed, looks._steps = scene, {}, {}
        return looks

    def cut(self) -> Any:
        """The scene with every face cut that reaches from shade into light
        past white and that no one picture can serve, or None where there is
        none (``filepictures.cut_by_light``)."""
        meshes, done = list(self.scene.meshes), {}
        for index in sorted(self.shown):
            part = self.parts[index]
            mesh = self.scene.meshes[part.mesh_index]
            if (part.mesh_index in done or not part.prelit
                    or part.role == "collision" or not mesh.colors
                    or max(self._steps_of(part), default=0) <= SHADE_STEPS):
                continue
            done[part.mesh_index] = faces = set()
            strong = [max(c[:3]) for c in mesh.colors]
            for k, t in enumerate(mesh.triangles):
                i, j, n, slot = t
                if max(i, j, n) >= len(strong):
                    continue
                most = max(strong[i], strong[j], strong[n])
                if (most <= mesh.color_unity
                        or min(strong[i], strong[j], strong[n]) >= most * 0.95):
                    continue
                lights = [mesh.colors[i], mesh.colors[j], mesh.colors[n]]
                name = (mesh.materials[slot] if isinstance(slot, int)
                        and 0 <= slot < len(mesh.materials) else "")
                if self._picking(name, lights, mesh.color_unity)[1] > CUT_LOSS:
                    faces.add(k)
            if faces:
                meshes[part.mesh_index] = filepictures.cut_by_light(
                    mesh, faces, GAINS[:-1])
        if not any(done.values()):
            return None
        scene = copy(self.scene)
        scene.meshes = meshes
        return scene

    def _lighting(self) -> dict[str, Counter]:
        """Each material's vertex lighting, counted in sixteenths of 1.0."""
        out: dict[str, Counter] = {}
        self._strong: dict[str, list] = {}
        seen = set()
        for part in self.data.parts:
            key = part.mesh_index, self._paint(part)
            if not part.prelit or key in seen:
                continue
            seen.add(key)
            steps = self._steps_of(part)
            mesh, strong = self.scene.meshes[part.mesh_index], [0.0] * 3
            if max(steps, default=0) > SHADE_STEPS:
                paint, unity = key[1], mesh.color_unity
                if paint is not None:
                    strong = list(paint)
                else:
                    for c in mesh.colors:
                        if max(c[:3]) > unity:
                            for k in range(3):
                                strong[k] += c[k] / unity
            for name in mesh.materials or ():
                if steps:
                    out.setdefault(name, Counter()).update(steps)
                if any(strong):
                    held = self._strong.setdefault(name, [0.0] * 3)
                    for k in range(3):
                        held[k] += strong[k]
        return out

    def _steps_of(self, part) -> Counter:
        """The vertex lighting of one mesh, counted in sixteenths of 1.0."""
        key = part.mesh_index, self._paint(part)
        if key not in self._steps:
            mesh, paint = self.scene.meshes[key[0]], key[1]
            colors, unity = mesh.colors, mesh.color_unity
            if paint is not None:
                colors, unity = (paint,) * len(mesh.vertices), 1.0
            self._steps[key] = Counter(
                round(max(0.0, c) * SHADE_STEPS / unity)
                for color in colors or () for c in color[:3])
        return self._steps[key]

    def _count(self, mesh, shade: dict, bright: dict,
               paint: tuple | None) -> None:
        """How many vertices are lit beyond what their file can state."""
        gain = [max(row) for row in zip(
            PLAIN, *(g for g, _base in shade.values()),
            *(row[0] for rows in bright.values() for row in rows))]
        if paint is not None:
            self.lit += len(mesh.vertices)
            self.beyond += len(mesh.vertices) * any(
                c > g * 1.01 for c, g in zip(paint, gain))
            return
        self.lit += len(mesh.colors)
        r, g, b = (mesh.color_unity * v * 1.01 for v in gain)
        self.beyond += sum(1 for c in mesh.colors
                           if c[0] > r or c[1] > g or c[2] > b)

    # -- what a person has to be told --------------------------------------
    def notes(self, laid: int = 0) -> list[str]:
        data, out = self.data, self.view.said(hides=True)
        # The names of the hidden scenes, as :meth:`of` gives them.
        hidden = self.view.hidden_words()
        if hidden:
            one = len(hidden) == 1
            out.append("The %s %s hidden, as in the view: tick %s in Blender "
                       "to see %s."
                       % (listed(hidden), "layer is" if one else "layers are",
                          "its collection" if one else "their collections",
                          "it" if one else "them"))
        around = self.view.around()
        if around:
            out.append("The view shows %s by where you stand, which a file "
                       "cannot: %s in a hidden layer."
                       % (listed(around), "it is" if around == [
                           tasks_inview.AROUND[tasks_inview.SKY]]
                          else "they are"))
        out += tasks_inview.stilled(self.ground, laid)
        if self.plain:
            out.append("No texture was found for %s, which %s plain gray."
                       % (counted(len(self.plain), "material"),
                          "is" if len(self.plain) == 1 else "are"))
        if self.images or self.lit:
            out.append("For the colors of the view, set Blender's view "
                       "transform to Standard.")
        if self.brighten and self.lit:
            out.append("The baked light is brightened, as in the view. To "
                       "export it as the file stores it, turn off Brighten "
                       "baked light first.")
        if any(gain != PLAIN for gain, _loss in self._picked.values()):
            out.append("What the game lights past white wears a brighter copy "
                       "of its texture, named for how much brighter.")
        if self.beyond:
            share = 100.0 * self.beyond / self.lit
            out.append("%s of the vertices are lit brighter than glTF can "
                       "state." % ("%d%%" % round(share) if share >= 1
                                   else "Less than 1%"))
        if self.lifts:
            out.append("The game draws surfaces that share a plane in a set "
                       "order, which glTF cannot state: road markings are "
                       "raised a few centimeters instead, and other such "
                       "surfaces may flicker.")
        elif data.submission_order is not None:
            out.append("The game draws surfaces that share a plane in a set "
                       "order, which glTF cannot state, so they may flicker.")
        if {"line", "tri"} <= {batch.kind for batch in data.batches
                               if batch.part in self.shown}:
            out.append("Lines, such as overhead wires, arrive as edges, which "
                       "Blender shows and does not render.")
        if self.mirrors:
            one = len(self.mirrors) == 1
            out.append("%s a picture that moves with the eye, which a file "
                       "cannot: %s in its average color."
                       % (counted(len(self.mirrors), "material")
                          + (" mirrors" if one else " mirror"),
                          "it is" if one else "each is"))
        if any(part.reflection for part in data.parts):
            out.append("The glass reflection of the view is not in the file.")
        left = [counted(n, word) for n, word in
                ((len(data.volumes), "bounded volume"),
                 (len(data.markers), "marker point")) if n]
        if left:
            alone = len(data.volumes) + len(data.markers) == 1
            out.append("%s %s not in the file."
                       % (listed(left), "is" if alone else "are"))
        if data.truncated:
            out.append(data.note)
        return out


def _group(part: Any) -> str:
    """The parent a copy is listed under: its vehicle in a file of many, the
    SDK's group, else its object role, else the head of its address (``unit12/mesh3``,
    ``eTS_Prelit[unit0/mesh0]``)."""
    if part.vehicle or part.group or part.role:
        return part.vehicle or part.group or part.role
    head = part.label.split("[", 1)[0].split("/", 1)[0].strip()
    return head if head != part.label.strip() else ""
