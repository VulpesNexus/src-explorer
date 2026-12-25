"""EXPLORE surface. The asset's verbs: what they are, which are live, and why
one is not.

Split out of ``asset.py`` because the rules here are the fiddly half of the
page and each one has a citation:

* **enabled means operational** (UXRN D7): a verb that cannot complete right
  now is off and carries its reason as tooltip *and* status tip, so keyboard
  focus states it too.
* **a verb that cannot apply to this file draws no button** (2026-10-24: "I
  feel greyed out buttons should just not show up when the asset doesn't have
  anything exportable with those").
* **nothing heavy on the UI thread**: a write runs on a worker, and an answer
  that needs the whole file (does this executable hold fonts) is fetched there
  too; the section rearranges itself when it lands.

Every export is one-way and named for what a person gets. Two are over the
SDK's own scene (OBJ with its ``.mtl`` and PNGs through
``model.export.write_bundle``, and one ``.glb`` through ``tasks_gltf``), one
writes a PNG per raster, one the Explorer's own JSON document. Package W4
(2026-10-23) added three over values every codec already produces, so none of
them names a format: *Export sound as WAV…* (any decoded ``AudioTrack``),
*Export movie as MKV…* (added 2026-12-23: the picture and every sound track in
one file a player opens),
*Export streams as they are…* (any stream a codec delimits), and *Save … as it
is…* (the bytes behind any address — a loose file, a disc member, a container
member).

What else can be done with a file is another surface's to add
(``addon.Addon.asset_actions``).
"""
from __future__ import annotations

import os
from typing import Any, Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractScrollArea, QFileDialog, QHBoxLayout,
                               QMessageBox, QVBoxLayout, QWidget)

from ...adapter import vocab
from ...adapter.worker import Cancelled
from .. import addon
from ..widgets import (button, clear_layout, open_folder, secondary,
                       verb_button)
from ..widgets.flow import FlowBox, FlowLayout
from .base import DocumentContext

#: **Words about this window** (register RC-K3): an answer is in flight on the
#: worker and this document is drawing without it yet. Nothing in the SDK
#: knows that.
SHELL_SENTENCES = {
    "checking": "SRC is checking what it can do with this file…",
}

STOPPED_EXPORT = ("Stopped. The files this export had written so far were "
                  "removed.")

#: locator → ``tasks_fonts.executable_state`` for an executable page, once
#: measured (added 2026-11-15): whether it holds fonts is a scan of the
#: whole file, so it is asked once on the worker.
_FONT_STATES: dict[str, Any] = {}

#: The font export (added 2026-11-15), named for what it writes.
FONT_EXPORT = "Export font (.fnt and PNG)…"
#: The one question the export asks, about a choice only this window offers.
FONT_TTF_QUESTION = ("Also write TrueType files? One is the glyphs traced as "
                     "outlines, which take any size and color; the other "
                     "carries the original pixels as a color bitmap font.")


#: The remembered folder each export starts in (``core.recent.WORKFLOWS``).
WORKFLOWS = {"3D scene": "export.scene", "mesh": "export.scene",
             "textures": "export.image", "font": "export.image",
             "sound": "export.audio", "movie": "export.video",
             "streams": "export.video", "JSON": "export.structure",
             "as it is": "export.asset"}


def _into_view(widget: QWidget) -> None:
    """Scroll what holds ``widget`` to it, once its line has been laid out:
    the outcome of an export is drawn below its buttons."""
    def go() -> None:
        try:
            parent = widget.parentWidget()
            while parent is not None:
                if isinstance(parent, QAbstractScrollArea):
                    parent.ensureWidgetVisible(widget, 0, 24)
                    return
                parent = parent.parentWidget()
        except RuntimeError:                    # the page went away
            pass
    QTimer.singleShot(0, go)


def _later(verb):
    """A click handler that reads ``verb.run`` **when it fires**.

    A verb declared before the answer that decides what it does has arrived is
    built with ``run=None`` and settled a worker turn later. ``basic.button`` connects ``clicked`` only
    when it is handed a callable — ``if on_click is not None`` — so a button
    born with ``None`` was never connected to anything, and
    :meth:`VerbSection._settle` then set ``verb.run``, enabled the widget and
    changed nothing about what pressing it did.

    **The result shipped: two buttons that looked live and were inert.**
    Reported from use.

    Three things hid it.

    * ``_settle``'s own docstring asserted "the click is connected once and
      reads ``verb.run`` when it fires". It described this function, which did
      not exist.
    * The *menu* entry was fine. ``documents.base.action_for`` connects
      ``lambda _=False, v=verb: v.run()``, which closes over the verb object
      and so picks up the later assignment. One verb, three faces — and only
      the face nobody tested worked.
    * The walkthrough asserted ``page[label].isEnabled()`` and never pressed
      anything, and the harness's ``verb LABEL`` command calls
      ``Shell.run_verb`` — the QAction — under a comment saying it drives the
      page "the way a person clicks its button". It does not; that is the
      whole defect in one sentence.
    """
    return lambda: verb.run() if verb.run is not None else None


class Exports(QWidget):
    """What every page with exports has: the folder chooser, the write on the
    worker, and the line that says where the export went."""

    def __init__(self, ctx: DocumentContext, asset=None, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.asset = asset
        self.status = secondary("")
        self.status.setWordWrap(True)
        self.status.hide()
        #: *Open folder*, beside the line that says where an export went.
        self._went = ""
        self.opens = button("Open folder", lambda: open_folder(self._went),
                            icon_role="folder", tokens=ctx.tokens)
        self.opens.hide()
        self.refusals = QWidget()
        self._refusal_lay = QVBoxLayout(self.refusals)
        self._refusal_lay.setContentsMargins(0, 0, 0, 0)
        self._refusal_lay.setSpacing(ctx.tokens.spacing.xs)

    def _outcome(self, lay) -> None:
        # Side by side, so that the way to the folder is beside the first line
        # and not under all a long export has to say.
        row = QHBoxLayout()
        row.setSpacing(self.ctx.tokens.spacing.md)
        row.addWidget(self.status, 1, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.opens, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(row)
        lay.addWidget(self.refusals)

    def exports_dir(self) -> str:
        """``state/temp/exports`` — the folder every write this page makes
        lands under, because this build keeps its writes inside the state root
        unless the user names somewhere else."""
        from ...adapter import bootstrap                        # noqa: PLC0415
        # The root comes from ``bootstrap`` rather than from this file's own
        # parents: in the portable package the parents are the read-only
        # bundle, and ``state/`` sits beside the executable instead.
        out = os.path.join(bootstrap.environment().state, "temp", "exports")
        os.makedirs(out, exist_ok=True)
        return out

    def _start(self, what: str) -> str:
        """The folder a chooser starts in: the last one an export of this
        kind went to, or the folder of this program's own."""
        prefs = self.ctx.prefs
        return (prefs.directory(WORKFLOWS[what]) if prefs is not None
                else "") or self.exports_dir()

    def _went_to(self, what: str, folder: str) -> None:
        if self.ctx.prefs is not None:
            self.ctx.prefs.remember_directory(WORKFLOWS[what], folder)

    def _folder(self, what: str) -> str:
        """The folder the person chooses for an export, or ``""``."""
        outdir = QFileDialog.getExistingDirectory(
            self, "Export %s — choose a folder" % what, self._start(what))
        if outdir:
            self._went_to(what, outdir)
        return outdir

    def _left_out(self):
        """What the person took out of the view: it stays out of the file."""
        return self.ctx.left_out() if self.ctx.left_out else None

    def _paint(self) -> str | None:
        """The paint on screen: a model is exported in the color it is shown."""
        return self.ctx.paint_shown() if self.ctx.paint_shown else None

    def _brighten(self) -> bool | None:
        """*Brighten baked light* as the view has it; None while it shows
        nothing, for how it starts."""
        shown = self.ctx.light_brightened
        return shown() if shown else None

    def say(self, text: str, folder: str = "") -> None:
        """The outcome line, with *Open folder* when it names one."""
        self.status.setText(text)
        self.status.show()
        self._went = folder
        self.opens.setVisible(bool(folder))

    def _exported(self, result) -> None:
        """What an export wrote and where, on the page and in the status
        line. The page may be gone by now; the status line is the window's."""
        from ...adapter import tasks_export                     # noqa: PLC0415
        result = tasks_export.saved(result)
        if self.ctx.notify is not None:
            self.ctx.notify(result.said, result.folder)
        try:
            clear_layout(self._refusal_lay)     # an earlier try's
            self.say("\n".join(filter(None, (result.said, result.note))),
                     result.folder)
            _into_view(self.opens)
        except RuntimeError:
            pass

    def run_export(self, write: Callable[[Any], Any], what: str,
                   reports: bool = False) -> None:
        """Run one write on a worker and say what it produced, in place. The
        status line has *Stop* while it runs (``tasks_export.stoppable``).
        ``reports`` hands the write the worker's surface, for one that says
        how far it is.

        Public because the slice test drives it: a test cannot click through a
        native folder dialog offscreen, and the dialog is not the part worth
        testing.
        """
        from ...adapter import tasks_export                     # noqa: PLC0415

        def run(surface, asset=self.asset):
            with tasks_export.stoppable(surface):
                return write(asset, surface=surface) if reports \
                    else write(asset)

        def done(result) -> None:
            self._exported(result)

        def failed(err) -> None:
            """The refusal, drawn as the shell's one error shape.

            Never ``str(exc)`` (ARCHITECTURE 6): anything the worker raises
            that is not already an ``AdapterError`` is wrapped into one, so
            what reaches the screen is a title, a cause, and *Details…* rather
            than a Python message.
            """
            from ...adapter import AdapterError                 # noqa: PLC0415
            from ..widgets import error_banner                   # noqa: PLC0415
            if isinstance(err, Cancelled):
                self._stopped()
                return
            if not hasattr(err, "cause"):
                err = AdapterError.from_exception(err, "exporting %s" % what)
            try:
                self.status.hide()
                self.opens.hide()
                clear_layout(self._refusal_lay)
                self._refusal_lay.addWidget(error_banner(err, self.ctx.tokens))
            except RuntimeError:
                pass

        if self.ctx.bridge is None:                            # pragma: no cover
            done(write(self.asset))
            return
        self.ctx.bridge.run(run, writes=True, name="export %s" % what, on_done=done,
                            on_error=failed, cancellable=True)

    def _stopped(self) -> None:
        """*Stop* was pressed: the page says what became of the files."""
        try:
            clear_layout(self._refusal_lay)
            self.say(STOPPED_EXPORT)
        except RuntimeError:
            pass


class ModelExports(Exports):
    """The exports of a car or a track on its own page (2026-12-23).

    The page shows the model and has not opened its file, so the worker opens
    it. ``worlds`` are ``(what to add to the label, address)``: a track has a
    world for each way round and is exported whole; a car has one file. The
    section itself is what
    the exports say; :attr:`buttons` go in the page's row.
    """

    def __init__(self, ctx: DocumentContext, worlds, track: bool) -> None:
        from ...adapter import tasks_export                     # noqa: PLC0415
        super().__init__(ctx)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(ctx.tokens.spacing.sm)
        self._outcome(lay)
        rows = [("Export 3D scene (glTF)%s…" % which, address, "3D scene",
                 "model", lambda a, folder, surface, paint, brighten, left:
                 tasks_export.scene(a, folder, surface, track, paint, left,
                                    brighten=brighten))
                for which, address in worlds]
        if track:
            rows += [("Export mesh (OBJ)%s…" % which, address, "mesh",
                      "model", lambda a, folder, surface, paint, _brighten,
                      left: tasks_export.mesh(a, folder, surface, True, paint,
                                              left))
                     for which, address in worlds]
            addresses, called = [a for _w, a in worlds], ctx.node.display
            rows.append((
                "Export textures…", "", "textures", "texture",
                lambda _a, folder, surface, *_shown:
                tasks_export.track_textures(
                    addresses, folder, surface, ctx.advanced, called)))
        else:
            (_which, address), = worlds
            rows += [
                ("Export mesh (OBJ)…", address, "mesh", "model",
                 lambda a, folder, surface, paint, _brighten, left:
                 tasks_export.mesh(a, folder, surface, False, paint, left)),
                ("Export textures…", address, "textures", "texture",
                 lambda a, folder, _surface, _paint, _brighten, left:
                 tasks_export.textures(a, folder, levels=ctx.advanced,
                                       left=left))]
        self.buttons = []
        for label, address, what, icon, write in rows:
            verb = ctx.verb(label, lambda w=write, a=address, k=what:
                            self._run(w, a, k), icon=icon)
            self.buttons.append(verb_button(
                verb.label, verb.run, icon_role=icon, tokens=ctx.tokens))

    def _run(self, write, address: str, what: str) -> None:
        from ...adapter import tasks_export                     # noqa: PLC0415
        outdir = self._folder(what)
        if not outdir:
            return
        shown = self._paint(), self._brighten(), self._left_out()
        self.run_export(lambda _none, surface=None: write(
            tasks_export.opened(address) if address else None, outdir,
            surface, *shown),
            what, reports=True)


class VerbSection(Exports):
    """*What you can do here*: the buttons, the outcome line, the refusals."""

    def __init__(self, ctx: DocumentContext, view, asset, parent=None) -> None:
        super().__init__(ctx, asset, parent)
        self.view = view
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(ctx.tokens.spacing.sm)

        # A wrapping row, not a squeezing one: six outcome-named buttons do
        # not fit 1,000 px, and UXRN D19 forbids drawing a label narrower
        # than its own words (observed on the foundation's smoke test).
        row = FlowBox()
        self._buttons = FlowLayout(row, spacing=ctx.tokens.spacing.sm)
        #: What another surface adds to this page, or ``None``.
        self.more = addon.current().asset_actions(self)
        for widget in self.more.first if self.more else ():
            self._buttons.addWidget(widget)
        for widget in self._export_buttons():
            self._buttons.addWidget(widget)
        for widget in self.more.last if self.more else ():
            self._buttons.addWidget(widget)
        self._buttons.addWidget(self._details_button())
        lay.addWidget(row)
        for widget in self.more.notes if self.more else ():
            lay.addWidget(widget)
        self._outcome(lay)

        ctx.verb("Show in source",
                 (lambda: ctx.show_in_source(ctx.node.address))
                 if ctx.show_in_source else None, icon="browse")
        if self.more:
            self.more.start()

    # -- the exports ---------------------------------------------------------
    def _export_buttons(self) -> list[QWidget]:
        """One button per export this file has something for.

        **A verb that cannot apply to this file draws no button** (redesign
        preview, 2026-10-24). Measured before: a Burnout 3 car page drew
        *Export sound as WAV…* and *Export streams as they are…* disabled,
        each with a two- or three-line reason under it, for a file that holds
        neither. A verb the file *does* have content for but cannot run now —
        waves no decoder reads, a stream the codec cannot delimit — keeps its
        disabled button and its printed reason, because there the reason is
        the news. Asked of the adapter rather than of the preview counts,
        because *a track is listed* and *a track decodes* are different
        answers (``AudioTrack.playable``).
        """
        from ...adapter import (tasks_export, tasks_gltf,      # noqa: PLC0415
                                tasks_preview, tasks_track_scene)
        ctx, view, asset = self.ctx, self.view, self.asset
        State = tasks_preview.ExportState
        def nothing(word):
            return State(False, vocab.sentence("asset", word), applies=False)
        model = tasks_gltf.state(asset, True) if asset is not None \
            else nothing("NO_GEOMETRY")
        has_images = bool(view.previews.image_tracks)
        rows = (
            (tasks_gltf.EXPORT_LABEL, self._export_gltf, "model", model),
            ("Export mesh (OBJ)…", self._export_mesh, "model", model),
            ("Export textures…", self._export_textures, "texture",
             State(True) if has_images or tasks_track_scene.offer(
                 view.locator).supported else nothing("NO_RASTER")),
            ("Export movie as MKV…",
             lambda: self._to_folder(tasks_export.movie, "movie"),
             "video", tasks_preview.movie_state(asset) if asset is not None
             else nothing("NO_MOVIE")),
            ("Export sound as WAV…",
             lambda: self._to_folder(tasks_export.audio, "sound"),
             "sound", tasks_preview.audio_state(asset) if asset is not None
             else nothing("NO_AUDIO")),
            ("Export streams as they are…",
             lambda: self._to_folder(tasks_export.streams, "streams"),
             "video", tasks_preview.stream_state(asset) if asset is not None
             else nothing("NO_STREAM")),
            ("Export JSON…", self._to_json, "metadata", State(True)),
        )
        widgets = []
        for label, run, icon, state in rows:
            # Every verb is declared, so *Edit* and the tree's context menu
            # keep the entry and its sentence; only the page's button goes.
            verb = ctx.verb(label, run if state.ok else None,
                            enabled=state.ok, icon=icon, reason=state.reason)
            if state.applies:
                widgets.append(verb_button(
                    verb.label, verb.run, enabled=verb.run is not None,
                    reason=verb.reason, icon_role=verb.icon,
                    tokens=ctx.tokens))
        # *Save … as it is* is the one export every file has: the bytes behind
        # its address, unchanged. Its tooltip says what *as it is* means, in
        # the adapter's words, because the label alone cannot.
        raw = ctx.verb("Save %s as it is…" % tasks_preview.as_is_name(
            view.locator), self._save_as_is, icon="copy")
        raw_button = verb_button(raw.label, raw.run, icon_role=raw.icon,
                                 tokens=ctx.tokens)
        raw_button.setToolTip(vocab.sentence("asset", "AS_IS"))
        return widgets + self._font_buttons() \
            + list(self.more.fonts if self.more else ()) + [raw_button]

    def _export_model(self, write, what: str, **how) -> None:
        """The model as the view shows it: the whole track, unless *Only this
        file* is ticked and this file has geometry of its own."""
        from ...adapter import tasks_export                     # noqa: PLC0415
        ctx, asset = self.ctx, self.asset
        content = ctx.session.content(asset.path) if ctx.session else None
        whole = tasks_export.opens_whole(
            asset, bool(ctx.track_whole_shown and ctx.track_whole_shown()))
        outdir = self._folder(what)
        if not outdir:
            return
        paint, left = self._paint(), self._left_out()
        self.run_export(lambda a, surface=None: write(
            a, outdir, surface, whole, paint, left, content=content, **how),
            what, reports=True)

    def _export_gltf(self) -> None:
        from ...adapter import tasks_export                     # noqa: PLC0415
        self._export_model(tasks_export.scene, "3D scene",
                           brighten=self._brighten())

    def _export_mesh(self) -> None:
        from ...adapter import tasks_export                     # noqa: PLC0415
        self._export_model(tasks_export.mesh, "mesh")

    def _export_textures(self) -> None:
        """The pictures of the file, or of the whole track where the page
        shows the whole track."""
        from ...adapter import (tasks_export,                  # noqa: PLC0415
                                tasks_track_scene)
        ctx, offer = self.ctx, tasks_track_scene.offer(self.view.locator)
        if offer.supported and (
                not self.view.previews.image_tracks
                or ctx.track_whole_shown and ctx.track_whole_shown()):
            outdir = self._folder("textures")
            if outdir:
                self.run_export(lambda _a, surface=None:
                                tasks_export.track_textures(
                                    [offer.world], outdir, surface,
                                    ctx.advanced), "textures", reports=True)
            return
        left = self._left_out()
        self._to_folder(lambda a, folder: tasks_export.textures(
            a, folder, levels=ctx.advanced, left=left), "textures")

    # -- the font export (2026-11-15) ----------------------------------------
    def _font_buttons(self) -> list[QWidget]:
        """*Export font (.fnt and PNG)…*, on a font file and on an executable
        that holds fonts.

        A file page knows at once whether it is a font (its codec, or a
        Legends DS font's path; ``tasks_fonts.font_state``). An executable
        has to be scanned, so its button is drawn off and *checking*,
        connected once through :func:`_later`, and settled when the worker
        answers (:meth:`_fetch_fonts`). A page that holds no font draws none.
        """
        from ...adapter import tasks_fonts                     # noqa: PLC0415
        ctx, view = self.ctx, self.view
        state = tasks_fonts.font_state(view.locator, view.codec, view.route)
        if not state.applies:
            return []
        if view.route != "executable":
            verb = ctx.verb(FONT_EXPORT, self._export_font if state.ok
                            else None, enabled=state.ok, icon="texture",
                            reason=state.reason)
            return [verb_button(verb.label, verb.run,
                                enabled=verb.run is not None,
                                reason=verb.reason, icon_role=verb.icon,
                                tokens=ctx.tokens)]
        # **An answer already known is drawn, not settled** (2026-12-11).
        # This button has no parent until the caller adds it to the row, and
        # settling it here (``_settle`` → ``setVisible(True)``) showed it as
        # a top-level window of its own: stray "SRC Explorer" windows on
        # every executable page opened a second time. A known answer (cached,
        # or measured here when there is no worker) builds the button in its
        # answered state; an unknown one builds it *checking* and the
        # worker's answer settles it later, once it is in the page.
        known = _FONT_STATES.get(view.locator)
        if known is None and ctx.bridge is None:
            known = _FONT_STATES[view.locator] = \
                tasks_fonts.executable_state(view.locator)
        if known is not None and not known.applies:
            return []
        ok = bool(known and known.ok)
        self.font_verb = verb = ctx.verb(
            FONT_EXPORT, self._export_font if ok else None, enabled=ok,
            icon="texture", reason=known.reason if known is not None
            else SHELL_SENTENCES["checking"])
        self.font_button = button(
            verb.label, _later(verb), enabled=ok, reason=verb.reason,
            icon_role=verb.icon, tokens=ctx.tokens)
        if known is None:
            self._fetch_fonts()
        return [self.font_button]

    def _fetch_fonts(self) -> None:
        """Ask the worker whether this executable holds fonts, once. Only
        an unknown answer is asked for, and it always arrives through the
        worker, after the page holds the button (see :meth:`_font_buttons`).
        """
        from ...adapter import tasks_fonts                     # noqa: PLC0415
        view, ctx = self.view, self.ctx
        if view.locator in _FONT_STATES or ctx.bridge is None:
            return

        def done(state, locator=view.locator) -> None:
            _FONT_STATES[locator] = state
            try:
                self._apply_fonts()
            except RuntimeError:
                pass

        game = ctx.node.game()
        ctx.bridge.run(lambda _surface, path=view.locator:
                       tasks_fonts.executable_state(path),
                       name="looking for fonts in %s" % view.file_name,
                       key=getattr(game, "source_key", "") or None,
                       on_done=done)

    def _apply_fonts(self) -> None:
        state = _FONT_STATES.get(self.view.locator)
        if state is None:
            return
        self._settle(self.font_verb, self.font_button, visible=state.applies,
                     run=self._export_font if state.ok else None,
                     reason=state.reason)
        if self.more:
            self.more.fonts_measured()
        self._refill_menus()

    def _font_source_root(self) -> str | None:
        """The opened game's folder, which bounds the search for a font's
        second file (``tasks_fonts``, 2026-12-11); ``None`` for an image."""
        game = self.ctx.node.game() if self.ctx.node is not None else None
        root = getattr(game, "path", "") if game is not None else ""
        return root if root and os.path.isdir(root) else None

    def _export_font(self) -> None:
        from ...adapter import tasks_export, tasks_fonts       # noqa: PLC0415
        outdir = self._folder("font")
        if not outdir:
            return
        locator, root = self.view.locator, self._font_source_root()

        # **A refusal that needs no answer comes before any question**
        # (2026-12-11). The service's preflight runs first, on the worker
        # (``NOT_LOOSE``, ``IN_PLACE``, the second file the disc layout
        # gives); only once it passes is the TrueType question asked, and
        # the export then uses the files the preflight settled. The question
        # used to come first, so choosing the font's own folder asked it and
        # then refused.
        def ask_then_export(plan) -> None:
            ttf = QMessageBox.question(
                self, "Export font", FONT_TTF_QUESTION,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No) == QMessageBox.Yes
            self._run_font(lambda companion=None, without=False:
                           tasks_export.place(
                               locator, outdir, "font", lambda folder, _name:
                               tasks_fonts.export_font(
                                   locator, folder, ttf,
                                   companion or plan.companion or None,
                                   without or plan.without,
                                   source_root=root)),
                           "font")

        self._run_font(lambda companion=None, without=False:
                       tasks_fonts.export_preflight(
                           locator, outdir, companion, without,
                           source_root=root),
                       "font", then=ask_then_export)

    def _run_font(self, job, what: str, companion=None,
                  without: bool = False, then=None, refused=None,
                  **settled) -> None:
        """Run one font write on the worker, as :meth:`run_export` does, and
        when the font needs a second file that was not beside it, ask for
        it by name and run again (``tasks_fonts.NeedsCompanion``).

        Since 2026-12-11 the question puts the file first in the dialog's
        title and the whole sentence on this section's status line while
        the dialog is open (a title bar cut the sentence off).

        ``refused(err, again)`` may answer a refusal with another question
        and run the job again; it returns whether it did. ``settled`` goes to
        the job as it is.
        """
        from ...adapter import tasks_fonts                     # noqa: PLC0415
        from ...adapter import AdapterError                     # noqa: PLC0415
        from ..widgets import error_banner                       # noqa: PLC0415

        title = settled.pop("title", tasks_fonts.EXPORT_TITLE)

        def again(**changed) -> None:
            self._run_font(job, what, then=then, refused=refused, title=title,
                           **{"companion": companion, "without": without,
                              **settled, **changed})

        def done(result) -> None:
            # ``then``: a preflight's answer goes to the next step (the
            # question it cleared the way for) instead of the status line.
            if then is not None:
                then(result)
                return
            self._exported(result)

        def failed(err) -> None:
            if isinstance(err, Cancelled):
                self._stopped()
                return
            if isinstance(err, tasks_fonts.NeedsCompanion):
                try:
                    self.status.setText(err.sentence)
                    self.status.show()
                except RuntimeError:
                    pass
                chosen, _filter = QFileDialog.getOpenFileName(
                    self, "%s — %s" % (err.needed[0], err.title),
                    os.path.dirname(self.view.locator), err.pattern)
                if chosen:
                    again(companion=chosen)
                    return
                if err.optional:
                    again(without=True)
                    return
            if refused is not None and refused(err, again):
                return
            # A refusal (2026-12-11) keeps its sentence verbatim under a
            # refusal's title: the adapter's coded ``FontRefusal`` as it is,
            # and any other ``ValueError`` through ``from_refusal``.
            # ``from_exception`` appended " while writing the font pair." to
            # the sentence, which changed what the refusal asked for.
            if not hasattr(err, "cause"):
                if isinstance(err, ValueError):
                    err = AdapterError.from_refusal(
                        err, title)
                else:
                    err = AdapterError.from_exception(err,
                                                      "writing the %s" % what)
            try:
                self.status.hide()
                self.opens.hide()
                self._refusal_lay.addWidget(error_banner(err, self.ctx.tokens))
            except RuntimeError:
                pass

        def run(surface):
            from ...adapter import tasks_export                 # noqa: PLC0415
            with tasks_export.stoppable(surface):
                return job(companion=companion, without=without, **settled)

        if self.ctx.bridge is None:                            # pragma: no cover
            try:
                done(run(None))
            except BaseException as err:                       # noqa: BLE001
                failed(err)
            return
        self.ctx.bridge.run(run, writes=True, name="write the %s" % what, on_done=done,
                            on_error=failed, cancellable=True)

    def _details_button(self) -> QWidget:
        """*Technical details* — the same Research document *View › Research*
        opens, focused on this file (ARCHITECTURE 2.1)."""
        ctx, view = self.ctx, self.view

        def go() -> None:
            from . import research                              # noqa: PLC0415
            research.focus(view.locator)
            shell = _shell_of(ctx)
            if shell is not None:
                shell.show_research()

        enabled = _shell_of(ctx) is not None
        verb = ctx.verb("Technical details", go if enabled else None,
                        enabled=enabled, icon="research",
                        reason="" if enabled else
                        "Research is a document of the window.")
        return button(verb.label, verb.run, variant="quiet", enabled=enabled,
                      reason=verb.reason, icon_role=verb.icon,
                      tokens=ctx.tokens)

    # -- a measured answer ---------------------------------------------------
    def _settle(self, verb, widget, visible: bool, run, reason: str) -> None:
        """One measured answer into one verb and its button.

        The click was connected once at construction, to :func:`_later`, which
        reads ``verb.run`` when it fires — so this can be called again (a
        second measurement, a rebuilt cache) without stacking connections or
        disconnecting a signal that was never connected.

        That sentence stood here for a build describing a connection nobody
        had made; see :func:`_later` for what it cost.

        **And then for a build describing two.** The pass that wrote
        :func:`_later` left the earlier attempt in place — a ``_wired`` flag,
        set here and never at construction, so the first settle added a
        *second* connection beside the one the constructor had already made.
        One press opened a dialog twice. The regression test that should have caught it was named for
        this method and never called it; ``test_settling_twice_still_fires_
        once`` calls it. **The connection is made once, at construction, and
        nothing here connects anything.**
        """
        verb.run = run
        verb.enabled = run is not None
        verb.reason = reason
        widget.setVisible(visible)
        widget.setEnabled(run is not None)
        widget.setToolTip(reason)
        widget.setStatusTip(reason)

    def _refill_menus(self) -> None:
        """*Edit* and the context menu read ``shell.verbs``; a verb that
        changed after the document was built has to be redrawn there too."""
        shell = _shell_of(self.ctx)
        if shell is not None and hasattr(shell, "verbs"):
            from .. import menus                                # noqa: PLC0415
            menus.fill_edit(shell)

    # -- the writes ----------------------------------------------------------
    def _to_folder(self, write: Callable[[Any, str], Any], what: str) -> None:
        outdir = self._folder(what)
        if not outdir:
            return
        self.run_export(lambda a: write(a, outdir), what)

    def _to_json(self) -> None:
        from ...adapter import tasks_export                     # noqa: PLC0415
        start = os.path.join(self._start("JSON"), "%s.json"
                             % tasks_export.known_name(self.view.locator))
        path, _filter = QFileDialog.getSaveFileName(
            self, "Export JSON — choose a file", start, "JSON (*.json)")
        if not path:
            return
        self._went_to("JSON", os.path.dirname(path))
        self.run_export(self.json_writer(path), "JSON")

    def json_writer(self, path: str) -> Callable[[Any], Any]:
        """The write *Export JSON…* runs, for this page's kind of file.

        An executable page holds no asset, so it writes the executable's own
        document (``tasks_preview.export_executable_json``); every other page
        writes the asset's. Public for the same reason :meth:`run_export` is.
        """
        from ...adapter import tasks_preview                    # noqa: PLC0415
        if self.asset is None and self.view.route == "executable":
            session, locator = self.ctx.session, self.view.locator
            return lambda _asset: tasks_preview.export_executable_json(
                session, locator, path)
        return lambda asset: tasks_preview.export_json(asset, path)

    def _save_as_is(self) -> None:
        from ...adapter import tasks_preview                    # noqa: PLC0415
        start = os.path.join(self._start("as it is"),
                             tasks_preview.as_is_name(self.view.locator))
        path, _filter = QFileDialog.getSaveFileName(
            self, "Save as it is — choose a file", start)
        if not path:
            return
        self._went_to("as it is", os.path.dirname(path))
        self.run_export(self.as_is_writer(path), "as it is")

    def as_is_writer(self, path: str) -> Callable[[Any], Any]:
        """The write *Save … as it is* runs: this page's address, unchanged."""
        from ...adapter import tasks_preview                    # noqa: PLC0415
        locator = self.view.locator
        return lambda _asset: tasks_preview.save_as_is(locator, path)

    def default_dir(self) -> str:
        """Where an export chooser starts: a folder named after the file.

        Named through ``tasks_preview.safe_name``: a member's file name is
        its address (``txd:2``), and a colon is not a folder name on Windows,
        so every export from a member page raised ``NotADirectoryError``
        before its dialog opened (found by ``test_export_paths``).
        """
        from ...adapter import tasks_preview                    # noqa: PLC0415
        out = os.path.join(self.exports_dir(), tasks_preview.safe_name(
            os.path.splitext(self.view.file_name)[0]))
        os.makedirs(out, exist_ok=True)
        return out

def _shell_of(ctx: DocumentContext):
    """The window, for the one command that is the window's own (*Research*).

    The navigator is created with the shell as its ``QObject`` parent, so this
    asks Qt rather than threading a fifth callable through every document.
    """
    nav = ctx.navigator
    parent = nav.parent() if nav is not None else None
    return parent if hasattr(parent, "show_research") else None
