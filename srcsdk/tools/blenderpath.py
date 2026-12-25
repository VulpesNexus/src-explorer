r"""
srcsdk.tools.blenderpath — where Blender actually is, and what a person can do
when SRC still cannot see it.

`tools.blendercap.blender_search` is one line over this module — `return
blenderpath.search()[:2]` — so there is exactly one answer to *where is
Blender* and one trail behind it. `blender_not_found_message` is the same
delegation, and `installed_versions` asks these routes too.

**Provenance.** Explorer Next `srcnext/blenderpath.py`, commits `a6876a1`
(the eight routes, the predicate, the diagnosis and the remedies) and
`98d4d3a` (every route writes a trail row even when it finds nothing).
Register rows RC-B1 and RC-B2; merge instruction
`SRC-Explorer-Next/docs/BLENDER_PATH_INTEGRATION.md` §2, §3, §5.

Why four routes were not enough
-------------------------------
`tools.blendercap` looks in four places and reports the trail, and one of those
four exists because **a PATH entry can be the executable rather than its
directory** — the finding of brief S11 (2026-08-28), on this same machine.

Measured again 2026-09-05, that fix cannot fire here:

    the machine's system PATH holds
        C:\Program Files\Blender Foundation\Blender 5.2\blender.exe
    and `os.environ["PATH"]`, inside a process that is already running,
    does not hold that entry at all.

**A process is handed PATH when it starts and never again.** Everything built
on `os.environ` — `shutil.which`, blendercap's rescan of PATH entries, every
`subprocess` call — is therefore answering about a snapshot, and the snapshot
can be hours old. Somebody who adds Blender to PATH *because SRC told them to*
and then presses the button again is in exactly that state: they did the thing
they were asked, and the program says no. That is the worst sentence this
product can produce, and it is the one this module exists to stop.

So this adds a fifth route — **the PATH Windows itself stores**, read out of
the two registry values the Environment Variables dialog edits — and four more
behind it (the uninstall entry, the `.blend` association, Steam, and a PATH
entry that is a Blender executable under any name). It also answers the
question the trail could not: *is this a machine with no Blender, or a program
with an old copy of PATH?* Those need different sentences and one of them is
solved by closing a window.

The order, and why it is not blendercap's
-----------------------------------------
blendercap searches BLENDER, PATH, PATH-entry, then the installer's folders,
and its own comment says the folders are "searched last and never instead of
PATH — somebody who put a particular build on PATH means that build." **On this
machine that principle was already broken**, because the live PATH could not be
seen: the answer came from the installer glob while PATH named a build the
process could not read. Here the live PATH is consulted *before* any guess, so
the stated principle and the code agree again.

    0  setting          the Blender this person chose inside the product
    1  BLENDER          the environment variable, a file or a folder
    2  PATH             `shutil.which` — the ordinary case, and the fastest
    3  PATH entry       an entry that IS a Blender executable
    4  live PATH        what the registry holds, whoever this process is
    5  installed        the folders an installer uses, newest first
    6  uninstall entry  `InstallLocation`, for an install somewhere else
    7  .blend           whatever opens a .blend file today
    8  Steam            every library folder Steam declares

Route 0 was added by the reconciliation (register RC-C10). The Qt shell had
been honoring its own *Blender* setting by writing `BLENDER` into its
process's `os.environ`, which is a fix with the lifetime and the reach of one
process: every other SDK caller — the Tk Explorer, `sdkaudit`, a script —
searched on without asking what the person had chosen. The setting is a
stored path like any other and it is now a route like any other.

Every route verifies with one `isfile` and every route appends to the trail,
including the ones that found nothing: *"Blender was not found"* with nothing
behind it is a dead end, and the trail is the product.

Route 7 earns its place by being wrong here, which is the point of verifying:
this machine's `.blend` association names `Blender 3.2\blender-launcher.exe`,
a version that was uninstalled and a launcher that would not run a `--python`
script even if it existed. It contributes a miss with a reason, not an answer.

Why this never writes PATH
--------------------------
It offers to write **`BLENDER`**, a variable that does not exist until SRC
creates it, and it will not append to PATH under any circumstance. That is a
deliberate refusal and this machine is the argument for it — its real PATH,
read out of the registry today:

    system PATH      45 entries, one of which is the literal string `%PATH%`
    user PATH        28 entries
    entries that are not folders   `C:\Users\<user, cut short>`, `C:\Users\<user>\AppDat`,
                                   and the `blender.exe` above

The `%PATH%` entry is a self-reference: every process that starts expands it
into a copy of the PATH it inherited, which is why this session's PATH has 136
entries built out of 73. A program that appends to a value in that state can
duplicate a few thousand characters, and PATH has a length at which Windows
starts dropping the tail — so an "automatic PATH update" that goes wrong takes
out things that have nothing to do with Blender or SRC. **Setting a new
variable cannot do that; editing PATH can.** For anybody who wants PATH edited
anyway, `open_environment_editor()` opens the dialog that owns it, and
`PATH_STEPS` is the exact sequence with the exact text to paste.

Stdlib only, no I/O outside the registry and one `isfile` per candidate,
and nothing here writes anything unless a caller asks it to by name.
"""
import collections
import os
import re
import shutil
import subprocess

try:                                                        # pragma: no cover
    import winreg
except ImportError:                                         # pragma: no cover
    winreg = None

from . import blendercap

WINDOWS = os.name == "nt"

#: What Blender's own launcher is called. It sits beside `blender.exe` in every
#: Windows install and is deliberately **not** a launch target: it re-launches
#: and returns, so a `--python` script handed to it never runs (blendercap says
#: the same thing and owns the reason). It is recognized here only so that a
#: PATH entry or a file association naming it can be answered with the
#: `blender.exe` beside it instead of with silence.
LAUNCHER = "blender-launcher.exe"

#: The two registry values Windows' *Environment Variables* dialog edits, in
#: the order Windows composes them into a new process. `HKCU` first is this
#: module's choice and not Windows' — a per-user Blender is the one a person
#: chose, and it is also the only one SRC could ever offer to write.
USER_ENVIRONMENT = ("HKCU", "Environment")
MACHINE_ENVIRONMENT = ("HKLM",
                       r"SYSTEM\CurrentControlSet\Control\Session Manager"
                       r"\Environment")
ENVIRONMENT_SCOPES = (USER_ENVIRONMENT, MACHINE_ENVIRONMENT)

#: The variable SRC offers to set for an account. Not PATH — see the module
#: docstring. Route 1 reads it before anything else, so setting it is a
#: complete fix and not a hint. **Spelled once, here**: `blendercap` used to
#: hold the literal in two of its own functions and now reads this name, which
#: is what the SDK's one-spelling rule asks of a string that crosses a read.
VARIABLE = "BLENDER"

#: The settings-file key an Explorer stores a chosen Blender under, and the
#: proof of concept's spelling of the same key, read for one release.
#:
#: **The key is the second shell's, and it is the same file** — the Qt
#: shell's `Preferences` is a facade over `core.settings`, exactly as
#: `patchersentences.SETTING` already is for the patcher. Before this route
#: existed the shell honored the setting by writing `BLENDER` into its own
#: `os.environ` (`settings_catalog.apply_environment`), which is a fix that
#: reaches only the process that did it: the Tk Explorer, `sdkaudit`, a
#: script, and every other SDK caller searched on without ever asking what
#: the person had chosen. One executable, one place it is written down
#: (register RC-C10).
SETTING_KEY = "srcexplorer.blender.executable"
LEGACY_SETTING_KEY = "explorer_next.blender.executable"

#: What the trail says when the `BLENDER` variable names a file that is not
#: called what Blender calls itself. **The variable route is permissive on
#: purpose** — a person typed that path and may have renamed the executable —
#: but taking somebody at their word silently is how a truncated PATH entry
#: came to be reported as a Blender (`blender_at`). So it is accepted *and*
#: said, in the trail, where the answer is read.
VARIABLE_UNNAMED = ("%s is not what Blender calls its executable; SRC is "
                    "taking you at your word because you named this file "
                    "yourself. Every route SRC scans on its own requires the "
                    "name.")

#: The dialog that owns PATH, and the one command that opens it directly.
#: `sysdm.cpl` alone opens System Properties and leaves the person three clicks
#: away; this entry point is the Environment Variables window itself.
EDITOR_COMMAND = ("rundll32.exe", "sysdm.cpl,EditEnvironmentVariables")

#: What to do in that window, for somebody who would rather edit PATH than let
#: SRC set a variable. Written as steps because *"add Blender to your PATH"* is
#: the instruction people have already followed when they arrive here.
PATH_STEPS = (
    "Under **User variables for you**, select **Path** and press **Edit…**.",
    "Press **New** and paste the folder below. It is the folder that holds "
    "blender.exe, not blender.exe itself — Windows searches folders.",
    "Press **OK** on all three windows. Nothing already open will notice.",
    "Close SRC and open it again. A program is handed PATH when it starts, "
    "so this is the step that is usually missed.",
)

WHERE_TO_GET_BLENDER = "https://www.blender.org/download/"


# ---- what the machine's PATH actually says ---------------------------------
class PathEntry(collections.namedtuple("PathEntry", "scope raw path kind")):
    """One entry of the stored PATH, and what is at it right now.

    `raw` is the text as stored (which may hold `%VARIABLES%`); `path` is that
    text expanded. `kind` is `folder`, `file` or `missing` — measured, never
    assumed, because an entry that is a **file** is the case that started all
    of this and an entry that is `missing` is the case a person cannot see by
    reading their own PATH.
    """

    __slots__ = ()

    @property
    def exists(self):
        return self.kind in ("folder", "file")


def _hive(scope):
    if winreg is None:
        return None
    return {"HKCU": winreg.HKEY_CURRENT_USER,
            "HKLM": winreg.HKEY_LOCAL_MACHINE}.get(scope)


def registry_value(scope, subkey, name):
    """`(value, kind)` from the registry, or `("", None)`. Never raises."""
    hive = _hive(scope)
    if hive is None:
        return "", None
    try:
        with winreg.OpenKey(hive, subkey) as key:
            value, kind = winreg.QueryValueEx(key, name)
            return ("" if value is None else str(value)), kind
    except OSError:
        return "", None


def _classify(path):
    if not path:
        return "missing"
    if os.path.isdir(path):
        return "folder"
    if os.path.isfile(path):
        return "file"
    return "missing"


def stored_path(scopes=ENVIRONMENT_SCOPES):
    """Every PATH entry Windows has **stored**, whatever this process holds.

    This is the value the Environment Variables dialog shows and the value a
    newly started program will be given. Empty off Windows, and empty rather
    than raising when the key cannot be read — a discovery route may not be
    the thing that fails.
    """
    out = []
    for scope, subkey in scopes:
        raw, _kind = registry_value(scope, subkey, "Path")
        if not raw:
            continue
        for entry in raw.split(os.pathsep):
            entry = entry.strip().strip('"')
            if not entry:
                continue
            expanded = os.path.expandvars(entry)
            if os.pathsep in expanded:
                # A self-referential entry — `%PATH%` inside PATH. It expands
                # to this process's whole PATH, which is already searched, and
                # letting it through would multiply the trail by seventy.
                continue
            out.append(PathEntry(scope, entry, expanded, _classify(expanded)))
    return tuple(out)


def process_path():
    """This process's PATH, as it was handed over when the process started."""
    return tuple(e.strip().strip('"')
                 for e in (os.environ.get("PATH", "") or "").split(os.pathsep)
                 if e.strip())


def _same(a, b):
    return os.path.normcase(os.path.normpath(a.rstrip("\\/"))) == \
        os.path.normcase(os.path.normpath(b.rstrip("\\/")))


def unseen(scopes=ENVIRONMENT_SCOPES):
    """Stored PATH entries this process was not given. Usually `()`.

    A non-empty answer is not a fault: it means the machine's PATH changed
    after this program started, which is what happens when somebody follows
    the instructions. It is the difference between *"there is no Blender"* and
    *"close this window and open it again"*.
    """
    live = process_path()
    return tuple(entry for entry in stored_path(scopes)
                 if not any(_same(entry.path, seen) for seen in live))


def blenders_on_path(scopes=ENVIRONMENT_SCOPES):
    """Every Blender the **stored** PATH names, seen or unseen by us.

    `(entry, executable)` pairs, in PATH order.
    """
    out = []
    for entry in stored_path(scopes):
        found = _blender_at(entry.path)
        if found:
            out.append((entry, found))
    return tuple(out)


#: What Blender calls its own executable, lower-cased for comparison.
EXECUTABLE_NAMES = tuple(n.lower() for n in blendercap.BLENDER_EXECUTABLES)


def blender_at(path, named=True):
    r"""The Blender at `path`, or `""`. A folder, or the executable itself.

    `named=True` is the **strict** reading and it is what every scanned route
    uses: the file has to be called what Blender calls itself. `named=False`
    is `blendercap`'s permissive reading, which is right for the `BLENDER`
    variable — a person named that file themselves and may call it what they
    like.

    **The strict reading is not optional for a scan, and that is measured.**
    The permissive reading returns any path that is a file: right when
    somebody typed it, wrong the moment a loop hands it every entry of a PATH.
    This machine's stored PATH holds `C:\Users\<user>\AppDat` — a truncated
    entry that happens to name a file, still there when this landed (measured
    2026-09-06: of 72 stored entries, two are files and one of them is that
    one) — and the first run of this module answered, in a sentence,

        SRC found Blender at C:\Users\<user>\AppDat.

    having verified nothing but existence. The permissive predicate was safe
    inside `blendercap` only because the route around it looked at PATH entries
    whose *text* contained "blender", which is a filter on the spelling of a
    folder rather than on what the file is. **Widening the scan without
    narrowing the predicate is the whole defect**, and `blendercap`'s own
    route 3 would have accepted `C:\my-blender-notes\todo.txt` until this
    landed.

    A `blender-launcher.exe` is answered with the `blender.exe` beside it. The
    launcher re-launches and returns, so a `--python` script handed to it never
    runs; `blendercap.BLENDER_EXECUTABLES` owns that reason and states it.

    **One predicate, in one place.** The reading itself lives in
    `blendercap.executable_at`, which every caller of either module reaches;
    this function adds only the launcher redirection. A second copy of *what
    counts as a Blender* is the defect the strict reading exists to close.
    """
    candidate = os.path.expandvars(str(path or "")).strip().strip('"')
    if not candidate:
        return ""
    if os.path.isfile(candidate) and \
            os.path.basename(candidate).lower() == LAUNCHER:
        return blendercap.executable_at(os.path.dirname(candidate), named=named)
    return blendercap.executable_at(candidate, named=named)


def _blender_at(path):
    """The strict reading, which is what everything in this module scans."""
    return blender_at(path, named=True)


# ---- the routes blendercap does not have -----------------------------------
def uninstall_locations():
    """`InstallLocation` of every installed program whose name says Blender.

    The three folders `blendercap.INSTALL_GLOBS` knows are where an installer
    puts Blender **by default**; this is where it went when somebody changed
    the folder, and Windows records that whether or not the path is ordinary.
    """
    if winreg is None:
        return ()
    subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    out = []
    for scope in ("HKLM", "HKCU"):
        hive = _hive(scope)
        if hive is None:
            continue
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for index in range(count):
                    try:
                        name = winreg.EnumKey(key, index)
                        with winreg.OpenKey(key, name) as entry:
                            shown = str(winreg.QueryValueEx(
                                entry, "DisplayName")[0])
                            if "blender" not in shown.lower():
                                continue
                            where = str(winreg.QueryValueEx(
                                entry, "InstallLocation")[0])
                            if where:
                                out.append((shown, where))
                    except OSError:
                        continue
        except OSError:
            continue
    return tuple(out)


def association_command():
    """Whatever opens a `.blend` file on this machine, as a path or `""`.

    **Verified like everything else, and it is wrong here.** This machine's
    association names `Blender 3.2\\blender-launcher.exe`: a version that has
    been uninstalled and a program that re-launches rather than running a
    script. It yields nothing, and that is the route working.
    """
    if winreg is None:
        return ""
    for scope, subkey in (("HKCU", r"Software\Classes\blendfile\shell\open"
                                   r"\command"),
                          ("HKLM", r"SOFTWARE\Classes\blendfile\shell\open"
                                   r"\command")):
        hive = _hive(scope)
        if hive is None:
            continue
        try:
            with winreg.OpenKey(hive, subkey) as key:
                command = str(winreg.QueryValueEx(key, "")[0])
        except OSError:
            continue
        if not command:
            continue
        # `"C:\...\blender-launcher.exe" "%1"` — the first quoted token.
        match = re.match(r'\s*"([^"]+)"', command) or \
            re.match(r"\s*(\S+)", command)
        if match:
            return match.group(1)
    return ""


_STEAM_LIBRARY = re.compile(r'"path"\s*"([^"]+)"')


def steam_folders():
    """Every Steam library folder Steam declares, as `steamapps/common`.

    Blender ships on Steam and lands in a library that may be on any drive, so
    a glob over Program Files cannot reach it. Steam records its libraries in
    one file and this reads that file rather than guessing at drive letters.
    """
    roots = []
    for scope, subkey, name in (
            ("HKCU", r"Software\Valve\Steam", "SteamPath"),
            ("HKLM", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")):
        got, _kind = registry_value(scope, subkey, name)
        if got:
            roots.append(got.replace("/", os.sep))
    for guess in (r"%ProgramFiles(x86)%\Steam", r"%ProgramFiles%\Steam"):
        expanded = os.path.expandvars(guess)
        if "%" not in expanded:
            roots.append(expanded)
    out = []
    seen = set()
    for root in roots:
        libraries = [root]
        manifest = os.path.join(root, "steamapps", "libraryfolders.vdf")
        try:
            with open(manifest, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            text = ""
        libraries.extend(m.replace("\\\\", "\\")
                         for m in _STEAM_LIBRARY.findall(text))
        for library in libraries:
            folder = os.path.join(library, "steamapps", "common", "Blender")
            key = os.path.normcase(folder)
            if key in seen:
                continue
            seen.add(key)
            out.append(folder)
    return tuple(out)


# ---- the search ------------------------------------------------------------
#: The route names, as they appear in the trail. The first four are
#: `blendercap.blender_search`'s own words and are repeated verbatim so that a
#: reader of either trail is reading the same vocabulary.
#: Route 0. Named `setting` because that is the word `RISK` and `remedies`
#: already use for it: the remedy *"Use this Blender"* stores this key, and a
#: remedy whose result no route reads would be an offer the product cannot
#: keep.
SETTING_ROUTE = "setting"
ENV_ROUTE = "BLENDER"
PATH_ROUTE = "PATH"
ENTRY_ROUTE = "PATH entry"
LIVE_ROUTE = "live PATH"
INSTALLED_ROUTE = "installed"
UNINSTALL_ROUTE = "uninstall entry"
ASSOCIATION_ROUTE = ".blend"
STEAM_ROUTE = "Steam"
ROUTES = (SETTING_ROUTE, ENV_ROUTE, PATH_ROUTE, ENTRY_ROUTE, LIVE_ROUTE,
          INSTALLED_ROUTE, UNINSTALL_ROUTE, ASSOCIATION_ROUTE, STEAM_ROUTE)


def setting_value(path=None):
    """The Blender this person chose, or `""`. Never raises.

    The new spelling wins; the proof of concept's is read for one release and
    written by nothing, so the first change to the setting retires it
    (register RC-C10, `reconciliation/SETTINGS_MIGRATION.md`).

    `path` is `core.settings`' own argument and exists here for the same
    reason it exists there: a test must be able to read a settings file it
    wrote rather than the person's.
    """
    try:
        from ..core import settings
    except Exception:                                        # noqa: BLE001
        return ""
    for key in (SETTING_KEY, LEGACY_SETTING_KEY):
        try:
            got = str(settings.get(key, "", path=path) or "").strip()
        except Exception:                                    # noqa: BLE001
            return ""
        if got:
            return got
    return ""


def search():
    """`(path, trail, route)` — the answer, every place looked, and which one.

    A superset of `blendercap.blender_search` in both directions: it can only
    find more, and its trail can only say more. Never raises.

    **Route 0 is the stored setting** (RC-C10). It sits above `BLENDER` for
    the same reason `patchersentences.patcher_path` puts its setting above
    `SRC_PATCHER`: a choice a person made inside the product outranks a
    variable their machine happens to carry, and the two can never disagree
    in the product anyway — the Qt shell publishes the setting into the
    variable at startup. Both readings are permissive, because both are paths
    a person typed.
    """
    trail = []

    def note(where, what, result):
        trail.append((where, str(what), str(result)))

    stored = (setting_value() or "").strip().strip('"')
    if stored:
        got = blender_at(stored, named=False)
        if got and not blender_at(stored, named=True):
            note(SETTING_ROUTE, stored,
                 "%s — %s" % (got, VARIABLE_UNNAMED % os.path.basename(got)))
        else:
            note(SETTING_ROUTE, stored,
                 got or "not a file, and holds no Blender executable")
        if got:
            return got, tuple(trail), SETTING_ROUTE
    else:
        note(SETTING_ROUTE, "not stored",
             "choose a Blender on the settings page to override everything "
             "below")

    configured = (os.environ.get(VARIABLE, "") or "").strip().strip('"')
    if configured:
        # Permissive: the person named this file, and `blendercap` has always
        # taken them at their word. Every route below it is strict.
        got = blender_at(configured, named=False)
        if got and not blender_at(configured, named=True):
            # Accepted, and said. The strict reading would refuse this file,
            # and a person who mistyped the variable has to be able to see
            # that from the trail rather than from a Blender that never opens.
            note(ENV_ROUTE, configured,
                 "%s — %s" % (got, VARIABLE_UNNAMED % os.path.basename(got)))
        else:
            note(ENV_ROUTE, configured,
                 got or "not a file, and holds no Blender executable")
        if got:
            return got, tuple(trail), ENV_ROUTE
    else:
        note(ENV_ROUTE, "not set",
             "set it to blender.exe to override everything below")

    for name in blendercap.BLENDER_EXECUTABLES:
        got = shutil.which(name)
        note(PATH_ROUTE, name, got or "not on this process's PATH")
        if got:
            return got, tuple(trail), PATH_ROUTE

    # An entry that IS an executable. Every entry is looked at, not only the
    # ones whose text says "blender": a build in `D:\tools\bl\blender.exe` is
    # on PATH just as much, and the check is one `isfile` per entry.
    entries = process_path()
    looked = 0
    for entry in entries:
        if os.path.basename(entry).lower() not in EXECUTABLE_NAMES + (LAUNCHER,):
            continue
        looked += 1
        got = _blender_at(entry)
        note(ENTRY_ROUTE, entry, got or "names a Blender and there is no file")
        if got:
            return got, tuple(trail), ENTRY_ROUTE
    if not looked:
        # **A route that answered nothing must still say it was asked.** The
        # trail is shown to somebody who cannot find Blender, under the
        # heading *where SRC looked*; a route that leaves no row when it finds
        # nothing makes that list shorter than the search. Measured on a
        # machine with no Blender at all (`test_slice_errors`): four of the
        # eight routes vanished from the trail, three of them silently.
        note(ENTRY_ROUTE, "%d entry/entries on this process's PATH"
             % len(entries), "none of them is a Blender executable")

    # The PATH Windows stores, which is not always the PATH we were given.
    named = blenders_on_path()
    if named:
        entry, got = named[0]
        note(LIVE_ROUTE, "%s (%s)" % (entry.raw, entry.scope), got)
        return got, tuple(trail), LIVE_ROUTE
    note(LIVE_ROUTE, "%d entries stored for this machine" % len(stored_path()),
         "none of them names a Blender")

    import glob as _glob
    if not blendercap.INSTALL_GLOBS:
        note(INSTALLED_ROUTE, "no install folders are known for this platform",
             "nothing to look in")
    for pattern in blendercap.INSTALL_GLOBS:
        expanded = os.path.expandvars(pattern)
        if "%" in expanded:
            continue                  # a variable this platform does not set
        for folder in sorted(_glob.glob(expanded), reverse=True):
            found = _blender_at(folder)
            if found:
                note(INSTALLED_ROUTE, folder, found)
                return found, tuple(trail), INSTALLED_ROUTE
        note(INSTALLED_ROUTE, pattern, "nothing there")

    installed_entries = uninstall_locations()
    for shown, where in installed_entries:
        got = _blender_at(where)
        note(UNINSTALL_ROUTE, "%s -> %s" % (shown, where),
             got or "the folder Windows records holds no executable")
        if got:
            return got, tuple(trail), UNINSTALL_ROUTE
    if not installed_entries:
        note(UNINSTALL_ROUTE, "installed programs",
             "Windows records no Blender among them")

    command = association_command()
    if command:
        got = _blender_at(command)
        note(ASSOCIATION_ROUTE, command,
             got or "what opens a .blend here is not there any more")
        if got:
            return got, tuple(trail), ASSOCIATION_ROUTE
    else:
        note(ASSOCIATION_ROUTE, ".blend files",
             "nothing on this machine is registered to open them")

    libraries = steam_folders()
    for folder in libraries:
        got = _blender_at(folder)
        if got:
            note(STEAM_ROUTE, folder, got)
            return got, tuple(trail), STEAM_ROUTE
    note(STEAM_ROUTE, "%d library folder(s)" % len(libraries),
         "no Blender in any of them")
    return "", tuple(trail), ""


# ---- the diagnosis ---------------------------------------------------------
class Diagnosis(collections.namedtuple(
        "Diagnosis", "path route trail on_path unseen versions")):
    """What SRC found, how, and what the machine says that we cannot see.

    `on_path` is `(entry, executable)` for every Blender the **stored** PATH
    names; `unseen` is the subset of those this process was not given. The
    difference between them is the whole reason this class exists.
    """

    __slots__ = ()

    @property
    def found(self):
        return bool(self.path)

    @property
    def stale(self):
        """PATH names a Blender that this process cannot see. Restart fixes."""
        return bool(self.unseen)

    @property
    def using_stale(self):
        """SRC is launching the very Blender this process's PATH cannot see.

        Then nothing is wrong and nothing needs restarting: SRC read the PATH
        Windows stores. Saying *"close SRC and open it again"* here would be
        asking somebody to fix a thing that is already working, which is the
        shape of advice this product spends its refusals avoiding.
        """
        return bool(self.found and self.unseen
                    and _same(self.path, self.unseen[0][1]))

    def sentence(self):
        """One line, chosen by the state and never by a guess."""
        if self.found and self.route in (ENV_ROUTE, PATH_ROUTE, ENTRY_ROUTE):
            return "Blender %s at %s." % (", ".join(self.versions) or "?",
                                          self.path)
        if self.using_stale:
            return ("Blender %s at %s — your PATH names it, and SRC read that "
                    "from Windows rather than from its own copy of PATH, "
                    "which is older. Nothing needs changing."
                    % (", ".join(self.versions) or "?", self.path))
        if self.found and self.stale:
            return ("SRC found Blender at %s. Your PATH also names %s, which "
                    "this window cannot see: a program is handed PATH when it "
                    "starts, and yours changed afterwards."
                    % (self.path, self.unseen[0][1]))
        if self.found:
            return ("Blender %s at %s, found by the %s route rather than by "
                    "PATH." % (", ".join(self.versions) or "?", self.path,
                               self.route))
        if self.stale:
            return ("Your PATH names %s and this window cannot see it. A "
                    "program is handed PATH when it starts; SRC started "
                    "before that change. Close SRC and open it again."
                    % self.unseen[0][1])
        return ("Blender was not found on this machine. The trail below names "
                "every place SRC looked, in order.")


def diagnose():
    """The whole answer in one call. Cheap enough for a settings row."""
    path, trail, route = search()
    named = blenders_on_path()
    live = process_path()
    missed = tuple((entry, got) for entry, got in named
                   if not any(_same(entry.path, seen) for seen in live))
    try:
        versions = tuple(blendercap.installed_versions())
    except Exception:                                       # noqa: BLE001
        versions = ()
    return Diagnosis(path, route, trail, named, missed, versions)


# ---- what a person can do about it -----------------------------------------
RESTART = "restart"
SETTING = "setting"
ACCOUNT = "account"
EDITOR = "editor"
INSTALL = "install"

#: How much of the machine each remedy changes. Shown, not inferred: a person
#: deciding between them is deciding exactly this.
RISK = {
    RESTART: "changes nothing",
    SETTING: "SRC only — stored with your other settings",
    ACCOUNT: "your Windows account — one new variable, removable here",
    EDITOR: "you edit it, in Windows' own dialog",
    INSTALL: "nothing until you install it",
}


class Remedy(collections.namedtuple(
        "Remedy", "key title detail steps value command risk")):
    """One thing that would fix it, and what it costs to try.

    `value` is the text the remedy needs — a path to set, or a folder to paste
    into PATH — so a surface can put it on the clipboard without composing it.
    """

    __slots__ = ()


def remedies(diagnosis=None):
    """The ranked list for this machine, cheapest and safest first."""
    got = diagnose() if diagnosis is None else diagnosis
    out = []
    if got.stale and not got.using_stale:
        entry, executable = got.unseen[0]
        out.append(Remedy(
            RESTART, "Close SRC and open it again",
            "Your PATH names %s. Windows hands a program its PATH when the "
            "program starts, so this window is working from the PATH it was "
            "given — the change you made is not in it. Nothing needs editing."
            % executable,
            (), executable, (), RISK[RESTART]))
    if got.found:
        out.append(Remedy(
            SETTING, "Use this Blender",
            "Store %s as SRC's Blender. It is written with your other "
            "settings, changes nothing outside SRC, and overrides every route "
            "below." % got.path,
            (), got.path, (), RISK[SETTING]))
        out.append(Remedy(
            ACCOUNT, "Set BLENDER for my Windows account",
            "Create a variable called %s holding %s, for your account only. "
            "Every program you start afterwards sees it, and SRC reads it "
            "before it looks anywhere else. SRC will not touch PATH: this "
            "machine's PATH already holds a self-reference and two truncated "
            "entries, and appending to a value in that state is how a PATH "
            "gets broken." % (VARIABLE, got.path),
            (), got.path, (), RISK[ACCOUNT]))
    folder = os.path.dirname(got.path) if got.path else ""
    out.append(Remedy(
        EDITOR, "Open Windows' environment variables…",
        "The window that owns PATH. SRC does not edit PATH for you — see the "
        "steps." if folder else
        "The window that owns PATH. Add the folder that holds blender.exe.",
        PATH_STEPS, folder, EDITOR_COMMAND, RISK[EDITOR]))
    if not got.found and not got.stale:
        out.append(Remedy(
            INSTALL, "Get Blender",
            "Nothing on this machine looks like a Blender install. Blender is "
            "free, and SRC works with any version from 3.0 onwards.",
            (), WHERE_TO_GET_BLENDER, (), RISK[INSTALL]))
    return tuple(out)


# ---- the two things a surface may run --------------------------------------
def open_environment_editor(run=None):
    """Open Windows' *Environment Variables* window. `(ok, why)`.

    `run` is injected by the tests, which must not open a window on a machine
    running a certification suite. It takes the command as a list and is the
    only thing between this function and the desktop.
    """
    if not WINDOWS:
        return False, ("Windows' environment variables dialog only exists on "
                       "Windows.")
    runner = run or (lambda command: subprocess.Popen(command))
    try:
        runner(list(EDITOR_COMMAND))
    except Exception as exc:                                # noqa: BLE001
        return False, ("The environment variables window would not open: %s. "
                       "It is in Settings, under System > About > Advanced "
                       "system settings." % exc)
    return True, ""


def account_variable(name=None, subkey=USER_ENVIRONMENT[1]):
    """What this account stores for `name`, or `""`."""
    return registry_value("HKCU", subkey, name or VARIABLE)[0]


def set_account_variable(value, name=None, subkey=USER_ENVIRONMENT[1],
                         announce=True):
    """Write one variable into this account's environment. `(ok, why)`.

    **Never PATH, and it will refuse to be.** The refusal is here rather than
    in the caller because this is the function a future surface would reach
    for, and the reason it must not is in this module's docstring.

    `subkey` is a parameter so the write can be proved end to end against a
    key of SRC's own — see `test_core_blenderpath.py`, which does exactly that
    and leaves the account's real environment alone.
    """
    name = name or VARIABLE
    if name.upper() == "PATH":
        return False, ("SRC does not edit PATH. It sets %s, which is a "
                       "variable of its own, and it opens Windows' dialog for "
                       "anybody who wants PATH edited." % VARIABLE)
    if winreg is None:
        return False, "This is not Windows; there is no account environment."
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0,
                                winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))
    except OSError as exc:
        return False, "%s could not be written: %s" % (name, exc)
    if announce:
        announce_environment_change()
    return True, ""


def clear_account_variable(name=None, subkey=USER_ENVIRONMENT[1],
                           announce=True):
    """Remove it again. Absent is success — this is how a remedy is undone."""
    name = name or VARIABLE
    if winreg is None:
        return False, "This is not Windows; there is no account environment."
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0,
                            winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        return True, ""
    except OSError as exc:
        return False, "%s could not be removed: %s" % (name, exc)
    if announce:
        announce_environment_change()
    return True, ""


def announce_environment_change():
    """Tell the desktop the environment changed, so new programs see it.

    Windows only re-reads the environment for a process it is starting, and it
    tells Explorer to re-read by broadcast. Without this, a variable written
    here reaches nothing started from the Start menu until the next sign-in.
    Best effort: a failure changes nothing about the value that was written.
    """
    if not WINDOWS:
        return False
    try:                                                    # pragma: no cover
        import ctypes
        HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG = 0xFFFF, 0x1A, 0x2
        result = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST, WM_SETTINGCHANGE, 0,
            ctypes.c_wchar_p("Environment"), SMTO_ABORTIFHUNG, 2000,
            ctypes.byref(result))
        return True
    except Exception:                                       # noqa: BLE001
        return False


def not_found_message():
    """The trail and every remedy. `blendercap.blender_not_found_message`
    returns exactly this, so the two surfaces cannot drift apart."""
    got = diagnose()
    lines = [got.sentence(), "", "Where SRC looked, in order:", ""]
    for where, what, result in got.trail:
        lines.append("    %-14s %s" % (where, what))
        lines.append("    %-14s -> %s" % ("", result))
    lines.append("")
    for remedy in remedies(got):
        lines.append("  * %s — %s" % (remedy.title, remedy.detail))
    return "\n".join(lines)


def main(argv=None):                                        # pragma: no cover
    got = diagnose()
    print(not_found_message())
    print()
    print("answer: %s (%s)" % (got.path or "nothing", got.route or "-"))
    return 0 if got.found else 1


if __name__ == "__main__":                                  # pragma: no cover
    import sys
    sys.exit(main())
