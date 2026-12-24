"""EXPLORE surface. A small thread pool with a queue the UI loop drains. No Qt,
no Tk.

Why it is shaped this way (ADAPTER_API_MAP §4.5, R8):

* Every backend call is synchronous and reports progress through a *surface*
  with ``report(stage, fraction)`` and ``_end_report()`` (``core.longtask``,
  ``core.progress``). Nothing in ``srcsdk`` starts a thread. So the adapter
  runs the call on a worker thread and hands it a ``Surface`` whose two
  methods push events onto a thread-safe queue; the UI loop calls
  ``drain()`` on its own thread and the callbacks run there.
* Work on one game source is serialized: ``core.discfs``, ``sourcehealth``,
  and ``knowledge.relations`` keep process-global caches keyed by path, and
  two threads walking one image at once is two answers to one question. A
  ``key`` names the lane; work with no key shares a small general pool.
* Cancellation is cooperative and opt-in, as ``longtask`` requires: a task
  polls ``Surface.raise_if_cancelled()`` where stopping is safe.
* **A result may be refused after the fact.** Cancellation stops work that has
  not run; it cannot help with work that already ran and whose answer is about
  a window that has moved on. So a task carries a ``generation`` stamp and the
  worker consults :attr:`Worker.accepts` **where the callbacks dispatch** --
  ``drain`` calls ``task.on_done``/``task.on_error`` before the owner's own
  callback ever sees the event, so a filter written anywhere else would be a
  gate that could not fail. A refused DONE/ERROR runs no task callback, is
  counted in :attr:`Worker.dropped`, and is still handed to the owner's
  callback carrying ``Event.stale``, because the owner's *running* bookkeeping
  has to be told the task ended or ``busy`` would never go false again.
* **Draining is bounded.** ``drain(deadline=...)`` stops between deliveries
  once the clock passes the deadline, so one turn of a UI timer cannot be held
  by fifty queued completions. It always delivers at least one event per call,
  so a budget can slow delivery but can never stall it.
"""
from __future__ import annotations

import itertools
import queue
import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

PROGRESS = "progress"
DONE = "done"
ERROR = "error"
END = "end"
LOG = "log"

_ids = itertools.count(1)


class Cancelled(Exception):
    """Raised inside a task that polled ``raise_if_cancelled`` after cancel."""


def say(surface: Any, stage: str, fraction: float | None = None) -> None:
    """Report a stage if there is anything to report to.

    Part 2's tasks take an optional ``surface`` so one function serves a
    worker (``Worker.submit`` passes its ``Surface``), a test, and a
    command line (``None``): the stage names are the backend's own words
    either way, and a task must not need a thread to be callable.
    """
    if surface is not None:
        surface.report(stage, fraction)


@dataclass
class Event:
    """One thing a worker said. ``task`` is None for a posted (``LOG``) event."""

    kind: str
    task: Task | None = None
    stage: str = ""
    fraction: float | None = None
    result: Any = None
    error: BaseException | None = None
    traceback: str = ""
    payload: Any = None
    when: float = field(default_factory=time.perf_counter)
    #: Set by :meth:`Worker.drain` when :attr:`Worker.accepts` refused this
    #: task's DONE/ERROR. The task's own callbacks were skipped; the event is
    #: still delivered so the owner can close its books on the task.
    stale: bool = False


class Surface:
    """What a backend task reports through. Every call is a queued event."""

    def __init__(self, task: Task, events: queue.SimpleQueue) -> None:
        self.task = task
        self._events = events
        self.last_stage = ""

    def report(self, stage: str, fraction: float | None = None,
               total: int | None = None) -> None:
        """``longtask`` calls ``report(stage, fraction)``; ``core.progress``
        calls ``fn(text, frac)``. A ``(done, total)`` pair is folded here so a
        raw reporter can be passed as well."""
        if total:
            try:
                fraction = float(fraction or 0) / float(total)
            except (TypeError, ZeroDivisionError):
                fraction = None
        self.last_stage = stage
        self.task.stage = stage
        self._events.put(Event(PROGRESS, self.task, stage, fraction))

    __call__ = report

    def _end_report(self) -> None:
        """``longtask.Task.finish`` clears the busy state through this."""
        self._events.put(Event(END, self.task))

    end_report = _end_report

    @property
    def cancelled(self) -> bool:
        return self.task.cancelled

    def raise_if_cancelled(self) -> None:
        if self.task.cancelled:
            raise Cancelled(self.task.name)


@dataclass
class Task:
    """A handle the caller keeps. State is written by the worker, read by
    the UI after ``drain``; the callbacks run on the draining thread."""

    id: int
    name: str
    key: str | None
    fn: Callable[..., Any]
    args: tuple
    kwargs: dict
    on_done: Callable[[Any], None] | None = None
    on_error: Callable[[BaseException], None] | None = None
    on_progress: Callable[[str, float | None], None] | None = None
    cancellable: bool = False
    #: Which epoch of the caller's world asked for this. ``0`` means
    #: *unstamped*: :attr:`Worker.accepts` must never refuse one, so every
    #: existing caller (source health, display names, install, build) keeps its
    #: answer no matter what the session did meanwhile. ``adapter.Session``
    #: counts from 1 for exactly that reason.
    generation: int = 0
    state: str = "queued"            # queued | running | done | error | cancelled
    stage: str = ""
    result: Any = None
    error: BaseException | None = None
    started: float | None = None
    finished: float | None = None
    _cancel: bool = False

    def cancel(self) -> bool:
        """Ask the task to stop. Refused (False) unless it opted in."""
        if not self.cancellable:
            return False
        self._cancel = True
        return True

    @property
    def cancelled(self) -> bool:
        return self._cancel

    @property
    def elapsed(self) -> float:
        if self.started is None:
            return 0.0
        return (self.finished or time.perf_counter()) - self.started

    @property
    def running(self) -> bool:
        return self.state == "running"


class _Lane:
    """One FIFO queue served by ``threads`` daemon threads."""

    def __init__(self, name: str, threads: int, run: Callable[[Task], None]) -> None:
        self.name = name
        self.queue: queue.SimpleQueue = queue.SimpleQueue()
        self._run = run
        self._threads = [threading.Thread(target=self._loop,
                                          name="explorer-next-%s-%d" % (name, i),
                                          daemon=True)
                         for i in range(max(1, threads))]
        for t in self._threads:
            t.start()

    def _loop(self) -> None:
        while True:
            task = self.queue.get()
            if task is None:
                return
            self._run(task)
            # A lane waits here for its next task, and would hold the last
            # one with its answer until then: every track once looked at,
            # a third of a gigabyte each (2026-12-23).
            del task

    def stop(self) -> None:
        for _ in self._threads:
            self.queue.put(None)


class Worker:
    """Submit work, drain events. One instance per application.

    ``threads`` is the size of the general pool (work with no key). A keyed
    lane is created on first use and has exactly one thread, which is what
    serializes per-source work.
    """

    def __init__(self, threads: int = 2) -> None:
        self._events: queue.SimpleQueue = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._lanes: dict[str | None, _Lane] = {}
        self._general_threads = threads
        self._tasks: dict[int, Task] = {}
        self._closed = False
        #: Asked once per DONE/ERROR, on the draining thread, before the
        #: task's own callbacks. ``None`` means *accept everything*, which is
        #: what a worker with no session over it does.
        self.accepts: Callable[[Task], bool] | None = None
        #: How many DONE/ERROR events ``accepts`` refused. A counter and not a
        #: log: a drop that is invisible is indistinguishable from a task that
        #: never finished, and a test needs a number that could have been zero.
        self.dropped = 0

    # -- submitting ---------------------------------------------------------
    def submit(self, fn: Callable[..., Any], *args: Any, name: str = "",
               key: str | None = None,
               on_done: Callable[[Any], None] | None = None,
               on_error: Callable[[BaseException], None] | None = None,
               on_progress: Callable[[str, float | None], None] | None = None,
               cancellable: bool = False, generation: int = 0,
               **kwargs: Any) -> Task:
        """Run ``fn(surface, *args, **kwargs)`` on a worker thread.

        The surface is the first positional argument so a task can hand
        ``surface.report`` to any backend reporter parameter and ``surface``
        itself to ``core.longtask.Task``.

        ``generation`` stamps the caller's epoch on the task; ``0``, the
        default, means the answer is always wanted. See :attr:`Worker.accepts`.
        """
        if self._closed:
            raise RuntimeError("worker is shut down")
        task = Task(next(_ids), name or getattr(fn, "__name__", "task"), key,
                    fn, args, kwargs, on_done, on_error, on_progress,
                    cancellable, generation=int(generation))
        with self._lock:
            self._tasks[task.id] = task
            lane = self._lanes.get(key)
            if lane is None:
                lane = _Lane(key or "general",
                             1 if key is not None else self._general_threads,
                             self._run)
                self._lanes[key] = lane
        lane.queue.put(task)
        return task

    def post(self, kind: str, payload: Any = None) -> None:
        """Push an event from any thread (a devlog subscriber marshals here)."""
        self._events.put(Event(kind, None, payload=payload))

    # -- running (worker thread) ---------------------------------------------
    def _run(self, task: Task) -> None:
        task.state = "running"
        task.started = time.perf_counter()
        surface = Surface(task, self._events)
        try:
            if task.cancelled:
                raise Cancelled(task.name)
            result = task.fn(surface, *task.args, **task.kwargs)
        except Cancelled:
            task.state = "cancelled"
            task.finished = time.perf_counter()
            self._events.put(Event(ERROR, task, error=Cancelled(task.name)))
        except BaseException as exc:                             # noqa: BLE001
            task.state = "error"
            task.error = exc
            task.finished = time.perf_counter()
            self._events.put(Event(ERROR, task, error=exc,
                                   traceback=traceback.format_exc()))
        else:
            task.state = "done"
            task.result = result
            task.finished = time.perf_counter()
            self._events.put(Event(DONE, task, result=result))
        finally:
            with self._lock:
                self._tasks.pop(task.id, None)

    # -- draining (UI thread) -------------------------------------------------
    def drain(self, callback: Callable[[Event], None] | None = None,
              limit: int | None = None,
              deadline: float | None = None) -> int:
        """Deliver queued events, in order, on the calling thread.

        Each event first reaches the task's own callback (``on_progress``,
        ``on_done``, ``on_error``) and then ``callback`` when one is given.
        Returns how many events were delivered. A callback that raises is
        reported through ``callback`` as an ``ERROR`` event rather than
        breaking the loop — a broken status line must not lose the work.

        **The validity guard lives here**, because this is where the task's own
        callbacks dispatch: ``on_done`` runs three lines before ``callback``
        does, so a filter written in the owner's callback would run after the
        work had already been published. A refused DONE/ERROR skips
        ``on_done``/``on_error``, increments :attr:`dropped`, and is still
        passed to ``callback`` with ``Event.stale`` set, so the owner can pop
        it out of whatever it calls *running*.

        ``deadline`` is an absolute ``time.perf_counter()`` value, checked
        **between** deliveries: one event is always delivered, so a budget can
        only slow the queue down, never stop it. ``limit`` is the older
        count-based bound and still works; a count alone cannot bound wall
        time, because a single ``on_done`` may be arbitrarily long.
        """
        delivered = 0
        accepts = self.accepts
        while limit is None or delivered < limit:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            delivered += 1
            task = event.task
            try:
                if task is not None:
                    if event.kind == PROGRESS and task.on_progress:
                        task.on_progress(event.stage, event.fraction)
                    elif event.kind in (DONE, ERROR):
                        if accepts is not None and not accepts(task):
                            event.stale = True
                            self.dropped += 1
                        elif event.kind == DONE and task.on_done:
                            task.on_done(event.result)
                        elif event.kind == ERROR and task.on_error:
                            task.on_error(event.error)
                if callback is not None:
                    callback(event)
            except Exception as exc:                             # noqa: BLE001
                if callback is not None:
                    try:
                        callback(Event(ERROR, task, error=exc,
                                       traceback=traceback.format_exc()))
                    except Exception:                            # noqa: BLE001
                        pass
            if deadline is not None and time.perf_counter() >= deadline:
                break
        return delivered

    def wait(self, task: Task, timeout: float = 60.0,
             callback: Callable[[Event], None] | None = None,
             poll: float = 0.01) -> Task:
        """Block until ``task`` finished, draining as we go. For tests and
        CLI use — a UI loop drains on its own timer instead.

        A task says that it is over just before it hands in its answer, so
        the wait goes on until ``_run`` has let go of it: a wait that ended
        between the two returned without the answer (2026-12-24)."""
        deadline = time.perf_counter() + timeout
        while task.state in ("queued", "running") or self._holds(task):
            self.drain(callback)
            if time.perf_counter() > deadline:
                raise TimeoutError("%s did not finish in %.1f s"
                                   % (task.name, timeout))
            time.sleep(poll)
        self.drain(callback)
        return task

    def _holds(self, task: Task) -> bool:
        with self._lock:
            return task.id in self._tasks

    def pending(self) -> int:
        with self._lock:
            return len(self._tasks)

    def undrained(self) -> int:
        """How many events are queued and not yet delivered.

        ``pending()`` cannot answer this: ``_run`` puts the DONE event on the
        queue and *then* pops the task out of ``_tasks``, so a finished task
        whose answer nobody has delivered yet counts as neither pending nor
        delivered. Anything that calls itself *idle* has to add this term, or
        it will say nothing is happening while a completion sits in the queue.
        ``SimpleQueue.qsize`` is exact enough for a single reader, which is
        what the drain contract already requires.
        """
        return self._events.qsize()

    def shutdown(self) -> None:
        self._closed = True
        with self._lock:
            lanes = list(self._lanes.values())
        for lane in lanes:
            lane.stop()
