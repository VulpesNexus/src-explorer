r"""
srcsdk.core.version — what this build of the product IS, in one place.

The defect this closes (L-2)
----------------------------
There was no such thing as a released SRC Explorer. *"The released Explorer"*
meant **whatever source checkout happened to exist**, so a tester's bug report
named no version, a support bundle named no version, a release fence pinned no
version, and two people running "the Explorer" could not tell whether they
were running the same one.

Three products ship out of this tree and they version independently, because
they are installed independently and a user can hold any combination:

    SRC Explorer     the GUI a tester double-clicks
    SRCSDK           the Python package under it
    Burnout Asset    the Blender add-on, versioned by its own `bl_info`

The add-on's version is deliberately **not** restated here — `bl_info` is its
one owner and `tools.blenderpackage` parses it — so `identity()` reads it
rather than declaring it, and says so when it cannot.

Why a hand-set constant and not a git describe
----------------------------------------------
This tree is not a git repository, and a version derived from the filesystem
would change without anybody deciding it had. A release number is a decision;
`EXPLORER_VERSION` is where that decision is written, and `tools.releasefence`
pins the bytes that go with it.

Stdlib-only.
"""
import os
import platform
import sys

#: The Explorer's release number. Bump it in the same change as the release.
#:
#: **The rule, so the number is derivable and not invented** (2026-09-04):
#: **+0.1.0 for each RC main version cut, +0.0.1 for each further iteration of
#: the same RC.** It is still a hand-set constant -- a release is a decision --
#: but the decision now has an arithmetic anybody can check against
#: `Public/releases/`.
#:
#: 0.1.0   2026-08-25  first versioned build. Everything before this was a
#:                     checkout, which is exactly the problem it closes.
#: 1.9.0   2026-09-12  RC18 cut, the TRUST + FLOW sprint: +0.1.0 for the
#:                     nineteenth main version. New capability a tester
#:                     meets -- one write contract (stage, read back,
#:                     verify, then commit), the platform read out of the
#:                     bytes with its witness, the per-file rebuild row,
#:                     a project that remembers the build it was authored
#:                     against, a window that remembers itself, a real
#:                     progress bar with a Stop where stopping is safe --
#:                     so a main version, not an iteration of RC17.
#: 1.8.1   2026-09-11  Release closure: +0.0.1 for a further iteration of
#:                     RC17, not a new main version. The tree is the
#:                     reconciled one with the closure queue landed --
#:                     RC-T7's runtime flag on its observation, RC-R17's
#:                     census, RC-R18 and RC-K15 in the suite accounting,
#:                     GE-036 and its sibling in the ledger tools. No new
#:                     capability, so no +0.1.0.
#: 1.8.0   2026-09-08  RC17-RECONCILED cut: +0.1.0 for the eighteenth main
#:                     version -- the first integrated Explorer. The iteration
#:                     count restarts at 0 because this is a main version, not
#:                     a further candidate of RC16 (register RC-C14, brief
#:                     §95: do not call the first integrated build the old
#:                     RC16).
#: 1.7.18  2026-09-04  RC16 cut: +0.1.0 for the seventeenth main version.
#:                     Bumped in the SAME change as the release, which is
#:                     what the line above this list asks for.
#: 1.6.18  2026-09-04  brought up to the history it had already accumulated.
#:                     16 main versions RC0-RC15 at +0.1.0 = 1.6.0, plus 18
#:                     iterations at +0.0.1 -- RC8 six candidates, RC12 twelve.
#:                     It had sat at 0.1.0 through RC12, RC13, RC14 and RC15
#:                     because nothing bumped it and no test read it.
#: 1.10.0  2026-09-28  RC19: bounded cross-title knowledge and read-only
#:                     GameCube world/traffic integration. Internal candidate;
#:                     incomplete certification is not runtime acceptance.
#: 1.10.1  2026-09-28  RC19 candidate 2: correct the generated codec-directory
#:                     staging destination; first candidate remains immutable.
# RC20: a new main candidate, with typed lineage and qualified evidence.
#: 1.12.0  2026-10-02  RC21 (internal candidate): +0.1.0 for a main version.
#:                     New capability a tester meets -- a Burnout 2 PS2 car
#:                     reshaped in Blender goes back into its .rcx/.rcf
#:                     through Apply edits (experimental, fixed topology),
#:                     the generating car writer is byte-identical unedited
#:                     on every retail PS2 car held, replay cameras import
#:                     facing the way the engine points them.
#: 1.12.1  2026-10-04  RC21 candidate 2: +0.0.1 for a further candidate of a
#:                     main version (the RC19 candidate 2 rule). The Burnout 2
#:                     car route closes from a disc image to a patched copy
#:                     of the game (install patch, packaged BPatcher, read
#:                     back), the Explorer's buttons answer from the product
#:                     capability contract (core.productcap), add-on 0.11.0.
#: 1.13.0  2026-10-05  RC22 (internal candidate): +0.1.0 for a main version,
#:                     because a tester meets new capability (the 1.9.0
#:                     rule): Burnout 3 body parts crumple, with weights a
#:                     modeler can paint and a stock car's own carried into
#:                     Blender; a Burnout 2 car is a project holding its race
#:                     and front-end models, validated and installed with one
#:                     patch. Add-on 0.12.0, SDK 0.3.0.
#: 1.13.1  2026-10-05  RC22 Candidate 2: +0.0.1 for a further iteration of
#:                     the same RC. A reshaped Burnout 2 race model's
#:                     collision cage and flying-part boxes move with the
#:                     body (model.rcxhull) instead of being carried; the
#:                     car-project text in the SDK guide and the Explorer
#:                     guide; a packaged Explorer names the retail NTSC-U
#:                     Burnout 2 build's type from the title profile, so its
#:                     car route is no longer scoped as experimental. SDK
#:                     0.3.1; add-on unchanged (0.12.0).
#: 1.14.0  2026-10-06  RC23 (internal candidate): +0.1.0 for a main
#:                     version (a decision): Burnout 2 car authoring --
#:                     topology, a new body in a car's slots, paint, tag
#:                     points, removed parts, the shadow and tags following
#:                     the body, the front-end model built from the race
#:                     model; Burnout 3 part and wheel zone bindings and part
#:                     boxes from the car itself. Add-on 0.13.0, SDK 0.4.0.
#: 1.15.0  2026-10-07  RC24 (internal candidate): +0.1.0 for a main version,
#:                     because a tester meets new capability (the 1.9.0
#:                     rule): a Burnout 2 car project re-renders the car's
#:                     menu and award pictures and installs them beside
#:                     other cars'; Burnout 2 car authoring on the Korean and
#:                     PAL retail games; the engine-sound check and the glass
#:                     transparency on the car page; Burnout 3 body crumple
#:                     weights painted in Blender and part hinges read back.
#:                     Add-on 0.14.0, SDK 0.5.0.
#: 1.15.1  2026-10-07  RC24 Candidate 2: +0.0.1 for a further iteration of
#:                     the same RC. The full suite's reds fixed: its child
#:                     reporter ships with the checkout, child bytecode stays
#:                     out of the tree, Blender tests install this checkout's
#:                     add-on into their own profile, two order-dependent and
#:                     two unguarded tests; the canonical pages adopted, three
#:                     serial commas in the shipped guides. SDK 0.5.1 (its
#:                     bytes moved with this file); add-on unchanged (0.14.0).
#: 1.16.0  2026-10-19  RC25: extracted Burnout 2 track authoring in
#:                     Blender and Explorer with four-file return and bounded
#:                     APTS runtime evidence.
#: 1.16.1  2026-10-19  RC25 Candidate 2: the PSW/P2W asset pages name and
#:                     enter that authoring route instead of a car build.
#: 1.16.2  2026-10-19  RC25 Candidate 3: disc and extracted track entry
#:                     paths, saved Blender track projects, and GL cleanup.
#: 1.16.3  2026-10-20  RC25 Candidate 4: collision diagnostics and complete
#:                     mesh preflight for authored track sectors.
#: 1.16.4  2026-10-20  RC25 Candidate 5: resume Blender asset bundles using
#:                     the correct occupant field and show worker failures.
#: 1.16.5  2026-10-20  RC25 Candidate 6: rebuild edited B2 PS2 world meshes.
#: 1.16.6  2026-10-20  RC25 Candidate 7: refuse partial track writes when
#:                     Blender reports edited resident meshes.
#: 1.16.7  2026-12-10  RC25 local overnight test iteration: integrated audio,
#:                     DS preview fixes and retained native-render services.
#:                     Packaging/runtime checks remain separately recorded.
#: 1.16.8  2026-12-10  Local launch-fix iteration: GUI subsystem, retained
#:                     pipe/log diagnostics, and same-window keyboard focus.
#: 1.16.10 2026-12-10  Local runtime-test iteration: capture-only native audio
#: completion check and retained DS displayed-frame regression.
#:                     Never delivered; 1.16.9 (2026-12-10, the feedback test
#:                     build) was delivered and has no line of its own above.
#: 1.16.11 2026-12-11  Local test iteration: PAL Revenge ALL_* clips reported
#:                     as not requested by the build; DS tracks open textured
#:                     and vehicle pages state their evidence class; vehicle
#:                     glass, authored world order, and logical layers in the
#:                     viewport; emulator texel rounding for sky packets;
#:                     BPatcher 2.0.1.
#: 1.16.12 2026-12-12  Local test iteration after an independent read of the
#:                     1.16.11 fixes: closing a tab releases only that file
#:                     and never one another document shows; car pages are
#:                     cached again and dropped when a project starts; one
#:                     ADC carrier rule for the PS2 color reader and writer;
#:                     static worlds decode one way; track bundles carry
#:                     their color-decode convention.
#: 1.17.0  2026-12-13  Local test iteration: the 3D view's bar is icon
#:                     buttons, with center on selection, reset view
#:                     center, full screen, hidden controls, mesh, unit and
#:                     box selection; the source pane and the inspector
#:                     fold; File > Settings; tables and logs take the
#:                     page's room before they scroll; pages use the full
#:                     width; track files with no geometry of their own
#:                     point to the track's world; About names Windows 11
#:                     and the architecture.
#: 1.17.1  2026-12-13  Local test iteration after the first hand test of
#:                     1.17.0: folded-pane rails on the header's surface
#:                     with drawn arrows; unavailable controls drawn
#:                     faint; optional captions on the 3D view's bar; the
#:                     view's axes; an empty view says so over the view;
#:                     logical layers shown where they are all a file has;
#:                     full screen no longer leaves the bar's lists
#:                     opening where the bar had been; road markings and
#:                     sign faces on Burnout 3 and later tracks no longer
#:                     flicker in the GPU view.
#: 1.17.2  2026-12-13  The caption choice is also in the 3D view's own
#:                     options menu; the user guide rewritten against the
#:                     window, with a test that fails when it is left
#:                     behind; the font verbs have rows in the control
#:                     table; the Progress Atlas dates itself from its
#:                     newest verification and states the Burnout 2 track
#:                     routes.
#: 1.18.0  2026-12-23  The first build in two editions, from one tree
#:                     (`srcexplorer/surface.py`): one that only opens,
#:                     shows, and exports, and the full one. New to a player
#:                     in both: whole tracks with their scenery, light, and
#:                     sky on every console, opening on the start line; every
#:                     paint color; movies with their sound, and one MKV with
#:                     both; a one-way glTF export of cars and tracks; the
#:                     names the disc gives its cars, tracks, songs, and
#:                     sounds; Vehicles and Tracks for every game, from a
#:                     folder or a disc image; every file down to its last
#:                     byte. Burnout 1 cars are solid on all three consoles,
#:                     and a PS2 car has the underside its game gives it.
#:                     *Vehicles* lists the traffic after the cars.
#:                     An exported track has solid wet roads and seas, and
#:                     its far ground gives way to the road.
#: 1.18.1  2026-12-25  The beta again, after its first day in use: a file with
#:                     another kind's name wears its own mark in the tree (a
#:                     program's symbol list and Sony's online sign-in were
#:                     marked as movies, and the movies of other demos as
#:                     tracks); the other games on a magazine's disc are marked
#:                     as not Burnout; a guide lists every build SRC knows; the
#:                     font of a program exports with its dictionary on another
#:                     drive.
#: 1.18.2  2026-12-25  A song of the Xbox games stays a sound once it is
#:                     opened. 1.18.1 then marked it as a movie, because their
#:                     movies are in the same container.
EXPLORER_VERSION = "1.18.2"

#: How finished that version is, in the word a person reads after the number, or
#: `""` for a finished one. The number stays a number: file names, tags, and the
#: checks that compare versions use `EXPLORER_VERSION` alone.
EXPLORER_STAGE = "beta"

#: The product name, spelled once. `core.captions.APP_CAPTION` is the *window*
#: caption and happens to be the same string; they are separate facts (one is
#: a product name, the other is a caption contract) and a test pins them equal
#: so a rename cannot silently split them.
EXPLORER_NAME = "SRC Explorer"


def sdk_version():
    """The Python package's version. Owned by `srcsdk.__init__`."""
    try:
        from .. import __version__
        return str(__version__)
    except Exception:                                       # noqa: BLE001
        return "unknown"


#: The BPatcher release this tree builds and a release of it ships in
#: `patcher/`, for the build that has no project file to read: **a packaged
#: Explorer**. `patcher_version()` read only `burnout-patcher.csproj`, which no
#: package carries, so every packaged About page, Developer Log head and
#: support bundle said *not found* beside a `patcher/BPatcher.exe` that was
#: there (RC22 and RC23 known limitation).
#:
#: A copy, so it is pinned rather than trusted: in a checkout the project file
#: is still what `patcher_version()` returns, and
#: `srcexplorer.tests.test_patcher_handoff.TheShippedPatcherNumber` fails when
#: this differs from the project file's `<Version>` or from the version
#: resource of a built `bpatcher/dist/BPatcher.exe`. Bump it in the same
#: change as the project file.
#:
#: 2.1.0 since 2026-12-23 (`bpatcher/CHANGELOG.md`): up to three added
#: Burnout 2 courses. Superseded, kept as they were:
#: `PATCHER_VERSION = "1.7.0"`, then `PATCHER_VERSION = "2.0.0"` (2026-10-23),
#: then `PATCHER_VERSION = "2.0.1"` (2026-12-11, the value database held to
#: its safe size).
PATCHER_VERSION = "2.1.0"


def _csproj_patcher_version():
    """`<Version>` out of BPatcher's own project file in a checkout, or `""`.

    The project file's own comment says that element *"must equal
    `Program.Version`"*, so it is the one owner on this side of the process
    boundary wherever it exists.
    """
    # **The project file beside this SDK first** (2026-10-23): `repo_root()`
    # names the repository the corpus belongs to, which from a worktree is
    # the main checkout, so a worktree read the main checkout's number
    # rather than the one built beside it.
    from . import title as title_mod
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "bpatcher", "src",
        "burnout-patcher.csproj")
    text = ""
    for path in (here, None):
        try:
            if path is None:
                path = os.path.join(title_mod.repo_root(), "Software",
                                    "bpatcher", "src",
                                    "burnout-patcher.csproj")
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            break
        except Exception:                                    # noqa: BLE001
            continue
    if not text:
        return ""
    import re
    found = re.search(r"<Version>([^<]+)</Version>", text)
    return found.group(1).strip() if found else ""


def patcher_version():
    """BPatcher's release number: the `.csproj`'s in a checkout, else the
    shipped `PATCHER_VERSION`.

    **Read where it can be read**, for the same reason `addon_version` parses
    `bl_info`: the patcher is a separately versioned product, and in a
    checkout its project file is the owner. A package has no project file,
    and before `PATCHER_VERSION` that made the answer `""` -- *not found* on
    the About page of every packaged Explorer, the one build a tester runs.
    """
    return _csproj_patcher_version() or PATCHER_VERSION


def addon_version():
    """The Blender add-on's version, read from `bl_info`, or `""`.

    Read rather than declared: two places recording an add-on's version is
    two places that will disagree, and Blender reads only one of them.
    """
    try:
        from ..tools import blenderpackage
        got = blenderpackage.version()
        if not got:
            return ""
        # `version()` returns a rendered string today and returned a tuple
        # when it was written. Joining a string character by character gave
        # `0...3...3`, which is what happens when a reader assumes a shape
        # instead of asking.
        if isinstance(got, str):
            return got
        return ".".join(str(n) for n in got)
    except Exception:                                       # noqa: BLE001
        return ""


def companions():
    """Whether this installation carries what the companion products belong to.

    The add-on and BPatcher are the authoring half's. A build that only
    explores ships neither, nor the module that packages the add-on, and has
    no version of them to state: *not built* there would report a gap where
    there is none.
    """
    try:
        from ..tools import blenderpackage                      # noqa: F401
    except ImportError:
        return False
    return True


def explorer_version():
    """The version as a person reads it: `1.18.2 beta`."""
    return ("%s %s" % (EXPLORER_VERSION, EXPLORER_STAGE)).strip()


#: Windows 11 still reports version 10.0; only its build number, 22000 and
#: up, tells the two apart. The review of 2026-12-12 read "Windows 10.0.26200"
#: on a Windows 11 machine as a wrong answer, which is how it reads.
WINDOWS_11_FIRST_BUILD = 22000

#: The names Windows gives processor architectures, as a person says them.
#: ``AMD64`` is the 64-bit x86 architecture whoever made the processor; on an
#: Intel machine it read as a mistake.
_ARCHITECTURES = {"AMD64": "x64 (64-bit)", "X86": "x86 (32-bit)",
                  "ARM64": "ARM64"}


def architecture_label(machine):
    """What to call a `machine` value on screen; an unknown one is itself."""
    return _ARCHITECTURES.get(str(machine or "").upper(), machine)


def _windows_name(major, minor, build):
    """`Windows 11 (10.0.26200)`: the name, then the version it reports."""
    numbers = "%d.%d.%d" % (major, minor, build)
    if (major, minor) == (10, 0):
        return "Windows %d (%s)" % (
            11 if build >= WINDOWS_11_FIRST_BUILD else 10, numbers)
    return "Windows %s" % numbers


def _host():
    """`(platform, machine)` without asking WMI. Never raises, never blocks.

    **`platform.system()` and `platform.machine()` can hang for minutes on
    Windows**, and on 2026-08-27 they did. Both route through
    `platform.uname()`, which calls `win32_ver()`, which issues a **WMI
    query**; when the WMI service is degraded that query does not time out in
    any useful sense. Measured on this machine that day: `sys.getwindowsversion
    ()` returned in 0.00 s and `platform.system()` had not returned after 45
    seconds — a `faulthandler` dump put the whole process in `_wmi_query`.

    That is not a cosmetic problem, because `identity()` is rendered by the
    **About box, the Developer Log's first line and the support bundle**. A
    degraded system service could therefore hang the product at startup and,
    worse, hang the bug report a user was trying to file *about* it. It hung
    the release build tool, which is how it was found.

    So Windows is answered from `sys.getwindowsversion()` — a plain syscall
    against data the loader already holds — and the architecture from the
    environment variable the OS sets for exactly this purpose. Every other
    platform keeps `platform`, where these calls are cheap and there is no WMI
    to be degraded. **Unknown is a value**: this returns a string saying so
    rather than propagating an exception into a bug report.
    """
    if os.name == "nt":
        try:
            v = sys.getwindowsversion()
            name = _windows_name(v.major, v.minor, v.build)
        except Exception:                                    # noqa: BLE001
            name = "Windows (version unavailable)"
        machine = (os.environ.get("PROCESSOR_ARCHITEW6432")
                   or os.environ.get("PROCESSOR_ARCHITECTURE")
                   or "unknown")
        return name, machine
    try:
        return ("%s %s" % (platform.system(), platform.release()),
                platform.machine())
    except Exception:                                        # noqa: BLE001
        return "unknown", "unknown"


def identity():
    """Everything a bug report needs in order to be reproducible.

    Deliberately cheap and deliberately total: a support bundle, the Developer
    Log's first line and the About box all render this, so they cannot come to
    describe three different builds.

    *Cheap* is a requirement rather than an aspiration — see `_host`, where
    the two fields that used to make it expensive now come from a syscall.
    """
    host, machine = _host()
    ident = {
        "product": EXPLORER_NAME,
        "explorer_version": explorer_version(),
        "sdk_version": sdk_version(),
        "python": platform.python_version(),
        "platform": host,
        # `machine` is the record, exactly as Windows states it; a fence or a
        # bundle compares it. `architecture` is the same fact for a reader.
        "machine": machine,
        "architecture": architecture_label(machine),
        "executable": os.path.basename(sys.executable or ""),
        "encoding": (sys.stdout.encoding or "") if sys.stdout else "",
    }
    if companions():
        ident["addon_version"] = addon_version() or "not built"
        # **The fourth product this tree ships with** (register RC-C14).
        # `patcher_version()` has read BPatcher's own `.csproj` since it was
        # written and nothing rendered it, so About, the Developer Log and a
        # support bundle all named three of the four things a person is
        # running -- and the patcher is the one that writes to their disc.
        #
        # *not found*, not *not built*: the add-on is built out of this tree,
        # so "not built" is a state of this checkout; BPatcher is a separate
        # product that may simply not be beside it (a release carries it in
        # `patcher/`, a checkout in `Software/bpatcher/`). Either way the
        # word is a word and never an empty string, so a bug report cannot
        # read a missing version as a version.
        ident["patcher_version"] = patcher_version() or "not found"
    return ident


def banner():
    """One line, for the Developer Log's head and a CLI `--version`."""
    ident = identity()
    versions = "srcsdk %(sdk_version)s"
    if "addon_version" in ident:
        versions += ", add-on %(addon_version)s"
    return ("%(product)s %(explorer_version)s (" + versions + ") "
            "on Python %(python)s, %(platform)s") % ident


def lines():
    """`[(label, value)]` for the About box and the support bundle."""
    ident = identity()
    rows = [("Explorer", ident["explorer_version"]),
            ("SRCSDK", ident["sdk_version"]),
            ("Burnout Asset add-on", ident.get("addon_version")),
            #: `BPatcher` is the name on the executable, the name the
            #: refusals use ("SRC could not find BPatcher.exe",
            #: `tools/patchersentences.py:216`) and therefore the name a
            #: person can act on. One label, everywhere.
            ("BPatcher", ident.get("patcher_version")),
            ("Python", ident["python"]),
            ("Platform", ident["platform"]),
            ("Architecture", ident["architecture"])]
    return [row for row in rows if row[1] is not None]


def main(argv=None):
    print(banner())
    return 0


if __name__ == "__main__":
    sys.exit(main())
