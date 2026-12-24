"""EXPLORE surface. Who was holding the GUI thread — sampled, opt-in, and off
by default.

A timing says *how long*; only a stack says *what*. When a window stops
answering, the one fact that shortens the investigation is what the UI thread
was executing while it did not run the event loop, and that is not recoverable
afterwards: by the time a person notices and reaches for a bug report, the
frame is gone. So this module samples it while it happens.

**How.** The GUI thread pats a heartbeat on a short ``QTimer``. A daemon
thread watches that stamp and, when it is older than ``THRESHOLD_MS``, reads
``sys._current_frames()[<the GUI thread>]`` and keeps the stack. A blocked GUI
thread cannot pat the heartbeat, which is exactly why the sampler must live on
a thread of its own — and why it never touches a Qt object, only a float and
its own list.

**Why it is off unless asked.** Three reasons, in the order they bind:

* a sampler that runs always is a cost every user pays for a report almost
  none of them will send;
* a stack is program text from this machine, and the diagnostic bundle's rule
  is *no path the user did not type* -- so the rows are trimmed to the last
  two path components here and redacted again by ``core.support`` on the way
  into the archive;
* an instrument nobody armed cannot be mistaken for a measurement. When the
  sampler was off the bundle says so in ``empty_because`` rather than
  carrying an empty member a reader would read as *nothing stalled*.

**Deliberately not** a ``QApplication.notify`` override: that would sit on the
path of every event the window handles -- a permanent cost on the very thread
whose responsiveness is the subject -- and would name the event being
dispatched rather than the code that is slow.

**What a sample may claim**: that the GUI thread was inside that code at that
instant. Sampling at ``SAMPLE_MS`` cannot see anything shorter than its own
interval, and a stack is one instant of an episode, not its profile.
"""
from __future__ import annotations

import os
import sys
import threading
import time

#: Set this to anything non-empty to arm the sampler. Named for the product
#: rather than the module so anyone reading a process's environment can see
#: whose instrument it is.
ENV_VAR = "SRC_EXPLORER_STALLPROBE"

#: How late the heartbeat must be before a stack is worth keeping. 50 ms is
#: half of Nielsen's 0.1 s: below it a person does not perceive a pause, so a
#: sample would describe work nobody felt.
THRESHOLD_MS = 50.0

#: How often the watcher looks. It must be well under the threshold or a
#: stall could start and end between two looks.
SAMPLE_MS = 10.0

#: How often the GUI thread pats the heartbeat. Under the threshold for the
#: same reason, and cheap: a stamp and an integer.
#:
#: **Deliberately shorter than ``SAMPLE_MS``.** The heartbeat has to recover
#: faster than the watcher looks, or a sample taken just after a stall ended
#: reads a stamp that is still stale and describes a thread that is already
#: back in the event loop. It does not remove that race — :meth:`_watch`
#: does that by keeping the first stack of an episode — but it narrows it.
BEAT_MS = 5

#: The list is bounded because this is a diagnostic, not a profiler, and
#: because the rows travel inside a bundle with a 1 MB target. Oldest rows are
#: dropped: a stall while the window is being closed matters less than the
#: first one, which is usually the one a person is reporting.
LIMIT = 64

#: Frames kept per sample, innermost last. The deep end is the answer; the
#: outer end is the same event-loop preamble every time.
FRAMES = 14


def _where(frame) -> list[str]:
    """The stack as short strings, without a path from anyone's desktop."""
    import traceback                                            # noqa: PLC0415
    out = []
    for f in traceback.extract_stack(frame)[-FRAMES:]:
        parts = f.filename.replace("\\", "/").rsplit("/", 2)
        out.append("%s:%d in %s" % ("/".join(parts[-2:]), f.lineno, f.name))
    return out


class StallProbe:
    """One sampler. Armed by :func:`arm`; ordinarily there is exactly one."""

    def __init__(self, threshold_ms: float = THRESHOLD_MS,
                 sample_ms: float = SAMPLE_MS, limit: int = LIMIT) -> None:
        self.threshold_ms = float(threshold_ms)
        self.sample_ms = float(sample_ms)
        self.limit = int(limit)
        self.gui_thread = threading.get_ident()
        self.worst_ms = 0.0
        self._beat = time.perf_counter()
        self._rows: list[dict] = []
        self._episode = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- the GUI thread's half -------------------------------------------------
    def beat(self) -> None:
        """Called on the GUI thread. The only thing it does is say *alive*."""
        self._beat = time.perf_counter()

    # -- the watcher's half ----------------------------------------------------
    def start(self) -> "StallProbe":
        self.gui_thread = threading.get_ident()
        self._beat = time.perf_counter()
        self._thread = threading.Thread(target=self._watch, name="stallprobe",
                                        daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _watch(self) -> None:
        while not self._stop.wait(self.sample_ms / 1000.0):
            beat = self._beat
            late = (time.perf_counter() - beat) * 1000.0
            if late < self.threshold_ms:
                continue
            frame = sys._current_frames().get(self.gui_thread)
            if frame is None:
                continue
            if late > self.worst_ms:
                self.worst_ms = late
            if self._rows and self._episode == beat:
                # Still the same stall: one row for it, so a five-second
                # block is one finding rather than five hundred. **The stack
                # is the first one and is never overwritten** — a correction,
                # not an economy. Keeping the newest stack was the first
                # draft, and a red control caught it: a planted 150 ms sleep
                # was sampled correctly at 150.6 ms and then resampled once
                # more, in the window between the block returning and the
                # heartbeat catching up, so the surviving row named
                # ``QEventLoop.exec`` — the loop the thread had gone back to.
                # A stack taken at the threshold is provably inside the
                # stall; one taken at its tail is ambiguous, and naming the
                # wrong frame is worse than naming none.
                row = self._rows[-1]
                row["blocked_ms"] = round(late, 1)
                row["samples"] += 1
                continue
            self._episode = beat
            self._rows.append({
                "blocked_ms": round(late, 1), "samples": 1,
                "when_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "threshold_ms": self.threshold_ms,
                "stack": _where(frame)})
            del self._rows[:-self.limit]

    def samples(self) -> tuple[dict, ...]:
        return tuple(self._rows)


_PROBE: StallProbe | None = None
_TIMER = None


def arm(parent=None) -> StallProbe | None:
    """Start the sampler if the environment asked for it; otherwise nothing.

    ``parent`` owns the heartbeat timer, so the timer dies with the window
    rather than outliving it. Returns the probe, or ``None`` when unarmed --
    and ``None`` is the state :func:`samples` reports as *the sampler was
    off*, which is a different fact from *nothing stalled*.
    """
    global _PROBE, _TIMER
    if not os.environ.get(ENV_VAR) or _PROBE is not None:
        return _PROBE
    from PySide6.QtCore import QTimer                           # noqa: PLC0415
    probe = StallProbe().start()
    _TIMER = QTimer(parent)
    _TIMER.setInterval(BEAT_MS)
    _TIMER.timeout.connect(probe.beat)
    _TIMER.start()
    _PROBE = probe
    return probe


def current() -> StallProbe | None:
    return _PROBE


def samples() -> tuple[dict, ...] | None:
    """The rows for the bundle, or ``None`` when the sampler was never armed."""
    return None if _PROBE is None else _PROBE.samples()


def disarm() -> None:
    """Stop and forget the sampler. For tests, and for a clean shutdown."""
    global _PROBE, _TIMER
    if _TIMER is not None:
        _TIMER.stop()
        _TIMER = None
    if _PROBE is not None:
        _PROBE.stop()
        _PROBE = None
