"""EXPLORE surface. What an export of a 3D view holds (2026-12-24).

One rule for the ``.glb`` and the ``.obj``: the file holds what the switches
over the picture show at that moment. A person's own changes come as
``tasks_export.LeftOut``; a file nobody opened counts as its view opens
(``tasks_layers.LayerModel.opening_parts``).

The two differ in one thing. What starts switched off and still is goes into a
``.glb`` as a hidden layer. An ``.obj`` cannot hide anything, so it goes
without: walls of collision stood on the roads of a track, and every prop had
its broken pieces around it. :meth:`InView.said` tells which layers those are.

No Qt. Runs on a worker.
"""
from __future__ import annotations

from copy import copy
from dataclasses import dataclass
import math
from typing import Any

from ..words import broken_words, counted, listed
from . import bootstrap, tasks_layers, tasks_scene, tasks_track_scene

bootstrap.import_sdk()

from srcsdk.knowledge import stillscene                    # noqa: E402
from srcsdk.model import lineup                            # noqa: E402
from srcsdk.model.mesh import DISTANT, IDENTITY            # noqa: E402

#: What of a track is written apart, and hidden (:meth:`InView._apart`).
SKY, FAR_COPIES = "sky", "far copies"
AROUND = {SKY: "the sky", FAR_COPIES: "the copies of the track's own far parts"}


def called(layer: str) -> str:
    """What the view's switches call a layer. A file named its hidden layers
    *lighting* and *logical*, and the switches *lights* and *markers*."""
    if layer == DISTANT:
        layer = "lod"
    return tasks_layers.SAID.get(layer, (layer,))[0]


@dataclass(frozen=True)
class Subject:
    """One file, or the whole track it belongs to, as its view draws it."""

    scene: Any
    data: tasks_scene.SceneData
    materials: tuple
    rasters: dict
    paint: tasks_scene.PaintChoice | None = None
    track: bool = False


def read(asset: Any, content: Any = None, sidecars: bool = False,
         surface: Any = None, paint: str | None = None) -> Subject:
    """What the view draws of ``asset``, in the paint called ``paint``.
    ``sidecars`` joins a track's file with its companions, as the view does
    unless *Only this file* is on."""
    path = str(getattr(asset, "path", "") or "")
    is_track = tasks_track_scene.offer(path).supported
    if is_track:
        track = tasks_track_scene.prepare(path, sidecars, surface,
                                          asset=asset, content=content)
        scene, data = track.scene, track.data
        materials, rasters = track.materials, track.rasters
    else:
        scene = tasks_scene.scene_of(asset)
        data = tasks_scene.data_for_asset(asset, content, surface=surface,
                                          materials=False, uvs=True)
        if hasattr(surface, "report"):
            surface.report("reading the textures")
        materials, rasters = tasks_scene.appearance_for(asset, content)
    choice = tasks_scene.choose_paint(tasks_scene.paints(asset), paint)
    data, rasters = tasks_scene.with_paint(data, rasters, choice)
    return Subject(scene, data, materials, rasters, choice, is_track)


def sky_ground(scene: Any, view: "InView", rows: dict, rasters: dict) -> tuple:
    """``(materials, color)``: the ground that lets the sky through, and the
    color of that sky. ``rows`` is ``{name: MaterialRow}``."""
    clear = set()
    for batch in view.data.batches if view.data.sky_parts else ():
        part = view.parts.get(batch.part)
        row = rows.get(batch.material)
        if part is not None and getattr(
                part.draw_state, "equation", "") in ("", "over") and (
                part.opacity < 0.999
                or tasks_scene.draw_alpha(part, row)[0] == "BLEND"
                and not (row is not None and not row.alpha_is_coverage)):
            clear.add(batch.material)
    names = stillscene.over_the_sky(scene, clear) if clear else ()
    below = stillscene.sky_below(scene, rasters.get) if names else None
    return (names, below) if below else (frozenset(), None)


def laid_out(scene: Any, view: "InView") -> tuple:
    """``(scene, how many far pieces were cut)``: the scene as it is written,
    with each far piece that is shown out of the track's way, and the one
    vehicle that was chosen of many back at its own origin."""
    if view.vehicle:
        scene = lineup.alone(scene, view.vehicle)
    if view.data.broken or view.data.lineup:
        scene = numbered(scene)
    placed = scene.placements()
    pieces = [i for i in sorted(view.shown)
              if view.parts[i].role in stillscene.LAID_ROLES
              and placed[i][1] in (None, IDENTITY)]
    ground = stillscene.track_ground(scene) if pieces else {}
    meshes, laid = list(scene.meshes), 0
    for i in pieces:
        at = view.parts[i].mesh_index
        cut = stillscene.laid_under(meshes[at], ground, [
            volume for volume, seen in view.data.viewpoints if i not in seen])
        if cut is not None:
            meshes[at] = cut
            laid += 1
    if laid:
        scene = copy(scene)
        scene.meshes = meshes
    return scene, laid


def numbered(scene: Any) -> Any:
    """``scene`` without the faces of which a corner is no number, as a damaged
    file can have them. No view draws one, a .glb that holds one is opened by
    no program, and an .obj says *nan*."""
    def sound(values) -> bool:
        return all(map(math.isfinite, values))
    meshes = []
    for mesh in scene.meshes:
        bad = {i for i, v in enumerate(mesh.vertices) if not sound(v)}
        if bad or not all(map(sound, mesh.normals)) \
                or not all(sound(uv) for one in mesh.uvs for uv in one):
            mesh = copy(mesh)
            mesh.vertices = [(0.0, 0.0, 0.0) if i in bad else v
                             for i, v in enumerate(mesh.vertices)]
            mesh.normals = [v if sound(v) else (0.0, 0.0, 0.0)
                            for v in mesh.normals]
            mesh.uvs = [[uv if sound(uv) else (0.0, 0.0) for uv in one]
                        for one in mesh.uvs]
            mesh.triangles = [t for t in mesh.triangles
                              if bad.isdisjoint(t[:3])]
            mesh.segments = [s for s in mesh.segments if bad.isdisjoint(s)]
        meshes.append(mesh)
    scene = copy(scene)
    scene.meshes = meshes
    return scene


def stilled(ground, laid: int) -> list[str]:
    """What a person has to know of the two."""
    out = []
    if ground:
        out.append("The game shows the sky through %s, such as a wet road or "
                   "the sea. In the file its color is part of their pictures."
                   % counted(len(ground), "surface"))
    if laid:
        out.append("%s of far scenery %s cut away where %s over the track."
                   % (counted(laid, "piece"), *(
                       ("is", "it lies") if laid == 1
                       else ("are", "they lie"))))
    return out


class InView:
    """Which placements of ``data`` an export holds, and in which layer."""

    def __init__(self, data: Any, left: Any = None) -> None:
        self.data = data
        self.layers = tasks_layers.layers_for(data)
        every = {part.index: part for part in data.parts}
        self.left = left if left is not None and all(
            i in every and every[i].label == label for i, label in
            (*left.parts.items(), *left.added.items())) else None
        out, added = (self.left.parts, self.left.added) if self.left \
            else ({}, {})
        #: Placed by what is no number, in a damaged file: no view draws it.
        self.nowhere = {i for i, part in every.items() if data.broken and
                        not all(map(math.isfinite, part.object_transform))}
        self.parts = {i: part for i, part in every.items()
                      if i not in out and i not in self.nowhere}
        #: What is seen, and what is written hidden or not at all.
        self.shown = (self.layers.opening_parts(data) | set(added)) \
            & set(self.parts)
        self.apart = self._apart()
        self.shown -= set(self.apart)
        #: The one vehicle that is shown of a file of many, or "".
        self.vehicle = self._vehicle()

    def _vehicle(self) -> str:
        """A vehicle that was switched off is not in the file at all, not
        even as its distant model in a hidden layer."""
        if not self.data.lineup:
            return ""
        def of(indices):
            return {part.vehicle for part in self.data.parts
                    if part.index in indices}
        seen = of(self.shown)
        gone = of(self.layers.opening_parts(self.data)) - seen
        self.parts = {i: part for i, part in self.parts.items()
                      if part.vehicle not in gone}
        return seen.pop() if len(seen) == 1 else ""

    def _apart(self) -> dict:
        """``{placement: layer}`` for what only an eye can place, unless the
        file holds nothing else."""
        apart = {i: SKY for i in self.data.sky_parts or () if i in self.parts}
        if self.data.viewpoints:
            apart.update((i, FAR_COPIES)
                         for i in tasks_track_scene.far_copies(self.data)
                         if i in self.parts)
        return apart if self.shown - set(apart) else {}

    def layer(self, index: int) -> str:
        """The hidden layer a placement is in, or ``""`` for one that is seen."""
        return "" if index in self.shown else (
            self.apart.get(index) or self.parts[index].alternate or
            self.layers.part_role.get(index, "other"))

    def hidden(self) -> list[str]:
        """The hidden layers but those an eye places, in the switches' order."""
        order = [row.role for row in self.layers.rows]
        return sorted({self.layer(i) for i in self.parts
                       if i not in self.shown and i not in self.apart},
                      key=lambda name: (order.index(name) if name in order
                                        else -1, name))

    def hidden_words(self) -> list[str]:
        """The same, as the switches call them."""
        return list(dict.fromkeys(called(name) for name in self.hidden()))

    def around(self) -> list[str]:
        return [words for name, words in AROUND.items()
                if name in self.apart.values()]

    def said(self, hides: bool) -> list[str]:
        """What a person has to know of what is in the file and what is not.
        ``hides``: the file can hold a layer that is hidden."""
        words = list(self.left.said) if self.left else []
        off = [] if hides else self.hidden_words()
        out = []
        broken = len(self.nowhere) + sum(self.parts[i].damaged
                                         for i in self.shown)
        if broken:
            out.append(broken_words(broken) + ".")
        if self.data.lineup and not self.vehicle:
            out.append("The vehicles stand side by side, as in the view. The "
                       "game's own file gives them no places.")
        if self.layers.alone:
            out.append("This file holds only %s." % listed(
                ["%s: %s" % (name, about[:1].lower() + about[1:].rstrip("."))
                 for name, about in (tasks_layers.SAID.get(row.role, (
                     row.role, row.why)) for row in self.layers.rows)]))
        if words or off:
            out.append("Left out, as in the view: %s." % listed(words + off))
        if off:
            out.append("An OBJ cannot hide a layer: switch on what it should "
                       "hold before you export, or take the 3D scene (glTF), "
                       "which has them all.")
        if self.around() and not hides:
            out.append("The view shows %s by where you stand, which a file "
                       "cannot, so %s left out too." % (
                           listed(self.around()),
                           "it is" if self.around() == [AROUND[SKY]]
                           else "they are"))
        kinds = {batch.kind for batch in self.data.batches
                 if batch.part in self.shown}
        lost = not hides and "point" in kinds
        if kinds and "tri" not in kinds:
            out.append("It holds %s and no surfaces.%s" % (
                listed([name for kind, name in (
                    ("line", "lines"), ("point", "points")) if kind in kinds]),
                "" if lost else " Blender shows them while you work and leaves "
                "them out of a rendered picture."))
        if lost:            # measured with Blender 5.2
            out.append("Blender opens no points from an OBJ. The 3D scene "
                       "(glTF) has them.")
        return out
