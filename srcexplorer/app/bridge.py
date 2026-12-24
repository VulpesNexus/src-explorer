"""EXPLORE surface. Worker → Qt: the one place a background answer becomes a UI
event.

The adapter's ``Worker`` is deliberately framework-free: every backend call is
synchronous, so the adapter runs it on a thread and pushes what it says onto a
``queue.SimpleQueue``; whoever owns the event loop drains that queue **on its
own thread** (ADAPTER_NOTES 4.5). This module is the Qt end of that contract:

* a 30 ms ``QTimer`` on the UI thread calls ``Worker.drain``;
* every task callback therefore runs on the UI thread, which is what makes it
  legal for a document to touch a widget from ``on_done``;
* nothing else in the shell may call ``drain``, start a thread, or touch a Qt
  object from one. That is the whole threading contract.
* a second ``QTimer``, one second, re-emits the last progress event while a
  task is running, so the status row's clock moves through work that reports
  one stage and then blocks. It lives on this (UI) thread like the first one.

The status bar is wired here rather than in the shell so that *what is
running* has one owner (UXRN D10): the bridge knows the stage, the elapsed
time, the last reported fraction, and whether the task opted into
cancellation; the shell only draws it.
"""
from __future__ import annotations

import time
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal

#: How often the UI thread drains the adapter's queue. 30 ms is the map's
#: number: fast enough that a stage change reads as immediate (well inside
#: Nielsen's 0.1 s), cheap enough to leave running while nothing is happening.
DRAIN_MS = 30

#: How often the row repaints itself while a task is running and saying
#: nothing. One second is the slowest tick that still reads as *alive*: a
#: BPatcher write of a multi-gigabyte image reports one stage and then blocks
#: inside ``subprocess.run`` for minutes, and the status row's clock is the
#: only thing that can move during it.
HEARTBEAT_MS = 1000

#: How long one drain turn may spend delivering completions before it gives
#: the event loop its thread back and re-arms itself at 0 ms.
#:
#: **Why four.** A drain turn runs task callbacks, and a callback paints: the
#: budget is the longest a person's keystroke or scroll may be made to wait
#: behind somebody else's finished work. Four milliseconds is a quarter of a
#: 60 Hz frame, so a turn that spends it whole still leaves three quarters of
#: the frame for the paint it delayed, and it is far enough inside Nielsen's
#: 0.1 s that no number of consecutive full turns reads as a pause.
#:
#: It is a **budget, not a limit**: ``Worker.drain`` always delivers at least
#: one event per call, so a single callback slower than this cannot stall the
#: queue -- it just gets a turn to itself. What this bounds is the *batch*: 50
#: queued completions can no longer be delivered inside one 30 ms tick.
DRAIN_BUDGET_MS = 4.0


class Bridge(QObject):
    """Drains the adapter's worker into Qt signals.

    Signals carry the adapter's own ``Task`` so a caller can compare identity
    and read ``stage``, ``elapsed``, and ``cancellable`` without a second
    bookkeeping structure.
    """

    #: A task started or reported a new stage: (task, stage, fraction|-1).
    taskProgress = Signal(object, str, float)
    # ``taskFinished`` was declared here and emitted on both the error and
    # the done branch below, with no listener anywhere under
    # ``srcexplorer/app`` (register RC-B13's shape, ``test_viewmodel_census``).
    # A caller that wants *this* task's result passes ``on_done`` to
    # :meth:`run`; a caller that wants *all work is finished* connects
    # ``idleReached``, which the shell does.
    #: A task raised: (task, exception).
    taskFailed = Signal(object, object)
    #: A task that makes files for a person ended, and whether it did.
    written = Signal(bool)
    #: Nothing is running any more.
    idleReached = Signal()
    #: The developer log said something (marshaled by ``Worker.post``).
    logged = Signal(object)

    def __init__(self, worker, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._worker = worker
        self._running: dict[int, Any] = {}
        self._writing: dict[int, Any] = {}
        #: The last fraction each running task reported, by task id. Written
        #: on every progress event, popped when the task ends. The heartbeat
        #: reads it so a re-emit cannot knock a determinate bar back to
        #: indeterminate once a second.
        self._fraction: dict[int, float] = {}
        #: The longest single drain turn this bridge has served, in
        #: milliseconds. Measured, never asserted to be small by construction:
        #: it is the reading a test compares against ``DRAIN_BUDGET_MS`` plus
        #: the one callback the budget could not subdivide.
        self._worst_batch_ms = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(DRAIN_MS)
        self._timer.timeout.connect(self.drain)
        self._timer.start()
        self._beat = QTimer(self)
        self._beat.setInterval(HEARTBEAT_MS)
        self._beat.timeout.connect(self._heartbeat)
        self._beat.start()

    # -- submitting ---------------------------------------------------------
    def run(self, fn: Callable[..., Any], *args: Any, name: str = "",
            key: str | None = None,
            on_done: Callable[[Any], None] | None = None,
            on_error: Callable[[BaseException], None] | None = None,
            on_progress: Callable[[str, float | None], None] | None = None,
            cancellable: bool = False, generation: int = 0,
            writes: bool = False, **kwargs: Any):
        """Run ``fn(surface, *args)`` on the adapter's worker.

        ``key`` names the lane: work on one game source is serialized because
        the backend's caches are keyed by path and two threads walking one
        image at once is two answers to one question (ADAPTER_NOTES 4.5).
        Callbacks arrive on the UI thread.

        ``writes``: the task makes files for a person, so the window asks
        before it closes on it (:attr:`writing`).

        ``generation`` is the caller's epoch, forwarded to ``Worker.submit``
        and consulted by ``Session._accepts`` before this task's callbacks
        run. It is **passed, not taken**: the default 0 means *unstamped*, and
        every task that reaches the worker through this door today -- source
        health, display names, the install, the mod build -- answers a
        question about a file or a game rather than about what the window is
        looking at. Stamping those with the session's epoch would make a
        health verdict disappear from a tree row because somebody opened a
        disc while it was being checked (revalidation D-1, risk note 3). A
        caller whose answer really is about the present passes one; the
        session's own open and enrich do exactly that, by submitting through
        ``Worker`` directly.
        """
        task = self._worker.submit(
            fn, *args, name=name or getattr(fn, "__name__", "task"), key=key,
            on_done=on_done, on_error=on_error, on_progress=on_progress,
            cancellable=cancellable, generation=generation, **kwargs)
        self._running[task.id] = task
        if writes:
            self._writing[task.id] = task
        self.taskProgress.emit(task, task.stage or name, -1.0)
        return task

    @property
    def writing(self) -> list:
        """The tasks that still make files for a person."""
        return list(self._writing.values())

    # -- draining (UI thread) ------------------------------------------------
    def drain(self) -> int:
        """Deliver what the worker queued, for up to ``DRAIN_BUDGET_MS``.

        Called by the 30 ms timer; a test may call it directly to step the
        shell without an event loop, and the budget is why it may have to call
        it more than once -- which is the honest shape, because that is what
        the timer does too.

        **Re-armed at 0 ms rather than left to the next tick.** A turn that
        hit the budget with events still queued has more to deliver *now*; the
        repeating timer would make the person wait another 30 ms for it, and
        50 completions would then take a second and a half to land. The
        single-shot gives the event loop its turn (a paint, a keystroke) and
        comes straight back.

        The clock starts here, at entry, and ``Worker.drain`` checks it
        between deliveries: the loop is in the worker, so that is the only
        place a deadline can be honored.
        """
        start = time.perf_counter()
        delivered = self._worker.drain(
            self._on_event, deadline=start + DRAIN_BUDGET_MS / 1000.0)
        batch = (time.perf_counter() - start) * 1000.0
        if batch > self._worst_batch_ms:
            self._worst_batch_ms = batch
        if delivered and self._worker.undrained():
            QTimer.singleShot(0, self.drain)
        return delivered

    @property
    def worst_batch_ms(self) -> float:
        """The longest drain turn served so far, in milliseconds. A
        measurement of this run, not a promise about the next one."""
        return self._worst_batch_ms

    def _on_event(self, event) -> None:
        task = event.task
        if task is None:
            if event.kind == "log":
                self.logged.emit(event.payload)
            return
        if event.kind == "progress":
            self._running[task.id] = task
            fraction = -1.0 if event.fraction is None else float(event.fraction)
            self._fraction[task.id] = fraction
            self.taskProgress.emit(task, event.stage, fraction)
        elif event.kind in ("error", "done"):
            # **A refused result is still an ended task.** ``Worker.drain``
            # skipped the task's own callbacks because ``Session._accepts``
            # said the answer is about a world that is gone; what it cannot
            # skip is this bookkeeping. ``_running`` is what ``busy`` reads
            # and what the status row draws, so a dropped DONE that left its
            # task in here would leave a dead task on screen and hang every
            # harness that polls ``wait_until_idle`` (revalidation D-1, risk
            # note 2). The only thing the drop removes is the *signal*: a
            # stale failure must not raise a banner about a file the person
            # already closed.
            self._running.pop(task.id, None)
            self._fraction.pop(task.id, None)
            if self._writing.pop(task.id, None) is not None:
                self.written.emit(event.kind == "done")
            if event.kind == "error" and not getattr(event, "stale", False):
                self.taskFailed.emit(task, event.error)
        if not self.busy:
            self.idleReached.emit()

    def _heartbeat(self) -> None:
        """Re-say the last thing that was said, once a second, while busy.

        **Why this is not a fake fraction.** It emits the fraction the backend
        last reported for *this* task, or ``-1.0`` when it never reported one;
        it never invents, interpolates, or advances a number. The only value
        that changes between two heartbeats is ``Task.elapsed``, which is a
        live wall-clock read on the task itself — the clock is a measurement,
        the bar is not. A task that reports one stage and then blocks for two
        minutes inside a subprocess therefore keeps a moving clock and a
        sweeping indeterminate bar, and still claims nothing about how far
        along it is (``srcsdk/core/longtask.py``; ``Public/alpha/REPORT_A_BUG.md``
        promises exactly this and nothing more).

        A no-op when nothing is running: ``idleReached`` fires from inside
        ``_on_event``, so a task that finished between two ticks has already
        emptied the row, and a heartbeat that repainted it would put a dead
        task back on screen.
        """
        if not self.busy:
            return
        task = self.current()
        if task is None:
            return
        self.taskProgress.emit(task, task.stage or task.name,
                               self._fraction.get(task.id, -1.0))

    # -- state ---------------------------------------------------------------
    @property
    def busy(self) -> bool:
        """Whether anything is queued, running, **or waiting to be told**.

        The third term is the one a budgeted drain makes necessary and it is
        not a refinement: ``Worker._run`` puts the DONE event on the queue and
        then pops the task out of ``_tasks``, so ``pending()`` reaches 0 while
        the answer is still undelivered, and five product call sites submit
        straight to the worker rather than through :meth:`run`, so they never
        enter ``_running`` at all (``adapter/session.py`` open, enrich, health,
        names; ``tasks_install``; ``tasks_project``). Before the budget, the
        single unbounded drain inside :meth:`idle` hid that: it delivered
        everything, so *undelivered* never outlived the question. A partial
        turn ends with completions queued, and without this term ``idle()``,
        ``wait_until_idle`` and the ``--script`` capture harness would settle
        one drain early and read a window that had not finished changing.
        """
        return (bool(self._running) or self._worker.pending() > 0
                or self._worker.undrained() > 0)

    def idle(self) -> bool:
        """True when nothing is queued, running, or waiting to be delivered.
        The capture harness's ``wait`` polls this."""
        self.drain()
        return not self.busy

    def current(self):
        """The task whose stage the status bar should show: the newest one."""
        if not self._running:
            return None
        return max(self._running.values(), key=lambda t: t.started or 0.0)

    def wait_until_idle(self, timeout: float = 60.0, poll: float = 0.01
                        ) -> bool:
        """Block the calling thread until the worker is idle, draining as it
        goes. For tests and the ``--script`` harness only — the window drains
        on its timer instead."""
        deadline = time.perf_counter() + timeout
        while True:
            if self.idle():
                return True
            if time.perf_counter() > deadline:
                return False
            time.sleep(poll)

    def stop(self) -> None:
        self._timer.stop()
        self._beat.stop()
