"""EXPLORE surface. The *Preview* section: what this file looks like and sounds like.

One rule decides everything here: **draw every preview the codec produced, and
where it produced none, say why in the backend's words.** An empty box teaches
nothing and a missing section teaches less; ``tasks_preview.absence_text``
returns the same sentence the current Explorer's empty preview pane shows
(``explorer_gui.py:4473`` — the note's own subject first, then *the audio
lives in the video tab*, then *identified, and no codec reads it*).

A car draws two previews at once (33 meshes and 8 rasters, measured on
``CAR1.BGV``); its sound bank draws one (8 waves, ``CAR1.HWD``); ``SYSTEM.CNF``
draws none and says *"SYSTEM.CNF is plain text (57 bytes). No codec in the SDK
reads this content yet."*

Playing a wave goes through the adapter on a worker: decoding is O(bytes),
0.37 s per MiB documented, and a streamed music bank is 176 MB — so *Play*
must never be a UI-thread call even though the buttons feel instant on a car's
1.3-second engine sample.
"""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QScrollArea, QSizePolicy, QSplitter, QTabWidget, QVBoxLayout, QWidget

from ...adapter.worker import Cancelled
from .. import addon
from ..widgets import button, secondary
from ..widgets.mediapreview import AudioPreview, ImagePreview, VideoPreview
from .base import DocumentContext

RASTER_EDITOR_SPLIT = (3, 1)


def _remember_raster_split(split):
    global RASTER_EDITOR_SPLIT
    sizes=split.sizes()
    if all(sizes):
        RASTER_EDITOR_SPLIT=tuple(sizes)

#: What the shell says when the model is there and the viewport is not.
#: ``srcexplorer.view3d`` lands in Stage 4; until it does, this section states
#: the absence rather than raising out of the document builder and taking the
#: whole Preview section with it.
NO_VIEWPORT = ("This file holds a model, and the 3D view is not in this copy of "
               "SRC. Everything else on this page still works.")

#: What the shell says when the backend has no sentence for an absent preview.
#: It states the measurement (no preview kinds came back) rather than guessing
#: a cause, and it is the only sentence in this module the shell owns.
NO_PREVIEW = ("There is no picture, model, sound, or movie here that SRC can "
              "show. Technical details has the file's structure and bytes.")

#: The facets this section can draw, and the heading each one gets when it is
#: not the first block on the page. The **order is not here**: it is
#: ``core.content.DEFAULT_ORDER``'s, read through :func:`preview_order`
#: (register RC-C18).
DRAWN_FACETS: dict[str, str] = {
    "scene": "",            # the viewport carries its own counts
    "audio": "Sounds",
    "image": "Textures",
    "video": "Video",
    "text": "Text",
}

#: Facets ``DEFAULT_ORDER`` names that this section does **not** draw, and
#: where the page answers them instead. Written down rather than left implicit
#: so the two-direction test can say the set is closed: a facet that is
#: neither drawn here nor placed there is a facet nobody decided about.
ELSEWHERE: dict[str, str] = {
    "filesystem": "the container document — a disc or a level is a node with "
                  "children, not a file with a preview",
    "executable": "the *Fields* section, from the build's identity rows",
    "metadata": "*What this asset is made of*, from the outline",
    "bytes": "the Advanced *Structure* section, where the tree and the bytes "
             "are synchronized",
}


def preview_order(facets) -> tuple[str, ...]:
    """The facets this section draws, in the order the backend ranks them.

    **The order is the SDK's, asked rather than restated** (register RC-C18).
    ``core.content.DEFAULT_ORDER`` is the table that decides which tab the Tk
    Explorer opens for a given content, and its argument — *never default to a
    component when the whole thing is available* — is exactly the argument for
    which block a one-page shell should lead with. This section used to stack
    scene, then rasters, then waves, which agrees with that table for a car
    and disagrees with it for anything holding both sound and pictures: the
    table ranks ``audio`` above ``image`` because a wave bank *is* the asset
    while a raster is usually a component of one.

    **Through the adapter** (RC-C18b): this read ``srcsdk.core.DEFAULT_ORDER``
    from inside ``app/``, which rule 3 forbids and nothing tested.
    ``tasks_preview.facet_order()`` is the same table, asked across one layer
    boundary instead of none.
    """
    from ...adapter import tasks_preview                        # noqa: PLC0415
    want = set(facets or ())
    return tuple(facet for facet in tasks_preview.facet_order()
                 if facet in DRAWN_FACETS and facet in want)


def drawn_facets(view) -> tuple[str, ...]:
    """Which of :data:`DRAWN_FACETS` this view actually produced, in order.

    Read off ``AssetView.previews`` — what the codecs produced — rather than
    off ``Content.facets()``, because a facet the content declares and the
    codec produced nothing for is a heading over an empty box.
    """
    previews = getattr(view, "previews", None)
    if previews is None:
        return ()
    have = []
    if getattr(previews, "scene_meshes", 0) or getattr(previews, "extents", 0):
        have.append("scene")
    if getattr(previews, "image_tracks", 0):
        have.append("image")
    if getattr(previews, "audio_tracks", 0):
        have.append("audio")
    if getattr(previews, "video_tracks", 0):
        have.append("video")
    if "text" in getattr(previews, "kinds", ()):
        have.append("text")
    return preview_order(have)


#: What *Stop* leaves on the page, each with *Load it again*.
STOPPED_SCENE = "You stopped this before it was drawn."
STOPPED_TEXTURES = "You stopped this before its textures were read."
STOPPED_MOVIE = "You stopped this before the movie was ready."

#: Said on the page of a track file that has nothing of its own to draw.
NO_GEOMETRY_OF_ITS_OWN = ("This file is part of a track and has no geometry "
                          "of its own. The picture is the track's world, "
                          "which reads this file with it.")
OPEN_TRACK_WORLD = "Show the whole track"


def track_world_pointer(ctx: DocumentContext, view) -> QWidget | None:
    """The way from a track file with no picture to the track's picture.

    Review of 2026-12-12: a track's ``STATIC.DAT`` or ``ENVIRO.DAT`` has no
    scene of its own, so its page has no 3D view and no track switch, and
    nothing on it led to the world it belongs to
    (measured on Dominator ``RK/04_V1``: 0 placements alone, 1,948 as part of
    the world). It stays without a view -- there is nothing to draw -- and
    says where the picture is, with the one button that goes there and asks
    for the whole track.

    ``None`` for a file that draws something, for the world itself, and for
    a file no track claims.
    """
    if "scene" in drawn_facets(view):
        return None
    from ...adapter import tasks_track_scene                    # noqa: PLC0415
    path = getattr(view, "locator", "") or ""
    try:
        offered = tasks_track_scene.offer(path)
    except Exception:                                           # noqa: BLE001
        return None
    if not offered.supported or not offered.world or offered.world == path:
        return None
    world = offered.world

    def go() -> None:
        ask = getattr(ctx, "request_track_only_file", None)
        if ask is not None:
            ask(world, False)
        if ctx.show_in_source is not None:
            ctx.show_in_source(world)

    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)
    lay.addWidget(secondary(NO_GEOMETRY_OF_ITS_OWN))
    lay.addWidget(button(OPEN_TRACK_WORLD, go,
                         enabled=ctx.show_in_source is not None,
                         icon_role="track", tokens=ctx.tokens),
                  0, Qt.AlignmentFlag.AlignLeft)
    return box


def preview_section(ctx: DocumentContext, view, asset) -> QWidget:
    """Every preview this file produced, stacked in the backend's own order."""
    from ...adapter import tasks_preview                        # noqa: PLC0415
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)

    # Each block is *built* on demand and *placed* by the order above, so the
    # ranking lives in one function instead of in the sequence of three `if`
    # statements this used to be.
    scene_widget = None
    rasters = None
    editor = None

    def build_scene():
        # **The gate is geometry OR extents, not geometry alone.** An Xbox or
        # GameCube car decodes its objects, roles and placements and not one
        # vertex; gating on ``scene_meshes`` gave those files an empty pane
        # beside a row asserting that N bounded volumes exist. The incumbent
        # opens its 3D tab for either kind and says so.
        nonlocal scene_widget
        if _viewport_class() is None:
            # The note is drawn here rather than returned by ``_scene_view``,
            # and ``scene_widget`` stays None, because ``_link`` below takes
            # the viewport by that name and calls its signals on it. A label
            # handed to it in a viewport's place raised
            # ``'QLabel' object has no attribute 'selectionChanged'`` and took
            # the whole car page down with it (observed).
            return [secondary(NO_VIEWPORT)]
        # ``_scene_view`` answers with a real ``Viewport`` in every branch
        # now that the flatten is asynchronous (register row D-3): the widget
        # has to be placed before the answer exists, so *nothing to draw* is
        # an empty state inside the viewport carrying the backend's own
        # sentence, not a missing block. ``None`` means only *this build has
        # no viewport class*, which the branch above already answered.
        scene_widget = _scene_view(ctx, asset)
        widgets = []
        from ...adapter import tasks_scene
        companion, why = tasks_scene.world_companion(asset)
        if companion and ctx.show_in_source:
            widgets.append(button("Open the track",
                lambda p=companion: ctx.show_in_source(p),
                icon_role="track", tokens=ctx.tokens))
            widgets[-1].setToolTip(why)
        if scene_widget is not None:
            widgets.append(scene_widget)
        return widgets

    def build_image():
        nonlocal rasters, editor
        rows = tasks_preview.image_rows(asset)
        if not rows:
            return []
        # The per-raster note is the codec's own technical sentence —
        # CLUT, ``CGtTexture``, GS block 0, ``mn8ColourPalette``, CBP —
        # and it was drawn with Advanced off, which is a third of the
        # undefined terms on a car page (WALKTHROUGH_BEGINNER B2; BRIEF
        # 21, 35, 38). It moves under Advanced and stays in the track's
        # own tooltip, where it was all along.
        rasters = ImagePreview(
            rows, lambda i, level=0: tasks_preview.image_pixels(
                asset, i, level),
            ctx.tokens, advanced=ctx.advanced)
        editor = addon.current().raster_editor(ctx, asset)
        return [rasters] + ([editor] if editor is not None else [])

    def build_audio():
        rows = tasks_preview.audio_rows(asset)
        return [_audio(ctx, asset, rows)] if rows else []

    def build_video():
        rows = tasks_preview.video_rows(asset)
        if not rows:
            return []
        def player(prepared):
            return VideoPreview(prepared, ctx.tokens,
                                previous=ctx.media_previous, next_file=ctx.media_next,
                                navigation_state=ctx.media_navigation_state,
                                sounds=ctx.playback)
        panel = QWidget()
        video_layout = QVBoxLayout(panel)
        video_layout.setContentsMargins(0, 0, 0, 0)
        pending = secondary(rows[0].note)
        video_layout.addWidget(pending)
        def delivered(prepared):
            from shiboken6 import isValid
            if not isValid(panel):
                return
            pending.hide()
            pending.deleteLater()
            video_layout.addWidget(player(prepared))
        again = button("Load it again", lambda: prepare(), tokens=ctx.tokens)
        again.hide()
        video_layout.addWidget(again, 0, Qt.AlignmentFlag.AlignLeft)
        def failed(exc):
            from shiboken6 import isValid
            if isValid(pending):
                stopped = isinstance(exc, Cancelled)
                pending.setText(STOPPED_MOVIE if stopped else
                                "This movie cannot be played: %s"
                                % tasks_preview.movie_fault(asset, exc))
                again.setVisible(stopped)
        def prepare():
            again.hide()
            pending.setText(rows[0].note)
            task = ctx.bridge.run(lambda surface: tasks_preview.prepare_video_rows(asset, surface),
                                  name="Prepare the movie", key="video-preview",
                                  on_done=delivered, on_error=failed, cancellable=True)
            if task is not None:
                panel.destroyed.connect(lambda: task.cancel())
        if ctx.bridge is not None:
            prepare()
        else:
            pending.setText("This movie cannot be prepared here. It can still be exported.")
        return [panel]

    def build_text():
        from ...adapter import tasks_text
        from ..widgets.textpreview import TextPreview
        drawn = addon.current().text_view
        return [drawn(ctx, item, view.locator, i)
                or TextPreview(ctx, item, view.locator, track_index=i)
                for i, item in enumerate(tasks_text.documents(asset))]

    builders = {"scene": build_scene, "image": build_image,
                "audio": build_audio, "video": build_video, "text": build_text}
    facets = QTabWidget()
    facets.setObjectName("fileViews")
    facets.tabBar().setAccessibleName("Views of this file")
    facets.setDocumentMode(True)
    facets.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
    lay.addWidget(facets, 1)
    drawn = False
    if asset is not None:
        shown_facets=drawn_facets(view)
        if 'scene' not in shown_facets:
            from ...adapter import tasks_track_scene
            if tasks_track_scene.offer(getattr(asset,'path','')).supported:
                shown_facets=preview_order(('scene',*shown_facets))
        for facet in shown_facets:
            widgets = builders[facet]()
            if not widgets:
                continue
            heading = DRAWN_FACETS[facet]
            panel = QWidget()
            panel_lay = QVBoxLayout(panel)
            panel_lay.setContentsMargins(0, 0, 0, 0)
            panel_lay.setSpacing(ctx.tokens.spacing.sm)
            if facet == "image":
                beside = tasks_preview.borrowed_from(asset)
                if beside:
                    panel_lay.addWidget(secondary(beside))
                # The image browser owns the available height; the editor has
                # its own bounded, resizable area instead of forcing the entire
                # list/picture into a scrolling page with a 256px ceiling.
                if editor is not None:
                    split=QSplitter(Qt.Orientation.Vertical)
                    split.setObjectName("rasterEditorSplit")
                    split.setChildrenCollapsible(False)
                    split.addWidget(rasters)
                    editing=QWidget();editing_lay=QVBoxLayout(editing)
                    editing_lay.setContentsMargins(0,0,0,0)
                    editing_lay.addWidget(editor)
                    scroll=QScrollArea();scroll.setWidgetResizable(True)
                    scroll.setMinimumHeight(110);scroll.setWidget(editing)
                    split.addWidget(scroll);split.setStretchFactor(0,1);split.setStretchFactor(1,0)
                    split.setSizes(RASTER_EDITOR_SPLIT)
                    split.splitterMoved.connect(lambda *_args,s=split:_remember_raster_split(s))
                    panel_lay.addWidget(split,1)
                else:
                    panel_lay.addWidget(rasters,1);editing_lay=panel_lay
                _link(ctx,scene_widget,rasters,editor,editing_lay)
                facets.addTab(panel,heading or "Textures")
                drawn=True
                continue
            for widget in widgets:
                panel_lay.addWidget(widget)
            if facet in ("scene", "video", "text"):
                facets.addTab(panel, {"scene":"Scene", "video":"Video", "text":"Text"}[facet])
            else:
                scroll = QScrollArea()
                scroll.setAccessibleName(heading or facet.title())
                scroll.setWidgetResizable(True)
                scroll.setWidget(panel)
                facets.addTab(scroll, heading or facet.title())
            drawn = True

    if not drawn:
        from ...adapter import tasks_executable_view
        executable=ctx.session.executable(view.locator) if ctx.session else None
        if tasks_executable_view.available(asset,executable):
            from ..widgets.executablepreview import ExecutablePreview
            facets.addTab(ExecutablePreview(ctx,asset,executable),'Program')
            box.setProperty('hasContentPreview',True)
            drawn=True

    if not drawn:
        from ...adapter import tasks_font_preview
        specimen = tasks_font_preview.specimen(asset)
        if specimen is not None:
            from ..widgets.fontpreview import FontPreview
            facets.addTab(FontPreview(specimen), 'Font')
            box.setProperty('hasContentPreview', True)
            drawn = True

    if not drawn:
        from ...adapter import tasks_members
        contextual = tasks_members.image_context(ctx.session, view.locator)
        if contextual is not None:
            parent_asset, index, explanation = contextual
            facets.hide()
            lay.addWidget(secondary(explanation))
            rows = tasks_preview.image_rows(parent_asset)
            raster = ImagePreview((rows[index],),
                        lambda _i, level=0: tasks_preview.image_pixels(
                            parent_asset, index, level),
                        ctx.tokens, advanced=ctx.advanced)
            lay.addWidget(raster, 1)
            box.setProperty('hasContentPreview', True)
            drawn = True

    for title, widget in addon.current().preview_tabs(ctx, view, asset):
        if not title:                       # a sentence, not a preview
            lay.addWidget(widget)
            continue
        facets.addTab(widget, title)
        box.setProperty('hasContentPreview', True)
        drawn = True

    if not drawn:
        from ...adapter import tasks_records
        from ..widgets.recordpreview import RecordPreview
        records = tasks_records.records(asset)
        if records.rows:
            # A bank the game ships empty says so above its values.
            why = tasks_preview.audio_about(asset)
            if why:
                lay.insertWidget(0, secondary(why))
            facets.addTab(RecordPreview(
                records, ctx.tokens, advanced=ctx.advanced), "Values")
            box.setProperty("hasContentPreview", True)
            return box
        # A sound bank the game ships empty says that it is empty.
        sentence = (tasks_preview.audio_about(asset)
                    or tasks_preview.absence_text(asset, "a preview")) \
            if asset is not None else ""
        lay.addWidget(secondary(sentence or NO_PREVIEW))
    return box


def _link(ctx: DocumentContext, viewport, rasters, editor, lay) -> None:
    """Join the surfaces that are all looking at the same textures.

    Each connection exists because a person asks the question in that
    direction:

    * **click a mesh → which texture is that?** The viewport knows which
      materials a placement draws with and which raster each material
      resolved to (``MaterialRow.texture``, carried by the adapter rather than
      matched by name), so the picture follows the selection.
    * **click a texture → which meshes wear it?** The other way, selecting
      those placements in the viewport and its object tree.

    ``editor`` is an add-on's panel under the pictures, or ``None``; it
    follows both. Every join is guarded: a page may have a viewport and no
    pictures, or pictures and no geometry. A re-entrance flag holds them
    apart, because selecting a texture selects
    meshes, which would otherwise select a texture.
    """
    guard = {"busy": False}

    def from_viewport(index: int) -> None:
        if guard["busy"] or index < 0 or viewport is None:
            return
        name = viewport.texture_of(index)
        if not name:
            return
        guard["busy"] = True
        try:
            if rasters is not None:
                rasters.select_label(name)
            if editor is not None:
                editor.focus(name)
        finally:
            guard["busy"] = False

    def from_texture(name: str) -> None:
        if guard["busy"] or not name:
            return
        guard["busy"] = True
        try:
            if rasters is not None:
                rasters.select_label(name)
            if editor is not None:
                editor.focus(name)
            if viewport is not None:
                switched_paint = False
                if rasters is not None:
                    switched_paint = viewport.set_paint_variant(
                        name, rasters.pixels_for_label(name))
                if switched_paint:
                    # Selecting every paint triangle covers the new livery
                    # with the selection outline instead of showing it.
                    viewport.select(())
                else:
                    parts = viewport.parts_wearing(name)
                    if parts:
                        viewport.select(parts)
        finally:
            guard["busy"] = False

    if viewport is not None:
        viewport.selectionChanged.connect(from_viewport)
        viewport.linked = from_viewport
    if rasters is not None:
        rasters.trackChosen.connect(from_texture)
    if editor is not None:
        editor.textureChosen.connect(from_texture)
        addon.current().raster_editor_wired(ctx, viewport, rasters, editor,
                                            lay)


def _viewport_class():
    """The viewport widget, or ``None`` when this build does not carry one.

    ``srcexplorer.view3d`` lands in Stage 4. Asked as a question rather than
    imported at the top, so a build without it draws every other preview and
    says one sentence about the one it cannot draw.
    """
    try:
        from ...view3d import Viewport                         # noqa: PLC0415
    except ImportError:
        return None
    return Viewport


def drawing_lane(path: str) -> str | None:
    """The worker lane that draws one file's page.

    Its own, beside the lane that connects the file to the ones around it. A
    shared one ran in the order asked, so a Burnout 3 Xbox car stayed a black
    pane for as long as its ten neighbors took to read, 12 seconds from a
    cold disk; its geometry takes a tenth of one.
    """
    return "draw " + path if path else None


def track_view(ctx: DocumentContext, path: str):
    """The whole track of the world at ``path``, for a page that has not opened
    it: the worker opens the world and its companions. ``None`` where no track
    claims the path or this build has no viewport."""
    return _scene_view(ctx, None, path)


def model_view(ctx: DocumentContext, path: str):
    """The model in the file at ``path``, the same way: a car's own page shows
    the car. ``None`` where this build has no viewport."""
    return _scene_view(ctx, None, path, closed=True)


def _scene_view(ctx: DocumentContext, asset, path: str = "",
                closed: bool = False):
    """The live viewport, in three phases and none of them on this thread.

    **Phase one is the flatten, and it moved to the worker** (register row
    D-3). It used to run right here, inside the document build, inside the
    callback the bridge drains on the UI thread — the one call in the shell
    that ``tasks_scene`` says out loud belongs on a worker (*"Runs on a
    worker: a track is hundreds of thousands of triangles and this copies
    every one of them once"*). Measured on this machine: 0.006 s for retail
    ``CAR1.BGV`` and **0.545 s** for retail ``FWYL.PSW`` (408,221 triangles,
    a retail Burnout 2 track) — and because phase 2's ``on_enriched`` rebuilds
    the
    document, it ran twice per open. The flatten now goes through the bridge
    with the asset's path as the lane key, so a person arrowing through a
    folder of cars supersedes the work instead of queueing behind it.

    Phase two is the materials, which take about 1.3 s because a car names a
    texture that lives in a shared dictionary three folders away. It is now
    **chained behind phase one** rather than started beside it: once geometry
    is asynchronous, a materials answer can arrive first, and
    ``Viewport.set_materials`` drops what it is given when no scene is on
    screen yet (``if self._data is None: return``) — which would leave a car
    permanently untextured under load. Phase three, the role corroboration,
    rides with it.

    **The widget is placed before the answer exists.** That is the contract
    change this move forces: ``_link`` below takes the viewport by name and
    calls ``selectionChanged`` on it, and the comment at the top of
    ``build_scene`` records what handing it something else did. So every
    branch here yields a real ``Viewport``, the empty case included — an
    asset with nothing to draw gets the viewport's own empty state carrying
    ``SceneData.note``, which is the backend's sentence about why, instead of
    a section that silently omits the block.

    There is deliberately **no caption under the picture**. The one that used
    to be there printed a placement-multiplied triangle count beside a drawing
    that contained only the unique meshes — 4,641 asserted over 3,768 drawn on
    ``CAR1.BGV`` — so the label and the picture disagreed by 873 triangles.
    The viewport now states its own counts, from the buffers it actually drew.
    """
    from ...adapter import tasks_scene                         # noqa: PLC0415
    viewport_class = _viewport_class()
    if viewport_class is None:          # the caller drew NO_VIEWPORT instead
        return None
    left, same = ctx.kept_views.pop(
        path or getattr(asset, "path", "") or "", (None, False))
    if same:
        left.come_along(bool(ctx.advanced))
        ctx.paint_shown = left.chosen_paint
        ctx.light_brightened = left.light_brightened
        ctx.left_out = left.left_out
        return left
    view = viewport_class(ctx.tokens)
    view.set_workbench_mode()
    view.evidence = bool(ctx.advanced)
    if left is not None:
        view.take_after(left)
    ctx.paint_shown = view.chosen_paint
    ctx.light_brightened = view.light_brightened
    ctx.left_out = view.left_out
    # The path travels with the scene: it is the key the session remembers
    # this asset's camera under (register row RC-V9, `view3d.viewport`
    # `SESSION_CAMERAS`), and this document is rebuilt on every open, so
    # without it a person who framed a wheel arch and came back would be
    # pushed to the whole car again. It is now also the **identity** the
    # viewport checks a late answer against.
    path = path or getattr(asset, "path", "") or ""
    from ...adapter import tasks_missing, tasks_track_scene
    track_offer = tasks_track_scene.offer(path)
    if asset is None and not track_offer.supported and not closed:
        return None
    #: The file the picture is of. The worker opens it where the page has not.
    read = {"asset": asset}
    # The whole track is what a track file opens to, as an import into Blender
    # gives it; *Only this file* narrows the view to the opened file.
    only_file = bool(getattr(ctx, "track_only_file", False))
    track_committed = {"value": only_file}
    track_generation = {"value":0}
    lane = drawing_lane(path)
    content = None
    if ctx.session is not None:
        # A dictionary lookup on the session's open table, not a decode, so
        # it is read here and captured rather than asked for on the worker.
        try:
            content = ctx.session.content(path)
        except Exception:                                      # noqa: BLE001
            content = None

    def prepare(surface):
        # ``prepared=True``: the de-indexed buffers the renderer uploads are
        # built here too, in the pass that already walked every index, rather
        # than inside ``paintGL`` (0.453 s of it on FWYL.PSW).
        if track_offer.supported:
            return tasks_track_scene.prepare(path,not track_committed["value"],surface,asset=asset,content=content)
        if read["asset"] is None:
            read["asset"] = tasks_scene.open_model(path)
        return tasks_scene.data_for_asset(read["asset"], content,
                                          surface=surface,
                                          materials=False, prepared=True,
                                          uvs=True)

    def show(data, only=only_file) -> None:
        try:
            if isinstance(data,tasks_track_scene.TrackSceneResult):
                # The world alone stands where the track does; any other file
                # alone, around its own origin.
                alone = only and os.path.normcase(path) != os.path.normcase(track_offer.world)
                view.set_scene(data.data,source=path,keep_view=view._data is not None and not view._data.empty,keep_objects=False,
                               place="#alone" if alone else "")
                view.set_appearance(data.materials,data.rasters)
                view.say_lacks("" if only else tasks_missing.of_track(
                    data.notes, data.materials))
                drawn = list(dict.fromkeys(
                    p.replace("\\", "/").rsplit("/", 1)[-1] for p in data.components))
                if not ctx.advanced and len(drawn) > 4:
                    drawn[3:] = ["and %d more files of the track" % (len(drawn) - 3)]
                view.say_only_this_file("Drawn now: " + ", ".join(drawn)
                    + "".join("\n" + note for note in data.notes))
                view.allow_only_this_file(True)
                return
            view.set_scene(data, source=path)
            if view.source != path:
                return              # a late answer about a file we have left
        except RuntimeError:
            # The document was replaced and Qt deleted the widget under this
            # callback. Nothing to draw on and nothing to chain.
            return
        _scene_phase_two(ctx, view, read["asset"], content, data, path)

    def failed(exc: BaseException) -> None:
        try:
            if isinstance(exc, Cancelled):
                view.halt(STOPPED_SCENE)
                view.allow_only_this_file(True)
                return
            view.set_scene(tasks_scene.unreadable_scene(str(exc)), source=path)
            view.allow_only_this_file(True)
        except RuntimeError:
            return

    def toggle_only_file(on):
        from shiboken6 import isValid
        track_generation["value"]+=1
        generation=track_generation["value"]
        view.allow_only_this_file(False)
        def work(surface):
            return tasks_track_scene.prepare(path,not on,surface,asset=asset,content=content)
        def delivered(result):
            if isValid(view) and generation==track_generation["value"]:
                show(result,on)
                track_committed["value"]=bool(on)
                changed=getattr(ctx,"track_only_file_changed",None)
                if changed is not None:changed(bool(on))
        def rejected(exc):
            if isValid(view) and generation==track_generation["value"]:
                if not isinstance(exc, Cancelled):failed(exc)
                view._chk_only_file.blockSignals(True)
                view._chk_only_file.setChecked(track_committed["value"])
                view._chk_only_file.blockSignals(False)
        if ctx.bridge is None:
            try:delivered(work(None))
            except Exception as exc:rejected(exc)
        else:
            ctx.bridge.run(work,name="Show only this file" if on else "Show the whole track",
                           key=lane,on_done=delivered,on_error=rejected,cancellable=True)

    if track_offer.supported and asset is not None:
        view.set_only_this_file(toggle_only_file,checked=only_file,reason=track_offer.reason)
        view.allow_only_this_file(False)

    if ctx.bridge is None:
        # No worker at all -- a harness or a test building one document. The
        # same calls, on this thread, so the page is identical either way.
        try:
            show(prepare(None))
        except Exception as exc:                               # noqa: BLE001
            failed(exc)
        return view

    def again() -> None:
        ctx.bridge.run(prepare, name="prepare the model", key=lane,
                       on_done=lambda data: show(data, track_committed["value"]),
                       on_error=failed, cancellable=True)
    view.reload = again
    view.await_scene(path)
    # Cancellable, and polled: the placement loop calls
    # ``surface.raise_if_cancelled()`` once per placement, so a *Stop* or a
    # supersession is noticed inside a track rather than after it.
    ctx.bridge.run(prepare, name="prepare the model", key=lane,
                   on_done=show, on_error=failed, cancellable=True)
    return view


def _scene_phase_two(ctx: DocumentContext, view, asset, content, data,
                     path: str) -> None:
    """The materials and the role corroboration, behind the geometry.

    Chained rather than parallel, for the ordering reason ``_scene_view``
    gives: ``set_materials`` needs a scene to attach to.
    """
    from ...adapter import tasks_missing, tasks_scene          # noqa: PLC0415
    if ctx.bridge is None or not data.parts:
        return

    def resolve(_surface):
        appearance = tasks_scene.appearance_for(asset, content)
        return (appearance, tasks_scene.paints(asset),
                tasks_missing.in_line(asset, appearance[0]))

    def show_appearance(answer):
        try:
            if view.source == path:
                appearance, paints, lacks = answer
                view.set_appearance(*appearance)
                view.say_lacks(lacks)
                view.set_paint_variants(paints)
        except RuntimeError:
            pass  # This page was replaced before its worker finished.

    def no_appearance(exc):
        try:
            if isinstance(exc, Cancelled) and view.source == path:
                view.halt(STOPPED_TEXTURES)
        except RuntimeError:
            pass  # This page was replaced before its worker finished.

    # Queued-drop only: ``materials_for`` is one backend resolve with no
    # poll point inside it, so a resolve a lane thread already started
    # runs to the end. What stops is the resolve still waiting behind the
    # previous asset's — which is the case that piles up when a person
    # arrows through a folder of cars. It writes nothing: the answer is
    # handed to the viewport through ``on_done`` or not at all.
    ctx.bridge.run(resolve, name="resolve materials and textures",
                   key=drawing_lane(path), on_done=show_appearance,
                   on_error=no_appearance, cancellable=True)
    # The role assignment, corroborated against the file's own semantic
    # projection. A second parse, so it goes to the worker; and it can
    # only ever add a sentence, never change what is drawn.
    from ...adapter import tasks_layers                         # noqa: PLC0415
    if path and view.needs_role_check:
        def show_roles(answer):
            try:
                if view.source == path:
                    view.set_role_check(answer)
            except RuntimeError:
                pass  # This page was replaced before its worker finished.

        # Queued-drop only, for the same reason: a second parse with no
        # interior poll, which can only ever add a sentence.
        ctx.bridge.run(lambda _s: tasks_layers.semantic_census(path),
                       name="check the roles",
                       key=path, on_done=show_roles,
                       on_error=lambda _exc: None, cancellable=True)


def _audio(ctx: DocumentContext, asset, rows) -> QWidget:
    """The wave list, with Play and Stop wired through the worker."""
    from ...adapter import tasks_preview                        # noqa: PLC0415
    controller = getattr(ctx, "playback", None)
    about = tasks_preview.audio_about(asset)
    if controller is not None:
        # The list is in the order a person reads; a row's index is the
        # codec's.
        labels = {r.index: r.label for r in rows}
        widget = AudioPreview(
            rows, ctx.tokens,
            play=lambda index: controller.play(asset, index, labels[index]),
            stop=controller.stop, about=about, advanced=ctx.advanced,
            limitation=tasks_preview.playback_limitation())
        widget.bind_controller(controller, asset)
        return widget
    widget = AudioPreview(rows, ctx.tokens, play=lambda index: None,
                          stop=tasks_preview.stop, about=about,
                          advanced=ctx.advanced,
                          limitation=tasks_preview.playback_limitation())

    def play(index: int) -> None:
        def run(_surface, i=index):
            return tasks_preview.play(asset, i)

        def done(playback) -> None:
            try:
                widget.report(playback)
            except RuntimeError:
                # The document moved on while the wave was decoding; the sound
                # is stopped by the next Play or by closing the file.
                pass

        if ctx.bridge is None:                                 # pragma: no cover
            done(run(None))
            return
        ctx.bridge.run(run, name="play %s" % rows[index].label, on_done=done)

    widget.set_player(play)
    return widget
