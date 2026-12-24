r"""
srcsdk.tools.generated — the freshness gate every generated page was missing.

    python -m srcsdk.tools.sdkreport --check     # STALE/FRESH per page, 1 if stale
    python -m srcsdk.tools.sdkreport --write     # rewrite the pages
    python -m srcsdk.tools.sdkreport --check --print   # and dump the render

What this closes, and how far the drift had already gone
--------------------------------------------------------
Nine pages under `Reversing/Documentation` open with *"GENERATED. Do not edit
by hand"* and name the command that produces them. Eight of them come from five
generators — `capabilityreport`, `sdkreport`, `baseline`, `productparity`,
`codeccensus` — and the ninth from `publicparity`; **not one of the six could
answer "is the checked-in page what I would write today?"**. `--write` existed;
`--check` did not, and the `--check` the two parity tools do have is a
content-policy gate (an over-claim in the measured rows), which passes happily
on a page that has been stale for a week.

Measured 2026-09-11 at trust-flow cde46ab, before this module existed: all
seven of the eight pages that can be rendered without a corpus walk were stale,
several grossly — `SDK_TECH_DEBT.md` 10,357 bytes on disk against a 52,467-byte
render, `SDK_MATURITY_REPORT.md` claiming 14 codecs registered where the render
says 28, `CAPABILITY.md` claiming 254 formats reachable by a user where the
render says 331. A reader had no way to tell, because a generated page carries
no date and these live outside the git repository (the tree's toplevel is
`Software/`), so there is not even a blame to date the drift with.

Why one helper rather than five compare loops
----------------------------------------------
Because the interesting part is not the comparison, it is the four answers a
freshness instrument must keep apart — and five hand-rolled loops would keep
them apart five different ways:

    0   FRESH         every page rendered and matched byte for byte
    1   STALE         a page was rendered and differs (or is absent)
    2   REFUSED       the render produced no pages at all
    3   NOT MEASURED  an input the render needs is not on this machine

`2` and `3` are the whole point. An instrument that cannot see its subject
must refuse loudly; it must never return an empty result that a caller reads
as "no findings" — the shape `srcexplorer/tests/test_design_tokens.py` has
today, where the one existing render-and-compare test skips itself into green
because its document is not in the tree. And a page whose figures come from the
corpus cannot be compared on a machine with no corpus: the honest answer there
is NOT MEASURED, not STALE, because nothing was measured at all.

Bytes, not characters
---------------------
`compare` reads the file in binary and compares against the render encoded as
UTF-8, so a CRLF that crept in is a difference rather than something universal
newlines quietly translate away. That is not hypothetical: measured the same
day, `VERSION_2_BASELINE.md` was the one page written with CRLF — its writer
opened the file in text mode without `newline="\n"` — and a character compare
would have called 288 line endings equal. The offset reported is a byte offset,
which is what `python -c "open(p,'rb').read()[N:N+80]"` wants.

The trailing newline is part of the page
-----------------------------------------
Each generator has its own convention — `sdkreport` and `codeccensus` append a
`"\n"` their renderers do not produce, `capabilityreport` does not — and the
convention is content: get it wrong and every page is stale by one byte
forever. So `render()` returns the exact text the writer would have written,
newline included, and `write()` writes exactly that.

Stdlib-only.
"""
from __future__ import annotations

import argparse
import collections
import io
import os
import sys
from typing import Callable, Iterable

#: One difference. `offset` is the first differing **byte**, or `-1` when the
#: page is absent from disk; `expected_len` is the render, `actual_len` the
#: file (0 when absent). Both lengths are in bytes.
Stale = collections.namedtuple("Stale", "path offset expected_len actual_len")

#: Exit codes, named because callers and tests both assert on them.
FRESH = 0
STALE_EXIT = 1
REFUSED = 2
NOT_MEASURED = 3


class NotMeasured(Exception):
    """The render needs an input this machine does not hold.

    Raised **by a generator's `render()`**, caught here, and reported as
    `NOT MEASURED <reason>` with exit 3. It is not an error: it is the
    difference between *"the page is wrong"* and *"nobody asked"*, and this
    project has been burnt often enough by the second being filed as the first
    that the two never share an exit code.
    """


def _encode(text: str) -> bytes:
    return text.encode("utf-8")


def compare(path: str, text: str) -> Stale | None:
    """`None` when the file on disk IS `text`; a `Stale` when it is not.

    A missing file is stale with offset `-1` rather than an exception: the
    question asked is *"is the checked-in page current?"* and "there is no
    checked-in page" is an answer to it.
    """
    want = _encode(text)
    try:
        with open(path, "rb") as fh:
            have = fh.read()
    except (IOError, OSError):
        return Stale(path, -1, len(want), 0)
    if have == want:
        return None
    limit = min(len(have), len(want))
    offset = limit
    for i in range(limit):
        if have[i] != want[i]:
            offset = i
            break
    return Stale(path, offset, len(want), len(have))


def check(pages: dict[str, str]) -> list[Stale]:
    """Every difference, in path order. `[]` when every page is current.

    Refuses an empty page set: a render that produced nothing has measured
    nothing, and returning `[]` for it would read as "all fresh".
    """
    if not pages:
        raise ValueError("generated.check: refusing an empty page set — "
                         "a render that produced no pages measured nothing")
    out = []
    for path in sorted(pages):
        stale = compare(path, pages[path])
        if stale is not None:
            out.append(stale)
    return out


def write(pages: dict[str, str]) -> list[str]:
    """Write every page. Returns the paths written, in path order.

    **Atomic per file**: the text goes to a temporary name beside the
    destination and is then `os.replace`d onto it, so a generator that raises
    half way through a multi-page render — `sdkreport` writes three — leaves
    the pages it had not reached untouched instead of leaving one truncated.
    """
    if not pages:
        raise ValueError("generated.write: refusing an empty page set")
    out = []
    for path in sorted(pages):
        folder = os.path.dirname(path)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder)
        tmp = "%s.generated-%d.tmp" % (path, os.getpid())
        try:
            with io.open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(pages[path])
            os.replace(tmp, path)
        except BaseException:
            # A half-written temp file beside a document folder is litter a
            # later reader has to identify. Take it with us.
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            raise
        out.append(path)
    return out


def describe(stale: Stale) -> str:
    """The one line `--check` prints for a difference."""
    if stale.offset < 0:
        return "STALE %s @-1 (absent; the render is %d bytes)" % (
            stale.path, stale.expected_len)
    return "STALE %s @%d (%d bytes on disk, %d rendered)" % (
        stale.path, stale.offset, stale.actual_len, stale.expected_len)


def _out():
    """A UTF-8 stdout. These pages carry em dashes; this console is cp932.

    `sdkreport` learned this the hard way — `print` raised `UnicodeEncodeError`
    and produced nothing at all, which is a tool that fails on its own output.
    """
    return io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n")


def emit(text: str) -> None:
    """Print page text to stdout as UTF-8, whatever the console claims to be."""
    out = _out()
    out.write(text)
    if not text.endswith("\n"):
        out.write("\n")
    out.flush()


def _dump(pages: dict[str, str]) -> None:
    out = _out()
    for path in sorted(pages):
        out.write(pages[path])
    out.flush()


def add_arguments(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """Add `--write`, `--check` and `--print` to a generator's own parser.

    Generators with flags of their own (`--gen3`, `--measure`, `--bytes`) call
    this, parse, and hand the namespace to `dispatch`. Generators without call
    `run`, which does both.
    """
    parser.add_argument("--write", action="store_true",
                        help="write the generated page(s) in place")
    parser.add_argument("--check", action="store_true",
                        help="render in memory and compare against the "
                             "checked-in page(s); exit 1 if any is stale")
    parser.add_argument("--print", action="store_true",
                        help="also print the render to stdout")
    return parser


def dispatch(args: argparse.Namespace,
             render: Callable[[], dict[str, str]],
             policy: Callable[[], Iterable[str]] | None = None,
             default: Callable[[argparse.Namespace], int] | None = None) -> int:
    """Act on a parsed namespace. Returns the process exit code.

    `policy` is an extra gate `--check` also runs — the content check the two
    parity tools already had (an over-claim in the measured rows). It returns
    one self-describing line per problem, printed verbatim, and **a problem it
    finds fails the same flag as a stale page**: over-claim or drift, one
    `--check`, exit 1. They are kept separable only in the output, because a
    reader has to know which of the two they are looking at.

    `default` is what the generator does with no mode flag (print its console
    render, print one of several documents, print help). Absent, the pages
    themselves are printed.
    """
    want_print = bool(getattr(args, "print", False))
    if getattr(args, "check", False):
        problems = [line for line in (policy() if policy else ())]
        for line in problems:
            print(line)
        try:
            pages = render()
        except NotMeasured as exc:
            print("NOT MEASURED %s" % exc)
            return STALE_EXIT if problems else NOT_MEASURED
        try:
            stales = check(pages)
        except ValueError as exc:
            print("REFUSED %s" % exc)
            return REFUSED
        bad = dict((s.path, s) for s in stales)
        for path in sorted(pages):
            print(describe(bad[path]) if path in bad else "FRESH %s" % path)
        if want_print:
            _dump(pages)
        return STALE_EXIT if (stales or problems) else FRESH

    if getattr(args, "write", False):
        try:
            pages = render()
        except NotMeasured as exc:
            print("NOT MEASURED %s" % exc)
            return NOT_MEASURED
        try:
            written = write(pages)
        except ValueError as exc:
            print("REFUSED %s" % exc)
            return REFUSED
        for path in written:
            print("wrote %s" % path)
        if want_print:
            _dump(pages)
        return FRESH

    if default is not None:
        return default(args)
    try:
        pages = render()
    except NotMeasured as exc:
        print("NOT MEASURED %s" % exc)
        return NOT_MEASURED
    _dump(pages)
    return FRESH


def run(argv, render: Callable[[], dict[str, str]], description: str) -> int:
    """Parser, parse, dispatch — for a generator whose only modes are these.

    Anything with flags of its own uses `add_arguments` + `dispatch` instead;
    the two paths share every line that matters.
    """
    ap = argparse.ArgumentParser(description=description)
    add_arguments(ap)
    return dispatch(ap.parse_args(argv), render)
