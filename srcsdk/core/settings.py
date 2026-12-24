"""
srcsdk.core.settings — the one owner of `settings.json`.

    settings.read()                       every setting
    settings.update({"theme": "dark"})    merge and write
    settings.remember_file(path)          the recently-opened list
    settings.rendering_enabled()          the viewport toggle

WHY THIS EXISTS
---------------
`settings.json` had **three writers** — `core.theme.save_choice`,
`core.recent._write` and `tools.explorer_gui.set_viewer_pref` — each with its
own read-modify-write. That is one fact with three owners, and it is the exact
precondition for losing a setting: two of them read the file, one writes, the
other writes, and the first write is gone. Nothing had lost one yet, which is
the only reason it had survived; adding a recent-files list and a rendering
toggle as a fourth and fifth writer would have made it a matter of time.

So there is one reader, one writer, and one merge. `theme` and `recent`
delegate here, and a test asserts they no longer serialize anything
themselves — because a rule kept by discipline is a rule that will be broken.

WHAT IS DELIBERATELY NOT HERE
-----------------------------
**`core.recent` is not folded in.** It is per-workflow *directory* memory with
a closed vocabulary of workflows, and its whole design argument is that
workflows never leak into each other — *"open a track"* must not be shown the
directory *"build an ISO"* last used. A recently-opened-**files** list is a
different question with a different shape, and bending one into the other
would destroy the property that makes the first one useful. It stores its data
through this module; it keeps its own model.

**No path is normalized, resolved or made absolute.** A recent-files entry is
whatever string opened the file, which for a disc-resident asset is a
`core.discfs` locator and not a path at all. Canonicalizing would turn
`image!/A/B.BGD` into nonsense.

TWO PROCESSES SHARE THIS FILE
-----------------------------
Register row **RC-P9**, brief §77: two Explorer instances may run at once and
**shared settings are the design** — one person, one preference store. What is
not the design is a *torn* file. Until 2026-09-07 `update` opened the target
`"w"`, which truncates first and writes second: a reader between those two
moments sees zero bytes or half a document, and a process killed between them
leaves the person's settings destroyed. `read` was written to survive that
(*"a settings file that has been corrupted -- by a crash mid-write ..."*), and
surviving a defect is not the same as not having it.

So the write is now **atomic**: a temporary file in the *same directory* — the
same directory because `os.replace` is only atomic within one filesystem —
flushed, and moved over the target with :func:`os.replace`, which replaces an
existing file in one step on POSIX and on Windows. A crash before the replace
leaves the previous file whole; a crash after it leaves the new one whole; a
reader never sees a third thing. The temporary carries this process's pid so
two instances writing at the same moment cannot each be the other's scratch
file.

**And the merge is locked.** One owner in one process was never enough for
two *processes*: measured 2026-09-07 with two packaged instances, one of them
wrote a recent entry and read the list back without its own entry in it,
because the other had read the file before that write and replaced it after.
Nothing was corrupted; an entry was lost, which a person meets as *"I opened
that file and Recent does not have it"*. `update` therefore holds a lock file
beside the target for the microseconds of one read-modify-write. That is not
the single-instance lock RC-P9 refuses — it is what lets two instances share
one store instead of overwriting each other.

**And a write that could not read does not write.** `read` answers `{}` for
four situations and three of them are a fine base for a merge — no file yet,
an empty file, a file nothing can parse. The fourth is not: `{}` because every
attempt to *open* it was refused means *I do not know what is in there*, and
replacing the file from that turns *I could not read it* into *there were no
settings*. `update` therefore asks `_read` for both answers and writes only on
the good one.

Layer 1. Reads and writes one settings file. Holds no application knowledge.

Stdlib-only, plus `core.atomicwrite` — the sibling that owns the commit.
"""
import io
import json
import os
import time

from . import atomicwrite

__all__ = ["path", "profile_root", "PROFILE_ROOT_ENV",
           "TEST_RUN_ENV", "RealProfileWrite", "test_run",
           "shell_state_root", "real_profile_roots", "refuse_real_profile",
           "read", "update", "get", "RecentEntry", "recent_files",
           "recent_entries", "remember_file", "clear_recent_files",
           "RECENT_MAX", "rendering_enabled", "set_rendering_enabled",
           "prune_recent_files", "forget_file", "reachable_root",
           "viewer_prefs", "set_viewer_pref"]

#: How many recently-opened files to keep. Overridable per user through the
#: `recent_files_max` setting — a constant a user cannot change is a
#: preference the developer took for themselves.
RECENT_MAX = 12

_RECENT = "recent_files"
_RECENT_MAX = "recent_files_max"
_RENDERING = "viewport_rendering"
_VIEWERS = "viewers"

#: The two keys a stored `recent_files` row carries. **A row used to be a bare
#: string**, and every settings file written before 2026-09-06 still holds
#: those; a row is a JSON object now so that a *when* can ride beside the
#: locator (RC-C19). MIGRATE, not a break: `_recent_rows` reads both shapes and
#: a row with no `opened` is a row whose time was never recorded, which is a
#: different thing from a time of zero and is drawn as such.
_LOCATOR = "locator"
_OPENED = "opened"


#: The one variable that moves this product's profile directory.
#:
#: **Why it exists** (register RC-P11, H-1): the SDK had no isolation switch
#: of its own. Its Tk tests construct the real `Explorer`, and `open_paths`
#: remembers what it opens, so a test run appended `recent_files` entries to
#: the person's own `%APPDATA%\\SRCExplorer\\settings.json` twice in one
#: sprint -- 2026-09-06 at 13:50 and, by the file's content, during Stage 1b.
#: The only guard was an operator remembering to redirect `APPDATA` before
#: the interpreter started, and a rule kept by discipline is a rule that will
#: be broken. The Qt shell already had `SRC_EXPLORER_ISOLATED`; this is the
#: same property on this side of the layering.
#:
#: It moves the **directory**, not the file name, because the profile holds
#: more than `settings.json`: `model.gamesource.cache_root` puts the unpacked
#: disc caches beside it, and isolating one without the other would send a
#: test's settings somewhere private and its 1.2 GB of cache to the person's
#: profile.
#:
#: Unset in the product, which resolves `%APPDATA%` exactly as before.
PROFILE_ROOT_ENV = "SRCSDK_PROFILE_ROOT"

#: **What marks a process as a test run**, for this module's resolution and
#: its guard. Measured 2026-12-11 (isolation lane): a test run launched with
#: `SRC_EXPLORER_ISOLATED=1` and `SRC_EXPLORER_STATE` set, but with the real
#: `APPDATA`, wrote the real profile from every SDK module that remembers a
#: folder (`test_vehicleauthorpanel`, `test_explorer_convert`,
#: `test_viewport_export`). Two facts made that possible: `srcsdk.tests` stood
#: down on the shell's flag alone, trusting a harness that only a `srcexplorer`
#: process ever runs, and this module knew nothing of the state root, so the
#: flag that says *isolated* moved nothing here. The flag is now read here
#: too, and so is the state root it travels with.
#:
#: * `SRC_EXPLORER_ISOLATED` (and its one-release legacy spelling): the shell
#:   harness's own marker, set by `suiterun.suite_env`, by
#:   `srcexplorer.testing.isolated_env.env` for every child, and by the task
#:   launchers.
#: * :data:`TEST_RUN_ENV`: set by `srcsdk.tests` at import in a process that
#:   runs tests, so every child a test starts inherits the marker even when
#:   it is handed no state root.
#:
#: **Not "`srcsdk.tests` is imported"**, although that looks like the obvious
#: third marker: product code imports it too (`model.trackcardinality`,
#: `knowledge.workflow`, `tools.b3capability` and `tools.generations` reach
#: `srcsdk.tests._corpus` or `_blender` lazily), and a product process that
#: did so would have every later settings write refused. The product sets
#: neither variable, so it resolves and writes exactly as before.
TEST_RUN_ENV = "SRCSDK_TEST_RUN"
#: A file of this name at the root of a clone says the same for every process
#: started from it, whichever module it imports first and whatever variables
#: were forgotten (`srcexplorer.testing.isolated_env.MARKER`).
CLONE_MARKER = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), ".always-isolated")
SHELL_ISOLATED_ENVS = ("SRC_EXPLORER_ISOLATED", "SRC_EXPLORER_NEXT_ISOLATED")
SHELL_STATE_ENVS = ("SRC_EXPLORER_STATE", "SRC_EXPLORER_NEXT_STATE")
SHELL_NO_ISOLATION_ENVS = ("SRC_EXPLORER_NO_ISOLATION",
                           "SRC_EXPLORER_NEXT_NO_ISOLATION")


class RealProfileWrite(RuntimeError):
    """A test run tried to write the person's own profile.

    **Not an `OSError`**, on purpose: :func:`update` turns an `OSError` into
    `False`, which a caller reads as *the disk refused*, and this is not a
    disk condition. It is a harness defect, and it has to be loud.
    """


def _env_set(names):
    return any((os.environ.get(name) or "").strip() for name in names)


def test_run():
    """Why this process counts as a test run, or `""` when it does not.

    See :data:`TEST_RUN_ENV` for the two markers. Read on every call, never
    cached: a parent may set a marker after this module was imported.
    """
    if _env_set(SHELL_ISOLATED_ENVS):
        return "SRC_EXPLORER_ISOLATED is set"
    if (os.environ.get(TEST_RUN_ENV) or "").strip() == "1":
        return "%s=1" % TEST_RUN_ENV
    if os.path.isfile(CLONE_MARKER):
        return "this clone is marked %s" % os.path.basename(CLONE_MARKER)
    return ""


def shell_state_root():
    """The test harness's state root this process was handed, or `""`.

    Only under a test run, and only when the shell's opt-out is not set:
    `srcexplorer.adapter.bootstrap` redirects `APPDATA` to
    `<state>/appdata` under exactly that condition, and this answer has to
    agree with it, or a `srcexplorer` process and an SDK child of the same
    run would write two different files.
    """
    if not test_run() or _env_set(SHELL_NO_ISOLATION_ENVS):
        return ""
    for name in SHELL_STATE_ENVS:
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    return ""


def profile_root():
    """The directory this product keeps its own state in.

    In this order, **resolved on every call** (never at import, so a test
    that sets its state root after importing this module is still obeyed):

    1. whatever :data:`PROFILE_ROOT_ENV` names;
    2. under a test run, `<state root>/appdata/SRCExplorer` -- the folder the
       shell harness redirects `APPDATA` to, so an SDK process started with
       the state root and the real `APPDATA` (a quick-gate child of the
       `srcsdk` suite, a lane's probe script, a child whose environment was
       rebuilt) writes where a `srcexplorer` process of the same run does;
    3. `%APPDATA%/SRCExplorer`, or its XDG equivalent -- the product.
    """
    override = (os.environ.get(PROFILE_ROOT_ENV) or "").strip()
    if override:
        return override
    state = shell_state_root()
    if state:
        return os.path.join(state, "appdata", "SRCExplorer")
    base = (os.environ.get("APPDATA")
            or os.path.join(os.path.expanduser("~"), ".config"))
    return os.path.join(base, "SRCExplorer")


def path():
    """`%APPDATA%/SRCExplorer/settings.json`, or its XDG equivalent."""
    return os.path.join(profile_root(), "settings.json")


def _known_roaming_folder():
    """The person's Roaming folder **as Windows knows it**, or `""`.

    Asked of the shell's known-folder API rather than of `APPDATA`, because
    `APPDATA` is the one thing a harness redirects, and a guard that read it
    would protect the redirected copy and not the real file.
    """
    if os.name != "nt":
        return ""
    try:
        import ctypes                                         # noqa: PLC0415
        from ctypes import wintypes                           # noqa: PLC0415

        class _GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

        # FOLDERID_RoamingAppData {3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}
        fid = _GUID(0x3EB685DB, 0x65F9, 0x4CF6,
                    (ctypes.c_ubyte * 8)(0xA0, 0x3A, 0xE3, 0xEF,
                                         0x65, 0x72, 0x9F, 0x3D))
        out = ctypes.c_wchar_p()
        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
        if shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None,
                                        ctypes.byref(out)) != 0:
            return ""
        try:
            return out.value or ""
        finally:
            ole32.CoTaskMemFree(out)
    except Exception:                                        # noqa: BLE001
        return ""


def real_profile_roots():
    """Every spelling of the person's own profile directory.

    The known Roaming folder, and `USERPROFILE\\AppData\\Roaming` (the
    reading `srcexplorer/tests/_env.py` and `adapter.bootstrap` use) -- or,
    off Windows, `~/.config`. Each with `SRCExplorer` joined. **Never from
    `APPDATA`**, for the reason :func:`_known_roaming_folder` gives.
    """
    bases = [_known_roaming_folder()]
    profile = (os.environ.get("USERPROFILE") or "").strip()
    if profile:
        bases.append(os.path.join(profile, "AppData", "Roaming"))
    if os.name != "nt":
        bases.append(os.path.join(os.path.expanduser("~"), ".config"))
    out = []
    for base in bases:
        if base:
            root = os.path.join(base, "SRCExplorer")
            if root not in out:
                out.append(root)
    return out


def _canon(where):
    """`where`, absolute and case-folded, with its **directory** resolved.

    **The file itself is never opened.** `os.path.realpath` of a file on
    Windows opens a handle on it, and a handle held on the settings file at
    the moment another instance runs `os.replace` over it can make that
    replace fail, which `update` reports as `False` and a caller as a lost
    setting. Measured 2026-12-11 as a precaution rather than a cause: under
    the same machine load, `test_settingsatomic`'s four-writer storm lost keys
    in 5 of 5 runs on the code before this guard existed, 2 of 5 with the
    file resolved, and 3 of 5 with only the folder resolved, so neither
    spelling is the loss; this one simply holds no handle on the file. The
    folder is resolved so a link cannot walk a write around the guard.
    """
    folder, name = os.path.split(os.path.abspath(where))
    return os.path.normcase(os.path.join(os.path.realpath(folder), name))


def refuse_real_profile(target):
    """Raise :class:`RealProfileWrite` if a test run is about to write
    `target` inside the person's own profile. Writes nothing, reads nothing.

    **How it knows.** :func:`test_run` says whether this is a test run;
    :func:`real_profile_roots` says where the real profile is, without
    reading `APPDATA`. Outside a test run this returns at once, so the
    product, launched normally, writes `%APPDATA%\\SRCExplorer\\settings.json`
    exactly as it always has.
    """
    why = test_run()
    if not why:
        return
    here = _canon(target)
    for root in real_profile_roots():
        base = _canon(root)
        try:
            inside = os.path.commonpath([here, base]) == base
        except ValueError:                  # another drive: not inside
            inside = False
        if inside:
            raise RealProfileWrite(
                "refusing to write %s: this process is a test run (%s) and "
                "that is the person's own profile. Give the run a state root "
                "(SRC_EXPLORER_STATE or %s) and pass it to every child."
                % (target, why, PROFILE_ROOT_ENV))


#: How many times a read retries when the file cannot be opened at all, and
#: how long it waits between tries. **Measured, not guessed** (register
#: RC-P9): with two instances writing, a reader on Windows meets
#: `PermissionError` — a sharing violation while `os.replace` is swapping the
#: file — about once in a few hundred reads, and it clears within a
#: millisecond. Four tries over ~6 ms is far more than that and far less than
#: anything a person could see.
READ_RETRIES = 4
READ_BACKOFF = 0.002


def read(path=None):
    """Every setting, or `{}`.

    **Never raises and never deletes.** A settings file that has been corrupted
    -- by a crash mid-write, by an editor, by a disk error — reads as empty so
    the application starts, and is *left alone* so a person can look at it.
    Rewriting it on read would destroy the evidence of whatever went wrong.

    **A read that could not open the file is retried** (register RC-P9, brief
    §77). Two instances share this file by design, and since the write became
    atomic the only moment a reader can be refused is the instant `os.replace`
    swaps it — Windows answers `PermissionError` there. Measured 2026-09-07
    with four writers and one reader: 1 of 519 reads. Returning `{}` for that
    instant would tell the second window that the person has no settings at
    all, which is the same wrong answer a torn file used to give, arriving by
    a different route. A file that is *unparsable* is still `{}` at once: it
    is a state that will not clear by waiting, and waiting on it would delay
    the window for a fault a retry cannot fix.
    """
    data, _ok = _read(path or globals()["path"]())
    return data


def _read(target):
    """`(settings, could I read it)` — what :func:`read` hides and
    :func:`update` must not.

    **The two answers `read` folds together are different for a writer.**
    `{}` because the file is not there yet, or holds nothing, or holds
    something no reader can parse, is a fine base for a merge. `{}` because
    every attempt to *open* it was refused is not: merging onto that and
    replacing the file destroys every setting the person had. `update` writes
    only when `ok`.

    Measured 2026-09-07, and by this module's own two-instance test rather
    than by argument: with a reader opening the file about thirty thousand
    times while two instances wrote it, a writer's own read was refused often
    enough to lose a scalar key — `theme` was gone from a file that had it a
    moment earlier.
    """
    for attempt in range(READ_RETRIES):
        try:
            with io.open(target, encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            # **Not retried.** There is no settings file until the first
            # write, which is every first run, and waiting 6 ms on the way to
            # the window for a condition that is normal would be paying for
            # the rare case in the common one.
            return {}, True
        except OSError:
            if attempt + 1 >= READ_RETRIES:
                return {}, False
            time.sleep(READ_BACKOFF)
            continue
        except Exception:                                    # noqa: BLE001
            # Unparsable. `{}` *is* the answer, and the file is left alone so
            # a person can look at it; a writer may replace it, because a
            # document nothing can parse is not settings anybody still has.
            return {}, True
        return (data if isinstance(data, dict) else {}), True
    return {}, False


#: The suffix a half-written settings file carries while it is being written.
#: Named here so a test can assert that nothing is left behind, and so a
#: person who finds one knows what it is.
TEMP_SUFFIX = ".writing"


def _write_atomically(target, data):
    """Serialize `data` over `target` in one step, or leave `target` alone.

    **A thin JSON wrapper over :func:`core.atomicwrite.staged`**, which is the
    one owner of the commit for the whole SDK now. The properties are the
    ones this function had and no others: the temporary lives in the target's
    own directory (`os.replace` is atomic only within one filesystem, and
    `%TEMP%` is often another) and carries this process's pid, so two Explorer
    instances writing in the same moment cannot use one scratch name; `flush` +
    `fsync` before the replace, because a rename that beats its own data to the
    disc is a rename that can still lose the file it replaced; and the scratch
    file is removed on `BaseException`, not `Exception`, because the
    interesting case is the one a test simulates by interrupting.

    **The name stays bound and the suffix stays `".writing"`**, and that is not
    housekeeping: `srcsdk/tests/test_settingsatomic.py:605-615` monkeypatches
    this attribute by name, `:127` and `:355` bind :data:`TEMP_SUFFIX`, and
    `srcexplorer/tests/test_two_instances.py:391-394` asserts both. Both
    modules declare PROVES claims `two-instances/no-cross-feed` and RC-P9, so
    unbinding either would weaken a certified claim silently rather than fail.

    **The bytes do not move, and neither does the failure channel.** The
    serializer still writes straight into the handle — `json.dump(data, fh,
    indent=1)`, the same call with the same arguments — rather than being
    handed a finished string, because
    `srcsdk/tests/test_settingsatomic.py:194-232` plants its crash *inside*
    `json.dump` and a wrapper that serialized first would have quietly
    disarmed that test instead of failing it. `staged` leaves `newline=None`,
    the default these files were already written with, so a settings file
    rewritten by this version is byte-identical to one rewritten by the last.

    Register **RC-P9**. Raises `OSError` like the write it replaces.
    """
    with atomicwrite.staged(target, suffix=TEMP_SUFFIX,
                            encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)


#: The lock file a writer holds while it reads, merges and replaces, and how
#: long another writer waits for it. **This is not a single-instance lock.**
#: Register RC-P9 refuses one of those — the brief asks for two instances to
#: coexist — and this is the opposite: it is held for the microseconds of one
#: read-modify-write and it is what *lets* them coexist.
LOCK_SUFFIX = ".lock"
LOCK_TIMEOUT = 2.0
LOCK_POLL = 0.001
#: A lock older than this belonged to a process that died holding it, and a
#: settings file nobody may ever write again is worse than a race. Broken with
#: a message rather than waited on forever.
LOCK_STALE = 5.0


def _hold(target):
    """Take the write lock for `target`, or say it could not be taken.

    Returns the lock path when this call created it, `""` when it gave up.
    **Giving up still writes**: a person's preference must not be lost
    because a lock file could not be made on a read-only directory or a
    filesystem with no exclusive create. The unlocked path is exactly what
    this module did before, so the worst case is the old behavior.
    """
    lock = target + LOCK_SUFFIX
    deadline = time.time() + LOCK_TIMEOUT
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):
            # **`PermissionError` is a taken lock too, on Windows.**
            # `os.remove` marks a file for deletion and the name lingers
            # until the last handle closes; an exclusive create against a
            # name in that state answers ERROR_ACCESS_DENIED, not
            # ERROR_FILE_EXISTS. Measured 2026-09-07: treating it as *the
            # lock cannot be made here* and writing unlocked left 1 of 80
            # concurrent keys lost; treating it as *somebody has it* leaves
            # none.
            try:
                age = time.time() - os.path.getmtime(lock)
            except OSError:
                age = 0.0
            if age > LOCK_STALE:
                try:
                    os.remove(lock)
                except OSError:
                    pass
                continue
            if time.time() > deadline:
                return ""
            time.sleep(LOCK_POLL)
            continue
        except OSError:
            return ""
        os.close(handle)
        return lock


def _release(lock):
    """Give the lock back. **Retried**: a removal that lost to a virus
    scanner or an indexer would leave every later writer waiting out
    :data:`LOCK_TIMEOUT` before writing unlocked, which is the slow shape of
    the defect the lock exists to remove."""
    if not lock:
        return
    for _attempt in range(5):
        try:
            os.remove(lock)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(LOCK_POLL)


def update(values, path=None):
    """Merge `values` into the file and write it. Returns True on success.

    Read-modify-write in **one** place, which is the whole point: every other
    module calls this instead of doing its own.

    **And the read-modify-write is locked** (register RC-P9, brief §77). One
    owner in one process was never enough for two *processes*: measured
    2026-09-07 with two packaged instances, one of them opened a file, wrote
    its recent entry, and read the list back **without its own entry in it**
    — the other instance had read the file before that write and replaced it
    after. Nothing was corrupted; an entry was simply lost, which is what a
    person sees as *"I opened that file and Recent does not have it"*.

    The lock is a file beside the target, held for the microseconds of one
    merge, and it is **not** the single-instance lock the row refuses: it is
    what lets two instances share one store instead of overwriting each
    other. A writer that cannot take it writes anyway, because the old
    behavior is a better worst case than a lost preference.

    The write itself is atomic (:func:`_write_atomically`): a reader must
    never see a truncated file.

    **Under a test run, a target inside the person's own profile raises
    :class:`RealProfileWrite`** before the lock file or anything else is
    made (:func:`refuse_real_profile`).
    """
    target = path or globals()["path"]()
    refuse_real_profile(target)
    lock = _hold(target)
    try:
        data, ok = _read(target)
        if not ok:
            # **A write that could not read is a write that would delete.**
            # Merging onto `{}` and replacing the file turns *I could not
            # open it* into *there were no settings*, which is the loss this
            # whole row is about, arriving by the last route left open.
            return False
        data.update(values)
        _write_atomically(target, data)
        return True
    except OSError:
        return False
    finally:
        _release(lock)


def get(key, default=None, path=None):
    return read(path).get(key, default)


# ------------------------------------------------------------ recent files --
class RecentEntry(object):
    """One remembered file: what it was, whether it is still there, and a
    label that distinguishes it from another file of the same name."""

    __slots__ = ("locator", "exists", "label", "detail", "opened")

    def __init__(self, locator, exists, label, detail, opened=""):
        self.locator = locator
        self.exists = exists
        self.label = label
        self.detail = detail
        #: When this file was last opened, `"YYYY-MM-DDTHH:MM:SS"` local, or
        #: `""` for a row remembered before the column existed. **Empty is
        #: "never recorded", not "a long time ago"** — a *when* column draws
        #: the difference rather than inventing a date, which is the same
        #: distinction `absence-is-not-measurement` draws everywhere else.
        self.opened = opened or ""

    def __repr__(self):
        return "<RecentEntry %s%s>" % (self.label,
                                       "" if self.exists else " (missing)")


def _recent_rows(path=None):
    """`[(locator, opened)]` as stored, most recent first. **Reads both
    shapes**: a bare string is a row written before `opened` existed, and a
    row whose object has no `opened` is one written by hand or by a build in
    between. Anything else in the list is dropped rather than guessed at."""
    rows = read(path).get(_RECENT)
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows:
        if isinstance(row, str):
            if row:
                out.append((row, ""))
            continue
        if isinstance(row, dict):
            locator = row.get(_LOCATOR)
            when = row.get(_OPENED)
            if isinstance(locator, str) and locator:
                out.append((locator, when if isinstance(when, str) else ""))
    return out


def _store_recent(rows, path=None):
    """Write `[(locator, opened)]` in the current shape."""
    update({_RECENT: [{_LOCATOR: locator, _OPENED: when}
                      for locator, when in rows]}, path)


def recent_files(path=None):
    """The remembered locators, most recent first.

    Still a list of strings: a caller that wants the *when* asks
    `recent_entries`, and the twelve call sites that want a path should not
    have to learn a row shape to keep working.
    """
    return [locator for locator, _when in _recent_rows(path)]


def remember_file(locator, path=None):
    """Record a file as just opened. Most recent first, no duplicates.

    Re-opening moves an entry to the top rather than adding a second, because
    a list in which one file appears three times is a list with a third of the
    history it claims. It also **restamps** it: the list is a history of
    openings, so the newest opening is the one the column reports.
    """
    if not locator:
        return
    rows = [row for row in _recent_rows(path) if row[0] != locator]
    rows.insert(0, (locator, time.strftime("%Y-%m-%dT%H:%M:%S")))
    limit = read(path).get(_RECENT_MAX) or RECENT_MAX
    _store_recent(rows[:int(limit)], path)


def clear_recent_files(path=None):
    """Empty the list and change nothing else."""
    update({_RECENT: []}, path)


def recent_entries(path=None):
    """`[RecentEntry]` — the list, with existence, labels and *when*.

    **A file that has moved is kept and marked, never dropped.** Dropping it
    silently discards the user's own history, and opening it raises out of a
    menu callback; saying *"APTL1.BGD -- missing"* lets them decide.
    """
    rows = _recent_rows(path)
    locators = [locator for locator, _when in rows]
    labels = _labels(locators)
    return [RecentEntry(locator, _exists(locator), labels[locator], locator,
                        when)
            for locator, when in rows]


def reachable_root(locator):
    """The volume or directory whose absence would explain a missing file.

    On Windows this is the drive letter's root; elsewhere the nearest existing
    ancestor. It is the difference between *"you deleted it"* and *"that drive
    is not plugged in"*, and those two want opposite treatment.
    """
    if not locator:
        return ""
    target = locator.split("!", 1)[0]
    drive, _rest = os.path.splitdrive(target)
    if drive:
        return drive + os.sep
    parts = os.path.dirname(os.path.abspath(target))
    return parts or os.sep


def prune_recent_files(path=None):
    """Drop entries whose file is gone **and whose volume is present**.

    Returns how many were removed.

    **Both halves of that condition are load-bearing.** Leaving a dead entry
    for ever is the complaint this closes: an alpha tester's list was six
    temporary directories that stopped existing when the process that made
    them ended, permanently grayed out, pushing their real files off the
    bottom. But a locator on an unplugged drive is not a dead entry — it is a
    file the user still has — and silently deleting somebody's history
    because a USB disc was out is worse than showing a row they cannot click.
    So a missing file on a *present* volume is pruned and a missing volume is
    kept and marked.
    """
    rows = _recent_rows(path)
    keep = [row for row in rows
            if _exists(row[0]) or not os.path.exists(reachable_root(row[0]))]
    if len(keep) != len(rows):
        _store_recent(keep, path)
    return len(rows) - len(keep)


def forget_file(locator, path=None):
    """Remove one entry. For the file that vanished between menu and click."""
    _store_recent([row for row in _recent_rows(path) if row[0] != locator],
                  path)


def _exists(locator):
    """Is this still openable? Understands a disc locator.

    A locator's image existing is not proof the entry inside it does, and
    walking a 4 GB image to draw a menu is not acceptable — so the image is
    what is checked, and the reason is here rather than in a comment nobody
    reads at the call site.
    """
    if not locator:
        return False
    if "!" in locator:
        try:
            from . import discfs
            parts = discfs.split(locator)
            return parts is not None
        except Exception:                                    # noqa: BLE001
            return False
    return os.path.exists(locator)


def _labels(rows):
    """`{locator: label}` — short, and unique within the list.

    A menu of six entries all reading `STREAMED.DAT` is a menu with one usable
    entry. The label grows leftwards one path component at a time until the
    names in the list are distinct, so the common case stays short and the
    ambiguous case stays usable. **Only as much path as it takes** — the brief
    asks not to store or show more filesystem detail than is needed.
    """
    out = {}
    for row in rows:
        out[row] = _tail(row, 1)
    depth = 1
    while depth < 8:
        counts = {}
        for label in out.values():
            counts[label] = counts.get(label, 0) + 1
        clashing = [r for r, label in out.items() if counts[label] > 1]
        if not clashing:
            break
        depth += 1
        for row in clashing:
            out[row] = _tail(row, depth)
    return out


def _tail(locator, depth):
    parts = locator.replace("\\", "/").rstrip("/").split("/")
    return "/".join(parts[-depth:]) if parts else locator


# -------------------------------------------------------- viewport toggle ---
def rendering_enabled(path=None):
    """Whether the 3D viewport draws. Defaults to **on**.

    Defaulting off would make a fresh install look broken; defaulting on and
    letting a user turn it off is the setting they asked for.
    """
    value = read(path).get(_RENDERING)
    return True if value is None else bool(value)


def set_rendering_enabled(enabled, path=None):
    update({_RENDERING: bool(enabled)}, path)


# ------------------------------------------------------------ viewer prefs --
def viewer_prefs(path=None):
    """`{facet: tab}` — which tab this user last used for each kind of data."""
    prefs = read(path).get(_VIEWERS)
    return dict(prefs) if isinstance(prefs, dict) else {}


def set_viewer_pref(facet, tab, path=None):
    prefs = viewer_prefs(path)
    if prefs.get(facet) == tab:
        return
    prefs[facet] = tab
    update({_VIEWERS: prefs}, path)
