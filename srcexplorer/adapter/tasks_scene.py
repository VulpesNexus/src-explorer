"""EXPLORE surface. The viewport's adapter half: a scene flattened **by the
SDK**, not by the UI.

Why this module exists, and why it is the fix for a defect rather than a
feature. The first proof of concept drew a model by walking ``scene.meshes``
and reading ``mesh.vertices`` straight out of each one. Every one of those
vertices is in the mesh's **own object space** — ``model.mesh.Mesh`` says so in
its first line — and the thing that puts a mesh where it belongs is a
*placement*, which lives on ``Scene`` beside it. Skipping the placements draws
a car with its four wheels stacked inside the gearbox and both doors closed
into the sills, because that is literally where those meshes are before their
transforms are applied.

Measured on retail ``CAR1.BGV``: **45 placements, 33 of them non-identity,
displaced by up to 2.401 m**, and one wheel mesh drawn at four corners. The
old widget drew 33 meshes once each at the origin, so it lost 12 drawn copies
outright and mislocated 33 more.

The rule this module exists to enforce is already written down in the SDK, at
``model/mesh.py`` in ``world_triangles``:

    Consumers go through here rather than reading ``mesh.triangles``
    directly, which is why it lives on ``Scene`` and not in a viewer --
    the viewport, OBJ export and any future glTF export all need the same
    answer, and a face normal computed from the wrong winding points into
    the surface.

So nothing here computes a transform. ``Scene.world_vertices``,
``Scene.world_normals`` and ``Scene.world_triangles`` are called and their
answers are copied into flat buffers; the mirroring rule, the inverse-transpose
for normals and the winding correction all stay in the one place that owns
them. If a placement is ever wrong it is wrong for the exporter, the Blender
bundle and the viewport together — which is the property that makes it fixable.

What comes out is deliberately dumb: flat ``array`` buffers a renderer can hand
to OpenGL without touching, plus one row per placement carrying the semantics
the SDK already attached (``extras_for`` / ``mesh_extras_for``) — the part
type, the object role, the LOD, the mesh role, the opacity. The view layer
picks colors and draws; it never decides *where* anything goes and never
decides *what* anything is.

Follows the Part 1 rules: imports ``srcsdk`` (it is the adapter), imports no
Qt, and hands out frozen values.
"""
from __future__ import annotations

import colorsys
import os
import math
import re
import time
from array import array
from copy import copy
from dataclasses import dataclass, field, replace
from typing import Any, Iterable

from . import bootstrap
from . import vocab as _vocab

bootstrap.import_sdk()

from srcsdk.core import preview as preview_mod        # noqa: E402
from srcsdk.knowledge import resolve as resolve_mod   # noqa: E402
from srcsdk.knowledge import vehiclepaints            # noqa: E402
from srcsdk.model import export as export_mod         # noqa: E402
from srcsdk.model import lineup as lineup_mod         # noqa: E402
from srcsdk.model import mesh as mesh_mod             # noqa: E402
from srcsdk.model.mesh import OPAQUE_OPACITY          # noqa: E402

#: Opacity is stored 0..128 on a Burnout vehicle mesh (``srcsdk.source_opacity``
#: — 128 on a body panel, 37 on glass, measured on CAR1.BGV). The renderer wants
#: 0..1, and the division belongs here rather than in a shader so that the one
#: place that knows the engine's scale is the layer that talks to the engine's
#: SDK.
#:
#: **The number is not this layer's** (RC-V6). ``model.mesh.OPAQUE_OPACITY``
#: is where it was measured — 128 on 6,040 of 6,077 non-glass meshes across 67
#: retail vehicles — and ``carbuild`` refuses an authored value above it. A
#: literal here would have been a second opinion about the engine's own scale.
OPACITY_FULL = float(OPAQUE_OPACITY)

#: Containers whose **own embedded atlas** carries an alpha byte that is not
#: coverage. A Generation 2/3 vehicle (``.bgv``/``.btv``) samples one atlas
#: for body, lamps, wheels and livery, and its alpha is continuous, differs by
#: surface class and sits at zero over large areas the car's own geometry
#: samples — ``srcsdk.tools.iconrender.TEXEL_ALPHA_IS_COVERAGE`` measured it
#: (*"on a Burnout Revenge atlas it deletes whole meshes"*: a wing top, every
#: tyre's running band, a lamp lens) against the game's own front-end icons.
#: The viewport read it as coverage, and that is the report of 2026-10-24
#: *"Revenge cars are sorta see-through"*: retail Revenge ``AS/CAR1A.BGV``
#: holds 31,299 of 65,536 atlas texels below alpha 32, B3 ``COMP/CAR1.BGV``
#: 26,727, and the Xbox atlases the same art (51,098 of 131,072 on Revenge
#: ``Car1A.bgv``). The surface's opacity is the mesh's own byte
#: (``srcsdk.source_opacity``), which this module already reads.
#:
#: Burnout 2's ``.rcx``/``.rcf`` skin is not listed: its alpha is all but
#: opaque (``JMUS.RCX`` 130,791 of 131,072 texels at 224 or above) and its
#: glass is a material state, not an alpha (``codecs.rcx.render_state``).
VEHICLE_ATLAS_CONTAINERS = (".bgv", ".btv")

#: Beyond this many triangles a scene is summarized rather than fully buffered
#: by :func:`scene_data`. It is not a drawing budget — the renderer has its own
#: and draws every triangle it is given — it is a guard against building a
#: 400 MB vertex buffer for a pathological asset on a machine that is also
#: running a certification suite. A track measured on this project is ~350,000
#: triangles, so the ceiling sits well above the largest real subject.
MAX_TRIANGLES = 2_000_000

#: Farther from the origin, in units, than any model has a point: beyond it a
#: 32-bit number no longer counts whole units, so nothing keeps its shape. A
#: damaged file can say 10^33, or no number at all, and one such vertex must
#: not decide how far back to stand.
FARTHEST = 2.0 ** 24

#: The floor between two progress reports out of the placement loop, in
#: seconds.
#:
#: **Measured, and it is about what the UI thread can absorb rather than
#: about what the loop can say.** The loop reports once per 64 placements;
#: retail ``FWYL.PSW`` has 4,230 placements and flattens in about 1.1 s, so
#: that rule emits 66 reports — one every 17 ms — while one delivery of a
#: progress event costs the shell 25 to 51 ms (measured offscreen, in
#: ``Bridge._on_event``: the status row repaints). The UI thread then cannot
#: drain the queue faster than the worker fills it, and ``Bridge.drain``,
#: which has no per-tick budget of its own, stays inside its loop for as long
#: as the task runs — a task that moved work *off* the UI thread giving it
#: back as event delivery. 100 ms is Nielsen's *instantaneous* threshold and
#: cuts a track to about 11 reports; the cancellation poll is untouched and
#: still runs once per placement, because *Stop* must be noticed at the
#: boundary, not at the next thing worth saying.
REPORT_INTERVAL = 0.1


# ------------------------------------------------------------------ values --
@dataclass(frozen=True)
class PartRow:
    """One **placement** — the engine's unit of a drawn thing, and the unit a
    person selects, isolates and frames.

    Not one mesh: a car holds one wheel mesh and four placements of it, and a
    person who clicks *front left wheel* means one of the four. ``mesh_index``
    says which geometry is drawn here so that two placements sharing a mesh
    are still visibly the same object.
    """

    index: int                      # placement index, stable for selection
    mesh_index: int
    label: str
    group: str = ""                 # 'body_parts', 'wheels', '' for the shell
    role: str = ""                  # srcsdk.object_role
    part_type: str = ""             # 'LeftDoor', 'FrontBumper', ...
    #: What a list files a thing of a track under and calls it, in words
    #: (``tasks_track_scene.named``); ``label`` stays its address in the file.
    heading: str = ""
    called: str = ""
    slot: int = -1                  # srcsdk.object_slot
    lod: int = -1                   # srcsdk.lod
    mesh_role: str = ""             # 'body' | 'glass' | 'rim' | 'tyre' | ...
    opacity: float = 1.0            # 0..1, from srcsdk.source_opacity/128
    texture_index: int = -1
    #: The file's own colour for this surface (``srcsdk.material_colour``,
    #: RGB), or ``None`` where the record states none. A renderer multiplies
    #: it into what it draws — the texel where the surface is textured, the
    #: whole colour where it is not. Burnout 2 glass is ``(0, 0, 0)``.
    tint: tuple[float, float, float] | None = None
    #: ``False`` only where the file says the surface is drawn **untextured**
    #: (``srcsdk.textured``, a GS prim without ``TME``). Its UVs exist and are
    #: not a lookup the game makes: Burnout 2's glass spans the whole sheet,
    #: and sampling it is what drew the sheet in the windows.
    textured: bool = True
    #: The surface takes the color chosen for the vehicle (``srcsdk.painted``).
    painted: bool = False
    #: What this copy is when the game draws it instead of another one here
    #: (``srcsdk.alternate``: "distant model", "later frames"), or "". The view
    #: starts with it hidden, so two versions of one thing never overlap.
    alternate: str = ""
    #: The vehicle it is of, in a file of many (``srcsdk.model.lineup``).
    vehicle: str = ""
    #: Far scenery that no place of its track shows, so the game never draws
    #: it (``resolve.name_viewpoints``). It has a switch of its own.
    unused: bool = False

    @property
    def distant(self) -> bool:
        """The copy the game draws from far away."""
        return self.alternate == mesh_mod.DISTANT

    @property
    def damaged(self) -> bool:
        """Whether it reaches where no model does (:data:`FARTHEST`)."""
        return not all(-FARTHEST < v < FARTHEST for v in (*self.lo, *self.hi))

    prelit: bool = False           # complete colors with a declared native RGB unity
    color_interpolation: str | None = None  # explicit producer declaration
    has_normals: bool = False
    draw_state: Any = None          # source material identity and native draw state
    triangles: int = 0
    vertices: int = 0
    center: tuple[float, float, float] = (0.0, 0.0, 0.0)
    lo: tuple[float, float, float] = (0.0, 0.0, 0.0)
    hi: tuple[float, float, float] = (0.0, 0.0, 0.0)
    displaced: float = 0.0          # how far its transform moves it, in meters
    object_transform: tuple[float, ...] = ()  # original SDK placement; no camera/phase inferred
    native_positions: tuple = ()      # original local stream, only typed native vehicle meshes
    native_normals: tuple = ()        # magnitude preserved; world_normals may normalize it
    native_draw_batches: tuple = ()   # original PS2 triangle ranges; never globally regroup passes
    #: The decoded PS2 vehicle reflection pass's coverage, or ``None``:
    #: ``(facing alpha, grazing alpha, r, g, b)`` in 0..1. See
    #: :func:`vehicle_reflection`. The environment image it samples is not
    #: decoded, so a renderer states its stand-in for that image.
    reflection: tuple | None = None

    @property
    def title(self) -> str:
        """What a person should see in a list. The part type when the SDK
        named one, because *Left door* is the answer and
        ``lod3/bodypart[0]/mesh0`` is the address."""
        if self.called:
            return self.called
        if self.part_type:
            return self.part_type
        if self.mesh_role:
            return self.mesh_role
        return self.label or "part %d" % self.index


@dataclass(frozen=True)
class Batch:
    """One contiguous run of indices drawn with one material.

    A placement can span several materials (a door is paint plus glass), and a
    renderer wants to change state as rarely as possible, so the run rather
    than the placement is the drawing unit. ``part`` points back at the
    :class:`PartRow` so selection, isolation and picking stay in placement
    terms.
    """

    part: int
    material: str
    start: int
    count: int
    opacity: float = 1.0
    kind: str = "tri"               # 'tri' | 'line' | 'point'
    has_uvs: bool = False            # UV0 covers every vertex in this mesh


@dataclass(frozen=True)
class MaterialRow:
    """A material and whatever the SDK could bind to it.

    ``rgb`` is ``knowledge.resolve.average_colour`` of the raster this material
    actually resolves to, divided by ``resolve.AVERAGE_COLOUR_UNITY`` — the
    same resolution the ``.mtl`` writer uses, so the view and the exported
    bundle cannot disagree about what a surface is painted with.

    **The pixels are not here** (register row RC-V15). This row used to carry
    the decoded raster as ``rgba`` bytes "so a renderer that can texture does
    not have to ask again", and no renderer then sampled them: measured, the
    only reads of the field in the whole shell were two truthiness tests in
    ``view3d/palette.py`` asking whether the material bound anything at all,
    which is what :attr:`has_raster` says in a boolean. The carried promise
    cost 288 KiB on retail ``CAR1.BGV`` and **10.7 MiB on retail APTS.PSW**
    (112 of 114 materials with a raster), copied out of the codec, held for
    the life of the scene and drawn by nothing. The viewport now receives
    pixels separately through :func:`appearance_for`, after geometry appears.
    Metadata-only callers still avoid that cost.
    """

    name: str
    rgb: tuple[float, float, float] = (0.72, 0.72, 0.74)
    state: str = ""                 # resolve.BOUND / LISTED / MISSING
    source: str = ""
    width: int = 0
    height: int = 0
    why: str = ""
    #: Whether the resolution reached a *decoded* raster. Not the same
    #: question as ``state == "bound"``: a binding can name a texture the
    #: dictionary would not decode, and a surface painted from a mean colour
    #: is a different claim from one painted from a name.
    has_raster: bool = False
    #: The **label of the raster this material actually resolved to**, or
    #: ``""``. Carried rather than inferred, because it is the join a surface
    #: needs to answer *"which texture does this mesh wear?"* and the two
    #: names only look interchangeable: a car's ``paint`` material happens to
    #: bind a track called ``paint``, and its ``VehicleUnderside`` material
    #: binds nothing at all while a *track* of that name exists in a shared
    #: dictionary. Matching by name would have reported the second as bound.
    texture: str = ""
    #: Whether the raster's **alpha byte is coverage** — a hole where it is
    #: zero. ``False`` for a Generation 2/3 vehicle's own atlas; see
    #: :data:`VEHICLE_ATLAS_CONTAINERS`. A renderer then draws the texels
    #: opaque and leaves the surface's opacity to the mesh's own byte.
    alpha_is_coverage: bool = True
    #: A Generation 2/3 vehicle's own texture is drawn at twice its stored
    #: color where the light is full. The PS2's modulate counts 128 as one,
    #: and the Xbox build's pixel shaders say it outright: every textured one
    #: ends ``T0 * V0`` with an output scale of two. The four consoles store
    #: the same values at the same points of a car (Xbox and PS2 agree at
    #: 0.99, measured 2026-12-23), so the rule is the artwork's and not one
    #: console's. A draw transform; the file's ImageTrack is untouched.
    doubled: bool = False
    alpha_mode: str = ""          # OPAQUE/MASK/BLEND from declared GS state
    alpha_cutoff: float = 0.5

    @property
    def textured(self) -> bool:
        return self.has_raster and self.width > 0 and self.height > 0


@dataclass(frozen=True)
class VolumeRow:
    """One recovered **extent** — where something is, not what it looks like.

    A separate channel from the geometry, and it has to stay separate for the
    reason ``core.preview.VolumeTrack`` gives: a bounding box added as a mesh
    would be counted as geometry by the exporter, the fidelity audit and every
    vertex-count oracle, and on screen a person could mistake a box for a
    model. So it travels beside the triangles, is drawn as wireframe in its own
    palette, and says what it bounds.

    This is the entire visible content of every Xbox and GameCube car and every
    GameCube stream unit. A viewport that draws nothing for those is not empty
    — it is wrong, because the SDK is holding the answer.
    """

    label: str
    corners: tuple[tuple[float, float, float], ...] = ()
    edges: tuple[tuple[int, int], ...] = ()
    role: str = ""
    grade: str = ""
    note: str = ""

    def bounds(self):
        if not self.corners:
            return ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        xs, ys, zs = zip(*self.corners)
        return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))


@dataclass(frozen=True)
class MarkerRow:
    """One **named point** the file declares — an anchor, not a surface.

    The third channel, beside the triangles and the extents, and separate for
    the same reason they are (register row RC-V17). A tag point folded into
    the geometry would be counted as a vertex by the exporter, the fidelity
    audit and every vertex-count oracle, and on screen a person could mistake
    a glyph for a part of the car.

    ``normal`` is the direction the file states and it is carried unchanged:
    `codecs.bgvmodel` records that 515 of 12,152 vehicle tags are not unit
    length *"so it is carried as read and never normalized"*, and a marker
    that states no direction at all has ``normal == (0, 0, 0)``.
    """

    label: str
    kind: str = ""                  # the producer's own slot name
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    normal: tuple[float, float, float] = (0.0, 0.0, 0.0)
    role: str = ""                  # the producer's array name; classify maps it
    grade: str = ""
    note: str = ""

    @property
    def oriented(self) -> bool:
        return any(self.normal)


@dataclass(frozen=True)
class MarkerBatch:
    """Every marker one asset published, with who reads each kind.

    ``consumers`` is ``[(kind, status, sentence)]`` **in the producer's
    order**, and it is carried rather than summarized because a marker layer
    that drew eighteen kinds alike would present a kind with no located reader
    as live. The status words are the SDK's
    (`model.vehicletagauthor.CONSUMER_STATES`); nothing here decides one, and
    nothing here shortens a sentence — the sentences carry their own search
    space, which is what keeps *"not found"* from reading as *"never read"*.
    """

    rows: tuple[MarkerRow, ...] = ()
    consumers: tuple[tuple[str, str, str], ...] = ()
    role: str = ""                  # the producer's array name
    note: str = ""                  # the producer's caveat, printed verbatim
    label: str = ""

    def __len__(self) -> int:
        return len(self.rows)

    @property
    def kinds(self) -> tuple[str, ...]:
        seen: list[str] = []
        for row in self.rows:
            if row.kind not in seen:
                seen.append(row.kind)
        return tuple(seen)

    def counts(self) -> tuple[tuple[str, int], ...]:
        out: dict[str, int] = {}
        for row in self.rows:
            out[row.kind] = out.get(row.kind, 0) + 1
        return tuple((k, out[k]) for k in self.kinds)

    def bounds(self):
        if not self.rows:
            return ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        xs, ys, zs = zip(*[r.position for r in self.rows])
        return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))


@dataclass(frozen=True)
class Expanded:
    """One index array **de-indexed** into flat vertex buffers.

    Why a renderer wants this and why it is built here. PySide6 binds
    ``glDrawElements`` with an integer ``indices`` parameter it will not accept
    as a byte offset into a bound element buffer, so ``view3d.glview`` draws
    each batch with ``glDrawArrays`` and has to expand the shared index array
    into a flat vertex array first. That expansion is a pure Python loop over
    every index, and it ran inside ``paintGL`` — on the UI thread, once per
    upload for each of the three channels. Measured on this machine (project
    venv, CPython 3.14, offscreen): expanding all three channels of retail
    ``TRACKS/FORWARD/FWYL/FWYL.PSW`` — 408,221 triangles, and only its own
    reverse layout is larger, at 408,685 of the 30 retail Burnout 2 track
    scenes — takes **0.453 s**, and of retail ``CAR1.BGV`` 0.004 s. So on a
    paint handler spent about half a second per upload doing arithmetic that
    has no reason to be on the UI thread at all.

    Nothing here is Qt and nothing here knows about a card: two ``array("f")``
    buffers, 3 floats per vertex, safe to build on a worker thread and hand
    over. The renderer keeps the in-place fallback for a scene nobody
    prepared, which is what keeps a hand-built fixture drawable.
    """

    positions: array = field(default_factory=lambda: array("f"))
    normals: array = field(default_factory=lambda: array("f"))

    def __bool__(self) -> bool:
        return bool(self.positions)


#: The gray of a collision surface whose file states no kind.
COLLISION_GRAY = (0.55, 0.55, 0.55)


def collision_rgb(material: str) -> tuple:
    """One muted color per collision surface kind, the same in every track.

    The kind is the number that ends the material's name
    (``collision_tag_1``, ``collision_tag_0x0011``); its hue steps by the
    golden angle, so kinds with neighboring numbers do not look alike.
    """
    _name, _sep, kind = material.rpartition("_tag_")
    try:
        number = int(kind, 0) if _sep else None
    except ValueError:
        number = None
    if number is None:
        return COLLISION_GRAY
    return colorsys.hsv_to_rgb((number * 0.618034) % 1.0, 0.42, 0.72)


def draw_alpha(part, material=None):
    """Per-draw alpha declaration; texture names are not material identity.

    These texture-coverage summaries do not implement native vertex/TEXA
    alpha, filtered raw-alpha precision, or the full GS framebuffer pipeline.
    Saturated raw values above128 are indistinguishable in the decoded image;
    higher cutoffs reject conservatively instead of inventing lost alpha.
    """
    state = getattr(part, "draw_state", None)
    # What this draw's own material says comes first: one picture can be cut
    # out on a fence and half transparent on a pane.
    stated = state.declared_alpha() if state is not None else None
    if stated is None:
        mode = getattr(material, "alpha_mode", None)
        return mode, getattr(material, "alpha_cutoff", None) if mode == "MASK" else None
    mode, cutoff = stated
    if mode == "BLEND" and not state.reads_texture_alpha:
        mode = "OPAQUE"                 # the constant alone (part_opacity)
    return mode, cutoff


def expand_indexed(positions: array, normals: array,
                   indices: Iterable[int]) -> Expanded:
    """De-index one channel: positions and normals, 3 floats per vertex.

    **One implementation, reached from both threads.** ``glview.expand``
    delegates here rather than holding a second copy of the loop, so a scene
    prepared on the worker and a scene expanded in the paint handler cannot
    disagree about what the card is shown. What ``test_scene_prep`` then
    proves by comparing them is the *pairing* — that the buffers a prepared
    scene carries were built from the index array it carries, over the
    positions it carries — not that two readings of one rule agree.

    A vertex whose normal is off the end of ``normals`` gets a zero normal:
    the renderer's signal to flat-shade from the face winding, which is the
    same rule :func:`scene_data` writes into the buffer for a mesh that
    supplied none.
    """
    p_out = array("f")
    n_out = array("f")
    for i in indices:
        b = i * 3
        p_out.append(positions[b]); p_out.append(positions[b + 1])
        p_out.append(positions[b + 2])
        if b + 2 < len(normals):
            n_out.append(normals[b]); n_out.append(normals[b + 1])
            n_out.append(normals[b + 2])
        else:
            n_out.append(0.0); n_out.append(0.0); n_out.append(0.0)
    return Expanded(positions=p_out, normals=n_out)


@dataclass(frozen=True)
class SceneData:
    """Everything a viewport needs and nothing it must compute.

    Buffers are flat and world-space. ``positions``/``normals`` are 3 floats
    per vertex; ``indices`` are 3 per triangle into those vertices. Vertices
    are **not** shared between placements: a mesh drawn at four corners
    contributes four copies, because they are at four different places once
    the transform is applied and de-duplicating them would mean re-deriving
    the transform at draw time, which is the defect this module exists to
    remove.

    ``uvs`` is **empty unless it was asked for** (register row RC-V15): 2
    floats per vertex, aligned with ``positions``. The Explorer requests it
    when flattening for its textured viewport; other callers keep the empty
    default. ``expanded_uvs`` follows the triangle indices for the GPU path.
    """

    name: str = ""
    #: The container extension this scene came out of, lowercased and with its
    #: dot (``".bgv"``, ``".rcx"``, ``""`` for a scene built by hand).
    #:
    #: **Carried so the role names can be looked up in the right table.** A
    #: codec attaches its own array name as ``srcsdk.object_role``, and
    #: ``wheel`` is an array name in three of them — `classify.CONTAINER_KINDS`
    #: says which table a given container's names are keys of, and without the
    #: extension a consumer has to search the tables in turn and can attribute
    #: a `.rcx` wheel to `.tra`'s field (register row RC-V3). It is the file's
    #: own suffix, not an identification: `core.gamesource` owns *what a file
    #: is* and nothing here decides that.
    container: str = ""
    positions: array = field(default_factory=lambda: array("f"))
    normals: array = field(default_factory=lambda: array("f"))
    uvs: array = field(default_factory=lambda: array("f"))
    colors: array = field(default_factory=lambda: array("f"))
    indices: array = field(default_factory=lambda: array("I"))
    line_indices: array = field(default_factory=lambda: array("I"))
    point_indices: array = field(default_factory=lambda: array("I"))
    parts: tuple[PartRow, ...] = ()
    batches: tuple[Batch, ...] = ()
    materials: tuple[MaterialRow, ...] = ()
    environment: Any = None          # decoded context; no time/weather selection invented
    frontend_lighting: Any = None    # verified phase offer; not an implicitly selected lighting rig
    volumes: tuple[VolumeRow, ...] = ()
    #: The named points, in their own channel beside the extents
    #: (register row RC-V17). Empty for every asset whose codec publishes no
    #: ``MARKERS`` preview, which is every container but a vehicle today.
    markers: MarkerBatch = field(default_factory=MarkerBatch)
    lo: tuple[float, float, float] = (0.0, 0.0, 0.0)
    hi: tuple[float, float, float] = (0.0, 0.0, 0.0)
    lods: tuple[int, ...] = ()
    groups: tuple[str, ...] = ()
    triangle_count: int = 0
    vertex_count: int = 0
    placement_count: int = 0
    mesh_count: int = 0
    seconds: float = 0.0
    note: str = ""
    truncated: bool = False
    #: How many parts reach where no model does (:attr:`PartRow.damaged`).
    broken: int = 0
    #: Whether the three ``expanded_*`` channels below were built. A scene the
    #: caller did not ask to prepare carries empty ones and the renderer
    #: expands in the paint handler instead, so nothing is required to ask.
    prepared: bool = False
    #: The de-indexed vertex buffers, one per index channel, built on the
    #: worker when ``prepared=True``. They cost memory — **29.4 MB** across
    #: the three channels on retail ``FWYL.PSW`` (0.3 MB on ``CAR1.BGV``),
    #: held for the life of the scene rather than for an upload's duration —
    #: and they buy a paint handler that allocates GL buffers and nothing
    #: else. Asked for by the viewport's document and by nobody else.
    expanded_tris: Expanded = field(default_factory=Expanded)
    expanded_lines: Expanded = field(default_factory=Expanded)
    expanded_points: Expanded = field(default_factory=Expanded)
    expanded_uvs: array = field(default_factory=lambda: array("f"))
    expanded_colors: array = field(default_factory=lambda: array("f"))
    #: Explicit complete batch permutation supplied by a qualified caller.
    #: None keeps the ordinary viewer pipeline. No codec or phase number
    #: supplies this automatically: resident/streamed native order is separate.
    native_depth_order: tuple[int, ...] | None = None
    #: Authored world submission rank per batch (aligned with ``batches``),
    #: or None. A rank is the position of the batch's material in the
    #: streamed world's material-major draw order (``tasks_track_scene``);
    #: None for a batch the world order does not name. Renderers order
    #: drawing and picking by it inside a phase instead of by eye distance,
    #: so coplanar overlays resolve the same way from every camera.
    submission_order: tuple | None = None
    #: Positions of ranked blended batches that repeat triangles of a
    #: later-ranked opaque batch in the same pass (Burnout 2 APTL's
    #: ``APT_RoadBlankWET`` over ``APT_Road_Blank``). Renderers draw them at
    #: their rank with their authored depth write, so the later material wins
    #: on equal depth as in the game. Empty when there are none.
    submission_early: frozenset = frozenset()
    #: Parts a renderer draws around the eye, behind everything: the sky dome
    #: of a track, which the game centers on the camera and the file therefore
    #: states no place for (``srcsdk.knowledge.resolve.RESIDENT_CAMERA_RELATIVE``).
    #: Empty where the dome is all there is, which is then an object like any
    #: other. These parts take no part in ``lo``/``hi``, nor does far scenery
    #: (:data:`FAR_ROLES`) where there is anything nearer.
    sky_parts: frozenset = frozenset()
    #: ``((prism, parts), ...)``: the far scenery the game draws from inside
    #: each unit of a Burnout 1 or 2 track. ``palette.unseen_backdrops`` reads it.
    viewpoints: tuple = ()
    #: The far scenery among them that repeats a part of the track itself, to
    #: leave out where no unit says what is seen: from the air.
    far_twins: frozenset = frozenset()
    #: ``{first index of a batch: a face normal for each of its corners}`` for
    #: the far scenery whose mesh states none: the view tells by them how far
    #: a face may stand in front of the real thing (``palette.depth_push``).
    planes: dict = field(default_factory=dict)
    #: Whether baked light starts brightened in this scene
    #: (``view3d.palette.lifted``). True for the worlds of Burnout 3 and
    #: later, which the game finishes with passes no viewer draws.
    lift_light: bool = False
    #: The role the opened file is about, and that its view starts with: the
    #: lanes of a track whose page was opened by its ``GAMEDATA.BGD``.
    subject: str = ""
    #: How near the eye may come, in world units; 0.0 leaves it to the scene's
    #: size (``view3d.camera.Camera.closest``).
    closest: float = 0.0
    #: What the overview frames where ``lo``/``hi`` would be too wide a view
    #: of it: ``(lo, hi)`` of a track's roads and buildings, without its sea.
    home: tuple = ()
    #: Where a first look stands: ``(eye, direction)`` on a track's start line.
    start: tuple = ()
    #: What the list of views calls it, where it is no start line.
    start_name: str = ""
    #: Texture addressing per material and axis, as the producer declares it:
    #: ``{material: (s_mode, t_mode)}``, modes ``repeat``, ``mirror`` or
    #: ``clamp`` (the Nintendo DS readers' ``material_wrap`` scene attribute,
    #: from TEXIMAGE_PARAM's repeat and flip flags). A material not named here
    #: repeats on both axes, which is what every renderer did before.
    material_wrap: dict = field(default_factory=dict)
    #: ``{vehicle: where it was put}`` in a file of many vehicles, which
    #: states no place for any of them (``srcsdk.model.lineup``).
    lineup: dict = field(default_factory=dict)
    #: The codec's own sentence for why this model wears no material, or
    #: ``""`` (:func:`material_note`): a Burnout Legends DS vehicle the
    #: loader table cannot bind says which liveries it would have to choose.
    #: Shown in place of the generic placeholder sentence.
    material_note: str = ""

    @property
    def empty(self) -> bool:
        """Nothing to draw at all — **in any channel this scene carries**.

        The distinction is the point. A scene with no triangles but 78 stream
        hulls is not empty, and the current Explorer opens its 3D tab for
        exactly that case; reporting it as empty is how every Xbox and
        GameCube car came to show a blank pane.

        **There are three channels and this answered for two** (register row
        RC-V21). ``markers`` arrived as a channel of its own with RC-V17 --
        beside the triangles and the extents, and separate for the same
        reason they are — and this property was not extended with it, so an
        asset that published only markers would report an empty scene and
        frame nothing while :func:`tasks_layers.layers_for` already listed
        its one switch (*"No surfaces is not no content"*). The filter was
        ready and the viewport was not. No corpus asset is markers-only
        today, which is exactly why this is worth stating in code rather
        than leaving for the file that finds it.
        """
        return not self.parts and not self.volumes and not len(self.markers)

    @property
    def drawable_geometry(self) -> bool:
        """True when there are surfaces, lines or points to draw."""
        return bool(self.indices or self.line_indices or self.point_indices)

    @property
    def center(self) -> tuple[float, float, float]:
        return tuple((self.lo[i] + self.hi[i]) / 2.0 for i in range(3))

    @property
    def radius(self) -> float:
        span = [self.hi[i] - self.lo[i] for i in range(3)]
        return max(1e-4, (sum(s * s for s in span) ** 0.5) / 2.0)

    def summary(self) -> str:
        """The one line a viewport prints under itself. Counts only — every
        number here was measured on the scene, none is a rounding of another."""
        bits = ["%s triangles" % f"{self.triangle_count:,}",
                "%d placements" % self.placement_count,
                "%d meshes" % self.mesh_count]
        if len(self.lods) > 1:
            bits.append("%d LODs" % len(self.lods))
        if self.materials:
            bits.append("%d materials" % len(self.materials))
        if self.volumes:
            bits.append("%d bounded volumes" % len(self.volumes))
        return "  ·  ".join(bits)


# ------------------------------------------------------------------- build --
def _extras(scene, index: int) -> tuple[dict, dict]:
    """``(placement extras, mesh extras)`` — through the accessors, never off
    the parallel lists, because a scene built before they existed answers
    ``None`` there and raises here."""
    try:
        ex = scene.extras_for(index) or {}
    except Exception:                                    # noqa: BLE001
        ex = {}
    try:
        mex = scene.mesh_extras_for(index) or {}
    except Exception:                                    # noqa: BLE001
        mex = {}
    return ex, mex


#: The scenery behind a track, by its codec's word: Burnout 2's backdrops and
#: Burnout 1's sky stream.
FAR_ROLES = frozenset(("backdrop", "backdrop_alpha", "sky_s"))
#: A skyline turned over in the water (``srcsdk.model.gen2scenery``).
MIRRORED = "reflection"


def _stated_opacity(mesh) -> float:
    """The constant a track material's own blend multiplies the surface by
    (``srcsdk.model.drawstate``): glass, wet road, and light glows whose
    picture is opaque. 1.0 where it states none."""
    stated = getattr(getattr(mesh, "draw_state", None), "opacity", None)
    return 1.0 if stated is None else max(0.0, min(1.0, float(stated)))


def _render_state(mex: dict) -> tuple:
    """``(tint, textured, opacity)`` for one placement, from what its mesh
    states about how it is drawn — and nothing else.

    **Opacity** is the file's byte where it states one
    (``srcsdk.source_opacity``, 0..128 on a Generation 2/3 vehicle mesh),
    else the alpha of the record's material colour (``srcsdk.material_colour``,
    0..1 on a Burnout 2 car: 0.75 on ``JMUS.RCX``'s glass, its
    ``mrGlassOpacity``), else opaque. A file that states both is read by its
    byte, the more specific word.

    **Tint and textured** are ``codecs.rcx.render_state``'s, carried as they
    arrive: a Burnout 2 render object whose GIF prim has no ``TME`` is drawn
    untextured in its material colour, which is how the game draws its glass
    and the reason the viewport drew the whole sheet there instead (2026-10-24,
    726 of 726 such objects over 464 PS2 car files carry a glass bit).
    """
    colour = mex.get("srcsdk.material_colour")
    tint = None
    alpha = None
    if colour is not None and len(colour) >= 3:
        tint = tuple(float(c) for c in colour[:3])
        if len(colour) >= 4:
            alpha = float(colour[3])
    native = mex.get("native_opacity")
    if "srcsdk.source_opacity" in mex:
        opacity = float(mex["srcsdk.source_opacity"]) / OPACITY_FULL
    elif (native is not None and len(native) >= 1
          and isinstance(native[0], (int, float)) and math.isfinite(native[0])
          and 0.0 <= native[0] <= 1.0):
        # An Xbox Generation 2/3 vehicle mesh states its opacity as a float
        # (`codecs.bgvxbox`, ``native_opacity``), carried here unconverted.
        # Measured over every held Burnout 3 and Revenge Xbox vehicle: the
        # first float is 1.0 on every non-glass placement and equals the
        # second, below 1, on every glass and translucent one; over the 348
        # Revenge PAL glass/translucent meshes paired with their PS2 twins it
        # never decreases as the PS2 byte rises (92 -> 185/255,
        # 7 -> 15/255; 4 and 5 both -> 10.2/255). Correlated, not decoded:
        # the Xbox blend that consumes it is not traced.
        # Reading it is what stops Xbox glass drawing as an opaque sheet.
        opacity = float(native[0])
    elif alpha is not None:
        opacity = alpha
    else:
        opacity = 1.0
    textured = mex.get("srcsdk.textured")
    return (tint, textured is not False,
            max(0.0, min(1.0, opacity)))


#: Glass-class roles of a Generation 3 vehicle mesh (``CB4VehicleMesh``
#: roles 0x100 glass, 0x200 translucent), whose base pass samples the global
#: ``UnbrokenGlass`` register.
VEHICLE_GLASS_ROLES = 0x300

#: ``ALPHA_2`` of the reflection context, ``(Cs - Cd) * Ad + Cd``: the
#: reflection is laid over the base pass by the destination alpha the base
#: pass wrote, which is the per-vertex alpha VU1 produced.
REFLECTION_BLEND_BY_DESTINATION_ALPHA = 0x54


def vehicle_reflection(state) -> tuple | None:
    """The decoded reflection coverage of one PS2 vehicle glass mesh, or None.

    Revenge's VU0 material stage (``srcsdk.model.vehiclelighting.
    material_uniforms``, 64 native witnesses) selects, for a glass-class
    mesh, color vectors whose alphas are ``opacity * 38.4`` (``color0``) and
    ``opacity * 128`` (``color1``); VU1 writes
    ``color1.a - (color1.a - color0.a) * (2c - c*c)`` per vertex, with
    ``c = |normal . eye direction|``, into destination alpha; the second
    (reflection) context then blends ``(Cs - Cd) * Ad + Cd``. So the
    reflection covers 30% of the glass seen face-on and all of it at
    grazing angles, whatever the base pass's fixed alpha.

    The inputs that are runtime state are fixed to the values every
    full-game witness shows: per-vehicle opacity 1 (an intact, visible car),
    ``factor_y`` 1, suppression mask 0, no ``ALPHA_2`` override. The
    reflectivity scalar only moves RGB, which this does not use. Only the
    0x54 branch with producer flags 0 (both contexts drawn) is admitted; the
    environment image that pass samples is not decoded here.
    """
    material = getattr(state, "vehicle_material", None)
    if material is None or not material.roles & VEHICLE_GLASS_ROLES:
        return None
    from srcsdk.model import vehiclelighting as lighting
    vehicle = lighting.single_vehicle_uniforms(
        (0.0,) * 9, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), opacity=1.0, reflectivity=1.0)
    try:
        uniforms = lighting.mesh_material_uniforms(
            vehicle, material, factor_y=1.0, suppression_mask=0,
            alpha2_override=False)
    except ValueError:
        return None
    if (uniforms.native_flags != 0
            or uniforms.alpha2 != REFLECTION_BLEND_BY_DESTINATION_ALPHA):
        return None
    unity = OPACITY_FULL
    facing, grazing = uniforms.color0[3] / unity, uniforms.color1[3] / unity
    rgb = tuple(max(0.0, min(1.0, c / unity)) for c in uniforms.reflection_rgba[:3])
    return (max(0.0, min(1.0, facing)), max(0.0, min(1.0, grazing))) + rgb


#: The Burnout Legends DS folders that hold vehicle files: the player
#: (``cars``), opponent (``enemy``) and traffic (``traffic``) tables the ARM9
#: loader reads. ``effects`` also holds ``.eff`` files and is not a vehicle.
DS_VEHICLE_FOLDERS = ("cars", "enemy", "traffic")
#: The role word the scene service attaches to a DS vehicle's drop-shadow
#: list; ``semantics.explorer.classify.DS_VEHICLE_KINDS`` classifies it.
DS_SHADOW_ROLE = "shadow"


def ds_shadow_mesh(scene, path: str) -> int:
    """Mesh index of a DS vehicle file's drop-shadow list, or -1.

    The list is the file's last display list (largest FIFO offset) when it
    has the shape every held vehicle file ends with: 16 vertices in four
    quads (8 triangles), no UVs, and an axis-aligned box (two values on each
    axis). Measured over both held DS builds: 246 of 246 vehicle files per
    build end in it (``DS_LAST_LIST_CENSUS.json`` in the 2026-12-11 viewer
    lane). Anything else, or any mesh that is not a DS FIFO list, is left
    alone. The game's shadow placement (``MTX_SCALE(0xDF0, 0x300, 0xC00)``) is
    not applied: it is decoded for the player car only.
    """
    # A loose file, a member of a cartridge image (``rom.nds!/game_data/
    # traffic/taxi.eff``) and a member with a trailing key (``...taxi.eff!
    # ds-container:payload``) are read as ``dscontainer._vehicle_folder``
    # reads them: split on ``/`` and ``!``, drop trailing ``codec:key``
    # members, then the file and the folder that holds it.
    names = [p for p in re.split(r"[/!]", str(path or "").replace("\\", "/").lower()) if p]
    while names and ":" in names[-1] and not names[-1].endswith(".eff"):
        names.pop()
    # A car copied out of its folder is known by its pieces, which name it.
    if not names or not names[-1].endswith(".eff") or (
            names[-2:-1] or [""])[0] not in DS_VEHICLE_FOLDERS and not any(
                label == DS_SHADOW_ROLE for _i, _t, label in scene.placements()):
        return -1
    meshes = getattr(scene, "meshes", None) or ()
    lists = []
    for index, mesh in enumerate(meshes):
        name = str(getattr(mesh, "name", "") or "")
        if not name.startswith("GXFIFO +") or not name[8:].isdigit():
            return -1
        lists.append((int(name[8:]), index))
    if not lists:
        return -1
    index = max(lists)[1]
    mesh = meshes[index]
    vertices = mesh.vertices or ()
    if (len(vertices) != 16 or len(mesh.triangles or ()) != 8
            or (mesh.uvs and mesh.uvs[0])):
        return -1
    if any(len({round(float(v[axis]), 6) for v in vertices}) != 2 for axis in range(3)):
        return -1
    return index


def material_note(asset) -> str:
    """Why this asset's model wears no material, in its codec's words, or "".

    The Nintendo DS container (``codecs.dscontainer``) puts a vehicle's
    page binding on its payload (``payload.vehicle``, a
    ``tools.dspages.VehicleResult``): a page and its evidence, or no page and
    the reason, such as the three liveries the loader table gives
    ``traffic/police.eff``. Only the refusal has a sentence here; a bound
    page is said by its material row.
    """
    payload = getattr(getattr(asset, "model", None), "payload", None)
    vehicle = getattr(payload, "vehicle", None)
    if vehicle is None or getattr(vehicle, "scene", None) is not None:
        return ""
    reason = str(getattr(vehicle, "reason", "") or "").strip()
    return "Vehicle page not bound: " + reason if reason else ""


def material_wrap(scene) -> dict:
    """The scene's declared ``material_wrap``, validated; ``{}`` when absent.

    ``model.export.material_wrap`` owns the reading, so the viewport and the
    OBJ/glTF exporters agree about every material's addressing.
    """
    return {str(k): v for k, v in export_mod.material_wrap(scene).items()}


def _material_name(mesh, tri_material: int | None) -> str:
    # ``None`` is a legal ``Triangle.material`` — a mesh built with no
    # material list (``model.xboxmesh.build_layout_mesh``) says so — and
    # comparing it raised ``TypeError`` and refused every Burnout 2 Xbox car.
    names = getattr(mesh, "materials", None) or []
    if isinstance(tri_material, int) and 0 <= tri_material < len(names):
        return str(names[tri_material])
    return ""


def scene_data(scene: Any, asset: Any = None, path: str = "",
               index: Any = None, materials: bool = True,
               surface: Any = None, uvs: bool = False,
               prepared: bool = False) -> SceneData:
    """Flatten a ``model.mesh.Scene`` into world-space buffers plus semantics.

    ``scene`` is the SDK's own object — the same one the OBJ exporter and the
    Blender bundle consume. ``asset``/``path``/``index`` are optional and only
    feed material resolution; without them the geometry is still complete and
    the materials simply come back unbound, which is the honest degradation.

    Runs on a worker: a track is hundreds of thousands of triangles and this
    copies every one of them once.

    ``materials=False`` returns the geometry alone. **The split is measured,
    not stylistic**: flattening retail ``CAR1.BGV`` takes 0.010 s and
    resolving its three materials takes 4.6 s, because one of them lives in
    ``Data/Global.txd`` and that dictionary has to be opened and decoded. A
    viewport that waited for the second number before drawing the first would
    be a viewport that takes five seconds to show a car it already has. So the
    shell asks for geometry, draws it, and asks for :func:`materials_for` on
    the worker afterwards.

    ``uvs=True`` also fills :attr:`SceneData.uvs`. Off by default because
    nothing draws it (RC-V15); :func:`uv_buffer` is the door for the caller
    that will.

    ``prepared=True`` also de-indexes the three channels into
    :class:`Expanded` buffers the renderer can upload without touching them.
    Off by default for the same reason ``uvs`` is — a caller that does not
    draw should not pay for them — and on for the viewport's own document,
    because the alternative is the same loop inside ``paintGL``.
    """
    t0 = time.perf_counter()
    if scene is None or not getattr(scene, "meshes", None):
        return SceneData(note="This file produced no geometry.",
                         seconds=time.perf_counter() - t0)

    name = str(getattr(scene, "name", "") or "")
    meshes = scene.meshes
    placements = list(scene.placements())
    # A DS vehicle's codec states no roles; its drop-shadow list gets the
    # shadow role here, so every consumer of this service sees it.
    shadow_mesh = ds_shadow_mesh(scene, path)

    positions = array("f")
    normals = array("f")
    uv_pairs = array("f")
    colors = array("f")
    indices = array("I")
    lines = array("I")
    points = array("I")
    parts: list[PartRow] = []
    batches: list[Batch] = []
    lods: set[int] = set()
    groups: set[str] = set()
    total_tris = 0
    truncated = False
    last_report = 0.0

    for pi, inst in enumerate(placements):
        # Once per placement. A placement is the unit of work here (the SDK
        # transforms it and this loop only copies the answer), so the boundary
        # between two of them is the one place where no buffer is half filled;
        # and a track is hundreds of thousands of triangles, so a poll any
        # coarser would mean a *Stop* that takes seconds to be noticed. Only
        # the worker's ``Surface`` carries the method — a plain reporter
        # passed here (tests do) is left alone, as with ``report`` below.
        if surface is not None and hasattr(surface, "raise_if_cancelled"):
            surface.raise_if_cancelled()
        mesh_index = inst[0]
        if not (0 <= mesh_index < len(meshes)):
            continue
        mesh = meshes[mesh_index]
        if total_tris > MAX_TRIANGLES:
            truncated = True
            break

        # -- the SDK does the transform; this loop only copies the answer ----
        world = scene.world_vertices(inst)
        if not world:
            continue
        wnormals = scene.world_normals(inst)
        base = len(positions) // 3
        uvset = (mesh.uvs[0] if uvs and getattr(mesh, "uvs", None) else None)

        lo = [float("inf")] * 3
        hi = [float("-inf")] * 3
        cx = cy = cz = 0.0
        for v in world:
            x, y, z = float(v[0]), float(v[1]), float(v[2])
            positions.append(x); positions.append(y); positions.append(z)
            cx += x; cy += y; cz += z
            if x < lo[0]: lo[0] = x
            if y < lo[1]: lo[1] = y
            if z < lo[2]: lo[2] = z
            if x > hi[0]: hi[0] = x
            if y > hi[1]: hi[1] = y
            if z > hi[2]: hi[2] = z
        n = len(world)
        if not math.isfinite(cx + cy + cz):
            # A comparison with no number is false, so the box did not show it.
            cx = cy = cz = 0.0
            hi = [float("inf")] * 3
        unity = getattr(mesh, "color_unity", None)
        source_colors = getattr(mesh, "colors", ())
        prelit = (isinstance(unity, (int, float)) and math.isfinite(unity)
                  and unity > 0 and len(source_colors) == n
                  and all(len(c) >= 3 and all(math.isfinite(float(v)) for v in c[:3])
                          for c in source_colors))
        # A copy that carries its own color paints every vertex with it
        # (``CB4InstanceData``: Burnout 3 and later instances and props, whose
        # shapes have no vertex colors; 1.0 is GS unity, see
        # ``srcsdk.model.gltf``). It is baked light like a vertex color.
        copy_color = None if prelit else _extras(scene, pi)[0].get("instance_colour")
        if copy_color and len(copy_color) >= 3 and not source_colors:
            prelit = True
            source_colors, unity = [copy_color] * n, 1.0
        for vi in range(n):
            if prelit:
                colors.extend(max(0.0, float(v) / unity) for v in source_colors[vi][:3])
            else:
                colors.extend((1.0, 1.0, 1.0))
        has_normals = bool(wnormals and len(wnormals) == n
            and all(len(nv) >= 3 and all(math.isfinite(float(v)) for v in nv[:3])
                    and sum(float(v) ** 2 for v in nv[:3]) > 1e-20 for nv in wnormals))
        if has_normals:
            for nv in wnormals:
                normals.append(float(nv[0])); normals.append(float(nv[1]))
                normals.append(float(nv[2]))
        else:
            # No normals is not an error — ``mesh.py`` says a mesh with none
            # still renders, flat-shaded from face winding. Zero here is the
            # renderer's signal to compute a face normal instead of a lie.
            for _ in range(n):
                normals.append(0.0); normals.append(0.0); normals.append(0.0)
        if uvs:
            # Only when a caller asked. The set is UV set 0 — a mesh may carry
            # several (``mesh.py:63``) and choosing one is the caller's, not
            # this loop's, which is a second reason the buffer waits for a
            # consumer that can say which it wants.
            if uvset and len(uvset) == n:
                for uv in uvset:
                    uv_pairs.append(float(uv[0]))
                    uv_pairs.append(float(uv[1]))
            else:
                for _ in range(n):
                    uv_pairs.append(0.0); uv_pairs.append(0.0)

        # -- batches, split where the material changes ----------------------
        tri_here = 0
        run_material = None
        run_start = len(indices)
        tris = scene.world_triangles(inst) if mesh.triangles else ()
        ex, mex = _extras(scene, pi)
        if mex.get("srcsdk.object_role") == "collision":
            # A file mixes the kinds of surface face by face, and every run
            # is a draw call: 24,528 of them on Burnout 2's APTL, 3.6 faces
            # each, made the view crawl (2026-12-25). Kinds are drawn alike,
            # so their order in the file has nothing to say here.
            tris = sorted(tris, key=lambda t: _material_name(mesh, t.material))
        for t in tris:
            if max(t.a, t.b, t.c) >= n:
                continue                     # skip, never fail (viewport.py)
            material = _material_name(mesh, t.material)
            if run_material is None:
                run_material = material
            elif material != run_material:
                if len(indices) > run_start:
                    batches.append(Batch(pi, run_material, run_start,
                                         len(indices) - run_start,
                                         has_uvs=bool(uvset and len(uvset) == n)))
                run_material = material
                run_start = len(indices)
            indices.append(base + t.a)
            indices.append(base + t.b)
            indices.append(base + t.c)
            tri_here += 1
        if run_material is not None and len(indices) > run_start:
            batches.append(Batch(pi, run_material, run_start,
                                 len(indices) - run_start,
                                 has_uvs=bool(uvset and len(uvset) == n)))

        # A mesh carrying segments is a GS line list, not a surface, and
        # reading it as triangles produces the fanning slivers ``mesh.py``
        # warns about. A mesh with neither is a point cloud.
        seg = getattr(mesh, "segments", None) or []
        if seg:
            start = len(lines)
            for (i, j) in seg:
                if i < n and j < n:
                    lines.append(base + i); lines.append(base + j)
            if len(lines) > start:
                batches.append(Batch(pi, "", start, len(lines) - start,
                                     kind="line"))
        if not tri_here and not seg:
            start = len(points)
            for k in range(n):
                points.append(base + k)
            batches.append(Batch(pi, "", start, n, kind="point"))

        tint, textured, opacity = _render_state(mex)
        lod = int(mex.get("srcsdk.lod", -1))
        group = str(ex.get("srcsdk.group", "") or "")
        if lod >= 0:
            lods.add(lod)
        groups.add(group)
        centroid = (cx / n, cy / n, cz / n)
        local = mesh.vertices
        # Where a file of many vehicles had this one put is no offset of its
        # own.
        put = lineup_mod.place_of(scene, pi)
        if local:
            lc = tuple(sum(v[k] for v in local) / len(local)
                       + (put[k] if put else 0.0) for k in range(3))
            displaced = sum((centroid[k] - lc[k]) ** 2 for k in range(3)) ** 0.5
        else:
            displaced = 0.0
        parts.append(PartRow(
            index=pi, mesh_index=mesh_index, label=str(inst[2] or ""),
            group=group, role=str(mex.get("srcsdk.object_role", "") or "")
            or (DS_SHADOW_ROLE if mesh_index == shadow_mesh else ""),
            part_type=str(ex.get("srcsdk.part_type", "") or ""),
            slot=int(mex.get("srcsdk.object_slot", -1)), lod=lod,
            mesh_role=str(mex.get("srcsdk.mesh_role", "") or ""),
            opacity=opacity * _stated_opacity(mesh),
            texture_index=int(mex.get("srcsdk.texture_index", -1)),
            tint=tint, textured=textured,
            painted=bool(mex.get("srcsdk.painted")),
            alternate=str(mex.get("srcsdk.alternate", "") or ""),
            vehicle=lineup_mod.vehicle_of(scene, pi) if put else "",
            unused=mex.get("srcsdk.seen_from") == [],
            prelit=prelit,
            color_interpolation=(getattr(mesh,"color_interpolation",None)
                                 if prelit else None),
            has_normals=has_normals,
            draw_state=getattr(mesh, "draw_state", None),
            reflection=(vehicle_reflection(getattr(mesh, "draw_state", None))
                        if tri_here else None),
            triangles=tri_here, vertices=n, center=centroid,
            lo=tuple(lo), hi=tuple(hi), displaced=displaced,
            # The SDK's placement, carried. Scene.place and Scene.placements
            # state one (the SDK's identity when none was given), but an
            # instance appended directly may carry None, which
            # Scene.world_vertices draws untransformed. The row then states
            # no matrix (the field's default), and decides none itself: this
            # module applies and invents no transform (test_view3d_oracle,
            # RC-V0).
            object_transform=tuple(inst[1]) if inst[1] is not None else (),
            native_positions=(tuple(tuple(float(v) for v in p[:3]) for p in mesh.vertices)
                if getattr(getattr(mesh,'draw_state',None),'vehicle_material',None) is not None else ()),
            native_draw_batches=(getattr(mesh,'draw_batches',())
                if getattr(getattr(mesh,'draw_state',None),'vehicle_material',None) is not None else ()),
            native_normals=(tuple(tuple(float(v) for v in p[:3]) for p in mesh.normals)
                if getattr(getattr(mesh,'draw_state',None),'vehicle_material',None) is not None else ())))
        total_tris += tri_here
        if surface is not None and hasattr(surface, "report") and pi % 64 == 0:
            # Metered by the clock as well as by the count
            # (:data:`REPORT_INTERVAL`): the cheap modulo gate first, then
            # one ``perf_counter`` for the few placements that pass it.
            now = time.perf_counter()
            if now - last_report >= REPORT_INTERVAL:
                last_report = now
                # The denominator is real, so it is passed as one rather than
                # only spelled in the sentence: ``Surface.report`` folds
                # ``(done, total)`` into the fraction the status bar draws a
                # determinate bar from. A stage with no ``total`` still
                # reports no fraction, which is what keeps every other task
                # indeterminate.
                surface.report("placing %d of %d" % (pi + 1, len(placements)),
                               pi + 1, total=len(placements))

    # -- scene bounds, from what was actually buffered ----------------------
    sky = frozenset(p.index for p in parts
                    if p.role in resolve_mod.RESIDENT_CAMERA_RELATIVE)
    placed = [p for p in parts if p.index not in sky and p.vertices]
    if not placed:
        sky, placed = frozenset(), [p for p in parts if p.vertices]
    # Nor is the far scenery of a track what a first look is for: hills four
    # times as far out as the road made the road a speck.
    near_by = [p for p in placed if p.role not in FAR_ROLES and p.role != MIRRORED]
    placed = near_by or placed
    broken = sum(p.damaged for p in parts if p.vertices)
    placed = [p for p in placed if not p.damaged]
    if placed:
        lo3 = tuple(min(p.lo[i] for p in placed) for i in range(3))
        hi3 = tuple(max(p.hi[i] for p in placed) for i in range(3))
    else:
        lo3 = hi3 = (0.0, 0.0, 0.0)

    material_rows = _materials(scene, asset, path, index) if materials else ()
    tris = expanded_lines = expanded_points = Expanded()
    expanded_uvs = array("f")
    expanded_colors = array("f")
    if prepared:
        # In the phase that has already walked every index once. Same
        # function the renderer falls back to; what moves is the thread.
        if surface is not None and hasattr(surface, "report"):
            surface.report("preparing the vertex buffers")
        tris = expand_indexed(positions, normals, indices)
        for vertex in indices:
            expanded_colors.extend(colors[vertex * 3:vertex * 3 + 3])
        expanded_lines = expand_indexed(positions, normals, lines)
        expanded_points = expand_indexed(positions, normals, points)
        if uvs:
            for vertex in indices:
                expanded_uvs.extend(uv_pairs[vertex * 2:vertex * 2 + 2])
    from copy import deepcopy
    return SceneData(
        environment=deepcopy(getattr(scene, "environment", None)),
        name=name, container=os.path.splitext(path or "")[1].lower(),
        positions=positions, normals=normals, uvs=uv_pairs, colors=colors,
        indices=indices, line_indices=lines, point_indices=points,
        parts=tuple(parts), batches=tuple(batches), materials=material_rows,
        lo=lo3, hi=hi3, sky_parts=sky, lods=tuple(sorted(lods)),
        groups=tuple(sorted(g for g in groups if g)),
        triangle_count=total_tris, vertex_count=len(positions) // 3,
        placement_count=len(parts), mesh_count=len(meshes),
        volumes=volumes_of(asset), markers=markers_of(asset),
        material_wrap=material_wrap(scene),
        lineup=dict(getattr(scene, "lineup", None) or {}),
        material_note=material_note(asset),
        prepared=prepared, expanded_tris=tris,
        expanded_lines=expanded_lines, expanded_points=expanded_points,
        expanded_uvs=expanded_uvs, expanded_colors=expanded_colors,
        seconds=time.perf_counter() - t0, truncated=truncated,
        broken=broken,
        note=("Only the first %s triangles were prepared." % f"{MAX_TRIANGLES:,}"
              if truncated else ""))


def volumes_of(asset: Any) -> tuple[VolumeRow, ...]:
    """Every drawable recovered extent this asset published.

    ``core.preview.EXTENTS`` is a **separate preview kind** from ``SCENE`` and
    is read separately here for the reason ``VolumeTrack`` gives: a bounding
    box mixed into the geometry would be counted as geometry by the exporter,
    the fidelity audit and every vertex-count oracle. Only ``drawable`` tracks
    come through — a volume whose corners are all identical collapses to a
    point, and a point at the origin inside a track that sits 1,500 units away
    silently ruins the framing of everything else.

    **This is the entire visible content of every Xbox and GameCube car and
    every GameCube stream unit.** The first proof of concept counted these in
    a text row and drew none of them, so those assets showed an empty pane
    beside a sentence asserting the volumes existed.
    """
    if asset is None:
        return ()
    tracks = (getattr(asset, "previews", {}) or {}).get(preview_mod.EXTENTS) or []
    out = []
    for v in tracks:
        if not getattr(v, "drawable", False):
            continue
        out.append(VolumeRow(
            label=str(getattr(v, "label", "") or ""),
            corners=tuple(tuple(float(c) for c in corner[:3])
                          for corner in v.corners),
            edges=tuple(tuple(int(k) for k in edge) for edge in v.edges),
            role=str(getattr(v, "role", "") or ""),
            grade=str(getattr(v, "grade", "") or ""),
            note=str(getattr(v, "note", "") or "")))
    return tuple(out)


def markers_of(asset: Any) -> MarkerBatch:
    """Every named point this asset published — the third channel.

    ``core.preview.MARKERS`` is read here exactly as ``EXTENTS`` is read one
    function above, from the previews the asset already exposes, and for the
    same reason: a point is not a surface and must not be counted as one. The
    alternative on the table was for this module to call
    ``codecs.bgvmodel.tag_points`` itself, which is where the register found
    it (row RC-V17) — a codec import from the adapter, crossing the line that
    keeps ``core.preview``, ``knowledge.resolve``, ``model.export``,
    ``model.mesh`` and ``tools.openasset`` as the whole of this layer's reach.
    The SDK publishing the kind is what made the short path unnecessary.

    **Nothing here decides what a marker is or who reads it.** The array's
    name, the provenance grade, the rest-pose caveat and the per-kind reader
    status all arrive on the track; this copies them into frozen rows and
    stops. The taxonomy role is looked up from the name in
    :mod:`tasks_layers`, through the SDK's own registry.
    """
    if asset is None:
        return MarkerBatch()
    tracks = (getattr(asset, "previews", {}) or {}).get(
        preview_mod.MARKERS) or []
    rows: list[MarkerRow] = []
    consumers: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    role = note = label = ""
    for track in tracks:
        if not getattr(track, "drawable", False):
            continue
        role = role or str(getattr(track, "role", "") or "")
        note = note or str(getattr(track, "note", "") or "")
        label = label or str(getattr(track, "label", "") or "")
        for m in getattr(track, "markers", ()) or ():
            rows.append(MarkerRow(
                label=str(getattr(m, "label", "") or ""),
                kind=str(getattr(m, "kind", "") or ""),
                position=tuple(float(c) for c in m.position[:3]),
                normal=tuple(float(c) for c in
                             (getattr(m, "normal", None) or (0.0, 0.0, 0.0))
                             [:3]),
                role=str(getattr(m, "role", "") or ""),
                grade=str(getattr(m, "grade", "") or ""),
                note=str(getattr(m, "note", "") or "")))
        for kind, said in (getattr(track, "consumers", {}) or {}).items():
            if kind in seen:
                continue
            seen.add(kind)
            status, sentence = (said if isinstance(said, (tuple, list))
                                else (str(said), ""))
            consumers.append((str(kind), str(status), str(sentence)))
    if not rows:
        return MarkerBatch()
    # **The producer's order, not the dictionary's.** The census a person
    # reads runs in the order the format declares its slots, and a `dict` on
    # the way in would have re-sorted it by whatever the producer happened to
    # build first.
    rank: dict[str, int] = {}
    for row in rows:
        rank.setdefault(row.kind, len(rank))
    consumers.sort(key=lambda c: rank.get(c[0], len(rank)))
    return MarkerBatch(rows=tuple(rows), consumers=tuple(consumers),
                       role=role, note=note, label=label)


def _resolution(scene, asset, path: str, index: Any):
    """``(material names, bindings by material, decoded tracks by key)``.

    The resolution itself, factored out so :func:`_materials` and
    :func:`material_rasters` are two readings of **one** answer rather than
    two resolutions that could disagree about which raster a material wears.
    """
    try:
        names = list(export_mod.material_names(scene))
    except Exception:                                    # noqa: BLE001
        names = []
    if not names:
        return [], {}, {}
    bindings: dict[str, Any] = {}
    tracks: dict[str, Any] = {}
    if path:
        # **One call, and deliberately this one.** ``material_bindings`` is
        # the only resolution that reaches a *shared* dictionary:
        # ``texture_images`` looks beside the asset, which is right for a
        # car's own skin and wrong for ``VehicleUnderside``, which lives in
        # ``Data/Global.txd`` three folders away — so calling the narrower
        # function would report a texture as not decoding having never opened
        # it. The ``Binding`` it returns already carries the decoded track,
        # the state and the sentence, so nothing has to be resolved twice.
        try:
            for b in resolve_mod.material_bindings(index, scene, path,
                    embedded=(getattr(asset, "previews", {}) or {}).get(preview_mod.IMAGE, ())):
                bindings[b.material] = b
                if b.track is not None:
                    tracks.setdefault(b.material, b.track)
        except Exception:                                # noqa: BLE001
            bindings = {}
    if asset is not None:
        # Whatever the asset already decoded, as a second source keyed by
        # label — the same ``preview.IMAGE`` list the Image tab draws, which
        # is how ``viewport.set_images`` is fed today.
        for t in (getattr(asset, "previews", {}) or {}).get(preview_mod.IMAGE) or []:
            if getattr(t, "viewable", False):
                label = str(t.label)
                # Every PVEH class has a CAR1.BGV, CAR2.BGV, etc.  The
                # relationship index identifies the holder by basename, so
                # its first CAR10 can supply COMP's red paint to HEVY's truck.
                # The opened BGV's own ImageTrack is the unambiguous raster
                # for its `paint` material.  Keep dictionary bindings (glass,
                # underside) on the shared resolver path.
                if (getattr(getattr(asset, "codec", None), "name", "") == "bgv"
                        and label == "paint" and "paint" in names):
                    tracks[label] = t
                else:
                    tracks.setdefault(label, t)
        if getattr(getattr(asset, "codec", None), "name", "") == "bgv":
            default = vehiclepaints.default_bank(path)
            for t in embedded_tracks(asset) if default else ():
                if t.paint == default and t.viewable and t.material in names:
                    tracks[t.material] = t
    return names, bindings, tracks


def lacks_texture(state: str) -> bool:
    """Whether a material of this binding state wants a texture and has none.
    The one rule for every count of missing textures: a surface the game draws
    in a plain color, and collision and shadow shapes, want none."""
    return state != resolve_mod.BOUND and state not in resolve_mod.NO_TEXTURE


@dataclass(frozen=True)
class TextureCount:
    """What the materials of one file have for a texture."""

    bound: int
    plain: int
    #: The bindings whose texture was looked for and not found.
    gone: tuple

    def line(self) -> str:
        parts = ["%s with a texture" % format(self.bound, ",")]
        if self.plain:
            parts.append("%s in a plain color" % format(self.plain, ","))
        if self.gone:
            parts.append("%s not found" % format(len(self.gone), ","))
        return " · ".join(parts)


def texture_count(materials) -> TextureCount | None:
    """The count of ``Enrichment.materials``, or ``None`` when nothing in the
    file is drawn with a texture or a color: collision shapes alone."""
    states = [m.state for m in materials]
    count = TextureCount(
        states.count(resolve_mod.BOUND), states.count(resolve_mod.UNTEXTURED),
        tuple(m for m in materials if lacks_texture(m.state)))
    return count if count.bound or count.plain or count.gone else None


def open_model(path: str) -> Any:
    """The file at ``path``, read for its picture alone: no session holds it.
    Runs on a worker."""
    from srcsdk.tools.openasset import OpenAsset               # noqa: PLC0415
    asset = OpenAsset(path)
    wear_clamped_pages(asset, path)
    borrow_pictures(asset, path)
    return asset


def borrow_pictures(asset: Any, path: str) -> None:
    """Give a model that holds no picture the ones it wears, out of the files
    beside it. A Burnout 1 car on Xbox is a ``.dff`` with its pictures in the
    ``.dic`` next to it, and its page had no *Textures* and nothing to export
    (2026-12-24). They stay out of ``previews``, which is what the file itself
    holds and what an edit of it could change.
    """
    asset.borrowed = ()
    scene = scene_of(asset)
    if embedded_tracks(asset) or not _named(scene):
        return
    names, bindings, _tracks = _resolution(scene, asset, path, None)
    worn = []
    for name in names:
        found = bindings.get(name)
        if found is not None and found.track is not None \
                and found.track.viewable:
            track = copy(found.track)
            track.note = "In %s." % os.path.basename(str(found.source))
            worn.append(track)
    asset.borrowed = tuple(worn)


def _named(scene: Any) -> bool:
    return any(name for mesh in getattr(scene, "meshes", None) or ()
               for name in mesh.materials or ())


def wear_clamped_pages(asset: Any, path: str) -> bool:
    """Give a Nintendo DS vehicle the page its texture coordinates leave.

    The SDK leaves such a list bare until whoever draws it says that it honors
    ``material_wrap``. The Explorer's renderers and exports do, so every file
    it opens for its picture goes through here: a car's own page that opened
    one without was gray (2026-12-23). True when the asset changed.
    """
    if getattr(getattr(asset, "codec", None), "name", "") != "ds-container":
        return False
    from srcsdk.tools import dspages                          # noqa: PLC0415
    if not dspages.declare_clamp_consumer(
            path, getattr(asset, "model", None), getattr(asset, "previews", {})):
        return False
    # The outline was built before the declaration and the Fields table reads it.
    asset.outline = asset.codec.outline(asset.model, asset.ctx)
    return True


def embedded_tracks(asset: Any) -> tuple:
    """The rasters the opened file holds itself (``core.preview.ImageTrack``)."""
    return tuple((getattr(asset, "previews", {}) or {})
                 .get(preview_mod.IMAGE) or ())


def _resolved_for(scene, asset, path: str, content: Any):
    """``(index, resolution)``, with the folder's index built only if a name
    needs it. A car's textures resolve without one; a Burnout 2 track's are in
    the ``.PSS`` beside it, and only the index says so."""
    index = _index_of(content)
    resolved = _resolution(scene, asset, path, index)
    if index is None and content is not None and any(
            getattr(b, "state", "") == resolve_mod.MISSING
            for b in resolved[1].values()):
        try:
            index = content.relations()
        except Exception:                                # noqa: BLE001
            return None, resolved
        resolved = _resolution(scene, asset, path, index)
    return index, resolved


def _track_for(name: str, bindings: dict, tracks: dict):
    """The decoded raster material ``name`` actually wears, or ``None``."""
    track = tracks.get(name)
    if track is None:
        b = bindings.get(name)
        if b is not None:
            track = tracks.get(str(getattr(b, "source", "") or ""))
    return track


def _states_alpha(mesh) -> bool:
    """Whether a mesh itself says what the alpha of its picture is, as an
    Xbox 360 car's do: the gloss of one panel is the hole of the next. A
    PlayStation 2 register pair is not such a word."""
    state = getattr(mesh, "draw_state", None)
    return (state is not None and state.alpha1 is None
            and state.declared_alpha() is not None)


def _materials(scene, asset, path: str, index: Any,
               resolved=None) -> tuple[MaterialRow, ...]:
    """One row per material, tinted by the raster it actually binds to.

    ``knowledge.resolve`` owns the resolution — the same call the ``.mtl``
    writer makes — so a surface drawn in the viewport and the same surface in
    an exported bundle are painted from one answer. A material nothing binds
    keeps the neutral default and carries the SDK's own sentence saying why,
    which is a different fact from *not textured* and is reported as one.
    """
    names, bindings, tracks = (resolved if resolved is not None else
                              _resolution(scene, asset, path, index))
    if not names:
        return ()
    own_file = os.path.basename(path or "").lower()
    unstated = {nm for mesh in scene.meshes if not _states_alpha(mesh)
                for nm in mesh.materials or ()}
    vehicle = os.path.splitext(own_file)[1] in VEHICLE_ATLAS_CONTAINERS
    rows: list[MaterialRow] = []
    for nm in names:
        b = bindings.get(nm)
        track = _track_for(nm, bindings, tracks)
        source = str(getattr(b, "source", "") or "")
        # The vehicle's **own** atlas only, named by the binding as this very
        # file: a global raster the same car binds (`VehicleUnderside`,
        # `UnbrokenGlass` — `Data/Global.txd` on PS2, an empty source on
        # Xbox) is not the atlas the measurement is about.
        embedded = (getattr(asset, "previews", {}) or {}).get(preview_mod.IMAGE, ())
        own_atlas = (vehicle and track is not None and
                     any(track is image for image in embedded))
        doubled = own_atlas
        rgb = (0.72, 0.72, 0.74)
        has_raster = False
        width = height = 0
        if track is not None:
            try:
                avg = resolve_mod.average_colour(track)
            except Exception:                            # noqa: BLE001
                avg = None
            if avg:
                # **Unconditional** (register row RC-V16). This read
                # `c / 255 if c > 1.0 else c`, which is a guess about a
                # function's units taken per channel: a raster whose mean is
                # 0 or 1 of 255 would have been drawn at full brightness.
                # `resolve.average_colour` now states its range and
                # `AVERAGE_COLOUR_UNITY` is it, so there is nothing left to
                # decide here.
                unity = float(resolve_mod.AVERAGE_COLOUR_UNITY)
                rgb = tuple(float(c) / unity for c in avg[:3])
                if doubled:
                    rgb = tuple(min(1.0, c * 2.0) for c in rgb)
            if getattr(track, "rgba", None):
                has_raster = True
                width = int(track.width or 0)
                height = int(track.height or 0)
        declared = (getattr(scene, "material_alpha", {}) or {}).get(nm, ("", None))
        rows.append(MaterialRow(
            name=nm, rgb=rgb,
            state=str(getattr(b, "state", "") or ""),
            source=str(getattr(b, "source", "") or ""),
            width=width or int(getattr(b, "width", 0) or 0),
            height=height or int(getattr(b, "height", 0) or 0),
            why=str(getattr(b, "why", "") or ""), has_raster=has_raster,
            texture=str(getattr(track, "label", "") or "")
            if track is not None else "",
            alpha_is_coverage=not own_atlas or nm not in unstated,
            doubled=doubled,
            alpha_mode=declared[0], alpha_cutoff=declared[1] if declared[1] is not None else .5))
    return tuple(rows)


# ---------------------------------------------------------------- entries --
def scene_of(asset: Any) -> Any:
    """The SDK ``Scene`` an opened asset produced, or ``None``."""
    return getattr(asset, "scene", None)


def data_for_asset(asset: Any, content: Any = None, surface: Any = None,
                   materials: bool = True,
                   prepared: bool = False, uvs: bool = False) -> SceneData:
    """:class:`SceneData` for an opened asset — the ordinary entry point.

    ``content`` provides a relationship index when available. Named shared
    textures can also resolve from the owning build without a populated index.

    ``prepared=True`` adds the de-indexed buffers the renderer uploads. The
    whole call **runs on a worker** — the module's contract, stated at
    :func:`scene_data` — and ``surface`` is what makes it stoppable: the
    placement loop polls it and reports through it.
    """
    scene = scene_of(asset)
    if scene is None:
        # No surfaces is not the same statement as nothing to show. An Xbox or
        # GameCube car decodes its objects, roles and placements and not one
        # vertex; the volumes are real recovered data and the incumbent opens
        # its 3D tab for exactly this case.
        volumes = volumes_of(asset)
        markers = markers_of(asset)
        # **Three channels, and the sentence answered for one** (register row
        # RC-V28, RC-V21's remainder). `SceneData.empty` counts the markers;
        # this note called an asset that publishes only markers *"no geometry
        # the SDK can decode"*, which is a surface contradicting the backend
        # fact it had just learned. `vocab.scene_channel_note` is where that
        # sentence is composed, out of the producer's own words.
        note = ""
        if not volumes:
            note = _vocab.scene_channel_note(markers) \
                or _no_geometry_note(asset)
        return SceneData(volumes=volumes, markers=markers, note=note,
                         prepared=prepared)
    index = _index_of(content) or (
        _resolved_for(scene, asset, getattr(asset, "path", "") or "",
                      content)[0] if materials else None)
    data=scene_data(scene, asset=asset, path=getattr(asset, "path", "") or "",
                    index=index, materials=materials, surface=surface,
                    prepared=prepared, uvs=uvs)
    if any(getattr(part.draw_state,'vehicle_material',None) is not None for part in data.parts):
        from srcsdk.knowledge.vehiclelighting import frontend_for_asset
        data=replace(data,frontend_lighting=frontend_for_asset(getattr(asset,'path','') or ''))
    return data


def unreadable_scene(why: str) -> SceneData:
    """An empty scene carrying the reason the flatten did not produce one.

    The viewport's empty state is a :class:`SceneData` with a ``note``, so a
    failure has somewhere to be said. Before the flatten moved to the worker
    the caller answered a raised exception by drawing no viewport at all
    (``assetpreview._scene_view`` returned ``None``), which is the shape this
    project keeps finding: **a surface that says nothing where the backend
    said something.** The words are the exception's own; this composes none.
    """
    return SceneData(note=why or "This file's geometry did not flatten.")


def materials_for(asset: Any, content: Any = None) -> tuple[MaterialRow, ...]:
    """The material rows alone, for the second phase.

    Separated from the geometry because it is 460 times slower on a retail car
    (4.6 s against 0.010 s) and every millisecond of it is spent opening a
    dictionary the geometry did not need. The viewport draws untextured, then
    repaints when this returns.
    """
    scene = scene_of(asset)
    if scene is None:
        return ()
    path = getattr(asset, "path", "") or ""
    index, resolved = _resolved_for(scene, asset, path, content)
    return _materials(scene, asset, path, index, resolved)


def appearance_for(asset: Any, content: Any = None):
    """Resolved material rows and their RGBA rasters from one binding pass."""
    scene = scene_of(asset)
    if scene is None:
        return (), {}
    path = getattr(asset, "path", "") or ""
    index, resolved = _resolved_for(scene, asset, path, content)
    return (_materials(scene, asset, path, index, resolved),
            _rasters_from_resolution(resolved))


@dataclass(frozen=True)
class PaintChoice:
    """One paint of a vehicle, as ``knowledge.vehiclepaints`` lists them.

    ``rasters`` is ``{material: (width, height, rgba)}`` for the paints the
    file keeps as pictures and ``tint`` the color the painted surfaces are
    multiplied by for the ones the game keeps as a color; one of the two is
    empty. ``labels`` names the raster behind each of ``rasters``, so a click
    in the raster list can choose the paint it shows.
    """

    name: str
    index: int = 0
    default: bool = False
    rasters: dict = field(default_factory=dict)
    labels: dict = field(default_factory=dict)
    tint: tuple[float, float, float] | None = None
    #: The color to show beside the name, 0..1, or ``None``.
    swatch: tuple[float, float, float] | None = None
    note: str = ""

    @property
    def title(self) -> str:
        return "%s (default)" % self.name if self.default else self.name


def paints(asset: Any) -> tuple[PaintChoice, ...]:
    """Every paint this vehicle comes in, the game's default first.

    Empty for a file that is not a vehicle and for a vehicle with one. Runs on
    a worker: a car's eight palettes are eight pictures, and a Burnout 2 car's
    default is read out of the game's executable.
    """
    codec = str(getattr(getattr(asset, "codec", None), "name", "") or "")
    model = getattr(asset, "model", None)
    rows = vehiclepaints.choices(str(getattr(asset, "path", "") or ""), codec,
                                 model, embedded_tracks(asset))
    if len(rows) < 2:
        return ()
    unity = float(resolve_mod.AVERAGE_COLOUR_UNITY)
    out = []
    for row in rows:
        held = {name: track for name, track in row.pictures.items()
                if track.viewable}
        out.append(PaintChoice(
            row.name, row.index, row.default,
            {name: (int(t.width), int(t.height), bytes(t.rgba))
             for name, t in held.items()},
            {name: str(t.label) for name, t in held.items()},
            row.tint, tuple(c / unity for c in row.swatch)
            if row.swatch else None, row.note))
    if any(choice.swatch is None for choice in out):
        out = [choice if choice.swatch else replace(choice, swatch=swatch)
               for choice, swatch in zip(out, _swatches(out, codec == "bgv"))]
    return tuple(out)


def _swatches(choices, doubled: bool = False) -> list:
    """The color each picture paint reads as: the mean of the texels that are
    not the same in all of them. The mean of a whole atlas is the gray of its
    tires, grilles, and shadows."""
    lead = next((name for name in ("paint", *choices[0].rasters)
                 if all(name in c.rasters for c in choices)), None)
    if lead is None:
        return [None] * len(choices)
    pictures = [c.rasters[lead][2] for c in choices]
    size = min(map(len, pictures)) // 4
    step = max(1, size // 4096)
    texels = [at for at in range(0, size * 4, 4 * step)
              if len({p[at:at + 3] for p in pictures}) > 1] \
        or range(0, size * 4, 4 * step)
    scale = (2.0 if doubled else 1.0) / max(1, len(texels)) \
        / float(resolve_mod.AVERAGE_COLOUR_UNITY)
    return [tuple(min(1.0, sum(p[at + k] for at in texels) * scale)
                  for k in range(3)) for p in pictures]


def with_paint(data: SceneData, rasters: dict, choice: PaintChoice | None):
    """``(data, rasters)`` with one paint on: the view's own step, shared with
    every export so a file is written in the color that is on screen."""
    if choice is None:
        return data, rasters
    if choice.rasters:
        rasters = dict(rasters, **{name: pixels for name, pixels
                                   in choice.rasters.items() if name in rasters})
    if choice.tint is not None and data is not None:
        data = replace(data, parts=tuple(
            replace(part, tint=choice.tint) if part.painted else part
            for part in data.parts))
    return data, rasters


def choose_paint(choices, name: str | None) -> PaintChoice | None:
    """The paint called ``name``, or the default when none is asked for."""
    if name is None:
        return next((c for c in choices if c.default), None)
    for choice in choices:
        if name in (choice.name, choice.title):
            return choice
    raise ValueError("This file has no paint called %r. It has: %s."
                     % (name, ", ".join(c.name for c in choices) or "none"))


def world_companion(asset: Any) -> tuple[str, str]:
    """The track classifier's known world entry point, when this is a component."""
    from srcsdk.core import trackasset
    path = str(getattr(asset, "path", "") or "")
    if not path or "!" in path:
        return "", ""
    verdict = trackasset.classify(path)
    return (verdict.companion, verdict.reason) if verdict.companion else ("", "")


# ------------------------------------------------ standalone texture doors --
# The Explorer asks for UVs during flattening and uses appearance_for to share
# one material resolution between metadata and pixels. These remain useful
# standalone readers for consumers that need just one channel.
def uv_buffer(asset: Any, content: Any = None) -> array:
    """UV set 0 for every buffered vertex — 2 floats each, aligned with
    :attr:`SceneData.positions` of the same asset.

    Built on request. The alignment is the whole value of it: a renderer that
    wants to texture needs the *placement-expanded* coordinates, in the same
    order the positions came out, and re-deriving that order later is exactly
    the second walk this module exists to prevent.
    """
    scene = scene_of(asset)
    if scene is None:
        return array("f")
    return scene_data(scene, materials=False, uvs=True).uvs


def material_rasters(asset: Any, content: Any = None) -> dict:
    """``{material name: (width, height, rgba)}`` for every material that
    resolved a decoded raster.

    The pixels :class:`MaterialRow` used to carry. Same resolution, same
    ``knowledge.resolve`` call, one answer — :func:`_resolution` is shared
    with :func:`_materials`, so the row's ``texture`` name and the pixels here
    can never name two different rasters.
    """
    scene = scene_of(asset)
    if scene is None:
        return {}
    _index, resolved = _resolved_for(
        scene, asset, getattr(asset, "path", "") or "", content)
    return _rasters_from_resolution(resolved)


def _rasters_from_resolution(resolved) -> dict:
    names, bindings, tracks = resolved
    out: dict[str, tuple[int, int, bytes]] = {}
    for nm in names:
        track = _track_for(nm, bindings, tracks)
        if track is None or not getattr(track, "rgba", None):
            continue
        out[nm] = (int(track.width or 0), int(track.height or 0),
                   bytes(track.rgba))
    return out


def _index_of(content: Any):
    """The relationship index behind a ``Content``, or ``None``.

    ``Content.relations`` is a *method*, and handing the bound method to
    ``resolve`` fails deep inside it with an ``AttributeError`` on ``.about``
    rather than at the call — so it is resolved here, once, and a content
    object that cannot produce an index leaves materials unbound instead of
    taking the viewport down with it.
    """
    if content is None:
        return None
    # **Only one that is already built.** Asking `relations()` here made the
    # first picture of a car wait for its whole folder to be indexed, while
    # the enrichment beside it built the same index (7 s, 2026-12-23). Names
    # resolve without one; :func:`_resolved_for` builds it for those that do
    # not.
    if hasattr(content, "built_relations"):
        return content.built_relations
    rel = getattr(content, "relations", None)
    try:
        return rel() if callable(rel) else rel
    except Exception:                                    # noqa: BLE001
        return None


def _no_geometry_note(asset: Any) -> str:
    """Why there is nothing to draw, in the backend's words where it has
    them. An empty viewport that explains itself is an empty state; one that
    does not is a bug report waiting to be filed."""
    from . import tasks_inspect                          # noqa: PLC0415
    for probe in ("mesh", "geometry", "model"):
        text = tasks_inspect.first_note_text(asset, probe)
        if text:
            return text
    text = tasks_inspect.no_reader_text(asset)
    return text or "This file holds no geometry the SDK can decode yet."


def track_scene(path: str, world: Any, codec: Any) -> tuple[Any, tuple[str, ...]]:
    """A whole track — streamed half and resident half — as one ``Scene``.

    ``knowledge.resolve.track_world_scene`` is, in its own words, *"the one
    call an exporter, a viewer or the Blender bundle should make"*: asking
    only for the ``.psw`` is what left every track in this pipeline with no
    horizon. The viewport makes that call rather than a narrower one so a
    track shows the road **and** the sky, water, backdrops and props.
    """
    scene, notes = resolve_mod.track_world_scene(path, world, codec)
    return scene, tuple(notes or ())
