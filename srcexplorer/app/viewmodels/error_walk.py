"""EXPLORE surface. The error walkthrough (BRIEF 76): real refusals, driven
end to end.

Slice I is not a widget. The error banner and the failed-source document exist
already; what did not exist was **evidence that a real refusal, made by the
real backend, arrives in them with a usable shape**. So this module builds the
fixtures, performs the failures BRIEF 76 lists, and hands each one to the
surface that owns it. The same module is imported by
``srcexplorer/tests/test_slice_errors.py`` (which asserts the shape) and by
the capture harness (``--script``, ``error <case>``), so a screenshot and a
test can never be about different things.

**Nothing here fabricates an error.** Every case is a call into
``srcexplorer.adapter`` with an input a person could really give it, and the
``AdapterError`` that comes back is drawn untouched. A surface with failures
of its own adds them through ``addon.Addon.refusals``.

The fixtures live under ``state/temp/slice_i``, inside the state root, and are made
fresh by :func:`prepare`; the only bytes copied from the corpus are the first
third of one retail ``.bgv``, which is the truncated file the case is about.
"""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass
from typing import Any, Callable

from ...adapter import bootstrap
from .. import addon

#: Where every fixture this walkthrough needs is written.
WORKROOT = os.path.join(bootstrap.STATE, "temp", "slice_i")

#: **The donor car is the caller's to name (RC-P12).** This module used to
#: spell an absolute path into ``../Reversing/Source Files``, a junction onto
#: a slow external disk, and ``prepare`` stat-ed it and read a third of a
#: ``.bgv`` out of it -- from PRODUCT code, by a route the SDK's title
#: registry does not know about, while every other fixture path in this tree
#: goes through ``srcsdk.tests._corpus``. It is a parameter now: a test hands
#: the car the registry found (``_env.CAR1``), and the capture harness hands
#: one out of the game the person has actually chosen
#: (:func:`donor_car_for`). With neither, ``truncated_car`` is ``""`` and the
#: case skips with its reason, exactly as it did when the corpus was absent.

#: A drive letter that does not exist, for the write-failure case. Checked at
#: run time; if the machine ever has one, the case says so instead of writing.
DEAD_DRIVE = "Q:"

@dataclass(frozen=True)
class Case:
    """One failure BRIEF 76 asks the product to compose itself under."""

    id: str
    asks: str          # what the person had asked for, in their words
    surface: str       # where the refusal is drawn
    note: str = ""     # an honest caveat, when there is one


CASES: tuple[Case, ...] = (
    Case("unknown-game",
         "Open game… on a file that is not a game",
         "the failed-source node's document"),
    Case("truncated-asset",
         "Click a car in a half-copied extraction",
         "the asset's inline error banner"),
    Case("write-failure",
         "Save a diagnostic bundle onto a drive that does not exist",
         "the Diagnostics inline error banner, with the traceback"),
    Case("modified-source",
         "Open a game folder whose files somebody has already changed",
         "the game document's health line",
         "the verdict is the SDK's own (`knowledge.sourcehealth`): the boot "
         "executable is one SRC has measured and named files differ from it"),
)

#: Another surface's cases: a module with ``CASES`` (as tuples), ``RUNNERS``,
#: ``prepare(root)``, and ``game_for(shell)``, or ``None``.
MORE = addon.current().refusals()
if MORE is not None:
    CASES += tuple(Case(*row) for row in MORE.CASES)

CASE_IDS: tuple[str, ...] = tuple(c.id for c in CASES)


def case(case_id: str) -> Case:
    for row in CASES:
        if row.id == case_id:
            return row
    raise KeyError(case_id)


# --- fixtures ---------------------------------------------------------------

def prepare(fresh: bool = False, donor_car: str = "",
            donor_boot: str = "") -> dict[str, str]:
    """Build every fixture the walkthrough needs and return their paths.

    ``fresh`` removes the work root first. ``donor_car`` is a retail ``.bgv``
    the caller has resolved -- a test through ``srcsdk.tests._corpus``, the
    harness through :func:`donor_car_for` -- and the truncated car is written
    only when one is given and is really there; its path is ``""`` otherwise
    and the case skips, exactly as it did when the corpus was absent.
    ``donor_boot`` is that game's boot executable, and the *modified source*
    fixture needs it for the same reason the SDK does: a folder with no boot
    file is an unknown build, which is a different row of BRIEF 80.
    """
    if fresh and os.path.isdir(WORKROOT):
        shutil.rmtree(WORKROOT, ignore_errors=True)
    os.makedirs(WORKROOT, exist_ok=True)

    made: dict[str, str] = {"root": WORKROOT}

    # 1 — a file that is not a game. Text, so nothing about it is a disc.
    not_a_game = os.path.join(WORKROOT, "my notes.txt")
    with open(not_a_game, "w", encoding="utf-8") as fh:
        fh.write("Notes about Burnout 3. Not a disc image.\n")
    made["not_a_game"] = not_a_game

    # 2 — a half-copied extraction: a real build layout (a PVEH tree is what
    # `model.gamesource` looks for) holding one car whose copy stopped early.
    build = os.path.join(WORKROOT, "half-copied build")
    car_dir = os.path.join(build, "PVEH", "MSCL")
    os.makedirs(car_dir, exist_ok=True)
    truncated = ""
    if donor_car and os.path.isfile(donor_car):
        truncated = os.path.join(car_dir, os.path.basename(donor_car))
        with open(donor_car, "rb") as src:
            whole = src.read()
        with open(truncated, "wb") as dst:
            dst.write(whole[:len(whole) // 3])
    made["half_copied_build"] = build
    made["truncated_car"] = truncated

    # 2b -- a game folder somebody has already changed. The boot executable
    # is the real one, so `knowledge.sourcehealth` recognizes the build; the
    # car beside it is the truncated copy, so named files differ from the
    # reference. That is `KNOWN_MODIFIED` -- the ONE state that says the word
    # modified -- and the sentence the shell draws is the SDK's.
    changed = os.path.join(WORKROOT, "changed build")
    made["modified_build"] = ""
    if truncated and donor_boot and os.path.isfile(donor_boot):
        os.makedirs(os.path.join(changed, "PVEH", "MSCL"), exist_ok=True)
        boot = os.path.join(changed, os.path.basename(donor_boot))
        # Copied once: a 4 MB read off the corpus disk on every `prepare`
        # would be this module paying for a fixture it already has.
        if not (os.path.isfile(boot)
                and os.path.getsize(boot) == os.path.getsize(donor_boot)):
            shutil.copyfile(donor_boot, boot)
        shutil.copyfile(truncated, os.path.join(changed, "PVEH", "MSCL",
                                                os.path.basename(truncated)))
        made["modified_build"] = changed

    if MORE is not None:
        made.update(MORE.prepare(WORKROOT))

    # 7 — a folder on a drive letter that does not exist.
    made["dead_path"] = os.path.join(DEAD_DRIVE + os.sep, "srcnowhere",
                                     "diagnostics.zip")
    return made


def game_for(shell) -> str:
    """The extracted game this window is working against, or ``""``, so the
    fixtures below are made out of the reader's own game rather than out of a
    path typed into this module (RC-P12)."""
    if MORE is not None:
        return MORE.game_for(shell)
    nav = getattr(shell, "nav", None)
    for node in (nav.game_nodes() if nav is not None else ()):
        if getattr(node.data, "kind", "") == "folder":
            return node.path
    return ""


def donor_car_for(shell) -> str:
    """A retail car out of that game, or ``""`` -- and the case then skips."""
    root = game_for(shell)
    car = os.path.join(root, "PVEH", "MSCL", "CAR1.BGV") if root else ""
    return car if car and os.path.isfile(car) else ""


def donor_boot_for(shell) -> str:
    """That game's PlayStation 2 boot executable, or ``""``.

    Found by the shape a boot file has, which is how
    ``knowledge.sourcehealth`` finds it too -- naming ``SLUS_210.50`` here
    would be one region's answer to a question the SDK answers for all of
    them.
    """
    root = game_for(shell)
    if not root:
        return ""
    for name in sorted(os.listdir(root)):
        if name.upper().startswith(("SLUS", "SLES", "SLPM", "SLAJ", "SLKA",
                                    "SCES", "SCUS")) \
                and os.path.isfile(os.path.join(root, name)):
            return os.path.join(root, name)
    return ""


def dead_drive_is_really_dead() -> bool:
    """The write-failure case is only a failure while the drive is absent."""
    return not os.path.exists(DEAD_DRIVE + os.sep)


# --- the refusals, without a window -----------------------------------------
# Each returns the AdapterError the adapter raised. The test asserts the shape;
# `run` below performs the same call through the shell so the banner is drawn
# on the surface that owns it.

def refusal_unknown_game(session, paths: dict[str, str]):
    from ...adapter import AdapterError                         # noqa: PLC0415
    try:
        session.open_source(paths["not_a_game"])
    except AdapterError as err:
        return err
    return None


def refusal_truncated_asset(session, paths: dict[str, str]):
    from ...adapter import AdapterError                         # noqa: PLC0415
    if not paths.get("truncated_car"):
        return None
    try:
        session.open_asset(paths["truncated_car"])
    except AdapterError as err:
        return err
    return None


def refusal_write_failure(paths: dict[str, str]):
    """A real ``OSError`` from ``core.support.write``, shaped by the adapter.

    The primary action is presentation data the caller supplies (ADAPTER_NOTES
    5): ``from_exception``'s default is *Try again*, and trying again on a
    drive that does not exist is not a recovery.
    """
    from ...adapter import AdapterError, tasks_inspect          # noqa: PLC0415
    try:
        tasks_inspect.diagnostics_write(paths["dead_path"],
                                        tool="SRCExplorer",
                                        operation="saving a diagnostic bundle")
    except AdapterError as err:
        return err
    except Exception as exc:                                    # noqa: BLE001
        return AdapterError.from_exception(
            exc, "saving the diagnostic bundle",
            primary_action="Choose another folder")
    return None


def health_of_modified_source(paths: dict[str, str]):
    """The SDK's verdict on a game folder whose files have been changed.

    ``tasks_inspect.source_health`` is ``knowledge.sourcehealth.check``
    through the adapter, and what comes back carries the backend's own
    ``state``, its user word and its sentence -- which is what BRIEF 80 asks
    for on this row: the product says what the backend says, and this module
    composes nothing. ``None`` when the fixture could not be built.
    """
    from ...adapter import tasks_inspect                        # noqa: PLC0415
    if not paths.get("modified_build"):
        return None
    return tasks_inspect.source_health(paths["modified_build"])


# --- driving the window -----------------------------------------------------

def run(shell, case_id: str, donor_car: str = "",
        donor_boot: str = "") -> Any:
    """Perform one case on a live shell, on the surface that owns it.

    Returns whatever the case produced (a node, an error, a report) so the
    capture harness can print one line about it. ``donor_car`` is the retail
    car the truncated copy is made from (RC-P12): a test names the one the
    registry found, and the harness resolves one out of the person's own
    game when the caller names none.
    """
    paths = prepare(donor_car=donor_car or donor_car_for(shell),
                    donor_boot=donor_boot or donor_boot_for(shell))
    runner: Callable[[Any, dict], Any] = _RUNNERS[case_id]
    got = runner(shell, paths)
    settle(shell)
    return got


def settle(shell, seconds: float = 40.0, after: float = 0.5) -> None:
    """Let the window finish answering, without blocking it.

    Two waits, and both are needed: the worker's own (health, names, phase 1)
    and the shell's 150 ms selection debounce, which has not even started when
    the worker goes idle. ``processEvents`` keeps the window live throughout,
    so a capture taken afterwards is a picture of a running program.
    """
    from PySide6.QtWidgets import QApplication                  # noqa: PLC0415
    deadline = time.perf_counter() + seconds
    while time.perf_counter() < deadline:
        QApplication.processEvents()
        bridge = getattr(shell, "bridge", None)
        if bridge is None or bridge.idle():
            break
        time.sleep(0.01)
    end = time.perf_counter() + after
    while time.perf_counter() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    QApplication.processEvents()


def _run_unknown_game(shell, paths):
    """*Open game…* on a text file. The node stays, marked failed."""
    return shell.open_game(paths["not_a_game"])


def _run_truncated_asset(shell, paths):
    """Open the half-copied build as a game, then click its one car."""
    node = shell.open_game(paths["half_copied_build"])
    if not paths.get("truncated_car"):
        return node
    shell.select_key(paths["truncated_car"])
    return node


def _run_modified_source(shell, paths):
    """Open the changed folder as a game. The document's health line draws
    the backend's verdict (``documents/game.py:_health``)."""
    if not paths.get("modified_build"):
        return None
    return shell.open_game(paths["modified_build"])


def _run_write_failure(shell, paths):
    from ..documents import settings as settings_doc            # noqa: PLC0415
    settings_doc.request("write-failure")
    shell.show_settings("Diagnostics")
    return paths["dead_path"]


_RUNNERS = {
    "unknown-game": _run_unknown_game,
    "truncated-asset": _run_truncated_asset,
    "write-failure": _run_write_failure,
    "modified-source": _run_modified_source,
    **(MORE.RUNNERS if MORE is not None else {}),
}
