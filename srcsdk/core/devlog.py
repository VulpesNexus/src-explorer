"""
srcsdk.core.devlog — developer-oriented output, kept away from normal users.

The Explorer's standing promise is that nothing shows a user a Python traceback,
and that every failure arrives as a sentence explaining what happened. That
promise has a cost: the detail a *developer* needs — which codec claimed a
file, why identification chose it, what the validator counted, what an exception
actually was before it became a diagnosis — had nowhere to go, so some of it
leaked into UI controls that users read.

This is the place it goes instead. Recording is always on and always cheap: a
ring buffer of the last `CAPACITY` records. Nothing is displayed unless someone
ticks *View → Developer Log*, and because recording never stopped, the log
already contains the history leading up to whatever went wrong. A log you have
to enable *before* reproducing a bug is a log that is never on when it matters.

Deliberately not the `logging` module: this has to be a ring buffer with live
subscribers and zero configuration, must never write to a file a user did not
ask for, and must never emit to stderr and pollute a console.

Stdlib-only, no dependency on any other srcsdk module — everything may log.
"""
import collections
import threading
import time

#: How many records to keep. Enough to cover a session's worth of opens without
#: unbounded growth in a long-running window.
CAPACITY = 4000

# Categories. A closed set, so the panel can offer a filter that is complete.
OPEN = "open"             # a file was opened, and what happened
IDENTIFY = "identify"     # which codec or build claimed something, and why
PARSE = "parse"           # parser decisions and outcomes
VALIDATE = "validate"     # validator verdicts and counts
PREVIEW = "preview"       # what previews a codec offered
CAPABILITY = "capability"  # capability probe results
DIAGNOSIS = "diagnosis"   # a user-facing diagnosis, as raised
EXCEPTION = "exception"   # an exception, before it became a diagnosis
UI = "ui"                 # view transactions: commits, refusals, re-entry
VERSION = "version"       # which build of which product produced this log
STATUS = "status"         # the technical half of a status-bar line
CAPTION = "caption"       # a caption `core.captions` refused, and why
SUPPORT = "support"       # a diagnostic bundle was written
TASK = "task"             # a long operation started, staged and ended

#: **Closed, so the panel's filter can be complete.** Four categories were
#: added on 2026-08-25 and every one of them had a call site before it had an
#: entry here — which is how a filter comes to be missing a row the log is
#: producing. The comment that used to stand here said a test asserted no
#: `devlog.log()` call names a category outside this tuple. **No such test
#: existed**, and by 2026-09-06 three categories were being written that this
#: tuple did not declare: `task` (`core.longtask`), `recent` and `authoring`.
#: `tests/test_devlog_surface.py` now asserts it in both directions, and
#: `TASK` below is the one of the three that earned a row of its own.
#:
#: What an undeclared category costs, in each surface: `tools/devlogpanel.py`
#: builds one checkbox per entry here and shows anything it has no checkbox
#: for (`:92`), so those lines could not be filtered out; the Qt shell asks
#: this tuple for the words its filter may offer and refuses a record it has
#: no word for (`srcexplorer/adapter/tasks_inspect.py:395`), so its own test
#: went red. Neither surface was wrong: the set was.
CATEGORIES = (OPEN, IDENTIFY, PARSE, VALIDATE, PREVIEW, CAPABILITY,
              DIAGNOSIS, EXCEPTION, UI, VERSION, STATUS, CAPTION, SUPPORT,
              TASK)

Record = collections.namedtuple("Record", "when category message detail")

_lock = threading.Lock()
_records = collections.deque(maxlen=CAPACITY)
_subscribers = []


def log(category, message, detail=""):
    """Record one developer-oriented event. Never raises, never blocks on UI."""
    rec = Record(time.time(), category, str(message), str(detail or ""))
    with _lock:
        _records.append(rec)
        subs = list(_subscribers)
    for fn in subs:
        try:
            fn(rec)
        except Exception:                                # noqa: BLE001
            # A broken viewer must never break the thing being observed.
            pass
    return rec


def ui(message, detail=""):
    """Record a view transaction. `log(UI, ...)` with the name callers used.

    **This existed as four call sites and no function.** `explorer_gui` called
    `devlog.ui(...)` from the theme switcher, the dashboard's population
    opener and the relationship navigator; none of them is on a path any test
    exercised, so all three raised `AttributeError` in front of a user and
    nothing went red. Switching the theme from the View menu — the most
    ordinary action in the application — died on it.

    Added rather than rewritten at the call sites, because `exception()` above
    is the same shape and the callers had already chosen the right name. What
    was missing was the definition.
    """
    return log(UI, message, detail)


def exception(exc, doing=""):
    """Record an exception in full, before it becomes a diagnosis.

    This is the *only* place the technical report is allowed to be complete:
    exception class, message and traceback. Everything a user sees is prose
    written for them, so a developer diagnosing a report needs this to hold the
    whole thing rather than a summary of it.

    The arguments are accepted in either order. Half a dozen call sites wrote
    `exception("doing something", exc)`, which silently logged the description
    as the failure — exactly the kind of quiet loss this module exists to
    prevent.
    """
    if isinstance(exc, str) and isinstance(doing, BaseException):
        exc, doing = doing, exc
    if not isinstance(exc, BaseException):
        return log(EXCEPTION, "%s while %s" % (exc, doing or "working"))
    import traceback
    detail = "".join(traceback.format_exception(type(exc), exc,
                                               exc.__traceback__)).rstrip()
    return log(EXCEPTION, "%s while %s: %s"
               % (type(exc).__name__, doing or "working", exc), detail=detail)


def records():
    with _lock:
        return list(_records)


def clear():
    with _lock:
        _records.clear()


def subscribe(fn):
    """Call `fn(record)` for every future record. Returns an unsubscribe."""
    with _lock:
        _subscribers.append(fn)

    def off():
        with _lock:
            if fn in _subscribers:
                _subscribers.remove(fn)
    return off


def format_record(rec):
    t = time.strftime("%H:%M:%S", time.localtime(rec.when))
    line = "%s  %-10s %s" % (t, rec.category, rec.message)
    if rec.detail:
        line += "\n%s%s" % (" " * 21, rec.detail.replace("\n", "\n" + " " * 21))
    return line
