r"""
srcsdk.tools.blendercap — the one owner of *what can go to Blender and come
back*, and of which of the three verbs a given asset is missing.

Three verbs, three answers
--------------------------
`Open in Blender`, `Export for Blender` and `Apply edits` are three different
capabilities and an asset may have any combination of them::

    vehicle                 OPEN yes   EXPORT yes   RETURN yes
    track                   OPEN yes   EXPORT yes   RETURN yes
    traffic library         OPEN yes   EXPORT yes   RETURN no
    texture dictionary      OPEN no    EXPORT no    RETURN no

They were one boolean once, then two, and the two were wired to the wrong
questions: the button that launches Blender was **enabled** by the kind-generic
gate and then **answered** by the track's classifier. A user who opened a car
saw a live button, pressed it, and was told

    CAR1.BGV is not a track world.  A Criterion Track is built from a .psw,
    .p2w or .p1w; this asset carries no gameplay objects to edit.

-- a sentence about a component that stopped being the Blender bridge on
2026-08-03, produced for an asset the SDK exports perfectly well. The same
mismatch raised `AttributeError: 'TrackVerdict' object has no attribute 'kind'`
for every asset that *did* pass the track gate, so the button worked for
nothing at all. Both faces are one root cause: **two classifiers, one button.**

This module is that one classifier. Nothing else may decide these three
questions, and a surface that wants to know asks here.

Capability, not kind
--------------------
The question is never `is_track(path)`. It is

    can this asset be projected?      -> EXPORT
    ... and can Blender be launched?  -> OPEN
    is there a route back?            -> RETURN

so a kind gains a verb by registering a route, not by being added to a tuple
somewhere in the UI.

Stdlib-only apart from the SDK.
"""
import os
import re
import shutil

OPEN = "open"
EXPORT = "export"
RETURN = "return"
VERBS = (OPEN, EXPORT, RETURN)

#: What each verb is called where a user can see it. One spelling, one owner.
VERB_LABEL = {
    OPEN: "Open in Blender",
    EXPORT: "Export for Blender",
    RETURN: "Apply edits",
}

#: **Why a verb answered the way it did, as a word rather than as prose.**
#:
#: A `Capability` has always carried a `reason` written for a person, and a
#: consumer that needed the *kind* of no had nowhere to ask: the Qt shell's
#: vocabulary matched the substrings `"Blender was not found"` and
#: `"cannot come back"` against that sentence to decide which badge to draw
#: (register RC-K2). Rewording a sentence — which this module has done twice,
#: for good reasons, and will again — silently moved a five-second fix into
#: the "this cannot be done here" bucket, and no test could see it.
#:
#: Four codes, because there are exactly four answers a caller acts on
#: differently:
#:
#:     OK              the verb is available
#:     NO_BLENDER      the asset is fine; this machine has no Blender. The
#:                     remedy is on the person's machine and takes seconds.
#:     RETURN_BLOCKED  the asset can go to Blender and has no way home,
#:                     which is a documented limit of the SDK's writers.
#:     NO              anything else: this asset cannot take this verb, and
#:                     `reason` says why.
#:
#: `reason` remains the sentence and stays the only thing a person reads.
OK = "OK"
NO = "NO"
NO_BLENDER = "NO_BLENDER"
RETURN_BLOCKED = "RETURN_BLOCKED"
CODES = (OK, NO, NO_BLENDER, RETURN_BLOCKED)

#: Asset kinds with a route **back** from an edited bundle, and the module
#: that owns it. A kind reaches this table by having a real importer, which is
#: why `RETURN` cannot drift from what the SDK can actually write: a test
#: imports every module named here and requires `plan` and a build entry point
#: on each.
RETURN_ROUTES = {
    "track": ("srcsdk.tools.trackimport",
              "an edited track is written back record by record"),
    "vehicle": ("srcsdk.tools.vehicleimport",
                "an edited car is written back into its .bgv"),
}

#: **A kind is not a container.** `vehicle` spans ten extensions across four
#: generations and exactly one family has a *Blender* route back, so answering
#: RETURN from the kind alone told a Burnout 2 `.rcx` owner that their car
#: could be written "back into its .bgv" — a sentence naming a format their
#: file is not. Each route may therefore narrow itself to the files it
#: actually emits.
_CONTAINER_GATE = {}


def emitting_extensions():
    """`{ext: codec name}` — every extension a registered codec re-emits.

    **Derived from the codec registry, never typed.** A codec that overrides
    `build()` is one that writes its own format back, and `codecs.registry()`
    is the whole population — so a format gains a writer here by having one,
    exactly as a kind gains a verb by registering a route.

    `round_trip_proven` is deliberately *not* the test. It is a claim about a
    codec reproducing every file of its format, and `codecs.bgv` leaves it
    False on purpose (six container versions, one of which `codecs.bgvwrite`
    emits) while being the writer `tools.vehicleimport` calls. Reading the
    flag as "has a writer" would report the SDK's most-used vehicle writer as
    absent.
    """
    try:
        from .. import codecs as codecs_pkg
        from ..codecs import base as codec_base
    except Exception:                                          # noqa: BLE001
        return {}
    out = {}
    for codec in codecs_pkg.registry():
        if type(codec).build is codec_base.Codec.build:
            continue
        for ext in getattr(codec, "ext", ()) or ():
            out.setdefault(ext.lower(), codec.name)
    return out


def _vehicle_container_gate(path):
    """`(ok, why)` — would the `.bgv` writer take *this* file?

    Cheap enough for a button: the extension answers most of the corpus, and
    only a `.bgv`/`.btv` is parsed. The full check runs again inside
    `vehicleimport`, where a refusal can name a field.

    **Corrected 2026-09-03.** The refusal used to read *"nothing re-emits this
    one yet"* for every non-`.bgv` vehicle, which is false of `.rcx`/`.rcf`:
    `codecs.rcxwrite` is a substituting writer for them and `codecs.rcx` has
    `round_trip_proven = True`. What `.rcx` lacks is a **Blender return
    route** — `tools.vehicleimport` takes an edited bundle into a `.bgv` and
    nothing joins one to `rcxwrite` — and that is a different refusal from
    *"this format cannot be written"*. The two are told apart by asking the
    registry rather than by a sentence, so a format that grows a writer stops
    being described as unwritable on the day it does. (That gap closed in
    RC21: `tools.rcxreturn` is the route, below.)
    """
    ext = os.path.splitext(path or "")[1].lower()
    if ext in PCF_CONTAINERS:
        from . import pcfreturn
        return pcfreturn.writable(path)
    if ext in RCX_CONTAINERS:
        # **RC21: a Burnout 2 PS2 car has a route home.** `tools.rcxreturn`
        # joins a reshaped mesh's face corners to the object's own triangle
        # list and regenerates its chain with `tools.vehiclegen`, whose
        # unedited output is byte-identical on every retail PS2 car held. The
        # file's answer is the route's own: Xbox, GameCube and the 0x0009 and
        # 0x000A layouts (demo, earlier prototypes) are refused by name.
        from . import rcxreturn
        try:
            return rcxreturn.writable(path)
        except Exception as exc:                            # noqa: BLE001
            # **Closed, unlike the `.bgv` branch** (RC21 verifier D9): this
            # route regenerates render chains, and a file the gate cannot
            # read is not one to offer that to.
            return False, "could not be checked: %s" % exc
    if ext not in (".bgv", ".btv"):
        name = os.path.basename(path) or "This file"
        writer = emitting_extensions().get(ext)
        if writer:
            return False, (
                "%s is a Generation 0/1 vehicle container. The format is not "
                "the obstacle — `codecs.%s` re-emits `%s` — but there is no "
                "route back from a Blender bundle to it: the vehicle importer "
                "(`srcsdk.tools.vehicleimport`) writes `.bgv` and `.btv` "
                "only. This car exports to Blender; applying the edit back is "
                "what is missing." % (name, writer, ext))
        return False, (
            "%s is a Generation 0/1 vehicle container. The vehicle writer "
            "emits `.bgv` and `.btv` (Burnout 3 and later); no registered "
            "codec re-emits `%s`, so edits cannot be written back to the "
            "game's file." % (name, ext or "this extension"))
    try:
        from ..codecs import base as codec_base, bgv as bgv_mod, bgvwrite
        from ..core import openable
        blob = openable.read_bytes(path)
        container = bgv_mod.VehicleContainerCodec().parse(
            blob, codec_base.Context(source=path))
        model = bgv_mod.VehicleContainerCodec().model_of(container)
        if getattr(model, 'render_encoding', '') == 'x360-opaque':
            from ..codecs import bgvx360write
            return bgvx360write.writable(container)
        if getattr(model, 'render_encoding', '') == 'xbox-indexed24':
            from ..codecs import bgvxboxwrite
            return bgvxboxwrite.writable(model)
        if getattr(model, 'render_encoding', '') == 'psp-ge':
            from . import pspvehiclereturn
            return pspvehiclereturn.writable(path, blob)
        ok, why = bgvwrite.writable(container)
        return bool(ok), ("" if ok else why)
    except Exception as exc:                                # noqa: BLE001
        # **Declining to block is the safe answer here.** This gate only
        # enables a button; the importer raises the specific error when the
        # user actually presses it, and a gate that turns unreadable files
        # into disabled buttons hides the reason instead of showing it.
        return True, "could not be checked before opening: %s" % exc


_CONTAINER_GATE["vehicle"] = _vehicle_container_gate

#: The Generation 1 containers `tools.rcxreturn` writes (RC21), and what the
#: route does, in the words the RETURN row shows when the gate admits a file.
PCF_CONTAINERS = ('.pc1', '.pc2', '.pcf', '.ac2', '.ac3', '.ac4')
PCF_ROUTE_SENTENCE = ('Burnout 1 PS2 body positions return through Apply edits; topology, '
                      'bounds, wheels, damage, normals, tags and textures are carried.')
PCF_GC_ROUTE_SENTENCE = ('Burnout 1 GameCube body positions and texture coordinates return through '
                         'Apply edits into the native GX arrays; topology, bounds, wheels, damage, '
                         'normals, tags and pixels are carried.')
RCX_CONTAINERS = (".rcx", ".rcf")
RCX_ROUTE_SENTENCE = (
    "a reshaped Burnout 2 car is written back by regenerating the render "
    "chains of the meshes that moved; faces, UVs, placements and the skin "
    "are kept (experimental)")

def _pcf_sentence(path):
    """The Burnout 1 route sentence for this file's platform (the gate already admitted it)."""
    from . import pcfreturn
    return PCF_GC_ROUTE_SENTENCE if pcfreturn.platform_of(path) == 'gc' else PCF_ROUTE_SENTENCE


#: The containers each narrowed route actually emits, as extensions.
#:
#: **A gate that is a function can only answer about a file, and a capability
#: ledger has no file.** `core.verbs` derives *"does a button write this format
#: back?"* from `RETURN_ROUTES` joined onto `core.assetkind`, and without this
#: it reported `replace: yes` for `.rcx` and `.pcf` — Generation 0/1 vehicle
#: containers whose own gate three lines above refuses them by name. The
#: over-claim is the direction `enabled implies appliable` exists to catch, and
#: it is the same distinction the gate's docstring already makes: a **kind** is
#: not a **container**.
#:
#: A kind absent from this mapping is not narrowed; every root extension of it
#: has a route.
ROUTE_CONTAINERS = {"vehicle": (".bgv", ".btv") + RCX_CONTAINERS + PCF_CONTAINERS}

#: Files a route writes **beside** the one it is opened from. A track goes to
#: Blender from its `.psw`/`.pss`, and `tools.trackimport` writes the edited
#: gameplay back into the track's `.bgd` (Generation 1+) or `.sgd`
#: (Generation 0) and its replay cameras into the `.bcd` (Generation 1) --
#: `trackimport._apply_bgd`, `_apply_sgd` and the camera routing. Opening one
#: of these alone offers no *Apply edits*; opening its track does. Stated so
#: the capability ledger (`core.verbs`) can say so instead of "nothing offers
#: editing" about formats a shipped button writes (RC21 Lane C, candidate 4).
ROUTE_MEMBERS = {"track": (".bgd", ".sgd", ".bcd")}

#: Why a projectable kind still has no way home. Stated, never implied: a kind
#: that can go to Blender and cannot come back is the single most disappointing
#: thing this product can do to somebody, and they should learn it before they
#: spend an evening modeling rather than after.
RETURN_BLOCKED_REASON = {
    "model": "a decoded model is a read-only projection — the SDK has no "
             "writer for the container it came out of, so edits cannot be "
             "written back to the game's file.",
    "traffic-library": "traffic models are decoded but not re-emitted: no "
                       "writer exists for the library container yet.",
}


class Capability(object):
    """One verb's answer for one asset. Falsy when the verb is unavailable."""

    __slots__ = ("verb", "ok", "kind", "path", "reason", "companion", "remedy",
                 "code")

    def __init__(self, verb, ok, kind="", path="", reason="", companion="",
                 remedy="", code=""):
        self.verb = verb
        self.ok = bool(ok)
        self.kind = kind
        self.path = path
        self.reason = reason
        #: A different file to open instead, when there is a better one.
        self.companion = companion
        #: What the user can do about it, when there is something.
        self.remedy = remedy
        #: **Which of the four answers this is** (`CODES`), for a consumer
        #: that must act on the kind of no rather than print it. Defaulted
        #: from `ok` so every existing construction stays correct and total:
        #: a caller that says nothing gets `OK` or the general `NO`, and the
        #: two branches that are *not* the general no name themselves.
        self.code = code or (OK if self.ok else NO)

    def __bool__(self):
        return self.ok

    __nonzero__ = __bool__

    def __repr__(self):
        return "<Capability %s %s %s %s>" % (
            self.verb, "yes" if self.ok else "no", self.kind or "?", self.code)

    def message(self):
        """The whole thing a dialog should say: reason, then what to do."""
        body = self.reason or ""
        if self.companion:
            body += ("\n\nOpen %s and try again from there."
                     % os.path.basename(self.companion))
        elif self.remedy:
            body += "\n\n" + self.remedy
        return body


#: The file names Blender ships its script-capable executable under, in
#: preference order. `blender-launcher.exe` sits beside `blender.exe` in every
#: Windows install and is deliberately NOT here: it re-launches and returns, so
#: a `--python` script handed to it never runs.
BLENDER_EXECUTABLES = ("blender.exe",) if os.name == "nt" else ("blender",)

#: Where an ordinary installer puts Blender, as glob patterns under roots that
#: may not exist. **Searched last and never instead of PATH** — somebody who
#: put a particular build on PATH means that build. That principle was broken
#: by its own code until 2026-09-06: the installer glob answered on this
#: machine while PATH named a build the process could not see, because the
#: PATH Windows *stores* was not a route. `blenderpath` reads it before this.
INSTALL_GLOBS = (
    "%ProgramFiles%/Blender Foundation/Blender *",
    "%ProgramFiles(x86)%/Blender Foundation/Blender *",
    "%LOCALAPPDATA%/Programs/Blender Foundation/Blender *",
    "/Applications/Blender.app/Contents/MacOS",
    "/usr/local/bin",
    "/usr/bin",
    "/snap/bin",
)


def executable_at(path, named=False):
    r"""`path` if it is a Blender executable, or the one inside it, or `""`.

    **A PATH entry can be the executable rather than its directory, and that
    is what made "Blender was not found" wrong on a machine with Blender on
    PATH.** The tester's `Path` held the .exe itself; `shutil.which` treats
    every entry as a directory, so it looked for `blender.exe\blender.exe`,
    which cannot exist. Discovery reported nothing while the user could see
    Blender on their PATH and was being told to put it there. Measured on that
    machine 2026-08-28 (brief S11).

    Accepting both readings costs one `isfile` and removes the commonest way
    this workflow dead-ends.

    **`named` is which question is being asked, and the two are not the same
    question.** `named=False` — the permissive reading, and the default this
    function has always had — accepts any existing file, which is right for a
    path a **person typed**: they named that file and may have renamed it.
    `named=True` requires the file to be called what Blender calls itself, and
    that is what every route SRC **scans on its own** must use, because a loop
    over somebody's PATH is not a person's word for anything.

    Measured on this machine 2026-09-05 and again 2026-09-06: the stored PATH
    holds `C:\Users\<user>\AppDat`, a truncated entry that happens to name a
    file, and the permissive reading answers *"SRC found Blender at
    C:\Users\<user>\AppDat"* about it. Route 3 below was safe from that only
    because it pre-filtered on entries whose **text** contained "blender" —
    a filter on the spelling of a folder rather than on what the file is, so
    `C:\my-blender-notes\todo.txt` passed it. Widening the search without
    narrowing the predicate is the whole defect; `blenderpath.blender_at` is
    the strict reading with the launcher redirection on top, and it is what
    the eight routes use. Register row RC-B2.
    """
    if not path:
        return ""
    path = os.path.expandvars(str(path)).strip().strip('"')
    if not path:
        return ""
    if os.path.isfile(path):
        if named and os.path.basename(path).lower() not in tuple(
                name.lower() for name in BLENDER_EXECUTABLES):
            return ""
        return path
    for name in BLENDER_EXECUTABLES:
        candidate = os.path.join(path, name)
        if os.path.isfile(candidate):
            return candidate
    return ""


def blender_search():
    """`(path, trail)` — the answer and every place looked, in order.

    **The trail is the product.** *"Blender was not found"* with nothing
    behind it is a dead end, and the one thing that resolves it — seeing
    which places were looked in and what each held — costs nothing to
    report. Never raises.

    **One answer to one question.** The four routes this function used to
    walk are the first four of the eight in `tools.blenderpath`, which is
    where the search now lives: a fifth route reads the PATH *Windows stores*
    rather than the snapshot this process was handed at start-up, and on this
    machine that is the difference between finding the build the user put on
    PATH and finding whatever an installer left behind. Every caller here —
    `blender_executable`, `open_capability`, `installed_versions` — sees the
    four extra routes by delegating rather than by growing a second copy of
    the search. Register row RC-B1; Explorer Next `a6876a1`, `98d4d3a`.

    The trail is a tuple now rather than a list, and it gains rows: a route
    that finds nothing still says it was asked.
    """
    from . import blenderpath
    path, trail, _route = blenderpath.search()
    return path, trail


def blender_executable():
    """Blender's path, or `""`. Nine ways, in order, and none of them a walk.

        setting          the Blender this person chose inside the product
        BLENDER          the environment variable, a file or a folder
        PATH             `shutil.which`, the ordinary case
        PATH entry       an entry that IS blender.exe — see `executable_at`
        live PATH        the PATH Windows stores, which this process may
                         predate — `tools.blenderpath` owns the reason
        installed        the folders an installer uses, newest first
        uninstall entry  `InstallLocation`, for an install somewhere else
        .blend           whatever opens a .blend file today
        Steam            every library folder Steam declares

    `blender_search()` is the same answer with the trail beside it, which is
    what a refusal shows. This wrapper exists because most callers want only
    the path.
    """
    return blender_search()[0]


#: A Blender version as its configuration directory spells it — `major.minor`,
#: which is also how every installer names the program folder (`Blender 5.2`).
_VERSION_IN_NAME = re.compile(r"(\d+\.\d+)")


def _all_executables():
    """Every Blender executable any discovery route can see, without stopping.

    `blender_search` returns the first and stops; that is right for launching
    and wrong for asking what a machine has.

    **All nine routes, not the first four.** A Blender found only by the live
    PATH, an uninstall entry, the `.blend` association or a Steam library was
    invisible here while `blender_executable()` launched it — so
    `installed_versions` reported `?` for the very build SRC was about to
    start, and `blenderpackage.config_root_status` called that version's
    profile orphaned. The routes are `blenderpath`'s; only the *stopping* is
    different. Register row RC-B1.

    The variable is read permissively — a person typed it — and every scanned
    route strictly, which is the split `executable_at`'s `named` argument
    exists for.
    """
    import glob as _glob
    from . import blenderpath
    out = []
    # The stored setting is route 0 of the search, so it is route 0 here too:
    # a version query that could not see the build SRC is about to launch is
    # the exact defect this function was widened to close (RC-B1, RC-C10).
    chosen = executable_at(blenderpath.setting_value())
    if chosen:
        out.append(chosen)
    configured = executable_at(os.environ.get(blenderpath.VARIABLE, ""))
    if configured:
        out.append(configured)
    for name in BLENDER_EXECUTABLES:
        got = shutil.which(name)
        if got:
            out.append(got)
    for _entry, found in blenderpath.blenders_on_path():
        out.append(found)
    for pattern in INSTALL_GLOBS:
        expanded = os.path.expandvars(pattern)
        if "%" in expanded:
            continue              # a variable this platform does not set
        for folder in sorted(_glob.glob(expanded)):
            got = blenderpath.blender_at(folder)
            if got:
                out.append(got)
    for _shown, where in blenderpath.uninstall_locations():
        got = blenderpath.blender_at(where)
        if got:
            out.append(got)
    association = blenderpath.association_command()
    if association:
        got = blenderpath.blender_at(association)
        if got:
            out.append(got)
    for folder in blenderpath.steam_folders():
        got = blenderpath.blender_at(folder)
        if got:
            out.append(got)
    return out


def installed_versions():
    """Every Blender `major.minor` this machine can be *shown* to have.

    **A configuration directory is not an install.** Uninstalling Blender
    leaves `<config>/<version>/` in place — preferences, bookmarks, add-ons --
    for ever, so anything that deploys by walking that tree eventually writes
    into a profile nothing can load from. `tools.blenderpackage` did exactly
    that, and the gate requiring every installed copy to match the checkout
    went red against Blender 3.2 on a machine where 3.2 no longer existed.

    **Empty means "could not be measured", never "none installed".** On a
    platform whose executable is `/usr/bin/blender` there is no version in any
    path, and a caller that read empty as *none* would deploy nowhere — which
    is the worse failure of the two, and the one this module's callers are
    warned about by name. Treat empty as unknown and keep the unfiltered
    behavior.

    **Three places are read, and none of them is the program.** The folder the
    executable sits in (`Blender 5.2\\blender.exe`), the executable's own name,
    and — the addition — a `major.minor` **directory beside it**, which is how
    Blender lays its own scripts out and the only one of the three that
    answers for a Steam library, whose path is `steamapps/common/Blender` with
    no version anywhere in it. Observed on this machine's one install:
    `C:\\Program Files\\Blender Foundation\\Blender 5.2\\5.2\\`.

    **`blender --version` is deliberately not asked.** It would answer every
    case, and it starts the program: this function is called from
    `blenderpath.diagnose`, which draws a settings row, and a version query
    that spawns a process is how a suite came to launch a real Blender on a
    machine running a certification run (BLENDER_PATH_INTEGRATION §5 hazard
    2). A name is free and cannot be a side effect. Where a name cannot
    answer, the version stays unknown and says so by being absent — which is
    what the paragraph above requires of every caller anyway.
    """
    found = set()
    for path in _all_executables():
        version = _version_of(path)
        if version:
            found.add(version)
    return tuple(sorted(found))


def version_of(path):
    """The `major.minor` of ONE executable, by its layout. `""` when unknown.

    `installed_versions` answers *what is on this machine*; this answers *what
    is this one*, which is the question `tools.blenderpackage.install_plan`
    asks to name the profile the add-on will be installed into (register
    RC-B5). Same reading, same refusal to run the program: a name is free and
    cannot be a side effect.
    """
    return _version_of(path) if path else ""


def _version_of(path):
    """The `major.minor` this executable's own layout names, or `""`."""
    for part in (os.path.basename(os.path.dirname(path)),
                 os.path.basename(path)):
        match = _VERSION_IN_NAME.search(part)
        if match:
            return match.group(1)
    # Blender keeps its scripts in a directory named for its version, beside
    # the executable. It is the only reading that answers for an install
    # whose folder is not named after a version — a Steam library, or a zip
    # somebody unpacked.
    folder = os.path.dirname(path)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return ""
    for name in names:
        match = _VERSION_IN_NAME.match(name)
        if match and match.group(1) == name and os.path.isdir(
                os.path.join(folder, name)):
            return match.group(1)
    return ""


def blender_not_found_message():
    """What to show instead of *"Blender was not found"*. Names every place.

    One sentence, one trail and every remedy, composed by
    `tools.blenderpath.not_found_message`. **The settings page and the
    Blender status object had two different answers to one question** — a
    trail on one and an unactionable paragraph on the other; delegating is
    what stops a third appearing here. Register row RC-B1.
    """
    from . import blenderpath
    return blenderpath.not_found_message()


def export_capability(path):
    """Can this asset be projected into a bundle? Delegates, never decides."""
    from ..tools import assetexport
    v = assetexport.verdict(path)
    return Capability(EXPORT, v.ok, v.kind, v.path or path, v.reason,
                      v.companion)


def open_capability(path):
    """Can it be projected **and** handed to a Blender we can find?

    Two failures, and a user needs to know which: an asset the SDK cannot
    project is a capability gap, and a Blender we cannot find is a five-second
    fix on their machine. Collapsing them into one disabled button taught
    neither.
    """
    exported = export_capability(path)
    if not exported:
        return Capability(OPEN, False, exported.kind, exported.path,
                          exported.reason, exported.companion,
                          code=exported.code)
    if not blender_executable():
        # **The trail, not the verdict.** "Blender was not found" is true and
        # unactionable, and it was wrong on a machine that had Blender on
        # PATH — see `executable_at`. Whatever the cause, the reader needs
        # every place that was looked in, and what to do about it.
        return Capability(
            OPEN, False, exported.kind, exported.path,
            "Blender was not found on this machine, so there is nothing to "
            "hand this asset to.",
            remedy=blender_not_found_message()
                   + "\n\nExport for Blender works either way: it writes the "
                     "bundle and you open it in Blender yourself.",
            code=NO_BLENDER)
    return Capability(OPEN, True, exported.kind, exported.path,
                      exported.reason)


def return_capability(path):
    """Is there a route from an edited bundle back into this asset's files?

    Asked of the **source asset**, which is what a button gates on. The bundle
    is checked again at apply time by `bundle_return_capability` — a user can
    always choose a folder holding something else.
    """
    exported = export_capability(path)
    kind = exported.kind
    if not exported:
        # **The export refusal is the whole story.** Composing a second
        # sentence here is how `FRONTEND.TXD` came to be told "can be sent to
        # Blender, but edits cannot come back" about a file that cannot be
        # sent to Blender at all. One fact, one owner.
        return Capability(RETURN, False, kind, exported.path, exported.reason,
                          exported.companion, code=exported.code)
    if kind in RETURN_ROUTES:
        gate = _CONTAINER_GATE.get(kind)
        if gate is not None:
            ok, why = gate(exported.path or path)
            if not ok:
                return Capability(
                    RETURN, False, kind, exported.path, why,
                    remedy="Export for Blender still works, and so does "
                           "exporting the model from the 3D view — both are "
                           "one-way.")
        ext = os.path.splitext(exported.path or path or "")[1].lower()
        if ext in ('.bgv', '.btv'):
            from . import xboxvehiclereturn, pspvehiclereturn, x360vehiclereturn
            if x360vehiclereturn.writable(exported.path or path)[0]:
                return Capability(RETURN, True, kind, exported.path, "Xbox360 source-bound positions and UV0 return within each object's original bounds; all other inflated vehicle bytes are carried.")
            if pspvehiclereturn.writable(exported.path or path)[0]:
                return Capability(RETURN, True, kind, exported.path,
                                  'PSP independent source-stream positions and UVs return within original bounds; other vehicle fields are carried.')
            if xboxvehiclereturn.writable(exported.path or path)[0]:
                return Capability(RETURN, True, kind, exported.path,
                                  'Xbox positions and UVs return within original object bounds; indices, normals, damage and collision are carried.')
        return Capability(RETURN, True, kind, exported.path,
                          _pcf_sentence(exported.path or path) if ext in PCF_CONTAINERS
                          else RCX_ROUTE_SENTENCE if ext in RCX_CONTAINERS
                          else RETURN_ROUTES[kind][1])
    why = RETURN_BLOCKED_REASON.get(
        kind, "no importer is registered for a %s, so an edited bundle has "
              "nowhere to go." % kind)
    return Capability(
        RETURN, False, kind, exported.path,
        "%s can be sent to Blender, but edits cannot come back: %s"
        % (os.path.basename(exported.path or path) or "This asset", why),
        remedy="Export for Blender still works, and so does exporting the "
               "model from the 3D view — both are one-way.",
        code=RETURN_BLOCKED)


def bundle_return_capability(bundle_dir):
    """Whether *this bundle* has a route home, read from its own manifest."""
    from ..model import bundle as bundle_mod
    if not bundle_mod.is_bundle(bundle_dir):
        return Capability(
            RETURN, False, "", bundle_dir,
            "That folder is not an asset bundle.",
            remedy="Choose the folder holding %s — the one exported for "
                   "Blender." % bundle_mod.MANIFEST)
    try:
        kind = bundle_mod.kind_of(bundle_mod.read(bundle_dir)) or ""
    except Exception as exc:                                # noqa: BLE001
        return Capability(RETURN, False, "", bundle_dir,
                          "This bundle's manifest could not be read: %s" % exc)
    if kind in RETURN_ROUTES:
        # **Answered for the file the bundle came from** (RC21 Candidate 2,
        # audit item 13): a Burnout 2 car bundle was told it is "written back
        # into its .bgv", a format it is not.
        why = RETURN_ROUTES[kind][1]
        doc = bundle_mod.read(bundle_dir) or {}
        ref = (doc.get("source_ref") or {}).get("path") or \
            doc.get("source") or ""
        if kind == "vehicle" and \
                os.path.splitext(str(ref))[1].lower() in RCX_CONTAINERS:
            why = RCX_ROUTE_SENTENCE
        if kind == "vehicle" and os.path.splitext(str(ref))[1].lower() in PCF_CONTAINERS:
            why = (PCF_GC_ROUTE_SENTENCE if doc.get('geometry_return') == 'b1-gc-fixed-position-uv-1'
                   else PCF_ROUTE_SENTENCE)
            if not doc.get('geometry_return'):
                return Capability(RETURN, False, kind, bundle_dir,
                                  'This B1 native vehicle bundle is a read-only projection; semantic edit return is unavailable.',
                                  code=RETURN_BLOCKED)
        if kind == 'vehicle' and doc.get('geometry_return') == 'x360-fixed-uv0-1':
            return Capability(RETURN, True, kind, bundle_dir, 'Xbox360 source-bound UV0 edits return; positions, topology, normals, rig and all other inflated bytes are carried.')
        if kind == 'vehicle' and doc.get('geometry_return') == 'x360-fixed-position-uv0-1':
            return Capability(RETURN, True, kind, bundle_dir, "Xbox360 source-bound positions and UV0 return within each object's original bounds; topology, packed normals, rig and all other inflated bytes are carried.")
        if kind == 'vehicle' and doc.get('projected_from') == 'x360':
            return Capability(RETURN, False, kind, bundle_dir,
                              'Xbox360 native source streams are a read-only inspection projection.',
                              code=RETURN_BLOCKED)
        if kind == 'vehicle' and doc.get('geometry_return') == 'psp-ge-fixed-position-uv-2':
            return Capability(RETURN, True, kind, bundle_dir,
                              'PSP independent source-stream positions and UVs return within original bounds; topology, normals, materials, rig and collision are carried.')
        if kind == 'vehicle' and doc.get('projected_from') == 'psp':
            return Capability(RETURN, False, kind, bundle_dir,
                              'This PSP bundle is an assembled inspection projection; native return requires the independent source-stream authoring projection.',
                              code=RETURN_BLOCKED)
        if kind == 'vehicle' and doc.get('geometry_return') == 'xbox-indexed24-fixed-position-uv-1':
            why = 'Xbox vehicle positions and UVs return within original bounds; topology, normals, damage, collision and runtime data are carried.'
        return Capability(RETURN, True, kind, bundle_dir, why)
    return Capability(
        RETURN, False, kind, bundle_dir,
        "This is a %s bundle, and nothing writes that kind back yet."
        % (kind or "unknown"), code=RETURN_BLOCKED)


def capabilities(path):
    """All three verbs for one asset, as `{verb: Capability}`."""
    return {OPEN: open_capability(path),
            EXPORT: export_capability(path),
            RETURN: return_capability(path)}


def summary(path):
    """Three lines a person can read. Used by the CLI and the support bundle."""
    caps = capabilities(path)
    return ["%-20s %-3s  %s" % (VERB_LABEL[v],
                                "yes" if caps[v] else "no",
                                caps[v].reason)
            for v in VERBS]


def main(argv=None):
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        sys.stderr.write("usage: python -m srcsdk.tools.blendercap <asset>\n")
        return 2
    for path in argv:
        print(path)
        for line in summary(path):
            print("  " + line)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
