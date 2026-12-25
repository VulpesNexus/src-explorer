"""EXPLORE surface. The open transaction, the container chain, and cheap
identity (map §4.1–4.3).

``Session`` owns what the Explorer keeps on its widget today: the opened
assets, which one is current, and the container chain the user is inside.
It reproduces three rules exactly and adds nothing to them:

* **Open is a transaction.** Nothing is recorded until the thing is known
  showable (``OpenAsset.openable``); a failed open leaves ``current`` and the
  chain untouched and raises an ``AdapterError`` built from the backend's own
  ``Diagnosis``. The recent-files entry is written only after that commit.
* **The chain** (``Explorer._track_container``): an address inside a
  container gives the whole prefix chain; content that declares openable
  members becomes level 0; anything else leaves the context alone.
* **Two phases.** Phase 1 is ``OpenAsset`` (0.14 s measured for a retail
  car) plus the facets computable from what it produced; phase 2 — the
  relation index and material bindings, seconds — runs on a worker and is
  published as an ``Enrichment``.

Identity is cheap by construction: an image is asked through
``discfs.build_ref`` (its boot executable, 2.4 MB, never the pressing), a
folder through its boot file, and an executable through ``buildid.of_path``.
Full digests of a 4 GB image are an explicit action elsewhere, never a side
effect of navigating (map §4.2).
"""
from __future__ import annotations

import dataclasses
import os
import time
from dataclasses import dataclass
from typing import Any, Callable

from .. import surface as surface_mod
from . import bootstrap, listing, vocab
from .compose import (build_ref_view, diagnosis_view, format_label,
                      health_view, level_label, preview_summary,
                      validation_summary)
from .errors import AdapterError
from .models import (AssetIdentity, AssetView, BuildRefView, CapabilityRow,
                     ChildRow, ContainerLevel, Enrichment, GameSource,
                     Identity, MaterialBinding, PreviewSummary,
                     ValidationSummary, VerbRow)
from .prefs import Preferences
from .worker import Surface, Task, Worker

bootstrap.import_sdk()

from srcsdk.bin import discimage  # noqa: E402
from srcsdk.core import buildid, content as content_mod, diagnostics  # noqa: E402
from srcsdk.core import corpus, discfs, locator as locator_mod  # noqa: E402
from srcsdk.core import openable  # noqa: E402
from srcsdk.core import session as core_session, title  # noqa: E402
from srcsdk.knowledge import buildsubmission, sourcehealth  # noqa: E402
from srcsdk.model import gamesource  # noqa: E402
from srcsdk.model.gamesource import is_image  # noqa: E402
# **The asset answers questions about itself** (register row RC-K9).
# `codecs.base.capability_report` takes seven arguments that are all
# fields of the opened asset; assembling that call here meant the adapter
# imported a codec module to ask a question `tools.openasset` owns.
from srcsdk.tools import openasset as openasset_mod  # noqa: E402
# **The Tk-free owner, not the window** (register RC-P1c). This module
# imported `tools.explorer_gui` for one name -- `OpenAsset` -- and that
# module imports `tkinter` at line 119, so `import srcexplorer.adapter`
# loaded Tcl/Tk into the Qt product (measured, Stage 3 verification
# finding L-2). `OpenAsset` has lived in `tools.openasset` since Stage 1b
# and `explorer_gui` re-exports it from there.
from srcsdk.tools.openasset import OpenAsset  # noqa: E402


@dataclass
class _Open:
    """What the session holds per opened locator. Backend objects stay here."""

    asset: Any                    # tools.openasset.OpenAsset, or None
    content: Any                  # core.content.Content
    view: AssetView
    executable: Any = None        # core.session.OpenExecutable (phase 2)
    identity: Any = None          # core.buildid.BuildIdentity (executables)
    #: ``tasks_inspect.structure_rows`` for this open, flattened **on the
    #: worker** that opened it (revalidation D-4, Wave D-delta). It lives
    #: here rather than in a dictionary beside ``_open`` so that its lifetime
    #: is the open's: a reopen makes a second ``_Open`` and this field is
    #: recomputed with it, which is the one invalidation rule that cannot be
    #: forgotten. ``None`` means *not flattened yet*; ``()`` is a real
    #: answer (a build image has no outline).
    structure: Any = None


def _unchecked(exc: BaseException):
    """The health of a game whose check did not finish: what it holds can be
    looked at all the same."""
    why = diagnostics.own_words(exc)
    return sourcehealth.Health(
        sourcehealth.UNKNOWN_BUILD, None, None, None, None, 0, (), (), "", 0.0,
        "SRC could not check this game%s. What it holds can still be looked "
        "at." % (": " + why if why else ""))


def _game_line(ref) -> str:
    """The game of *From …*, inside that sentence."""
    from .compose import UNKNOWN_GAME                          # noqa: PLC0415
    return ref.line if ref.line != UNKNOWN_GAME else \
        UNKNOWN_GAME[:1].lower() + UNKNOWN_GAME[1:]


class Session:
    """Sources, opened assets, the current one, and the container chain."""

    #: The stamp :meth:`release` puts on a released file's own tasks. Every
    #: live epoch counts from 1 and ``0`` means *unstamped*, so
    #: :meth:`_accepts` refuses this one and no other file's work.
    RELEASED = -1

    def __init__(self, worker: Worker | None = None,
                 prefs: Preferences | None = None) -> None:
        self.worker = worker or Worker()
        self.prefs = prefs or Preferences()
        self.sources: dict[str, GameSource] = {}
        self.current_source: str | None = None
        self._open: dict[str, _Open] = {}
        self._order: list[str] = []
        self.current: str | None = None
        #: Outermost first; the only state, every reading below is derived.
        self.source_chain: tuple[ContainerLevel, ...] = ()
        self._names: dict[str, dict[str, str]] = {}
        self._refs: dict[str, BuildRefView] = {}
        #: The open/enrich tasks this session submitted, newest last, by
        #: locator. Kept **only** so :meth:`cancel_superseded` has a handle to
        #: cancel with: a ``Task`` that is still queued can be dropped before
        #: its lane thread ever calls ``fn``, and a caller that threw the
        #: handle away could not ask for that. Entries are pruned on every
        #: sweep, so this is not a second record of what is open.
        self._submitted: dict[str, list[Task]] = {}
        #: The session's epoch. **It counts from 1, not 0**, because ``0`` is
        #: ``Task.generation``'s *unstamped* value and every task that is not
        #: an open or an enrich keeps it -- source health, display names, the
        #: install, the build. Those answer questions about a file or a game,
        #: not about what the window is looking at, and refusing them because
        #: somebody opened a disc meanwhile would make health verdicts vanish
        #: from tree rows (revalidation D-1, risk note 3).
        self._generation = 1
        #: **Where the refusal happens is the whole point.** ``Worker.drain``
        #: calls ``task.on_done`` before it calls the bridge's callback, so a
        #: filter in the bridge would run after the result had been published.
        #: The worker asks this, on the draining thread, before either.
        self.worker.accepts = self._accepts

    # --------------------------------------------------------- generation ---
    @property
    def generation(self) -> int:
        """Which epoch of this session's world is current.

        Bumped by the three events that make an earlier answer be about a
        different world: :meth:`open_source` (a different game), :meth:`close`
        (there is no longer anything at that address), and a **reopen** in
        :meth:`open_asset` (the same address, a second ``_Open``, so an
        enrichment still in flight is enriching an object nobody holds).
        :meth:`release` closes one file **without** moving it; that file's
        own tasks are stamped :data:`RELEASED` instead.
        """
        return self._generation

    def _bump(self) -> int:
        self._generation += 1
        return self._generation

    def _accepts(self, task: Task) -> bool:
        """Whether a finished task's answer is still wanted.

        Unstamped (``0``) is always wanted; see ``_generation`` above for why
        that is not a loophole but the design. A stamped task is wanted only
        while the epoch it was asked in is still the present.
        """
        generation = getattr(task, "generation", 0)
        return not generation or generation == self._generation

    # ------------------------------------------------------------ sources ---
    def open_source(self, path: str, behind: bool = False) -> GameSource:
        """A disc image or a game folder, identified cheaply (no hashing of
        an image, no health). Raises ``AdapterError`` with the chooser's own
        sentence when the path is neither.

        ``behind`` is a game of the library that comes back after a launch,
        while a person already looks at something: it is one more game, and
        what they asked for is still wanted."""
        t0 = time.perf_counter()
        path = os.path.abspath(path)
        # **Browsing is broader than authoring, and the SDK says how much
        # broader** (register RC-C21). This asked `describe(path)` — the
        # authoring question — and then kept its own second rule beside it for
        # the folders that answer differently. The rule is
        # `gamesource.PURPOSES` now and the adapter asks; what a game is has
        # one owner, as what a disc image is does (RC-C2/C3).
        kind, reason = gamesource.describe(path, purpose=gamesource.BROWSE)
        # What can be *built* from the source is separate and is the author
        # surface's to answer (`authoring.backend.pipeline`), below.
        # **There is no second opinion about a file here** (RC-C3). This used
        # to follow ``describe`` with ``if not kind and is_image(path)``,
        # because the adapter's own ``is_image`` asked by content while
        # ``gamesource``'s asked by content *and then by suffix* — two answers
        # to one question inside one function, and the second one turned "this
        # could not be read" into "this is your game". One door now answers,
        # and ``describe`` is the caller of it: a file that is not an image
        # arrives here with ``image_refusal``'s own diagnosis in ``reason``.
        if not kind:
            raise AdapterError.refusal("Not a game", reason or
                                       "There is nothing at that path.",
                                       primary_action="Choose a game…",
                                       secondary_action="What SRC can open")
        serial = volume = container = ""
        versions: tuple[str, ...] = ()
        filesystems: tuple[str, ...] = ()
        authored = False
        if kind == "disc":
            img = discimage.identify(path)
            serial, volume = img.serial or "", img.volume_id or ""
            container = img.container or ""
            filesystems = tuple(img.filesystems or ())
            authored = img.authored is not None
            ref = build_ref_view(discfs.build_ref(path))
        else:
            ref, versions = self._folder_ref(path), ()
            if not ref.title:
                # Two printings of one disc in one folder. The page said *A
                # game SRC does not know* over *SRC knows this release*
                # (2026-12-23), because the folder itself starts nothing.
                versions = tuple(corpus.version_dirs(path))
                if versions:
                    ref = self._folder_ref(os.path.join(path, versions[0]))
                    ref = dataclasses.replace(ref, **{
                        name: getattr(ref, name).replace(" " + versions[0], "")
                        for name in ("identifier", "line")})
            serial = ref.identifier
        author = surface_mod.contributed("backend")
        pipeline, pipeline_reason = author.pipeline(ref, kind, path) \
            if author is not None else ("", "")
        label = ref.title or os.path.basename(path.rstrip("\\/")) or path
        source = GameSource(
            path=path, kind=kind, label=label, build=ref,
            identity_line=" · ".join(filter(None, (
                ref.line, " and ".join(versions)))),
            reason=reason, serial=serial, versions=versions,
            volume_id=volume, container=container, filesystems=filesystems,
            authored=authored, walkable=True, pipeline_target=pipeline,
            pipeline_reason=pipeline_reason,
            seconds=time.perf_counter() - t0)
        self.sources[source.key] = source
        if behind:
            # The first game of the session too: a loose file somebody had
            # just opened then waited for good, for its answer was refused
            # as one about the time before the game (2026-12-24).
            self.current_source = self.current_source or source.key
            return source
        self.current_source = source.key
        # **After the commit, never before it.** A game that failed to open
        # changed nothing, so nothing that was asked before it may be refused
        # because of it; a game that opened is a different world, and an open
        # or an enrich queued against the previous one is now an answer to a
        # question nobody is asking (revalidation D-1).
        self._bump()
        return source

    def read_ahead(self, path: str) -> None:
        """Read what :meth:`open_source` and the first look at a game need,
        on whichever thread calls it, so the window can do it on a worker
        before it asks.

        On a hard drive, the first walk through a disc image took between 1
        and 47 seconds (measured 2026-12-23 on 85 images); the second takes
        0.01.
        """
        from . import tasks_entities
        if os.path.isfile(path):
            if gamesource.describe(
                    path, purpose=gamesource.BROWSE)[0] != "disc":
                return
            discfs.build_ref(path)
        else:
            self._folder_ref(path)
        tasks_entities.game_entities(path)

    def source_for(self, path: str) -> GameSource | None:
        """The source this session already opened for ``path``, or ``None``.

        **The measured one** (register RC-R4). ``open_source`` builds a fresh
        ``GameSource`` with ``health=None`` and stores it, so a second caller
        asking for a game this window had already checked *replaced* the
        answer ``check_health`` had landed and then reported *not checked* for
        a game whose verdict was on screen a pane away. Callers that want the
        window's own answer — the build page's *For which game* row — ask
        here first and open only what nobody has opened.

        A door rather than ``session.sources[...]`` at the call site: the key
        is a normalization rule (``GameSource.key``) and a shell that spelled
        it itself would be a second copy of it.
        """
        if not path:
            return None
        key = os.path.abspath(path).replace("\\", "/").lower()
        return self.sources.get(key)

    def _folder_ref(self, root: str) -> BuildRefView:
        # Synchronous UI callers only use the existing boot-file route.
        # Full DS carrier hashing belongs to asset/health workers below.
        key = root.replace('\\', '/').lower()
        if key in self._refs:
            return self._refs[key]
        try:
            found = buildid.ref_of_folder(root)
        except Exception:                                    # noqa: BLE001
            found = None
        ref = BuildRefView() if found is None else build_ref_view(found)
        self._refs[key] = ref
        return ref

    def check_health(self, source: GameSource,
                     on_done: Callable[[GameSource], None] | None = None,
                     on_error: Callable[[BaseException], None] | None = None
                     ) -> Task | None:
        """``sourcehealth.check`` on the source's own lane: a folder by its
        files, an image by the files on it (``sourcehealth.check_image``).

        SUPERSEDED 2026-10-24, kept: *"Folders only — the check lists a
        directory (map §2.26); an image answers nothing."* An image is walked
        and its files hashed from their extents now, against the held-build
        table (``knowledge.heldbuilds``), so a game opened as its ``.iso``
        is checked as its folder is."""
        if source.kind not in ("folder", "disc"):
            return None

        def run(surface: Surface) -> GameSource:
            surface.report("checking %s against SRC's fingerprints"
                           % os.path.basename(source.path))
            try:
                h = (sourcehealth.check(source.path)
                     if source.kind == "folder"
                     else sourcehealth.check_image(source.path))
            except Exception as exc:                        # noqa: BLE001
                # Without this the page says for good that SRC is checking.
                from srcsdk.core import devlog  # noqa: PLC0415
                devlog.exception(exc, "checking %s" % os.path.basename(
                    source.path))
                h = _unchecked(exc)
            changes = {'health': health_view(h)}
            if source.kind == 'folder' and not source.versions \
                    and not title.boot_file(source.path):
                # Rehash on each worker measurement; never cache this fallback
                # under the root-only synchronous _refs key.
                ident = buildid.of_recorded_carrier(source.path)
                ref = build_ref_view(buildid.BuildRef.from_identity(ident))
                changes.update(build=ref, identity_line=ref.line,
                               label=ref.title or os.path.basename(source.path),
                               serial=ref.identifier)
            updated = dataclasses.replace(source, **changes)
            self.sources[source.key] = updated
            return updated

        return self.worker.submit(run, name="source health", key=source.key,
                                  on_done=on_done, on_error=on_error)

    def export_submission(self, source: GameSource, target: str,
                          on_done: Callable[[tuple[str, str]], None] | None = None,
                          on_error: Callable[[BaseException], None] | None = None
                          ) -> Task:
        """Write a digest-only report from the selected original on a worker.

        The writer rechecks the build before writing; a previous health chip
        is never authority for a file changed after that check.
        """
        if source.kind not in ("folder", "disc") or not source.health or \
                source.health.classification != buildsubmission.UNKNOWN_INTACT:
            raise ValueError("a submission needs an unknown but intact game")

        def run(surface: Surface) -> tuple[str, str]:
            surface.report("hashing the build for a submission report")
            return buildsubmission.export(source.path, target,
                                          kind=source.kind)

        return self.worker.submit(run, name="submission report", key=source.key,
                                  on_done=on_done, on_error=on_error)

    def display_names(self, source: GameSource,
                      on_done: Callable[[dict[str, str]], None] | None = None
                      ) -> Task | None:
        """The game's own car names, as the list of vehicles shows them
        (``tasks_entities``, which has usually read them already). Until they
        land, listings show file names."""
        root = source.path
        key = root.replace("\\", "/").lower()
        if key in self._names:
            if on_done:
                on_done(self._names[key])
            return None

        def run(surface: Surface) -> dict[str, str]:
            surface.report("reading the game's car names")
            from . import tasks_entities
            found = tasks_entities.game_entities(root)
            # Only in these games does one listed file stand for a car
            # (``listing.car_of_path``); elsewhere no row waits for a name.
            names = {car.code: car.name for car in found.cars if car.name} \
                if found.rule == "classes" else {}
            self._names[key] = names
            return names

        return self.worker.submit(run, name="display names", key=source.key,
                                  on_done=on_done)

    def names_for(self, root: str) -> dict[str, str]:
        return self._names.get(root.replace("\\", "/").lower(), {})

    # ----------------------------------------------------------- listing ----
    def list_children(self, where: GameSource | ContainerLevel | str,
                      path: str = "/", *, raw_members: bool = False) -> tuple[ChildRow, ...]:
        """One level of a container (P1–P4 kept apart, map §2.3); see
        ``listing`` for the three shapes."""
        host = where.path if isinstance(where, GameSource) else (
            where.locator if isinstance(where, ContainerLevel) else str(where))
        held = self._open.get(host)
        if held is not None and held.asset is not None and held.content.members:
            from .tasks_members import navigation_members
            members = held.content.members if raw_members else navigation_members(
                held.asset, held.content.members, host)
            return listing.member_rows(host, held.asset.codec,
                                       members)
        if "!" not in host and os.path.isdir(host):
            return listing.folder_rows(host, path, self.names_for(host))
        # A codec leaf inside an image is not the image filesystem.
        # Walking storage folders passes the image and a separate path.
        if "!" in host:
            return ()
        image = host
        if is_image(image):
            return listing.disc_rows(image, path, self.names_for(image))
        return ()

    # ------------------------------------------------------------- opening --
    def open_asset(self, locator: str, report: Callable | None = None
                   ) -> AssetView:
        """Phase 1: open, identify, parse, validate, outline, previews —
        synchronously (0.14 s for a retail car, measured). Commits only when
        showable; raises ``AdapterError`` from the backend's diagnosis
        otherwise, leaving the view where it was."""
        # **Two modules the first asset open used to import on the GUI
        # thread.** Measured 2026-09-12 by ``app/stallprobe`` on the first
        # CAR1 open: ``tasks_layers`` 178.5 ms, imported inside
        # ``Viewport.__init__``; ``tasks_build`` 131.6 ms, imported by the
        # header's mod offer (``authoring.backend.warm``). Offscreen they hide
        # behind the rasterizer; on
        # the shipped GL path they would be the worst gap of a first open.
        # Importing them here, on the worker that is about to read the file,
        # costs the drawing thread nothing; a warm-up thread at bootstrap was
        # measured to contend with the first ``open_game`` instead
        # (53 -> 113 ms) and was taken out.
        from . import tasks_layers                 # noqa: F401,PLC0415
        author = surface_mod.contributed("backend")
        if author is not None:
            author.warm()
        t0 = time.perf_counter()
        loc = str(locator)
        if "!" not in loc and os.path.isdir(loc):
            raise AdapterError.refusal(
                "Not a file", "%s is a folder. Open it as a game to browse "
                "what is inside." % os.path.basename(loc.rstrip("\\/")),
                primary_action="Open as a game")
        route = "asset"
        if "!" not in loc:
            if is_image(loc):
                route = "image"
            elif core_session.is_build_image(loc):
                route = "executable"
        if route == "executable":
            held = self._open_executable_phase1(loc, t0)
        else:
            a = OpenAsset(loc, report=report)
            from . import tasks_inspect, tasks_scene           # noqa: PLC0415
            tasks_scene.wear_clamped_pages(a, loc)
            tasks_scene.borrow_pictures(a, loc)
            tasks_inspect.grow_outline(a)
            # Phase 1 is the backend's own (RC-C17). `corpus` and `research`
            # stay off: both probes read the checkout's research store, which
            # is a developer's data and not the product's, so a facet derived
            # from it would describe this machine rather than this file.
            content = content_mod.Content.phase1(asset=a, path=loc,
                                                 corpus=False, research=False)
            if not a.openable:
                note = a.headline or diagnostics.internal(
                    RuntimeError("no diagnosis"), "opening %s"
                    % os.path.basename(loc))
                raise AdapterError.from_diagnosis(
                    note, user_word=vocab.diagnosis(note).user)
            view = self._compose_view(a, content, loc, route, t0)
            held = _Open(asset=a, content=content, view=view)
        # -- commit ---------------------------------------------------------
        # **A reopen invalidates the first open's second half.** ``enrich``
        # captures the ``_Open`` it was asked about and mutates it on the
        # worker; opening the same address again puts a *different* ``_Open``
        # in the map, so the enrichment still running is filling in an object
        # this session no longer holds and its ``on_done`` would publish a
        # view of the previous open (revalidation D-1, session.py:342).
        # Only a reopen bumps: a first open of a second file supersedes
        # nothing, and bumping there would drop the enrichment of the file
        # beside it for no reason at all.
        reopened = loc in self._open
        self._open[loc] = held
        if reopened:
            self._bump()
        if loc in self._order:
            self._order.remove(loc)
        self._order.append(loc)
        self.current = loc
        self._track_container(held.content, loc)
        held.view = dataclasses.replace(held.view, chain=self.source_chain)
        # **The outline is flattened here, on this thread.** Three documents
        # want the same pre-order walk of the same outline -- the asset page's
        # *What this asset is made of*, Advanced's *Structure and bytes*, and
        # Research's spans -- and each of them used to walk it again, inside
        # the document build, on the thread that serves the event loop. On
        # retail ``FWYL.PSW`` that walk is 21.6 ms and the shell rebuilds the
        # document four times per open, so it was paid eight times for one
        # file. It is pure data over an object this method already holds, so
        # it belongs on whichever thread did the open: here, once.
        held.structure = self._flatten(held.asset)
        try:
            self.prefs.remember_file(loc)
        except Exception:                                    # noqa: BLE001
            pass
        return held.view

    def open_asset_async(self, locator: str,
                         on_done: Callable[[AssetView], None] | None = None,
                         on_error: Callable[[BaseException], None] | None = None,
                         on_progress: Callable[[str, float | None], None] | None = None,
                         enrich: bool = True,
                         on_enriched: Callable[[AssetView], None] | None = None,
                         cancellable: bool = False
                         ) -> Task:
        """Phase 1 on the source's lane, then phase 2 queued behind it.
        The callbacks run on the draining thread (the UI's).

        ``cancellable`` is **queued-drop only for phase 1**: ``open_asset`` is
        one ``OpenAsset`` call through the SDK with no place to poll, so a
        phase-1 open a lane thread has already picked up runs to the end. What
        the flag buys is the case that actually happens — arrowing down a
        file list queues one open per keystroke behind a one-thread lane, and
        ``Worker._run`` drops a cancelled task before it calls ``fn``
        (``adapter/worker.py``). It is forwarded to the phase-2 ``enrich``,
        which *does* poll, so the second and slower half is stoppable while it
        is running.
        """
        key = lane_key(locator)

        def run(surface: Surface) -> AssetView:
            # **A task is never refused by its own commit -- and a task that
            # was already stale is never rescued by it.** Reopening an address
            # bumps the generation inside ``open_asset`` below, and this task
            # is the one that did it, so it must carry forward to the epoch it
            # created rather than arrive one behind it. The guard is that it
            # carries forward *only* if it was still the present when it
            # started: an open that the window had already moved on from
            # reopens nothing anybody is waiting for, and assigning it the new
            # generation unconditionally would hand it a fresh stamp and
            # publish exactly the result this whole mechanism exists to
            # refuse. Written on the worker thread and read on the draining
            # thread, ordered by the event queue between them.
            asked, before = surface.task.generation, self._generation
            view = self.open_asset(locator, report=surface.report)
            # A file released while it was being read stays released: its
            # stamp is never carried forward to a live epoch.
            if asked == before and self._generation != before and \
                    surface.task.generation != self.RELEASED:
                surface.task.generation = self._generation
            return view

        def done(view: AssetView) -> None:
            if on_done:
                on_done(view)
            if enrich:
                self.enrich(locator, on_done=on_enriched, on_error=on_error,
                            cancellable=cancellable)

        task = self.worker.submit(run, name="open %s" % os.path.basename(
            locator.split("!")[-1]), key=key, on_done=done, on_error=on_error,
            on_progress=on_progress, cancellable=cancellable,
            generation=self._generation)
        self._remember(locator, task)
        return task

    def enrich(self, locator: str,
               on_done: Callable[[AssetView], None] | None = None,
               on_error: Callable[[BaseException], None] | None = None,
               cancellable: bool = False
               ) -> Task | None:
        """Phase 2 on a worker: the relation index, material bindings, and
        the explanation facet (map §4.1). Published as ``Enrichment`` and
        merged into the view on the draining thread.

        ``cancellable`` is honest here: :meth:`_enrich_asset` polls at both of
        its slow doors, and the method commits nothing until its last three
        lines, so a cancelled enrichment leaves the view at phase 1 — exactly
        what it was before — and the document may ask for it again.
        """
        held = self._open.get(locator)
        if held is None:
            return None

        def run(surface: Surface) -> Enrichment:
            if held.view.route == "executable":
                return self._enrich_executable(held, locator, surface)
            return self._enrich_asset(held, locator, surface)

        def done(enrichment: Enrichment) -> None:
            # **The cheap half of the guard, and it stands on its own.** This
            # closure holds the ``_Open`` that existed at submit time; by the
            # time it runs, ``close`` may have popped it or a reopen may have
            # replaced it, and ``held.view`` would then be a view of an asset
            # this session does not hold (revalidation D-1, session.py:342).
            # Identity, not equality: two ``_Open`` objects for one address
            # are exactly the case being refused. The generation stamp below
            # refuses the same event for the same reason; this check needs no
            # counter and no worker, so it also holds for a caller that never
            # goes through one.
            if self._open.get(locator) is not held:
                return
            if on_done:
                on_done(held.view)

        # A lane of its own: on the game's lane, the next file a person clicked
        # waited until this one's folder had been read (2026-12-23).
        task = self.worker.submit(run, name="enrich %s" % held.view.file_name,
                                  key=lane_key(locator) + CONNECTIONS_LANE,
                                  on_done=done,
                                  on_error=on_error, cancellable=cancellable,
                                  generation=self._generation)
        self._remember(locator, task)
        return task

    # -- superseded work ------------------------------------------------------
    def _remember(self, locator: str, task: Task) -> None:
        self._submitted.setdefault(locator, []).append(task)

    def at_work_on(self, locator: str) -> bool:
        """Whether an open or an enrichment of this file is queued or running."""
        return any(task.state in ("queued", "running")
                   for task in self._submitted.get(locator, ()))

    def cancel_superseded(self, keep: str | None = None) -> int:
        """Drop every still-**queued** open/enrich whose locator is not
        ``keep``; return how many were dropped.

        The shape this exists against: arrowing through a file list queues one
        open (and one enrich behind it) per row on a one-thread lane, so by the
        time a person stops on the row they wanted, the lane is still working
        through the rows they passed. A queued task has not called ``fn`` yet
        — ``Worker._run`` raises ``Cancelled`` before it does
        (``adapter/worker.py``) — so dropping it costs nothing and publishes
        nothing: ``on_done`` never runs, and this session's ``_open`` map is
        never written.

        **Queued only, deliberately.** A *running* phase-1 open has no poll
        point, so cancelling it would set a flag nothing reads and report a
        stop that did not happen. A running enrich does poll, but it is stopped
        through its own *Stop* button (``task.cancellable``), not by a
        selection change: the number returned here has to mean "this many tasks
        will never run", and folding in tasks that merely *may* stop soon would
        make it a number nobody can check. A task that starts between the test
        and the ``cancel()`` in this loop is counted and then runs on; that
        race is inherent to a cooperative scheme and is bounded by one task.
        """
        dropped = 0
        for loc, tasks in list(self._submitted.items()):
            alive: list[Task] = []
            for task in tasks:
                if task.state not in ("queued", "running"):
                    continue
                if loc != keep and task.state == "queued" and task.cancel():
                    dropped += 1
                    continue
                alive.append(task)
            if alive:
                self._submitted[loc] = alive
            else:
                self._submitted.pop(loc, None)
        return dropped

    def _enrich_asset(self, held: _Open, loc: str, surface: Surface
                      ) -> Enrichment:
        t0 = time.perf_counter()
        a, content = held.asset, held.content
        name = os.path.basename(loc.split("!")[-1])
        # Poll A. Nothing has been read yet and nothing on ``held`` has been
        # touched, so stopping here is indistinguishable from never having
        # asked: the view stays at phase 1 and the document may ask again.
        surface.raise_if_cancelled()
        surface.report("connecting %s to the files beside it" % name)
        # **The backend's own second half** (RC-C17). This was eleven lines
        # that reproduced `Content.of`'s tail out of three private names,
        # because `of` had no half a two-phase open could call. It has one
        # now, `of` is `phase1().enrich()`, and a facet is decided in one
        # place again.
        full = content.enrich()
        relations = full.relations()
        from . import tasks_entities                         # noqa: PLC0415
        n = tasks_entities.companions(loc)
        explanation = full.has("explanation")
        materials: tuple[MaterialBinding, ...] = ()
        scene = a.scene
        if scene is not None and getattr(scene, "meshes", None):
            # Poll B, and the one that pays: resolving a retail car's three
            # materials is 4.6 s measured against 0.010 s for the geometry,
            # because one of them lives in ``Data/Global.txd``. Still before
            # any commit — ``held.content``/``held.view`` are replaced only at
            # the end of this method.
            surface.raise_if_cancelled()
            surface.report("finding the textures of %s" % name)
            try:
                from srcsdk.knowledge import resolve as resolve_mod  # noqa: PLC0415
                materials = tuple(
                    MaterialBinding(b.material, b.state, b.source or "",
                                    int(b.width or 0), int(b.height or 0),
                                    b.why or "")
                    for b in resolve_mod.material_bindings(relations, scene,
                                                           loc, embedded=(a.previews or {}).get("image", ())))
            except Exception as exc:                         # noqa: BLE001
                from srcsdk.core import devlog  # noqa: PLC0415
                devlog.exception(exc, "resolving material bindings")
        added = tuple(f for f in full.facets() if f not in content.facets())
        enrichment = Enrichment(loc, added, n, materials, explanation,
                                time.perf_counter() - t0)
        held.content = full
        held.view = dataclasses.replace(held.view, phase=2,
                                        facets=tuple(full.facets()),
                                        enrichment=enrichment)
        return enrichment

    def _enrich_executable(self, held: _Open, loc: str, surface: Surface
                           ) -> Enrichment:
        """``OpenExecutable`` (8 s measured under load) and its capability
        report, on the worker, for a file phase 1 identified by hash."""
        t0 = time.perf_counter()
        x = core_session.OpenExecutable(loc, report=surface.report)
        held.executable = x
        caps: list[CapabilityRow] = []
        facets = set(held.content.facets())
        if x.ok:
            facets.update(("executable", "bytes", "metadata"))
            if getattr(x, "sections", None):
                facets.add("evidence")
            try:
                for name, av in x.report():
                    caps.append(CapabilityRow(
                        name, av.state, vocab.capability(av).user, av.reason,
                        tuple((k, str(v)) for k, v in av.measured.items())))
            except Exception:                                # noqa: BLE001
                caps = []
            if caps:
                facets.add("capabilities")
        content = content_mod.Content(facets, path=loc, asset=None,
                                      executable=x)
        held.content = content
        notes = tuple(diagnosis_view(n) for n in x.notes)
        enrichment = Enrichment(loc, tuple(f for f in content.facets()
                                           if f not in held.view.facets),
                                0, (), False, time.perf_counter() - t0)
        held.view = dataclasses.replace(
            held.view, phase=2, facets=tuple(content.facets()),
            capabilities=tuple(caps), notes=notes,
            headline=notes[0] if notes else None,
            enrichment=enrichment)
        return enrichment

    # ------------------------------------------------------- composition ----
    def _compose_view(self, a, content, loc: str, route: str, t0: float
                      ) -> AssetView:
        file_name = os.path.basename(loc.split("!")[-1].replace("\\", "/"))
        ident = a.asset
        identity = AssetIdentity(ident.sha256, ident.short, ident.size,
                                 ident.ext, ident.platform, ident.source) \
            if ident is not None else AssetIdentity(size=len(a.blob))
        v = a.verdict
        concerns = tuple((c.kind, c.detail) for c in v.concerns()) if v else ()
        notes = tuple(diagnosis_view(n) for n in a.notes)
        headline = diagnosis_view(a.headline) if a.headline is not None else None
        # What can be written is the author surface's question: its verb rows,
        # its line, and the rebuild that proves a file can go back.
        author = surface_mod.contributed("backend")
        caps = tuple(
            CapabilityRow(name, av.state, vocab.capability(av).user, av.reason,
                          tuple((k, str(val)) for k, val in av.measured.items()))
            for name, av in openasset_mod.capability_report(
                a, loc, rebuild=author is not None))
        build, source_line, display = self._source_context(loc, file_name)
        from . import tasks_entities
        from .tasks_members import navigation_members, stated_words
        nav_members=navigation_members(a,content.members,loc)
        subject = tasks_entities.subject_of(loc)
        purpose = tasks_entities.purpose(loc, a.format_label) if subject else ""
        subject, purpose = stated_words(a) or (subject, purpose)
        return AssetView(
            locator=loc, file_name=file_name, display_name=display,
            route=route, codec=a.codec.name if a.codec else None,
            kind_label=a.format_label, declared_label=a.declared_label,
            detected_label=a.detected_label, confidence_text=a.confidence_text,
            agreement=v.agreement if v else "", concerns=concerns,
            identity=identity, source_line=source_line, build=build,
            chain=(), facets=tuple(content.facets()), openable=bool(a.openable),
            is_parent_context=bool(content.is_parent_context and
                                   (nav_members or not content.members)),
            member_tree=bool(content.member_tree),
            has_structure=bool(content.has_structure),
            member_count=len(nav_members),
            previews=preview_summary(a), validation=validation_summary(a),
            notes=notes, headline=headline, capabilities=caps,
            capability_line=(author.capability_line(a, loc)
                             if author is not None else ""),
            verbs=author.verb_rows(a, loc) if author is not None else (),
            outline_nodes=a.outline.count() if a.outline is not None else 0,
            phase=1, seconds=time.perf_counter() - t0,
            content_family=listing.measured_family(a),
            subject=subject, purpose=purpose)

    def _open_executable_phase1(self, loc: str, t0: float) -> _Open:
        """Phase 1 for a build image: identity by hash (0.013 s on the retail
        ELF, measured), nothing parsed. ``OpenExecutable`` is phase 2."""
        ident = buildid.of_path(loc)
        ref = build_ref_view(buildid.BuildRef.from_identity(ident))
        file_name = os.path.basename(loc)
        size = os.path.getsize(loc)
        kind = format_label(file_name) or "Executable"
        known, line = bool(ref.title), ref.line
        if not known:
            # A console driver is a program too, and no build is known by it:
            # it is its own file, in the game around it. Every ``.irx`` was
            # called *IOP*, after its folder, until 2026-12-23.
            around, line, _name = self._source_context(loc, file_name)
            ref = around or ref
        content = content_mod.Content({"bytes", "metadata"}, path=loc)
        sha = ident.answer("sha256") or ""
        view = AssetView(
            locator=loc, file_name=file_name,
            display_name=known and ident.label() or file_name,
            route="executable",
            codec=None,
            kind_label="Executable — %s" % ident.label() if known else kind,
            declared_label=kind,
            detected_label="", confidence_text="", agreement="",
            concerns=(), identity=AssetIdentity(
                sha, sha[:12], size, os.path.splitext(file_name)[1].lower(),
                ref.platform, file_name),
            source_line=line, build=ref, chain=(),
            facets=tuple(content.facets()), openable=True,
            is_parent_context=False, member_tree=False, has_structure=False,
            member_count=0, previews=PreviewSummary(),
            validation=ValidationSummary(False, None), notes=(),
            headline=None, capabilities=(),
            capability_line="identified by %s" % ident.route, verbs=(),
            outline_nodes=0, phase=1, seconds=time.perf_counter() - t0)
        return _Open(asset=None, content=content, view=view, identity=ident)

    def _source_context(self, loc: str, file_name: str
                        ) -> tuple[BuildRefView | None, str, str]:
        """Which game this file is in, said cheaply: an image through its
        boot executable, a loose file through the build root near it."""
        host, _sep, inner = loc.partition("!")
        display = file_name
        if inner:
            if is_image(host):
                ref = build_ref_view(discfs.build_ref(host))
                if not ref.title:
                    ref = _pinned_ds_ref(loc, title.build_root_near(host) or "") or ref
                where = os.path.dirname(inner.split("!")[0]).strip("/")
                identity = listing.car_of_path(inner.split("!")[0])
                display = self.names_for(host).get(identity) or file_name
                return ref, " · ".join(
                    filter(None, (_game_line(ref), where))), display
            return None, host, display
        root = title.build_root_near(host)
        if root:
            ref = self._folder_ref(root)
            if not title.boot_file(root):
                # _compose_view runs in the asset-open worker. Every reopen
                # checks current carrier bytes; no root-only fallback cache.
                ident = buildid.of_recorded_carrier(root)
                ref = build_ref_view(buildid.BuildRef.from_identity(ident))
                if not ref.title:
                    ref = _pinned_ds_ref(host, root) or ref
            rel = os.path.relpath(os.path.dirname(host), root).replace("\\", "/")
            identity = listing.car_of_path(
                "/" + os.path.relpath(host, root).replace("\\", "/"))
            display = self.names_for(root).get(identity) or file_name
            return ref, " · ".join((_game_line(ref),
                                    *([] if rel == "." else [rel]))), display
        return None, os.path.dirname(host), display

    # ---------------------------------------------------------- the chain ---
    def _track_container(self, content, path: str) -> None:
        """``Explorer._track_container`` (explorer_gui.py:3159–3248), rule
        for rule: (1) inside something → the whole prefix chain; (2) declares
        openable members → level 0; (3) otherwise leave the context alone."""
        loc = None
        if path:
            try:
                loc = locator_mod.parse(path)
            except locator_mod.LocatorError:
                loc = None
        if loc is not None and loc.segments:
            openable.load_resolvers(loc)
            levels = []
            for i, seg in enumerate(loc.segments):
                resolver = locator_mod.RESOLVERS.get(seg.resolver)
                own = locator_mod.Locator(loc.host, loc.segments[:i])
                levels.append(ContainerLevel(
                    locator=str(own), label=level_label(own), key=seg.key,
                    resolver=seg.resolver,
                    walkable=bool(getattr(resolver, "tree", False))))
            self.source_chain = tuple(levels)
            return
        if content is not None and getattr(content, "is_parent_context", False):
            where = self.source_internal if path == self.source_container else ""
            own = loc if loc is not None else locator_mod.Locator(path)
            self.source_chain = (ContainerLevel(
                locator=str(own), label=level_label(own), key=where,
                resolver="", walkable=bool(getattr(content, "member_tree",
                                                   False))),)

    @property
    def source_container(self) -> str:
        """The innermost ancestor's address, or ``""``. Derived."""
        return self.source_chain[-1].locator if self.source_chain else ""

    @property
    def source_internal(self) -> str:
        return self.source_chain[-1].key if self.source_chain else ""

    def select_internal(self, key: str) -> None:
        """The Disc pane reports a selection; the chain takes it."""
        if self.source_chain:
            last = dataclasses.replace(self.source_chain[-1], key=str(key or ""))
            self.source_chain = self.source_chain[:-1] + (last,)

    @property
    def source_drawn(self) -> ContainerLevel | None:
        """The level a disc pane draws: the nearest *walkable* ancestor."""
        for level in reversed(self.source_chain):
            if level.walkable:
                return level
        return None

    @property
    def source_walkable(self) -> bool:
        return self.source_drawn is not None

    # --------------------------------------------------------- lifecycle ----
    def view(self, locator: str | None = None) -> AssetView | None:
        loc = locator or self.current
        held = self._open.get(loc) if loc else None
        return held.view if held else None

    def asset(self, locator: str | None = None):
        """The backend ``OpenAsset`` (for ``tasks_inspect``), or None."""
        loc = locator or self.current
        held = self._open.get(loc) if loc else None
        return held.asset if held else None

    def let_go(self, locator: str) -> None:
        """Give back what a file out of sight holds decoded; the file stays
        open, and what asks for the scene next reads it again."""
        asset = self.asset(locator) if locator else None
        # A Nintendo DS vehicle has had its pages changed since it was read
        # (``tasks_scene.wear_clamped_pages``), and is small.
        if asset is not None and getattr(asset.codec, "name", "") \
                != "ds-container":
            asset.let_go()

    def gave_back(self, locator: str) -> bool:
        return bool(getattr(self.asset(locator) if locator else None,
                            "gave_back", False))

    def executable(self, locator: str | None = None):
        loc = locator or self.current
        held = self._open.get(loc) if loc else None
        return held.executable if held else None

    def content(self, locator: str | None = None):
        loc = locator or self.current
        held = self._open.get(loc) if loc else None
        return held.content if held else None

    def structure(self, locator: str | None = None) -> tuple:
        """The flattened outline for an open locator (``StructureRow``, ...).

        Prepared by :meth:`open_asset` on the worker; recomputed here only
        for a caller that reached an ``_Open`` this session made before the
        field existed, or a test that built one by hand. It answers ``()`` for
        an address nothing holds, which is what every caller already draws for
        *no codec produced a structural outline*.
        """
        loc = locator or self.current
        held = self._open.get(loc) if loc else None
        if held is None:
            return ()
        if held.structure is None:
            held.structure = self._flatten(held.asset)
        return held.structure

    @staticmethod
    def _flatten(asset) -> tuple:
        """``tasks_inspect.structure_rows``, imported where it is used.

        Not at module scope: ``tasks_inspect`` pulls in the codec directory
        and the tutorial table, and this module is imported by everything.
        """
        from . import tasks_inspect                             # noqa: PLC0415
        return tasks_inspect.structure_rows(asset)

    def opened(self) -> tuple[str, ...]:
        return tuple(self._order)

    def close(self, locator: str | None = None) -> None:
        """Close one asset (the current one by default). Closing the current
        one clears the container context, as ``close_current`` does today;
        the next current asset rebuilds it."""
        loc = locator or self.current
        if not loc:
            return
        # Closing is the plainest form of *this is about a world that is
        # gone*: an open or an enrich still in flight for this address is
        # answering a question the person withdrew, and its ``on_done`` would
        # put the file back in the window's view cache.
        if self._open.pop(loc, None) is not None:
            self._bump()
        self._forget(loc)

    close_current = close

    def release(self, locator: str) -> None:
        """Close one file, and refuse only that file's work (2026-12-12).

        :meth:`close` moves the session's one epoch, so every stamped open
        and enrich still in flight is refused, whichever file it is about.
        The window's tab close called it, and closing one file's tab refused
        the second phase of another file still being read; nothing asked for
        that phase again, because the window opens only an address its view
        cache lacks (``Shell._selection_changed``).

        This takes the file out of the open map, the open order, and the
        container chain exactly as :meth:`close` does, and leaves the epoch
        alone. The file's own submitted tasks are cancelled where they are
        still queued (``Worker._run`` drops them before they read anything)
        and stamped :data:`RELEASED` either way, so a running one's answer is
        refused at the drain while every other file's answer keeps the stamp
        it was asked under.
        """
        loc = str(locator or "")
        if not loc:
            return
        for task in self._submitted.pop(loc, ()):
            if task.state in ("queued", "running"):
                task.cancel()
                task.generation = self.RELEASED
        self._open.pop(loc, None)
        self._forget(loc)

    def _forget(self, loc: str) -> None:
        """Out of the open order; the chain follows the next current file."""
        if loc in self._order:
            self._order.remove(loc)
        if self.current == loc:
            self.current = self._order[-1] if self._order else None
            self.source_chain = ()
            if self.current:
                held = self._open[self.current]
                self._track_container(held.content, self.current)

    # ---------------------------------------------------------- identity ----
    def identity_of(self, path: str) -> Identity:
        """What a path is, decided without ever hashing a disc image
        (map §4.2): image → boot executable; executable → its own hash;
        loose file or folder → the boot file of the build root near it."""
        t0 = time.perf_counter()
        if not path or not os.path.exists(path.split("!", 1)[0]):
            return Identity(path, "missing", "There is nothing at that path.",
                            None, seconds=time.perf_counter() - t0)
        host = path.split("!", 1)[0]
        if os.path.isdir(host):
            root = title.build_root_near(host)
            ref = self._folder_ref(root) if root else BuildRefView()
            return Identity(path, "folder", ref.line, ref, root,
                            health_available=bool(root),
                            seconds=time.perf_counter() - t0)
        if is_image(host):
            ref = build_ref_view(discfs.build_ref(host))
            return Identity(path, "image", ref.line, ref, "",
                            health_available=False,
                            seconds=time.perf_counter() - t0)
        if "!" not in path and core_session.is_build_image(host):
            ident = buildid.of_path(host)
            ref = build_ref_view(buildid.BuildRef.from_identity(ident))
            return Identity(path, "executable", ident.label() or ref.line,
                            ref, os.path.dirname(host), health_available=False,
                            seconds=time.perf_counter() - t0)
        root = title.build_root_near(host)
        ref = self._folder_ref(root) if root else None
        line = ref.line if ref else "not in a game SRC knows"
        return Identity(path, "asset", line, ref, root,
                        health_available=bool(root),
                        seconds=time.perf_counter() - t0)


# ------------------------------------------------------------ helpers --------
#
# ``phase1_content`` lived here and is gone (RC-C17). It assembled
# ``Content.of``'s first half out of six private ``core.content`` probes,
# because ``of`` had no half a two-phase open could call. It has one now --
# ``Content.phase1(asset=a, path=loc, corpus=False, research=False)`` -- and
# the composition is the backend's again.


def _pinned_ds_ref(where: str, root: str = "") -> BuildRefView | None:
    """A Burnout Legends DS build named by its pinned ARM9, or None.

    An extracted DS tree has no boot executable, and its recorded carrier
    (``buildid.of_recorded_carrier``) is named through the corpus registry,
    ``Reversing/Documentation/corpus_registry.json``, which a frozen package
    does not carry: every DS page there read "unidentified build" (packaged
    journeys of 2026-12-11). The SDK ships the two Legends DS ARM9 digests it
    binds vehicle tables to (``tools.dspages.build_of``: a loose file through
    its build's ``.srcsdk/rom-regions/arm9.bin``, a cartridge member through
    the ARM9 range its header names), so the build is named from content, as
    other platforms are named from their boot executable. The build type is
    taken from the build folder's name only, and said to be a name.
    """
    try:
        from srcsdk.tools import dspages                     # noqa: PLC0415
        label = dspages.build_of(where)
    except Exception:                                         # noqa: BLE001
        return None
    if not label:
        return None
    region, _sep, identifier = label.partition(" ")
    ident = buildid.BuildIdentity()
    why = ("the build's ARM9 SHA-256 is one of the Burnout Legends DS ARM9 "
           "digests the SDK pins (tools.dspages, %s)" % label)
    for field, value in (("title", "Burnout Legends"), ("platform", "ds"), ("region", region),
                         ("identifier", identifier), ("catalog", identifier)):
        ident.add(field, value, "content", why)
    if "(retail)" in os.path.basename(os.path.normpath(root or "")).lower():
        ident.add("build_type", "Retail", "name", "the build folder's name")
    return build_ref_view(buildid.BuildRef.from_identity(ident))


#: Added to a game's lane for the second, slower half of an open.
CONNECTIONS_LANE = "|connections"


def lane_key(locator: str) -> str:
    """The worker lane for an address: its game (build root or image)."""
    host = locator.split("!", 1)[0]
    root = title.build_root_near(host) if "!" not in locator and \
        os.path.exists(host) and not is_image(host) else host
    return (root or host).replace("\\", "/").lower()
