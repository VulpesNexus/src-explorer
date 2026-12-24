"""EXPLORE surface. The isolated runtime the tests and the capture harness run
under.

``srcsdk`` resolves its settings, its disc cache, and the Blender add-on roots
from ``APPDATA`` (``core/settings.py``, ``model/gamesource.py``,
``tools/blenderpackage.py``); its bytecode cache from ``PYTHONPYCACHEPREFIX``;
its temp files from ``TEMP``. Redirecting those isolates the person's real
configuration without touching a line of backend code.

**This is a harness property, not a product property** (register RC-B5). The
product installs and refreshes the Blender add-on in the user's own Blender
and writes its settings where every other Windows application writes them;
only tests and captures are isolated. :func:`isolating` is that rule, in one
place, read both by :func:`env` for a child process and by
:func:`srcexplorer.adapter.bootstrap.should_isolate` for this one — because
until lane 7-2 measured it, the child half asked no such question and
redirected the product's Blender too.

Moved here from the proof of concept's ``tools/isolated_env.py``, where it
also carried a frozen ``baseline/SRCExplorer`` to put on ``sys.path``. There
is no baseline now: the SDK is the checkout this package sits in.
"""
from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.dirname(HERE)
#: The directory that holds ``srcsdk/`` and ``srcexplorer/`` — the checkout.
CHECKOUT = os.path.dirname(PACKAGE)
#: The project root: the directory that holds the checkout, ``Reversing/``,
#: and ``Public/``. Nothing here ever climbs past it.
PROJECT = os.path.dirname(CHECKOUT)

if getattr(sys, "frozen", False):
    # A packaged build has no workspace above it: the folder holding the
    # executable is the root, and a portable folder writes nothing outside
    # itself.
    CHECKOUT = os.path.dirname(os.path.abspath(sys.executable))
    PROJECT = CHECKOUT

#: The variable that moves the isolated state (a read-only folder, a shared
#: machine). ``SRC_EXPLORER_NEXT_STATE`` is the proof of concept's spelling
#: and is still read; **it is accepted for one release and then removed.**
VARIABLE = "SRC_EXPLORER_STATE"
LEGACY_VARIABLE = "SRC_EXPLORER_NEXT_STATE"

#: Set by :func:`env` in an isolated child, and the flag ``bootstrap`` reads
#: to decide whether to isolate at all. ``SRC_EXPLORER_NEXT_ISOLATED`` is the
#: old spelling, read for one release.
ISOLATED_FLAG = "SRC_EXPLORER_ISOLATED"
LEGACY_ISOLATED_FLAG = "SRC_EXPLORER_NEXT_ISOLATED"

#: Turns isolation off inside a process that would otherwise get it.
#: ``adapter.bootstrap`` re-exports this name; the predicate is
#: :func:`isolating`, and there is one.
NO_ISOLATION_FLAG = "SRC_EXPLORER_NO_ISOLATION"

#: Where the isolated state lands when nothing redirects it: beside the
#: checkout, never inside it, so a test run leaves the tree byte-identical and
#: the tree digest the suite hashes cannot move because a test ran.
#: **Under the project's `.workspace/` when it has one** (2026-09-11): the
#: project root holds only what its owner put there, and harness material goes
#: in `.workspace/`. A checkout with no `.workspace` beside it, and a frozen
#: build, keep the old place. `suiterun.SHELL_STATE` and
#: `srcsdk/tests/_blender.py` apply the same rule.
WORKSPACE = os.path.join(PROJECT, ".workspace")
TEST_STATE = os.path.join(WORKSPACE if os.path.isdir(WORKSPACE) else PROJECT,
                          "state-shell")

#: **The product's own state root**, for the day the product resolves one:
#: a per-user folder under ``LOCALAPPDATA``, where a Windows application's
#: state belongs. Written here as the one constant so nothing else guesses.
#: **Stage 10 decides the final path** — today the SDK still resolves its
#: settings from ``APPDATA`` (``core.settings``), and the migration of
#: ``%APPDATA%\\SRCExplorer\\settings.json`` is that stage's to design.
PRODUCT_STATE_NAME = "SRC Explorer"


def product_state_root() -> str:
    """``%LOCALAPPDATA%\\SRC Explorer`` — never created here, only named."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, PRODUCT_STATE_NAME)


#: A file of this name at the root of a clone makes every process started from
#: it isolated, whatever the environment says. On 2026-12-23 three scripts that
#: forgot the variable wrote into a person's real settings. Never tracked and
#: never shipped: a checkout somebody works in has none.
MARKER = ".always-isolated"


def under_tests() -> bool:
    """Whether this process is a test run (or has been told it is one)."""
    if os.environ.get(ISOLATED_FLAG) or os.environ.get(LEGACY_ISOLATED_FLAG):
        return True
    if os.path.isfile(os.path.join(PROJECT, MARKER)):
        return True
    return "unittest" in sys.modules or "pytest" in sys.modules


def isolating() -> bool:
    r"""Whether the isolated roots apply to this process **and its children**.

    **The one predicate, and it had two readers that disagreed** (register
    RC-B5, lane 7-2). ``bootstrap.should_isolate`` asked this question for the
    process itself and answered *"tests only"*; :func:`env` never asked it at
    all and redirected every child unconditionally — including the Blender
    ``tasks_blender.launch`` starts. Measured 2026-09-07 with
    ``SRC_EXPLORER_ISOLATED`` unset and ``unittest`` unimported: ``env()``
    still set ``BLENDER_USER_SCRIPTS`` under the state root, so the product
    installed its add-on into a folder of its own instead of into the person's
    Blender — the opposite of what RC-B5 decided, of what this module's own
    docstring claims, and of what ``tasks_blender``'s claims.

    ``bootstrap.should_isolate`` delegates here, so there is one answer.
    """
    if (os.environ.get(NO_ISOLATION_FLAG) or "").strip():
        return False
    return under_tests()


def state_root() -> str:
    """Where the isolated roots live for this process.

    The explicit variable wins; otherwise a test run gets ``state-shell``
    beside the checkout and everything else gets the product's own root.
    """
    explicit = (os.environ.get(VARIABLE)
                or os.environ.get(LEGACY_VARIABLE) or "").strip()
    if explicit:
        return explicit
    return TEST_STATE if under_tests() else product_state_root()


#: The four variables **Blender itself** honors. Kept apart from the rest
#: because they are the ones the product must NOT set: see :func:`isolating`.
BLENDER_VARIABLES = ("BLENDER_USER_RESOURCES", "BLENDER_USER_CONFIG",
                     "BLENDER_USER_SCRIPTS", "BLENDER_USER_EXTENSIONS")


def state_dirs(root: str | None = None) -> dict[str, str]:
    """The redirected roots, created. ``{variable: directory}``.

    The four :data:`BLENDER_VARIABLES` are here only while :func:`isolating`
    is true. In the product they are absent, and absent is the whole point:
    Blender then resolves its own user folders and
    ``blender_launch._install`` lands in the person's Blender, which is what
    register RC-B5 decided and what the Blender panel now says out loud.
    """
    base = root or state_root()
    d = {
        "APPDATA": os.path.join(base, "appdata"),
        # **The SDK's own profile switch, pinned to the same place.**
        # `core.settings.PROFILE_ROOT_ENV` outranks `APPDATA` when it is set,
        # and `srcsdk.tests` pins it to a temp root of its own at import
        # when nothing has. MEASURED 2026-09-12: with an SDK test module
        # imported first, `Preferences.settings_path()` answered that temp
        # root while `ENV.state` was this one, and
        # `test_adapter_core_asset`'s isolation guard held only when its
        # module ran alone. Set here, this harness wins in either order
        # and the SDK harness inherits it. The value is where a redirected
        # `APPDATA` resolved the profile already, so nothing moves.
        "SRCSDK_PROFILE_ROOT": os.path.join(base, "appdata", "SRCExplorer"),
        "LOCALAPPDATA": os.path.join(base, "localappdata"),
        "TEMP": os.path.join(base, "temp"),
        "PYTHONPYCACHEPREFIX": os.path.join(base, "pycache"),
        # **Blender does not read APPDATA.** On Windows it resolves its user
        # folders through the shell's known-folder API, so a Blender started
        # with only the variables above still installs add-ons into the real
        # %APPDATA%\Blender Foundation (measured 2026-09-04 in the proof of
        # concept: a headless run under this env wrote to the user's own
        # scripts\addons). Blender's own override variables are the only
        # thing it honors — and they are set only here, in the harness,
        # because the product deliberately installs into the user's Blender
        # (register RC-B5).
        "BLENDER_USER_RESOURCES": os.path.join(base, "appdata", "BlenderUser"),
        "BLENDER_USER_CONFIG": os.path.join(base, "appdata", "BlenderUser",
                                            "config"),
        "BLENDER_USER_SCRIPTS": os.path.join(base, "appdata", "BlenderUser",
                                             "scripts"),
        "BLENDER_USER_EXTENSIONS": os.path.join(base, "appdata",
                                                "BlenderUser", "extensions"),
    }
    if not isolating():
        for key in BLENDER_VARIABLES:
            d.pop(key, None)
    for p in d.values():
        os.makedirs(p, exist_ok=True)
    return d


def env(extra: dict | None = None) -> dict:
    """The environment for a child. Isolated roots applied only when they are.

    **The redirects are conditional and the encoding is not.** A child of the
    product gets ``PYTHONIOENCODING`` and ``PYTHONUTF8`` — the launcher prints
    for a person to read and a console codepage may not eat it — and gets
    nothing else of this harness: no redirected ``APPDATA``, no redirected
    ``TEMP``, no :data:`BLENDER_VARIABLES`, and not the flag that tells a
    child it is under tests. See :func:`isolating` for the measurement that
    made this conditional.
    """
    e = dict(os.environ)
    if isolating():
        d = state_dirs()
        e.update(d)
        e["TMP"] = d["TEMP"]
        e[ISOLATED_FLAG] = "1"
    e["PYTHONIOENCODING"] = "utf-8"
    e["PYTHONUTF8"] = "1"
    if extra:
        e.update(extra)
    return e


def apply_in_process() -> str:
    """Point THIS process at the isolated state. Returns the state root.

    ``PYTHONPYCACHEPREFIX`` in the environment only governs interpreters
    started afterwards; for this interpreter ``sys.pycache_prefix`` has to be
    set as well, or every module imported from here writes its bytecode beside
    the source it came from — which moves the tree digest the suite hashes.
    """
    for k, v in env().items():
        os.environ[k] = v
    sys.pycache_prefix = os.environ["PYTHONPYCACHEPREFIX"]
    return state_root()


def popen(args, cwd=None, extra=None, **kw):
    """Start a child under the isolated env and return the ``Popen``."""
    return subprocess.Popen(args, cwd=cwd or CHECKOUT, env=env(extra), **kw)


def python() -> str:
    return sys.executable


if __name__ == "__main__":
    print("%-22s %s" % ("state root", state_root()))
    for k, v in state_dirs().items():
        print("%-22s %s" % (k, v))
