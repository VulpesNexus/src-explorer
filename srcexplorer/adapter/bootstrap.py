"""EXPLORE surface. Wire this process to the checkout's ``srcsdk``, exactly
once.

**What changed from the proof of concept.** That workspace consumed a frozen,
vendored copy of the SDK (``baseline/SRCExplorer``) which it was forbidden to
write, so this module's whole job was to keep that copy byte-identical: a
bytecode prefix set before the first import, an isolated ``APPDATA`` applied
before the first settings read, and the copy put on ``sys.path`` last.

There is no vendored copy here. ``srcsdk`` is the checkout this package sits
in, a sibling directory, and the SDK is edited in the same tree the shell
ships from. What survives is the part that was never about the baseline:

* **one importable root.** The directory holding ``srcsdk/`` is what goes on
  ``sys.path``, and nothing else. It is derived from this file, so a checkout
  that is moved or renamed keeps working and a checkout that is nested inside
  another one cannot reach the outer tree.
* **isolation is opt-in, not automatic** (register RC-B5). The proof of
  concept isolated every process it started, because it was a harness. The
  product is not: it writes the person's real settings and installs the
  Blender add-on into the person's real Blender. The isolated roots are
  applied only when ``SRC_EXPLORER_ISOLATED`` is set or the process is
  running tests — :func:`srcexplorer.testing.isolated_env.under_tests`
  decides, and it decides here, once.
* **the release root is resolved, never climbed.** The guides, the example
  vehicle, and the patcher live in a published release. A climb from this
  workspace reaches whatever checkout happens to be above it, which is how a
  release unpacked inside a developer's tree became a materially different
  product (``core.title.repo_root``'s own docstring records the measurement).

**The one invariant a test pins.** Every path this module produces starts at
the reconciliation root — the directory holding this checkout, ``Reversing/``
and ``Public/``. Nothing climbs past it. The two fields that deliberately name
somewhere else are ``real_appdata`` and ``real_settings_path``: they exist to
record where the person's own configuration is, so a guard can prove it was
not touched, and :meth:`Environment.resolved_paths` leaves them out.

**Those two are resolved from ``USERPROFILE``, not from ``APPDATA``**
(Stage 2, finding 1), and that is the whole point of them. The harness
redirects ``APPDATA`` *before the interpreter starts*, so a field that read
it would name the isolated copy in exactly the situation a guard runs in —
measured in Stage 2, ``real_settings_path`` came back inside the harness's
own ``state-shell/appdata/SRCExplorer`` folder, and a guard comparing that
with itself is a zero that could not have been non-zero.
``srcexplorer/tests/_env.py`` already resolved it this way; the adapter does
now too, through :func:`real_configuration_root`.
"""
from __future__ import annotations

import dataclasses
import importlib.util
import os
import sys

from ..testing import isolated_env

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.dirname(HERE)
#: The directory that holds ``srcsdk/`` and this package: what goes on
#: ``sys.path``, and the answer to *where is the SDK*.
ROOT = os.path.dirname(PACKAGE)
#: The reconciliation root: the directory holding the checkout, ``Reversing/``
#: and ``Public/``. Every path below is under it, and the guard test says so.
PROJECT = os.path.dirname(ROOT)

#: True in a packaged build. A package has no workspace above it: the folder
#: holding the executable is the root and carries ``docs/``, ``examples/`` and
#: ``patcher/`` beside it.
FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    ROOT = os.path.dirname(os.path.abspath(sys.executable))
    PROJECT = ROOT

#: Where the isolated state lands when it is applied at all. Resolved by the
#: harness so there is one owner of the answer; refreshed by :func:`ensure`.
STATE = isolated_env.state_root()

#: The release this build reads its shipped things from: the guides
#: (``docs/``), the reference vehicle (``examples/``), and the patcher
#: (``patcher/BPatcher.exe``). **Pinned to RC16 and recorded as a Stage 10
#: item** — the integrated line has not cut a release yet, so this directory
#: may not exist, and every consumer already treats a missing one as "the
#: shipped thing is not here" rather than as an error.
DEFAULT_RELEASE_ROOT = os.path.join(PROJECT, "Public", "releases",
                                    "SRC-RC16-IDENTITY-INTERNAL")


def frozen_release_root(exe_dir: str) -> str:
    """The release folder a frozen Explorer was shipped in, measured.

    **The executable is not at the release's root** (found by the RC21
    Candidate 2 packaged journey). `tools.rcbuild` puts it at
    `explorer/SRCExplorer/SRC Explorer.exe` and `docs/`, `examples/` and
    `patcher/` two levels up, beside `MANIFEST.json`; taking the executable's
    folder as the release made the packaged Explorer say *"SRC could not find
    BPatcher.exe"* with the patcher in the package, and only harnesses that
    set `SRC_EXPLORER_DOCS` or `SRC_PATCHER` ever saw it work. The folder that
    holds the manifest is the release; a package with the old flat layout
    still answers with its own folder.
    """
    for candidate in (exe_dir, os.path.dirname(os.path.dirname(exe_dir))):
        if os.path.isfile(os.path.join(candidate, "MANIFEST.json")):
            return candidate
    return exe_dir


if FROZEN:
    # The release this package was shipped in, measured from its manifest.
    DEFAULT_RELEASE_ROOT = frozen_release_root(ROOT)

#: Where the shipped guides live.
DEFAULT_DOCS_ROOT = os.path.join(DEFAULT_RELEASE_ROOT, "docs")

#: Set to skip the isolated environment even under tests (a child that was
#: already launched under it, or a deliberate experiment).
#: Re-exported from the harness so the flag has one spelling.
NO_ISOLATION_FLAG = isolated_env.NO_ISOLATION_FLAG

#: The proof of concept's spellings, read for one release and then removed.
#: A variable a person has in their environment should not stop working on
#: the day the product is renamed; it should stop working on the day the note
#: said it would.
LEGACY_VARIABLES = {
    "SRC_EXPLORER_RELEASE": "SRC_EXPLORER_NEXT_RELEASE",
    "SRC_EXPLORER_DOCS": "SRC_EXPLORER_NEXT_DOCS",
    "SRC_EXPLORER_NO_ISOLATION": "SRC_EXPLORER_NEXT_NO_ISOLATION",
    # `SRC_EXPLORER_PATCHER` is gone (RC-C12): where the patcher is belongs to
    # neither shell, so `tools.patchersentences` owns the name -- `SRC_PATCHER`
    # -- and reads the proof of concept's `SRC_EXPLORER_NEXT_PATCHER` beside it
    # for one release, itself. A row here would have been a third spelling.
    "SRC_EXPLORER_STATE": "SRC_EXPLORER_NEXT_STATE",
    "SRC_EXPLORER_ISOLATED": "SRC_EXPLORER_NEXT_ISOLATED",
}

#: Filled by :func:`variable` with every deprecated name this process actually
#: read, so About and a report can say which ones are still in use.
DEPRECATED_IN_USE: list[str] = []


def variable(name: str, default: str = "") -> str:
    """An environment variable, accepting the proof of concept's old name.

    Deprecated for one release: reading one records it in
    :data:`DEPRECATED_IN_USE` so the removal is not a surprise.
    """
    value = (os.environ.get(name) or "").strip()
    if value:
        return value
    old = LEGACY_VARIABLES.get(name)
    if old:
        value = (os.environ.get(old) or "").strip()
        if value:
            if old not in DEPRECATED_IN_USE:
                DEPRECATED_IN_USE.append(old)
            return value
    return default


@dataclasses.dataclass(frozen=True)
class Environment:
    """What the process was wired to. Plain strings, safe to show in About."""

    root: str
    #: The directory holding ``srcsdk/``. Named ``checkout`` and not
    #: ``baseline``: there is no frozen copy any more, and a field that still
    #: said "baseline" would be the last thing in the product claiming one.
    checkout: str
    state: str
    docs_root: str
    isolated: bool
    pycache_prefix: str
    settings_path: str
    #: The person's own ``%APPDATA%`` — **resolved from ``USERPROFILE``**, the
    #: one variable this harness does not redirect. ``""`` where there is no
    #: ``USERPROFILE`` (a stripped environment, or not Windows), because a
    #: guard that cannot see the thing it watches must say so rather than
    #: watch the wrong thing.
    real_appdata: str
    real_settings_path: str
    #: The published release the guides, the example, and the patcher come
    #: from. See :data:`DEFAULT_RELEASE_ROOT`.
    release_root: str = DEFAULT_RELEASE_ROOT
    #: Deprecated environment variable names this process read, if any.
    deprecated_variables: tuple[str, ...] = ()

    def resolved_paths(self) -> dict[str, str]:
        """Every path this wiring *produced*, for the containment guard.

        ``real_appdata`` and ``real_settings_path`` are deliberately absent:
        they name the person's own configuration, which is outside this tree
        by definition, and are recorded so a guard can prove it was left
        alone.
        """
        out = {"root": self.root, "checkout": self.checkout,
               "state": self.state, "docs_root": self.docs_root,
               "release_root": self.release_root,
               "settings_path": self.settings_path}
        if self.pycache_prefix:
            out["pycache_prefix"] = self.pycache_prefix
        return out


_ENV: Environment | None = None


def _load_isolated_env():
    """The harness module. A name a test can take over, as before.

    The proof of concept loaded ``tools/isolated_env.py`` by path because
    ``tools`` was not a package. It is a sub-package here, so this is an
    import — but the seam is kept, because two tests suppress a real Blender
    launch by replacing it.
    """
    return isolated_env


def real_configuration_root() -> str:
    """The person's own ``%APPDATA%``, or ``""``.

    **Not ``os.environ["APPDATA"]``.** Under the test harness that variable is
    the isolated copy — it is redirected before the interpreter starts — so a
    guard built on it compares the isolated settings with themselves and can
    never fail. ``USERPROFILE`` is the one this harness does not touch, and
    ``AppData/Roaming`` under it is where Windows puts the folder ``APPDATA``
    normally names.

    Two things this cannot see, said rather than papered over: a person who
    has moved their Roaming folder off the default, and any platform with no
    ``USERPROFILE`` at all. Both answer ``""``, and a caller must read that as
    *not measured* rather than as *nothing there* — every consumer of these
    two fields skips when they are empty.
    """
    profile = (os.environ.get("USERPROFILE") or "").strip()
    if not profile:
        return ""
    return os.path.join(profile, "AppData", "Roaming")


def should_isolate() -> bool:
    """Whether this process gets the isolated roots. Opt-in (RC-B5).

    Delegates to ``isolated_env.isolating``, which is the same question a
    child process's environment has to answer and, until lane 7-2, the only
    place it was asked. Two readers of one rule is how the product came to
    redirect its own Blender.
    """
    return isolated_env.isolating()


def ensure() -> Environment:
    """Wire the process. Idempotent; the second call returns the first answer.

    Order matters and is the reason this is one function: the bytecode prefix
    before any SDK import, the isolated environment before any settings read,
    and the checkout on ``sys.path`` last.
    """
    global _ENV, STATE
    if _ENV is not None:
        return _ENV

    real_appdata = real_configuration_root()
    real_settings = os.path.join(real_appdata, "SRCExplorer", "settings.json") \
        if real_appdata else ""

    isolated = should_isolate()
    STATE = isolated_env.state_root()
    pycache = ""
    if isolated:
        # Both halves, and in this order: the environment variable governs
        # interpreters started from here, the attribute governs this one, and
        # only the attribute keeps bytecode out of the tree the suite hashes.
        _load_isolated_env().apply_in_process()
        STATE = isolated_env.state_root()
        pycache = os.path.join(STATE, "pycache")
        os.makedirs(pycache, exist_ok=True)
        if not sys.pycache_prefix:
            sys.pycache_prefix = pycache
    if FROZEN:
        # A frozen build ships the SDK as source beside the executable, so
        # bytecode is worth keeping: without it every launch recompiles the
        # several hundred modules an open reaches.
        #
        # **It may not be kept inside the package** (register RC-P3, RC-P4).
        # The release names every shipped file with its digest and reports
        # anything else as ALTERED, so a product that caches its own bytecode
        # beside the source it ships reports itself as tampered with the first
        # time it runs. MEASURED 2026-09-07 on the first frozen build of this
        # tree: one `--self-test`, launched with no isolation, wrote **190
        # `.pyc` in 9 `__pycache__` directories** into its own product
        # directory. The prefix was set only on the isolated path -- which is
        # the harness -- so the product was the one case nobody had covered.
        #
        # The cache therefore goes where the rest of this product's runtime
        # state goes: under the state root, outside the package, isolated or
        # not. An explicit `PYTHONPYCACHEPREFIX` still wins, because a person
        # who named a cache directory meant it.
        sys.dont_write_bytecode = False
        if not sys.pycache_prefix:
            frozen_cache = os.path.join(STATE, "pycache")
            os.makedirs(frozen_cache, exist_ok=True)
            sys.pycache_prefix = frozen_cache

    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)

    release_root = variable("SRC_EXPLORER_RELEASE") or DEFAULT_RELEASE_ROOT
    docs_root = variable("SRC_EXPLORER_DOCS") \
        or os.path.join(release_root, "docs")

    from srcsdk.core import settings as settings_mod  # noqa: E402,PLC0415
    _ENV = Environment(
        root=ROOT, checkout=ROOT, state=STATE, docs_root=docs_root,
        isolated=isolated, pycache_prefix=sys.pycache_prefix or "",
        settings_path=settings_mod.path(), real_appdata=real_appdata,
        real_settings_path=real_settings, release_root=release_root,
        deprecated_variables=tuple(DEPRECATED_IN_USE))
    return _ENV


def environment() -> Environment:
    """The wiring, ensuring it happened."""
    return ensure()


def import_sdk() -> None:
    """Import ``srcsdk`` and register every codec.

    Codecs self-register on import (``codecs/__init__.py``); a process that
    has not imported the package identifies nothing. Kept separate from
    :func:`ensure` so a caller that only wants paths pays nothing.

    **Through the SDK's own door** (register row RC-K11). This said ``import
    srcsdk.codecs``, which is a codec import inside the adapter, and it was
    the one site `test_zz_guard` exempted by name from rule 3 -- *the
    adapter imports no codec module directly*. An exemption is the
    two-authorities shape one door down, and rule 3 has no exception clause,
    so the fact this line wanted (*every codec has registered*) is now asked
    for by name at ``tools.codecdirectory.register()``, where the import
    lives and where it can also be counted.
    """
    ensure()
    import srcsdk  # noqa: F401,PLC0415
    from srcsdk.tools import codecdirectory  # noqa: PLC0415
    codecdirectory.register()


# ------------------------------------------------ the SDK half, now landed --
# ``PENDING_SDK`` and ``optional_sdk`` stood here while Stage 2 shipped against
# a checkout whose SDK half was still being written. Four modules were named,
# each with the feature it is, and a guarded import turned an absent one into a
# sentence a person reads instead of an ``ImportError`` that takes the whole
# shell down over one section. Stage 1b closed it:
#
#   srcsdk.model.vehicleskin        landed  (writing a car's skin back)
#   srcsdk.model.texturecapability  landed  (the per-file texture answer)
#   srcsdk.tools.blenderpath        landed  (finding Blender)
#   srcsdk.model.textureproviders   never lands
#
# The fourth is the one worth recording. Reading a texture container did not
# arrive as a providers module; each owning codec calls
# ``texturecapability.register_texture_provider()`` and
# ``srcsdk.codecs.install()`` makes the three calls, which is what the merge
# instruction preferred and what ``srcsdk/codecs/__init__.py:45`` does. So the
# entry was not *waiting*: it named a module that was never going to exist, and
# an entry like that keeps a live feature switched off — the nineteen texture
# cases in ``test_slice_textures`` skipped on it after their SDK had landed.
#
# The mechanism goes with the last entry rather than staying empty. An empty
# registry of pending modules is an invitation to add one, and the degradation
# it bought is only honest while something is genuinely in flight;
# ``adapter/tasks_textures.py`` and ``adapter/tasks_blender.py`` import their
# SDK modules like every other module now.


def sdk_module_path(name: str) -> str:
    """A module's file on disc, **without importing it**, or ``""``.

    ``srcsdk.tools.blender_launch`` runs inside Blender and imports ``bpy`` at
    module level, so it cannot be imported here at all — and the launcher has
    to be named by path, because Blender is handed a file. ``find_spec``
    answers the location without executing the module, which is the whole
    reason this is not ``module.__file__``.
    """
    ensure()
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, AttributeError, ValueError):
        return ""
    return str(spec.origin) if spec is not None and spec.origin else ""
