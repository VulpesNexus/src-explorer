"""
srcsdk.core.atomicwrite — the one safe write, and the one refusal before it.

    atomicwrite.write_bytes(target, blob)          bytes, committed or not at all
    atomicwrite.write_text(target, text)           the same, through an encoder
    with atomicwrite.staged(target) as fh: ...     a handle, committed on exit
    atomicwrite.destination_refusal(src, target)   "" or the one sentence
    atomicwrite.refuse_inside(sources, target)     the same, over a whole set
    atomicwrite.read_back(target, expected)        (True, digest) | (False, why)

WHY THIS EXISTS
---------------
MEASURED at HEAD on 2026-09-11, before a line of this module was written:
`grep -rn "def .*atomic" --include=*.py srcsdk srcexplorer` found exactly two
helpers — `core.settings._write_atomically` (JSON only, private, one caller)
and `model.isoemit._write_atomically` (bytes, private, one caller) — while
`os.replace` appeared at **22 non-test sites** across `srcsdk` plus two more in
`retail/authoring.py`. Those 24 writers were each an inline re-spelling of the
same idea with different answers to the same four questions: the temporary's
suffix (`.writing`, `.partial`, `.part`, `.tmp` — four spellings), whether the
temporary is cleaned up (`BaseException`, `Exception`, `finally`, or not at
all), whether the bytes are on the disc before the rename (**three** `os.fsync`
calls in the whole tree: `settings.py:254`, `blender/carauthoring.py:2254`,
`retail/authoring.py:701`), and whether the check runs before or after the
commit (`tools/carrierdelta.py:175` verifies *after* replacing — a name that
promises the right order over code that has the wrong one).

A rule with 24 spellings is 24 rules. This module is the one spelling, taken
from the strongest of them (`settings._write_atomically`, register **RC-P9**,
the only one with all six properties) and widened to bytes, to text, and to
writers that need a handle rather than a finished buffer.

THE CONTRACT, IN ORDER
----------------------
PLAN → **refuse the source as a destination** → write a temporary *beside* the
destination → flush → fsync → (optionally reopen and verify) → `os.replace`.
Every failure path leaves the source unchanged, the previous target intact, and
no temporary behind — and never a successful-looking invalid output.

**The temporary lives in the target's own directory** because `os.replace` is
atomic only within one filesystem and `%TEMP%` is usually another, and it
**carries this process's pid** because two Explorer instances may write the
same file in the same moment (RC-P9: shared settings are the design, a torn
file is not). Cleanup is on `BaseException`, not `Exception`, because the
interesting case is the one a test simulates by interrupting.

WHAT THIS DELIBERATELY DOES NOT DO
----------------------------------
**No verification by default.** `write_bytes(..., verify=True)` reopens the
temporary and compares sha256 *before* the replace, so a caller that wants
verify-then-commit gets it in the right order; but the default is off, because
a second open on every settings write is a cost the common case should not pay
and because `read_back` lets a caller ask the question about the committed file
instead. What never happens here is commit-then-verify.

**No `--force`/preexistence policy.** `tools/bgdconvert.py:135-153` mixes one
into its private writer; carrying that here would hand every other caller a
refusal it never had.

**No journal, no multi-file transaction.** `bpatcher/src/Disc/Transaction.cs`
is the project's strongest write discipline and it is C# and disc-image-shaped.
`refuse_inside` is the only concession to multi-file writers: it lets a writer
that emits several files ask the refusal question **once, over the whole set,
before any byte lands**, so a refusal cannot arrive halfway through an apply.

**The Blender add-on keeps its own copy.** `srcsdk/blender/carauthoring.py`
(header 44-45) is copied out of the checkout into Blender's addons directory
and *cannot import `srcsdk`*, so its `.part` writer and the export operator's
own destination refusal at `srcsdk/blender/__init__.py:589` stay where they
are. The tree has two spellings by design; that one is the exception, and it is
named here so the next audit does not re-report it as a gap.

TWO SUFFIXES, AND WHY BOTH SURVIVE
----------------------------------
:data:`TEMP_SUFFIX` is ``".partial"`` — the majority spelling (isoemit,
discedit, vehicleproject, modification, xmvaudio, bpatch, bgdconvert, videoedit
and explorer_gui all use it) and it collides with nothing. `core.settings` keeps
``".writing"`` as its own `TEMP_SUFFIX` because two tests bind that constant by
name — `srcsdk/tests/test_settingsatomic.py:127` and `:355`, and
`srcexplorer/tests/test_two_instances.py:392-394` — and because settings.py's
own documentation (228-231) describes what *"a person who finds one"* is
looking at. Hence the `suffix` keyword: the caller may name the scratch file,
and the default names it for everybody else.

THE REFUSAL
-----------
`destination_refusal` is the SDK's one statement of *"the SDK does not
overwrite a game file in place"*, moved here from `tools/textures.py:194` so
the refusal and the commit are one vocabulary. `tools.textures` and
`model.texturecapability` are now delegates.

MEASURED on this machine, which is why the comparison is not a string compare:
for `CAR1.BGV` and `car1.bgv` in one directory, `os.path.abspath(a) ==
os.path.abspath(b)` is **False** while `os.path.samefile(a, b)` is **True** —
the old rule let a case-variant destination overwrite the original. So identity
here is `os.path.normcase(os.path.realpath(...))` on both, which also collapses
a symlink, a junction and a `subst` drive, *plus* `os.path.samefile` when both
paths already exist, which catches a hard link that resolves to two names.

And the comparison **never fails open**. The old code's `except Exception:
return ""` turned any failure of the question into permission to write; a rule
that fails open is not a rule. An unanswerable comparison refuses, and the
refusal names why.

A locator is not a path: `image!/INTERNAL/PATH` (`core.locator.SEPARATOR`, the
spelling every recent-files entry and window title uses) addresses a member
*inside* a container and can never be the file `os.replace` lands on, so it is
never equal to a destination. Resolved explicitly rather than left to fall into
the new refusal branch — otherwise the Qt texture panel would start refusing
every asset opened out of a disc image.

T0 vocabulary: stdlib only (`contextlib`, `hashlib`, `io`, `os`). `srcsdk.core`
may know nothing else, and this module knows nothing else.
"""
import contextlib
import hashlib
import io
import os
import re
import threading

__all__ = [
    "TEMP_SUFFIX", "LOCATOR_SEPARATOR", "REFUSAL", "UNANSWERABLE",
    "VerificationFailed", "temp_name", "write_bytes", "write_text", "staged",
    "destination_refusal", "refuse_inside", "read_back", "Stopped",
    "stopping", "while_wanted", "go_on",
]

#: The suffix a half-written file carries while it is being written. One
#: spelling for the whole SDK, so a person who finds one knows what it is and
#: a sweep for leftovers has one pattern to look for. `core.settings` keeps
#: ``".writing"`` — see the module docstring for which tests bind it.
TEMP_SUFFIX = ".partial"
_TEMP_NAME = re.compile(r".\.\d+\.partial$")

#: `core.locator.SEPARATOR`, restated rather than imported: `srcsdk.core` is
#: the bottom layer and this module deliberately imports nothing from it, so a
#: settings write cannot be made to depend on the locator grammar. One
#: character, fixed by the format's own documentation and by every recent-files
#: entry written since `core.discfs` landed.
LOCATOR_SEPARATOR = "!"

#: How many bytes `read_back` hashes at a time. A disc image is 4 GB and the
#: point of reopening it is to prove what is on the disc, not to hold it twice.
CHUNK = 1 << 20

#: **The one sentence.** Interpolated with the destination. Moved verbatim from
#: `tools/textures.py:218-220` so no surface's wording changes: the Qt texture
#: panel, the Tk panel, the `import` CLI verb and `srcexplorer/tests/
#: test_slice_textures.py` all show or assert this text.
REFUSAL = ("%s is the file that was opened. The SDK does not overwrite a "
           "game file in place — choose another name, so the original is "
           "still there when the edit turns out wrong.")

#: What a refusal says when the comparison itself could not be performed. It
#: names the failure, because *"no"* with no reason is indistinguishable from a
#: bug, and it still says what to do.
UNANSWERABLE = ("%s could not be compared with the file that was opened (%s), "
                "and a rule that cannot be answered refuses rather than "
                "permits. The SDK does not overwrite a game file in place — "
                "choose another name, so the original is still there when the "
                "edit turns out wrong.")


#: Set while the program is ending: no export starts another file (the
#: settings, whose scratch files have a suffix of their own, are still
#: written: the closing window writes its last ones then), and a long
#: copy that asks (:func:`go_on`) ends where it is and takes its scratch file
#: with it. What is finished stays.
stopping = threading.Event()


class Stopped(Exception):
    """The program is ending, or the export was stopped, and this file was not
    written."""


#: ``wanted``: what one thread's export asks before each file, for a *Stop*
#: that ends it alone (:func:`while_wanted`).
_ASKED = threading.local()


@contextlib.contextmanager
def while_wanted(wanted):
    """Within, what this thread writes ends once ``wanted()`` is false: before
    the next file, or inside a long copy that asks (:func:`go_on`). No writer
    has to know of it."""
    before = getattr(_ASKED, "wanted", None)
    _ASKED.wanted = wanted
    try:
        yield
    finally:
        _ASKED.wanted = before


def go_on():
    """Return, or raise :class:`Stopped` while the program is ending or once
    this thread's export is not wanted any more."""
    if stopping.is_set():
        raise Stopped("SRC was closed before this file was written.")
    wanted = getattr(_ASKED, "wanted", None)
    if wanted is not None and not wanted():
        raise Stopped("The export was stopped before this file was written.")


#: The scratch files this process is writing now, for a program that ends
#: without waiting for them (:func:`unfinished`).
_OPEN = set()


def unfinished():
    """The scratch files that would stay behind if the program ended now."""
    return sorted(os.path.abspath(temp) for temp in tuple(_OPEN))


def clear_unfinished(paths):
    """Remove scratch files an earlier run left: only what still has the name
    :func:`temp_name` gives one. Returns those that could not be removed."""
    left = []
    for path in paths:
        head, tail = os.path.split(str(path))
        if not _TEMP_NAME.search(tail) or not os.path.isfile(path):
            continue
        try:
            os.remove(path)
        except OSError:
            left.append(path)
    return left


class VerificationFailed(OSError):
    """What was on the disc is not what the writer meant to write.

    An `OSError` on purpose: `core.settings.update` and several tool verbs
    already turn an `OSError` from a write into *the write did not happen*,
    which is exactly the right answer here. Raised only *before* the commit,
    so the previous target is still the previous target.
    """


# ----------------------------------------------------------- the commit ------
def temp_name(target, suffix=TEMP_SUFFIX):
    """The scratch name for `target`: beside it, and this process's alone.

    Beside it because `os.replace` is atomic only inside one filesystem; this
    process's alone because `srcsdk/tests/test_settingsatomic.py:127` measures
    that two instances writing at the same moment cannot collide on one scratch
    name, and that is RC-P9's whole subject.
    """
    return "%s.%d%s" % (target, os.getpid(), suffix)


def _prepare_parent(target):
    """Make the destination's directory, as every inline writer already did."""
    parent = os.path.dirname(os.path.abspath(target))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    return parent


def _discard(temp):
    """Remove a scratch file, and never let that removal mask the real error.

    Called from an `except BaseException` handler that is about to re-raise:
    an `OSError` escaping here would replace the exception a caller needs to
    see — *the replace failed* — with *the cleanup failed*.
    """
    try:
        if os.path.exists(temp):
            os.remove(temp)
    except OSError:
        pass


def write_bytes(target, blob, suffix=TEMP_SUFFIX, verify=False, sync=True):
    """Put `blob` at `target` in one step, or leave `target` alone.

    `write_bytes(target, blob) -> target`. Makes the parent directory, writes
    a pid-stamped temporary beside the destination, flushes, fsyncs, and
    `os.replace`s. On **any** exception — `KeyboardInterrupt` included — the
    temporary is removed and the exception is re-raised, so the previous target
    is untouched and nothing half-written is left for the next reader to
    wonder about.

    `verify=True` reopens the temporary and compares sha256 with `blob` before
    the replace, raising :class:`VerificationFailed` on a mismatch. Before,
    never after: `tools/carrierdelta.py:175` checks after committing, and a
    check that runs after the commit cannot prevent anything.

    `sync=False` leaves the flush to the disc to the system: for the hundreds
    of small files of an export, which can be made again, where only a program
    that ends in the middle of one matters.
    """
    if suffix == TEMP_SUFFIX:
        go_on()
    _prepare_parent(target)
    temp = temp_name(target, suffix)
    _OPEN.add(temp)
    try:
        with io.open(temp, "wb") as fh:
            fh.write(blob)
            # A rename that beats its own data to the disc is a rename that can
            # still lose the file it replaced.
            fh.flush()
            if sync:
                os.fsync(fh.fileno())
        if verify:
            ok, why = read_back(temp, blob)
            if not ok:
                raise VerificationFailed(why)
        os.replace(temp, target)
    except BaseException:
        _discard(temp)
        raise
    finally:
        _OPEN.discard(temp)
    return target


def write_text(target, text, encoding="utf-8", newline=None, suffix=TEMP_SUFFIX):
    """The same commit, through a text encoder. Returns `target`.

    `newline=None` is Python's own default — the platform's line ending on the
    way out — and it is the default here because that is what the writers this
    replaces already did. `core.settings` writes JSON through this vocabulary,
    and the settings files already on people's machines carry CRLF for exactly
    that reason; passing `newline="\n"` would silently rewrite every one of
    them.
    """
    with staged(target, suffix=suffix, encoding=encoding,
                newline=newline) as fh:
        fh.write(text)
    return target


@contextlib.contextmanager
def staged(target, suffix=TEMP_SUFFIX, encoding=None, newline=None):
    """Yield an open handle on the temporary; commit on a clean exit.

    Binary by default (`encoding=None`), which is what a writer that hands over
    bytes wants; pass an `encoding` for a text handle. For the writers that do
    not have a finished buffer — an emitter that seeks, a converter that
    streams, a `zipfile` that wants a file object, a `json.dump` that wants to
    serialize straight into the file. The body writes into the handle and never
    names the destination; leaving the block flushes, fsyncs, closes and
    replaces.

    **A serializer that raises must be able to raise through this.** Any
    exception out of the body — including a refusal the body raises after
    seeing what it wrote, and `KeyboardInterrupt` — closes the handle, removes
    the temporary and re-raises, so the previous target is untouched. That is
    the shape `codecs/xmvaudio.py:736-748` invented for itself (examine the
    temporary, refuse before the replace) with the commit lifted out of it, and
    it is what `srcsdk/tests/test_settingsatomic.py:194-232` plants a failure
    inside `json.dump` to measure.
    """
    if suffix == TEMP_SUFFIX:
        go_on()
    _prepare_parent(target)
    temp = temp_name(target, suffix)
    _OPEN.add(temp)
    if encoding is None:
        fh = io.open(temp, "wb")
    else:
        fh = io.open(temp, "w", encoding=encoding, newline=newline)
    try:
        yield fh
        # A rename that beats its own data to the disc is a rename that can
        # still lose the file it replaced.
        fh.flush()
        os.fsync(fh.fileno())
        fh.close()
        os.replace(temp, target)
    except BaseException:
        try:
            fh.close()
        except OSError:
            pass
        _discard(temp)
        raise
    finally:
        _OPEN.discard(temp)


# ----------------------------------------------------------- the refusal -----
def _is_locator(text):
    """Is this an address inside a container rather than a file on the disc?

    `image!/INTERNAL/PATH`. The test is the separator *and* the absence of a
    file by that whole name, so a real file whose name happens to contain `!`
    is still a path — measured the only way that matters, by asking the
    filesystem about the exact string.
    """
    return LOCATOR_SEPARATOR in text and not os.path.exists(text)


def _identity(path):
    """The comparable form of a path: resolved, then case-folded.

    `realpath` collapses a symlink, a junction, a `subst` drive and `..`;
    `normcase` collapses the case Windows does not distinguish and separators
    it treats alike. Neither alone is enough — see the module docstring's
    CAR1.BGV measurement.
    """
    return os.path.normcase(os.path.realpath(path))


def destination_refusal(source, target):
    """Why `target` may not be written from `source`, or `""`. Reads only.

    **The one statement of "the SDK does not overwrite a game file in
    place".** Until 2026-08-31 the rule lived only in a Tk callback, so both
    write paths underneath it would take a source and a destination that were
    the same file; until this module it was `os.path.abspath(a) ==
    os.path.abspath(b)` inside `tools/textures.py`, which a case-variant
    spelling walked straight past.

    The whole source is read and parsed before anything is opened for writing,
    so an in-place import produced a correct edit rather than a truncated
    file — which is why nobody ever met the defect. That makes it a rule with
    no enforcement rather than a crash, and the reason to state it here is
    that the next writer will not be so lucky.

    Returns `""` when the write may proceed and one sentence otherwise. An
    empty `source` or `target` is not a comparison and answers `""`; a
    comparison that *raises* answers with a refusal naming the failure, never
    with permission.
    """
    if not source or not target:
        return ""
    source, target = str(source), str(target)
    if source == target:
        # The cheapest case, and the one a person actually produces by
        # accepting the file dialog's default. Answered before anything can
        # raise, so the commonest refusal is also the most robust one.
        return REFUSAL % target
    try:
        if _is_locator(source) or _is_locator(target):
            # A member of a container is not a file on the disc and can never
            # be what `os.replace` lands on. Resolved here rather than left to
            # fall into the refusal below, or the Qt texture panel would refuse
            # every asset opened out of a disc image.
            return ""
        if _identity(source) == _identity(target):
            return REFUSAL % target
        if (os.path.exists(source) and os.path.exists(target)
                and os.path.samefile(source, target)):
            # Only when both already exist: `samefile` raises on a destination
            # that does not, which is the normal case for an import.
            return REFUSAL % target
    except Exception as exc:                                 # noqa: BLE001
        return UNANSWERABLE % (target, exc)
    return ""


def refuse_inside(source_paths, target):
    """The same sentence when `target` is any of `source_paths`, or `""`.

    A writer that emits several files asks **once, over the whole set, before
    any byte lands**. `tools/trackimport.py` writes five files inside one
    function; asking at each write means a refusal can arrive with two of the
    five already replaced, which is the partial apply the whole contract
    exists to prevent.
    """
    if not target:
        return ""
    for source in source_paths or ():
        why = destination_refusal(source, target)
        if why:
            return why
    return ""


# ----------------------------------------------------------- the readback ----
def read_back(target, expected):
    """Reopen `target` from the disc and compare it with `expected`.

    `(True, sha256)` when the file holds those bytes, `(False, reason)`
    otherwise — a value, not an exception, because the caller usually has
    something better to say than a traceback and because a reason a person can
    read is the point.

    **Reopened, not remembered.** The handle that wrote the file is not
    evidence about the file: it is evidence about the buffer. Hashed in
    :data:`CHUNK`-sized pieces so proving a 4 GB image does not cost 4 GB of
    memory.
    """
    want = hashlib.sha256(expected).hexdigest()
    digest = hashlib.sha256()
    size = 0
    try:
        with io.open(target, "rb") as fh:
            while True:
                block = fh.read(CHUNK)
                if not block:
                    break
                digest.update(block)
                size += len(block)
    except OSError as exc:
        return False, ("%s could not be reopened after the write (%s), so "
                       "nothing about it has been proved." % (target, exc))
    got = digest.hexdigest()
    if got != want or size != len(expected):
        return False, ("%s holds %d bytes with sha256 %s; %d bytes with "
                       "sha256 %s were written." % (target, size, got,
                                                    len(expected), want))
    return True, got
