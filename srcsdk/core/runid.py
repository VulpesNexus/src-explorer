r"""
srcsdk.core.runid — one identifier for one workflow, across four processes.

Why this is the diagnostics contract's first item
-------------------------------------------------
A single golden-path run is **four programs**: the Explorer exports a bundle,
Blender edits it, the Explorer authors a package, the patcher builds an image.
Each keeps its own log, and until now nothing joined them — so a support
bundle from the Explorer could not be matched to the patcher diagnostic that
described the same run, and *"it failed"* had four possible owners and no way
to tell which.

A run id turns four logs into one story. It costs one string.

What it is NOT
--------------
**It is not an asset id.** Two runs over the same car have different run ids;
one run over two cars has one. It says *"these records are the same piece of
work"* and nothing about what the work was about.

**It is not a session id either.** A user who exports a bundle, changes their
mind, and exports a different one has done two workflows in one session. A run
begins at the verb, which is why `begin()` takes the operation's name.

How it crosses a process boundary
---------------------------------
`SRCSDK_RUN_ID` in the environment. Blender is launched by the Explorer, the
patcher is launched by a user, and neither shares memory with anything — so
the id travels the two ways a workflow actually moves:

  * **in the environment**, for a child process the Explorer starts;
  * **in the document**, for a file the user carries — `asset.json`, the
    `.bpatch` manifest, the installed-state record.

A tool that finds neither **mints one and says so** (`inherited=False`), which
is honest: an orphan record is better than a record wearing somebody else's
id.

Shape
-----
`<UTC date>-<8 hex>` — e.g. `20260825-3f9c1a04`. Sortable, greppable, short
enough to read out over a support channel, and carrying no machine name, user
name or path. The diagnostics contract forbids all three.

Stdlib-only.
"""
import datetime
import os
import re
import uuid

#: The environment variable a child process reads.
ENV = "SRCSDK_RUN_ID"

#: `20260825-3f9c1a04`.
PATTERN = re.compile(r"^\d{8}-[0-9a-f]{8}$")

_CURRENT = {"id": "", "operation": "", "inherited": None}


def mint():
    """A fresh id. Never reads the environment, never stores anything."""
    day = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
    return "%s-%s" % (day, uuid.uuid4().hex[:8])


def valid(text):
    return bool(text) and bool(PATTERN.match(str(text)))


def begin(operation="", inherit=True):
    """Start (or join) a run and return its id.

    `inherit` is what makes a child process part of its parent's run. A tool
    that genuinely starts a new workflow passes `inherit=False`.
    """
    got = os.environ.get(ENV, "") if inherit else ""
    inherited = valid(got)
    if not inherited:
        got = mint()
    _CURRENT.update({"id": got, "operation": str(operation or ""),
                     "inherited": inherited})
    # Published so anything this process launches joins the same run.
    os.environ[ENV] = got
    return got


def current(operation=""):
    """This process's run id, starting one if no verb has yet."""
    if not _CURRENT["id"]:
        return begin(operation)
    return _CURRENT["id"]


def operation():
    return _CURRENT["operation"]


def inherited():
    """True when this run was joined rather than started. `None` if unstarted."""
    return _CURRENT["inherited"]


def clear():
    """Forget the current run. For tests; the product never calls it."""
    _CURRENT.update({"id": "", "operation": "", "inherited": None})
    os.environ.pop(ENV, None)


def stamp(doc, operation=""):
    """Write the run id into a document that is about to be saved.

    One key, `run_id`, at the top level. A document that already carries one
    keeps it — **a run id records where a document came from, and re-stamping
    an edited bundle would erase the export that produced it.**
    """
    if not isinstance(doc, dict):
        return doc
    if not doc.get("run_id"):
        doc["run_id"] = current(operation)
    return doc


def of(doc):
    """The run id a document carries, or `""`."""
    if isinstance(doc, dict):
        got = doc.get("run_id") or ""
        return str(got) if valid(got) else ""
    return ""


def environ(extra=None):
    """An environment mapping for a child process, carrying this run."""
    env = dict(os.environ if extra is None else extra)
    env[ENV] = current()
    return env
