"""
srcsdk.core.recent — per-workflow directory memory for file dialogs.

**The defect this exists to remove.** Not one dialog in SRC Explorer passed
`initialdir`, so every one of them fell through to Tk's single process-global
"last directory", which is shared by every dialog in the application. Export a
PNG and the next *Open* started in the PNG folder; build an ISO and the next
scene export started wherever the ISO went. One workflow overwriting another's
location was not a bug in any one call site — it was the absence of the
concept, and every call site inherited it.

So a workflow is a first-class, closed vocabulary here. `WORKFLOWS` names them
and nothing may invent one at a call site: `directory()` and `remember()` both
refuse a key they do not know, because a typo'd key would silently create a
private history nothing else ever reads, which is the same failure wearing a
different mask.

Two properties worth stating, because both were asked for explicitly:

  * **Independent.** Each workflow keeps its own history. Nothing falls back to
    another workflow's directory — a fallback is how they leak into each other,
    and "sensible default" is exactly the argument that produced the shared
    global in the first place. A workflow with no history returns None and the
    dialog uses the platform default, which is the honest starting point.

  * **Durable.** History lives in the same `settings.json` the theme uses, so
    it survives a restart. Writing is best-effort: a read-only profile
    directory degrades to in-session memory rather than raising in the middle
    of a file dialog.

Stdlib-only, and deliberately free of Tk — `tools/dnd.py` and the test suite
use it headlessly.
"""
import io
import json
import os

from . import theme

#: The closed set of workflows, each with the sentence a settings UI shows.
#: Ordered as a user meets them: what you open, then what you produce.
#:
#: **Four of these have no dialog yet** — `open.executable`, `import`,
#: `build.iso` and `build.patch` are CLI-only today (`tools/discimport.py`,
#: `tools/build.py`). They are declared anyway, and that is the point: the
#: shared-global bug was caused by the *absence* of this vocabulary, so a
#: workflow that arrives later should find its key waiting rather than reach
#: for whichever neighbor looks close enough. `unwired()` lists them so the
#: gap stays visible instead of looking like dead configuration.
WORKFLOWS = (
    ("open", "Opening game files and disc images"),
    ("open.executable", "Opening executables and symbol files"),
    ("import", "Importing edited assets back into the SDK"),
    ("export.asset", "Saving rebuilt game files"),
    # The *labels* are user-facing and the *keys* are storage. Both were
    # stale, and only one may be corrected: renaming `export.track` would
    # orphan every folder a user has already taught the Explorer to remember,
    # for no gain they can see. So the key keeps its history and the sentence
    # tells the truth — glTF has been the default container since it began
    # carrying prelit vertex color, and cars have exported for Blender since
    # 2026-08-03.
    ("export.scene", "Exporting geometry (glTF, or OBJ with its textures)"),
    ("export.track", "Exporting assets as bundles for Blender"),
    ("export.image", "Exporting textures and rasters as PNG"),
    ("export.audio", "Exporting waves and wave banks"),
    ("export.video", "Exporting video streams"),
    ("export.structure", "Exporting parsed structure, reports and JSON"),
    ("export.log", "Exporting diagnostics and developer logs"),
    ("build.iso", "Building disc images"),
    ("build.patch", "Writing patches and pnach files"),
    # Added 2026-08-26 with the custom-vehicle authoring surface. Two keys and
    # not one: where a user keeps the vehicles they are authoring and where
    # they extracted their retail disc are different folders that a person
    # visits for different reasons, and collapsing them is the shared-global
    # bug at a smaller scale.
    ("authoring.vehicle", "Custom vehicle projects"),
    ("authoring.build", "Your extracted retail game folder"),
    # **Added 2026-08-28, because its absence made a menu command do
    # nothing.** `Help > Export Diagnostic Bundle...` was written against a
    # key nobody declared, so `directory()` raised `UnknownWorkflow` on its
    # first line — before the chooser opened, inside a Tk menu callback,
    # whose traceback goes to a stderr a windowed launch does not have. The
    # one thing a tester is asked to send was the one command that could not
    # run, in RC1, RC2, RC3 and RC4; RC0 predates the `recent` seeding and is
    # why the only bundle anybody ever produced is an RC0 one.
    # `tests/test_recentkeys.py` now reads every key spelled at a call site
    # and fails on one that is not here, because the closed vocabulary was a
    # good decision that had no enforcement.
    ("export.diagnostics", "Saving diagnostic bundles for a bug report"),
    # **Four more, found by the same test in the same minute.** Adding the key
    # above was one line; writing the scan that proves no *other* call site has
    # the same fault was nine, and it returned five undeclared keys across
    # twelve call sites — five user-facing commands that raised the moment
    # somebody reached them:
    #
    #     export.package   Export mod package…        (packagepanel)
    #     import.texture   Import edited texture        (imagepanel)
    #     import.audio     Replace the audio in a video (videopanel)
    #     import.video     Replace the video stream     (videopanel)
    #     mod.set          Save / load a modification set (modpanel)
    #
    # None of them is a typo of a declared key: each is a workflow that is
    # genuinely its own, written by somebody who did the right thing at the
    # call site and never came here. That is the failure mode a closed
    # vocabulary has, and the reason it now has a test in both directions.
    ("export.package", "Exporting mod packages"),
    ("import.texture", "Writing an edited texture back into a game file"),
    ("import.audio", "Replacement audio for a video stream"),
    ("import.video", "Replacement video streams"),
    ("mod.set", "Modification sets"),
    # **Two more, and both were in one module the earlier scan's list did not
    # reach.** `vehicleauthorpanel`'s sound picker had shipped without a key
    # since it was written, and the picture picker added on 2026-08-29 made
    # the same mistake in the same file on the same day the scan was run --
    # which is what a closed vocabulary with a test in both directions is
    # for: the second one was caught within the hour.
    ("import.icon", "A picture for a car's front-end record"),
    ("import.wave", "A recording to replace one of a car's engine notes"),
)

#: `{key: description}`, for lookups that do not care about order.
DESCRIPTIONS = dict(WORKFLOWS)

#: How many directories each workflow remembers. Small on purpose: this is a
#: "where was I?" memory, not a browsing history, and a long list in a settings
#: pane is noise.
HISTORY = 8

_SETTINGS_KEY = "recent_paths"

#: Populated when the settings file cannot be written, so a read-only profile
#: still gets within-session memory instead of no memory at all.
_session = {}


class UnknownWorkflow(KeyError):
    """A workflow key that is not in `WORKFLOWS`.

    Raised rather than tolerated: a mistyped key creates a history no other
    call site reads, which looks exactly like the shared-global bug this module
    removes — the user's location "not being remembered" — while being much
    harder to find.
    """


def _check(workflow):
    if workflow not in DESCRIPTIONS:
        raise UnknownWorkflow(
            "%r is not a workflow; add it to core.recent.WORKFLOWS rather than "
            "inventing one at a call site. Known: %s"
            % (workflow, ", ".join(k for k, _d in WORKFLOWS)))
    return workflow


# **The storage is `core.settings`; the model stays here.** This module's own
# design argument — one directory memory per workflow, and workflows never
# leaking into each other — is untouched. What moved is the read-modify-write,
# which was the third copy of one and is now nobody's but `core.settings`'s.
def _read():
    from . import settings as _settings
    data = _settings.read()
    stored = data.get(_SETTINGS_KEY)
    if not isinstance(stored, dict):
        stored = {}
    # Session memory wins: it is what a failed write fell back to, and it is
    # newer than anything on disk by construction.
    merged = dict(stored)
    merged.update(_session)
    return data, merged


def _write(data, paths):
    from . import settings as _settings
    return _settings.update({_SETTINGS_KEY: paths})


def history(workflow):
    """`[directory]` for one workflow, most recent first. Never None."""
    _check(workflow)
    _data, paths = _read()
    got = paths.get(workflow)
    if isinstance(got, str):                # tolerate an older single-value file
        got = [got]
    if not isinstance(got, list):
        return []
    return [p for p in got if isinstance(p, str)]


def directory(workflow, fallback=None):
    """The directory this workflow should open in, or `fallback`.

    **Never another workflow's directory.** The whole point is that exporting a
    PNG cannot move where *Open* starts, so a workflow with no history of its
    own returns the caller's explicit fallback (usually the folder of the file
    already open, which is context rather than history) and otherwise None.

    A remembered directory that no longer exists is skipped rather than
    returned: handing a dialog a dead path is how it silently reverts to the
    platform default, which reads to a user as the memory having been lost.
    """
    for path in history(workflow):
        if os.path.isdir(path):
            return path
    return fallback


def remember(workflow, path):
    """Record where a workflow just read or wrote. Returns the directory.

    Takes a *file* path or a directory; the directory is what is stored,
    because that is the only part a dialog can be seeded with. Silently does
    nothing for an empty path, so a call site can pass a canceled dialog's
    return value without guarding it — canceling must not disturb history.
    """
    _check(workflow)
    if not path:
        return None
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    if not folder:
        return None
    folder = os.path.abspath(folder)
    data, paths = _read()
    got = [p for p in (paths.get(workflow) or []) if isinstance(p, str)] \
        if isinstance(paths.get(workflow), list) else []
    got = [p for p in got if os.path.normcase(p) != os.path.normcase(folder)]
    got.insert(0, folder)
    del got[HISTORY:]
    paths[workflow] = got
    _session[workflow] = got
    _write(data, paths)
    return folder


def forget(workflow=None):
    """Drop one workflow's history, or every workflow's. For a settings pane
    and for tests, which must not inherit a developer's real directories."""
    data, paths = _read()
    if workflow is None:
        paths = {}
        _session.clear()
    else:
        _check(workflow)
        paths.pop(workflow, None)
        _session.pop(workflow, None)
    _write(data, paths)


#: Workflows with no file dialog behind them yet. Kept as data so a test can
#: assert the *rest* are all wired — a call site that quietly stops passing
#: `initialdir` is the exact regression this module exists to prevent, and it
#: is invisible in a screenshot.
#: Declared workflows nothing calls yet. **`import` and `build.iso` left
#: this list on 2026-08-18**, when the Explorer's Disc tab became the
#: first surface to replace a file inside an image: its source dialog is
#: an import and its output dialog builds a disc.
UNWIRED = ("open.executable", "build.patch")


def unwired():
    return tuple(k for k in UNWIRED if k in DESCRIPTIONS)


def summary():
    """`[(workflow, description, directory or "")]` in `WORKFLOWS` order.

    What a settings pane renders, and what makes the separation visible: a user
    who reports that "it forgets where I was" can be shown eleven independent
    answers instead of one.
    """
    _data, paths = _read()
    out = []
    for key, description in WORKFLOWS:
        got = paths.get(key) or []
        if isinstance(got, str):
            got = [got]
        out.append((key, description, got[0] if got else ""))
    return out
