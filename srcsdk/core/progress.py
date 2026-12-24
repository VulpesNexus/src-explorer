"""
srcsdk.core.progress — saying what is happening, while it happens.

Measured, from the user's side, on Burnout Revenge's 108 MB prototype:

    OpenExecutable            876 ms
    Workbench.index           617 ms
    Workbench.index (Aug 5)   378 ms

None of that is *wrong*, and all of it is long enough that a window which says
nothing looks broken. A responsive interface is preferable to a silent one, so
the SDK's long operations take a reporter and call it.

The design, and the two constraints that shaped it
--------------------------------------------------
**No threads.** Tcl is not thread-safe and this project has already been bitten
once by touching it off the main thread (`tk-ctypes-wndproc`). So a reporter is
called *synchronously* from inside the work, and it is the GUI's job to repaint
when it is called. That is the whole protocol:

    def report(stage, done=None, total=None): ...

`stage` is a sentence a user can read. `done`/`total` are optional and only ever
advisory — an operation that cannot count its work still says what it is doing,
which is the part that matters.

**Absent by default.** `NULL` is a reporter that does nothing, so every call site
can report unconditionally without a `if reporter is not None` at each one. A
library that is silent when nobody is listening costs nothing.

Nesting
-------
`Progress.sub(weight, stage)` returns a reporter for a phase of a larger job, so
`Workbench.index()` can report per-source progress without knowing it is one step
of opening a file. Fractions compose; stage text is prefixed.

Stdlib-only. No I/O, no timers, no threads.
"""


class Progress(object):
    """A reporter. Call it; it reports. Never raises at the caller.

    A callback that throws must not break the operation being reported on --
    losing a status line is a cosmetic failure and losing the work is not.
    """

    __slots__ = ("_fn", "_base", "_span", "_prefix", "last_stage", "calls")

    def __init__(self, fn=None, base=0.0, span=1.0, prefix=""):
        self._fn = fn
        self._base = base
        self._span = span
        self._prefix = prefix
        self.last_stage = ""
        self.calls = 0

    def __call__(self, stage, done=None, total=None):
        self.calls += 1
        text = (self._prefix + stage) if self._prefix else stage
        self.last_stage = text
        if self._fn is None:
            return
        frac = None
        if done is not None and total:
            try:
                frac = self._base + self._span * (float(done) / float(total))
            except (TypeError, ZeroDivisionError):
                frac = None
        try:
            self._fn(text, frac)
        except Exception:                                    # noqa: BLE001
            # A broken status callback is not a reason to abandon the work.
            pass

    def sub(self, base, span, prefix=""):
        """A reporter for a phase occupying [base, base+span) of this one."""
        return Progress(self._fn, self._base + self._span * base,
                        self._span * span,
                        (self._prefix + prefix) if prefix else self._prefix)

    @property
    def listening(self):
        """Whether anyone is actually receiving reports.

        For the rare call site where *producing* the message is itself expensive.
        Most are not, and most should not ask.
        """
        return self._fn is not None


#: The do-nothing reporter. Shared, because it holds no state worth having.
NULL = Progress()


def of(reporter):
    """Coerce None, a callable, or a `Progress` into a `Progress`."""
    if reporter is None:
        return NULL
    if isinstance(reporter, Progress):
        return reporter
    return Progress(reporter)


class Collector(object):
    """A reporter that records what it was told. For tests, and for the log.

    Progress reporting is easy to add and easy to get silently wrong — a stage
    that never fires, or fires once at the end, is worse than none because it
    looks like it works. This makes the sequence assertable.
    """

    def __init__(self):
        self.stages = []
        self.fractions = []

    def __call__(self, stage, fraction=None):
        self.stages.append(stage)
        self.fractions.append(fraction)

    def progress(self):
        return Progress(self)

    def monotonic(self):
        """Whether the fractions that were reported never went backward."""
        seen = [f for f in self.fractions if f is not None]
        return all(b >= a for a, b in zip(seen, seen[1:]))
