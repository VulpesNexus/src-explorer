r"""
srcsdk.core.console — a tool may not crash because of the code page it prints
into.

The failure this closes
-----------------------
This machine's console code page is **cp932**. Every report this project writes
uses `·`, `—` and `→` freely, and a Python process whose `stdout` is a cp932
console raises `UnicodeEncodeError` on the first one — *after* the work has
been done and *after* the result exists. The user sees a traceback from a tool
that worked perfectly and merely could not print its answer.

It is invisible on a developer machine set to UTF-8, which is why it reached
a product tool at all, and it is the exact class of failure the diagnostics
contract exists to prevent: **the tool is correct, the report is correct, and
what the user gets is a stack trace.**

What `configure()` does
-----------------------
Reconfigures `sys.stdout` and `sys.stderr` to UTF-8 where the interpreter
supports it (3.7+), and otherwise wraps them. **`errors="backslashreplace"`
rather than `"replace"`**: a mangled character should still say what it was,
so a user quoting the line back is quoting something recoverable rather than
a row of question marks.

It is **idempotent**, it never raises, and it leaves a stream alone when that
stream already encodes UTF-8 — so a developer machine, a pipe under
`PYTHONIOENCODING=utf-8`, and a test capturing output all see no change at
all.

Where it is called
------------------
`srcsdk/tools/__init__.py`, which is the CLI layer's own entry: every
`python -m srcsdk.tools.<anything>` imports it before the tool's `main()`
runs, so no tool has to remember. A library caller that imports `srcsdk.core`
or a codec is untouched, because a library must not reconfigure its host's
streams.

Stdlib-only.
"""
import sys

#: Set once `configure()` has run, so importing forty tools costs one call.
_DONE = False

#: What the last call actually did, for the support bundle and for a test that
#: wants to assert the no-op case.
LAST = {}


def encoding_of(stream):
    return (getattr(stream, "encoding", "") or "").lower().replace("-", "")


def is_utf8(stream):
    return encoding_of(stream) in ("utf8", "utf8sig")


def configure(force=False):
    """Make stdout/stderr able to carry the characters our reports use.

    Returns a dict describing what changed, which is `{}` when nothing did.
    """
    global _DONE
    if _DONE and not force:
        return LAST
    changed = {}
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        before = encoding_of(stream)
        if is_utf8(stream):
            continue
        try:
            stream.reconfigure(encoding="utf-8",
                               errors="backslashreplace")
            changed[name] = {"from": before, "to": "utf-8"}
            continue
        except Exception:                                   # noqa: BLE001
            pass
        try:
            import io
            buffer = getattr(stream, "buffer", None)
            if buffer is None:
                continue
            wrapped = io.TextIOWrapper(buffer, encoding="utf-8",
                                       errors="backslashreplace",
                                       line_buffering=True)
            setattr(sys, name, wrapped)
            changed[name] = {"from": before, "to": "utf-8", "wrapped": True}
        except Exception:                                   # noqa: BLE001
            # **Declining is the right answer here.** A stream we cannot
            # reconfigure is one we must not replace: breaking output is worse
            # than mangling one character, and the caller's work is already
            # done either way.
            continue
    _DONE = True
    LAST.clear()
    LAST.update(changed)
    return changed


def describe():
    """`{stream: encoding}` — an environment fact for a support bundle."""
    out = {}
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        out[name] = encoding_of(stream) if stream is not None else "none"
    try:
        import locale
        out["preferred"] = locale.getpreferredencoding(False)
    except Exception:                                       # noqa: BLE001
        out["preferred"] = "unknown"
    return out


def safe(text):
    """`text`, guaranteed printable on whatever stdout turned out to be.

    A last resort for a caller that cannot rely on `configure()` having
    worked — it degrades the characters rather than the message.
    """
    enc = encoding_of(sys.stdout) or "ascii"
    try:
        return str(text).encode(enc, "backslashreplace").decode(enc, "replace")
    except Exception:                                       # noqa: BLE001
        return str(text)
