"""
srcsdk.core.productcap — the product capability contract.

    answer = productcap.answer(locator, productcap.AUTHOR)
    answer.available        -> the button's enabled state
    answer.sentence         -> why not, or what the experimental part is
    productcap.capability("b2.car.geometry.ps2-retail-ntscu").release_class

**Why this module exists (RC21 Candidate 2).** RC21 Candidate 1 certified a
Burnout 2 car route whose codec, writer and Blender record all agreed, and
the person using the Explorer still could not finish the job: a car opened
from the disc image could not come back, the written car stopped as a loose
file, and the page said "edit and write back" about Xbox and GameCube cars the
writer refuses (*RC21_PROPAGATION_AUDIT.md*). Every one of those answers was
derived from a fact about a **codec** or an **extension**. None was derived
from the question a person asks, which is about a **journey**: *can I take
this car, from where I opened it, to a game that runs it?*

So a capability here is scoped by every dimension that changes that answer,
and it is a list of **stages**, not a flag:

* **scope** — title, platform, population (the car's declared layout
  revision), build (the executable's catalog identifier and build type),
  source kind (inside a disc image, in a game folder, or a loose file), asset
  kind (`b2.car.rcx`, `b2.car.rcf`, `track`, ...);
* **stages** — `open` through `runtime`, each `PROVEN`, `REFUSED`,
  `NOT_APPLICABLE` or `NOT_MEASURED`, with its evidence;
* **release class** — `USER_JOURNEY_CLOSED` only when every mandatory stage
  of one ordinary journey is proven (and the seal holds a journey certificate
  for the bundle it seals); `SDK_ONLY` when the work exists and no button
  reaches it; `EXPERIMENTAL_WITH_EXPLICIT_MISSING_STAGE` when a person can do
  it and a named stage has not been measured.

**Nothing is inferred from an extension alone.** An `.rcx` is answered from
its own header (layout revision, byte order) and from where it was opened.

**One owner.** The Explorer's Blender panel, `core.verbs`' per-file rows,
`codecs.rcx`'s `authoring_refusal`, the generated capability pages and the
release notes read this module; none of them restates it. A route that gains
a stage gains it here.

Layer 1 (core). Imports codecs, discs and identity lazily, inside functions,
so importing the contract costs nothing.
"""
import collections
import os

# -- the vocabulary -----------------------------------------------------------

#: Every stage a user-visible authoring journey passes through, in order.
STAGES = ("open", "identify", "source_backing", "export", "blender_import",
          "edit", "blender_export", "plan", "write", "validate", "package",
          "apply", "read_back", "runtime")

PROVEN = "PROVEN"
REFUSED = "REFUSED"
NOT_APPLICABLE = "NOT_APPLICABLE"
NOT_MEASURED = "NOT_MEASURED"
STATES = (PROVEN, REFUSED, NOT_APPLICABLE, NOT_MEASURED)

USER_JOURNEY_CLOSED = "USER_JOURNEY_CLOSED"
SDK_ONLY = "SDK_ONLY"
EXPERIMENTAL = "EXPERIMENTAL_WITH_EXPLICIT_MISSING_STAGE"
#: A record that states a boundary rather than releasing anything: the
#: operation is refused for this scope, with the reason.
NOT_OFFERED = "NOT_OFFERED"
CLASSES = (USER_JOURNEY_CLOSED, SDK_ONLY, EXPERIMENTAL, NOT_OFFERED)

#: The operations a person asks for, and the stages each one needs. An
#: operation is available exactly when every stage it needs is `PROVEN` or
#: `NOT_APPLICABLE` for the scope. `runtime` is in no operation: it decides
#: the release class, never whether a button works.
AUTHOR = "author"
PACKAGE = "package"
INSTALL = "install"
OPERATIONS = collections.OrderedDict([
    (AUTHOR, ("open", "identify", "source_backing", "export",
              "blender_import", "edit", "blender_export", "plan", "write",
              "validate")),
    (PACKAGE, ("open", "identify", "source_backing", "export",
               "blender_import", "edit", "blender_export", "plan", "write",
               "validate", "package")),
    (INSTALL, ("open", "identify", "source_backing", "export",
               "blender_import", "edit", "blender_export", "plan", "write",
               "validate", "package", "apply", "read_back")),
])

DISC = "disc"
FOLDER = "folder"
STANDALONE = "standalone"
SOURCE_KINDS = (DISC, FOLDER, STANDALONE)

#: Asset kinds the contract answers for, by extension. A kind not here gets
#: no record and the caller keeps its own (older) answer: the contract never
#: invents a refusal for a format nobody has scoped.
KIND_OF_EXTENSION = {
    ".rcx": "b2.car.rcx", ".rcf": "b2.car.rcf",
    ".psw": "track", ".p2w": "track", ".p1w": "track",
    ".xbw": "track",
    ".bgd": "track.member", ".sgd": "track.member", ".bcd": "track.member",
}

#: A Burnout 3 vehicle project (`model.vehicleproject`, target `b3-ps2`)
#: and a Burnout 2 car project (`tools.b2carproject`, target `b2-ps2`).
#: **No extension maps to either**: a project is reached through the
#: Explorer's project and car pages, so these kinds scope records the
#: generated pages, the release notes and the journey certificates read,
#: and change no file's answer (RC22).
B3_PROJECT = "b3.vehicle.project"
B2_CAR_PROJECT = "b2.car.project"

#: Burnout 2 car layouts, by the revision word `.rcx` declares (measured over
#: the 18 held Burnout 2 builds, RC21 Candidate 2: 0x0009 on the 2002-07-27/29
#: prototypes, 0x000A on 2002-08-05 and the three demos, 0x000B on the
#: 2002-08-31 prototypes and the five PS2 retail builds, 0x2001 on Xbox,
#: 0x2003 on GameCube).
B2_PS2_LAYOUT = 0x000B


class Stage(collections.namedtuple("Stage", "state evidence")):
    """One stage of one capability: its state and what shows it."""


class Scope(collections.namedtuple(
        "Scope", "title platform population build build_type source_kind "
                 "asset_kind")):
    """The dimensions an answer depends on, measured from one file."""

    def describe(self):
        bits = [self.title or "unknown title", self.platform or "?",
                self.population or "?", self.build or "unidentified build",
                self.source_kind or "?", self.asset_kind or "?"]
        return " / ".join(bits)


class Capability(object):
    """One user-visible capability over one scope."""

    def __init__(self, ident, label, stages, release_class, title="",
                 platforms=(), populations=(), builds=(), build_types=(),
                 source_kinds=(), asset_kinds=(), mandatory=STAGES,
                 journeys=(), new_in="", why_refused="", note=""):
        self.id = ident
        self.label = label
        self.title = title
        self.platforms = tuple(platforms)
        self.populations = tuple(populations)
        self.builds = tuple(builds)
        self.build_types = tuple(build_types)
        self.source_kinds = tuple(source_kinds)
        self.asset_kinds = tuple(asset_kinds)
        self.stages = collections.OrderedDict(
            (name, stages.get(name, Stage(NOT_APPLICABLE, "")))
            for name in STAGES)
        self.release_class = release_class
        self.mandatory = tuple(mandatory)
        #: Named journey certificates a seal must hold for this capability
        #: before it may ship as `USER_JOURNEY_CLOSED`.
        self.journeys = tuple(journeys)
        self.new_in = new_in
        #: The refusal sentence when an operation is refused for this scope.
        #: A function of the scope when it depends on the file.
        self.why_refused = why_refused
        self.note = note

    def state(self, stage):
        return self.stages[stage].state

    def missing(self):
        """Mandatory stages that are not proven, in order."""
        return tuple(s for s in self.mandatory
                     if self.stages[s].state not in (PROVEN, NOT_APPLICABLE))

    def matches(self, scope):
        def ok(allowed, value):
            return not allowed or value in allowed
        # Titles compare by `core.title.title_key`: a folder's profile says
        # "Burnout 2: Point of Impact" and a disc's registry row "Burnout 2",
        # and both are one title.
        return (ok((_title_key(self.title),) if self.title else (),
                   _title_key(scope.title))
                and ok(self.platforms, scope.platform)
                and ok(self.populations, scope.population)
                and ok(self.builds, scope.build)
                and ok(self.build_types, scope.build_type)
                and ok(self.source_kinds, scope.source_kind)
                and ok(self.asset_kinds, scope.asset_kind))

    def operation_stages(self, operation):
        return OPERATIONS[operation]

    def allows(self, operation):
        return all(self.stages[s].state in (PROVEN, NOT_APPLICABLE)
                   for s in OPERATIONS[operation])

    def blocking(self, operation):
        """The first stage that stops `operation`, or `""`."""
        for s in OPERATIONS[operation]:
            if self.stages[s].state not in (PROVEN, NOT_APPLICABLE):
                return s
        return ""

    def as_dict(self):
        out = collections.OrderedDict()
        out["id"] = self.id
        out["label"] = self.label
        out["release_class"] = self.release_class
        out["scope"] = collections.OrderedDict([
            ("title", self.title), ("platforms", list(self.platforms)),
            ("populations", list(self.populations)),
            ("builds", list(self.builds)),
            ("build_types", list(self.build_types)),
            ("source_kinds", list(self.source_kinds)),
            ("asset_kinds", list(self.asset_kinds))])
        out["stages"] = collections.OrderedDict(
            (k, {"state": v.state, "evidence": v.evidence})
            for k, v in self.stages.items())
        out["mandatory"] = list(self.mandatory)
        out["missing"] = list(self.missing())
        out["journeys"] = list(self.journeys)
        out["new_in"] = self.new_in
        out["note"] = self.note
        return out


def _title_key(name):
    from . import title as _title
    return _title.title_key(name)


def _s(state, evidence=""):
    return Stage(state, evidence)


# -- the evidence the Burnout 2 car stages rest on ----------------------------

_EXPORT = ("tools.assetexport over the codec's own triangle list; a disc-image "
           "locator records the car's digest and its path inside the image "
           "(RC21 C2, test_rc21_closure.DiscSourceBacking)")
_BLENDER = ("BA² 0.11.0 imports the bundle and records reshaped meshes as "
            "vehicle_geometry.json (test_rcxreturn, real Blender 5.2 scenes)")
_PLAN = ("tools.rcxreturn.plan joins the record to the source by digest and "
         "face order; Explorer Apply edits shows one row per mesh "
         "(test_adapter_rcx_return, test_b2_journey_closure)")
_WRITE = ("tools.vehiclegen regenerates the moved meshes; the container "
          "verifier, the semantic diff and the codec's validation must pass; "
          "verify-then-commit and read back (B2_VEHICLE_ROUNDTRIP_CERT.md)")
_PACKAGE = ("tools.replacepatch composes a BPatcher format-2 replacement for "
            "the build the car came from (test_rc21_closure.ReplacementRoute)")
_APPLY = ("the packaged BPatcher.exe apply writes a patched copy and never "
          "the source; Explorer reads the replaced file back out of the copy "
          "and compares digests (journey certificate)")
_RUNTIME_NTSCU = ("a reshaped DRIVEED.RCX booted in PCSX2 from a patched copy "
                  "of SLUS-20497, driven, replayed and restarted (RC21 C2); "
                  "in RC22 inside a car project with its front-end model, "
                  "driven into walls at speed and restarted (journey "
                  "certificates B2-PS2-CARPROJECT-DISC and -FOLDER)")
_RUNTIME_PROJECT = ("the patched copy holding both written models cold-boots "
                    "in PCSX2; the race model's edit is drawn, driven into "
                    "walls at speed and reloaded by Retry; the front-end "
                    "model is installed and read back (journey certificates "
                    "B2-PS2-CARPROJECT-DISC and -FOLDER)")
_RUNTIME_B3 = ("B3_VEHICLE_RUNTIME_CERT.md: an authored car on the old rigid "
               "lanes, the RC22 default and a painted crease, each loaded "
               "from its own disc (read from the vehicle pool), raced and "
               "crashed at the same wall: a flat lifted bonnet, a bent one "
               "and one folded at the crease; the packaged journey "
               "B3-PS2-AUTHORED-CAR")


_B2_PROJECT = ("tools.b2carproject: one project per car holds the race "
               "and front-end models, the build they came from and each "
               "written model; b2carvalidate re-checks a written model when "
               "it is packaged (test_b2carproject, test_b2_car_project)")
_B2_PROJECT_PACKAGE = ("b2carproject.package: one BPatcher format-2 patch "
                       "replaces every written model of the car "
                       "(test_b2_car_project)")

_B2_AUTHOR_EDIT = ("BA² 0.13.0 records reshaped meshes with texture "
                   "coordinates (route 2), deleted parts, the Burnout 2 Tags "
                   "arrows and a painted skin (test_rcxauthoring_blender, "
                   "real Blender 5.2)")
_B2_AUTHOR_PLAN = ("tools.rcxreturn.plan: reshape, rebuild (faces changed or "
                   "a new body), removal, tag points, paint; Explorer shows "
                   "one row per edit (test_b2_authoring_route)")
_B2_AUTHOR_WRITE = ("model.rcxauthor (Burnout 2 strip runs proved by the "
                    "decoder's own rule, damage transferred, relayout), "
                    "model.rcxbody (cage, shadow, tags follow), "
                    "model.vehicleskinb2 (paint); test_rcxtopology, "
                    "test_rcxbody, test_vehicleskinb2")
_RUNTIME_B2_NEWBODY = ("a body built from quads in DRIVEED's slots, painted, "
                       "with its own lights, booted from a patched copy of "
                       "SLUS-20497: drawn, driven in Lesson One, crashed, "
                       "replayed and restarted; its damage morph dents it "
                       "where it hits (A/B against the same car with no "
                       "damage, rc23/runtime/newbody); the same body in the "
                       "Coupe's slots drawn on the car-select screen (its "
                       "front-end model) and raced (rc23/runtime/"
                       "newbody-coupe); the journeys' "
                       "patched copies cold-boot and drive (journey "
                       "certificates B2-PS2-AUTHORING-DISC and -FOLDER)")
_RUNTIME_B2_OTHER = ("the Korean (SLKA-25039) and both PAL (SLES-51044, "
                     "SLES-52968) retail games hold the same 88 car files, "
                     "front end and sound modules as SLUS-20497 (byte for "
                     "byte), so a car project writes the same models on "
                     "them; the RC23 new body booted from a patched copy of "
                     "each, drawn and driven in Lesson One (PAL: after the "
                     "50/60 Hz page), replayed (rc24/runtime/korea-newbody, "
                     "pal-newbody, pal2-newbody); the journeys' patched "
                     "copies cold-boot and drive (journey certificates "
                     "B2-PS2-AUTHORING-KOREA-DISC, -PAL-DISC, -PAL2-DISC)")
_B2_OTHER_PROJECT = ("a car project of a Burnout 2 PS2 build the authoring "
                     "journeys do not cover (the Japanese release, whose 44 "
                     "car models differ from SLUS-20497's) is written, "
                     "packaged and applied by the same code; it has not been "
                     "booted on that build")

_B3_OPEN = ("model.vehicleproject: a vehicle project created or opened in "
            "the Explorer, or created from a stock car")
_B3_BUILD = ("the project's authored_against build, identified by its boot "
             "executable")
_B3_SOURCE = ("the identified build's own donor, carrier, roster and "
              "front-end files, read from the build")
_B3_BLENDER = ("tools.blender_launch opens the project with the packaged "
               "add-on; a car created from a stock car arrives with its own "
               "part crumple weights (RC22, test_vehiclepartweights)")
_B3_EDIT = ("geometry, roles, wheels, hinges, part crumple weights (the "
            "Burnout Part Bone A group; Fill In Part Weights, RC22), paint")
_B3_EXPORT = ("blender.carexport: the projection, with painted part weights "
              "at every level of detail (RC22)")
_B3_PLAN = "vehicleproject.readiness and tools.carauthor.plan (Validate)"
_B3_WRITE = ("model.carbuild: every render chain generated; body-part "
             "influence lanes in Burnout 3's own encoding (RC22 "
             "part_weights row)")
_B3_VALIDATE = "carbuild.verify and knowledge.authorseverity"
_B3_PACKAGE = "Build the mod: tools.modexport and tools.bpatchbuild"
_B3_APPLY = ("the packaged BPatcher installs into a copy of the disc; the "
             "Explorer reads the copy back")


def _b3_stages(**override):
    base = collections.OrderedDict([
        ("open", _s(PROVEN, _B3_OPEN)),
        ("identify", _s(PROVEN, _B3_BUILD)),
        ("source_backing", _s(PROVEN, _B3_SOURCE)),
        ("export", _s(PROVEN, _B3_BLENDER)),
        ("blender_import", _s(PROVEN, _B3_BLENDER)),
        ("edit", _s(PROVEN, _B3_EDIT)),
        ("blender_export", _s(PROVEN, _B3_EXPORT)),
        ("plan", _s(PROVEN, _B3_PLAN)),
        ("write", _s(PROVEN, _B3_WRITE)),
        ("validate", _s(PROVEN, _B3_VALIDATE)),
        ("package", _s(PROVEN, _B3_PACKAGE)),
        ("apply", _s(PROVEN, _B3_APPLY)),
        ("read_back", _s(PROVEN, _B3_APPLY)),
        ("runtime", _s(NOT_MEASURED, "")),
    ])
    for key, value in override.items():
        base[key] = value
    return base


def _car_stages(**override):
    base = collections.OrderedDict([
        ("open", _s(PROVEN, "core.openable reads the car inside a disc image "
                            "or a folder")),
        ("identify", _s(PROVEN, "the car's own layout revision and byte "
                                "order, and the build's boot executable")),
        ("source_backing", _s(PROVEN, _EXPORT)),
        ("export", _s(PROVEN, _EXPORT)),
        ("blender_import", _s(PROVEN, _BLENDER)),
        ("edit", _s(PROVEN, "vertex positions of existing render meshes at "
                            "fixed topology")),
        ("blender_export", _s(PROVEN, _BLENDER)),
        ("plan", _s(PROVEN, _PLAN)),
        ("write", _s(PROVEN, _WRITE)),
        ("validate", _s(PROVEN, _WRITE)),
        ("package", _s(PROVEN, _PACKAGE)),
        ("apply", _s(PROVEN, _APPLY)),
        ("read_back", _s(PROVEN, _APPLY)),
        ("runtime", _s(NOT_MEASURED, "")),
    ])
    for key, value in override.items():
        base[key] = value
    return base


def _layout_refusal(scope):
    return ("SRC regenerates Burnout 2 car geometry for the PlayStation 2 "
            "layout (revision 0x%04X: the five PS2 retail builds and the "
            "2002-08-31 prototypes) and this car declares %s. It can be "
            "opened, previewed and exported, and its edits cannot be written "
            "back. This is a limit of SRC's writer, not of the game."
            % (B2_PS2_LAYOUT, scope.population or "another layout"))


_NOT_RETAIL = ("This car belongs to a prototype or a demo of Burnout 2. SRC "
               "opens, previews and exports it in full. Changes are written "
               "back for retail games only, so open the car from a retail "
               "game to edit it.")

_LOOSE = ("This car is a loose file, so SRC cannot tell which game build it "
          "belongs to, and a patch has to name one. Open the car from your "
          "disc image or your game folder to build an install patch.")

_TRACK = ("Track edits made in Blender are written back by the SDK's "
          "tools.trackimport. The Explorer's Apply edits does not run that "
          "route yet, so from the Explorer a track or one of its files is "
          "opened, previewed and exported, not written back.")

#: Populations the writer regenerates. Every other `.rcx` population is
#: refused by `_layout_refusal`, named rather than guessed.
_PS2 = "ps2-0x000B"

REGISTRY = (
    Capability(
        "b2.car.geometry.ps2-retail-ntscu",
        "Reshape a Burnout 2 PS2 car in Blender and install it into a copy "
        "of the game",
        _car_stages(runtime=_s(PROVEN, _RUNTIME_NTSCU)),
        USER_JOURNEY_CLOSED, title="Burnout 2", platforms=("ps2",),
        populations=(_PS2,), builds=("SLUS-20497",),
        build_types=("Retail",), source_kinds=(DISC, FOLDER),
        asset_kinds=("b2.car.rcx",),
        journeys=("B2-PS2-CARPROJECT-DISC", "B2-PS2-CARPROJECT-FOLDER"),
        new_in="RC21"),
    Capability(
        "b2.car.project.ps2-retail-ntscu",
        "Make a car project of a Burnout 2 PS2 car, reshape its race and "
        "front-end models in Blender, and install both with one patch",
        _car_stages(plan=_s(PROVEN, _B2_PROJECT),
                    validate=_s(PROVEN, _B2_PROJECT),
                    package=_s(PROVEN, _B2_PROJECT_PACKAGE),
                    runtime=_s(PROVEN, _RUNTIME_PROJECT)),
        USER_JOURNEY_CLOSED, title="Burnout 2", platforms=("ps2",),
        populations=(_PS2,), builds=("SLUS-20497",),
        build_types=("Retail",), source_kinds=(DISC, FOLDER),
        asset_kinds=(B2_CAR_PROJECT,), new_in="RC22",
        journeys=("B2-PS2-CARPROJECT-DISC", "B2-PS2-CARPROJECT-FOLDER"),
        note="Each model is written and validated on its own page; the "
             "project installs every written model together."),
    Capability(
        "b2.car.authoring.ps2-retail-ntscu",
        "Author a Burnout 2 PS2 car in Blender: reshape it, add or delete "
        "faces, build a new body in its slots, paint it, place its lights, "
        "and install it into a copy of the game",
        _car_stages(edit=_s(PROVEN, _B2_AUTHOR_EDIT),
                    plan=_s(PROVEN, _B2_AUTHOR_PLAN),
                    write=_s(PROVEN, _B2_AUTHOR_WRITE),
                    validate=_s(PROVEN, _B2_PROJECT),
                    package=_s(PROVEN, _B2_PROJECT_PACKAGE),
                    apply=_s(PROVEN, _APPLY),
                    read_back=_s(PROVEN, _APPLY),
                    runtime=_s(PROVEN, _RUNTIME_B2_NEWBODY)),
        # **Closed by its journeys** (RC23): the seal refuses without a
        # certificate for each, on the bundle it seals (`tools.journeycert`).
        USER_JOURNEY_CLOSED, title="Burnout 2", platforms=("ps2",),
        populations=(_PS2,), builds=("SLUS-20497",),
        build_types=("Retail",), source_kinds=(DISC, FOLDER),
        asset_kinds=(B2_CAR_PROJECT, "b2.car.rcx", "b2.car.rcf"),
        new_in="RC23",
        journeys=("B2-PS2-AUTHORING-DISC", "B2-PS2-AUTHORING-FOLDER"),
        note="The car's slots are the author's: its paint body, glass and "
             "other surfaces, its flying parts (up to eight), its wheel. "
             "What a new body does not author comes from the car it "
             "replaces: physics, handling, sound, the camera."),
    # **The other retail builds whose car files are SLUS-20497's** (RC24).
    # Before this record a car project there matched nothing
    # (`find` → None), so it was ungoverned rather than experimental.
    Capability(
        "b2.car.authoring.ps2-retail-pal-korea",
        "Author a Burnout 2 PS2 car of the Korean or a PAL retail game in "
        "Blender and install it into a copy of the game",
        _car_stages(edit=_s(PROVEN, _B2_AUTHOR_EDIT),
                    plan=_s(PROVEN, _B2_AUTHOR_PLAN),
                    write=_s(PROVEN, _B2_AUTHOR_WRITE),
                    validate=_s(PROVEN, _B2_PROJECT),
                    package=_s(PROVEN, _B2_PROJECT_PACKAGE),
                    apply=_s(PROVEN, _APPLY),
                    read_back=_s(PROVEN, _APPLY),
                    runtime=_s(PROVEN, _RUNTIME_B2_OTHER)),
        USER_JOURNEY_CLOSED, title="Burnout 2", platforms=("ps2",),
        populations=(_PS2,), builds=("SLKA-25039", "SLES-51044",
                                     "SLES-52968"),
        build_types=("Retail",), source_kinds=(DISC, FOLDER),
        asset_kinds=(B2_CAR_PROJECT, "b2.car.rcx", "b2.car.rcf"),
        new_in="RC24",
        journeys=("B2-PS2-AUTHORING-KOREA-DISC", "B2-PS2-AUTHORING-PAL-DISC",
                  "B2-PS2-AUTHORING-PAL2-DISC"),
        note="The car files are SLUS-20497's, byte for byte; the patch names "
             "the build it was made from."),
    # Decision of 2026-12-14: mods are for retail games. A prototype or a demo
    # is read and exported in full and never written back. This record comes
    # before every car record that names no build type, so it answers first.
    Capability(
        "b2.car.not-retail",
        "Change a car of a Burnout 2 prototype or demo",
        _car_stages(edit=_s(NOT_APPLICABLE, ""),
                    blender_export=_s(NOT_APPLICABLE, ""),
                    write=_s(REFUSED, _NOT_RETAIL),
                    validate=_s(NOT_APPLICABLE, ""),
                    package=_s(NOT_APPLICABLE, ""),
                    apply=_s(NOT_APPLICABLE, ""),
                    read_back=_s(NOT_APPLICABLE, ""),
                    plan=_s(REFUSED, _NOT_RETAIL),
                    runtime=_s(NOT_APPLICABLE, "")),
        NOT_OFFERED, title="Burnout 2",
        build_types=("Prototype", "Demo"),
        asset_kinds=("b2.car.rcx", "b2.car.rcf", B2_CAR_PROJECT),
        why_refused=_NOT_RETAIL),
    Capability(
        "b2.car.geometry.ps2-other-builds",
        "Reshape a Burnout 2 PS2 car of another retail build",
        _car_stages(), EXPERIMENTAL, title="Burnout 2", platforms=("ps2",),
        populations=(_PS2,), source_kinds=(DISC, FOLDER),
        asset_kinds=("b2.car.rcx",), new_in="RC21",
        note="Written, packaged and applied by the same code as the NTSC-U "
             "journey; not yet booted on this build (the Japanese release: "
             "the Korean and PAL retail games have their own record). A "
             "prototype or a demo is refused by its own record."),
    Capability(
        "b2.car.geometry.ps2-frontend-model",
        "Reshape a Burnout 2 PS2 car's front-end model (.rcf)",
        _car_stages(), EXPERIMENTAL, title="Burnout 2", platforms=("ps2",),
        populations=(_PS2,), source_kinds=(DISC, FOLDER),
        asset_kinds=("b2.car.rcf",), new_in="RC21",
        note="The .rcf is the model the car-select menus draw. On the "
             "retail games whose authoring journeys close (SLUS-20497, "
             "SLKA-25039, SLES-51044, SLES-52968) the authoring records "
             "govern it, and an edited one is drawn on the car-select "
             "carousel (rc23/runtime/newbody-coupe; DRIVEED's with Driver's "
             "Ed unlocked, rc24/runtime/driveed-profile1). On the builds "
             "left here it is written, packaged and applied by the same code "
             "and has not been seen."),
    Capability(
        "b2.car.geometry.ps2-loose-file",
        "Reshape a loose Burnout 2 PS2 car file",
        _car_stages(package=_s(REFUSED, _LOOSE), apply=_s(REFUSED, _LOOSE),
                    read_back=_s(NOT_APPLICABLE, "")),
        EXPERIMENTAL, title="Burnout 2", platforms=("ps2",),
        populations=(_PS2,), source_kinds=(STANDALONE,),
        asset_kinds=("b2.car.rcx", "b2.car.rcf"), new_in="RC21",
        why_refused=_LOOSE),
    Capability(
        "b2.car.geometry.other-layouts",
        "Reshape a Burnout 2 car of another platform or an earlier layout",
        _car_stages(write=_s(REFUSED, "tools.vehiclegen generates layout "
                                      "0x000B only"),
                    validate=_s(NOT_APPLICABLE, ""),
                    package=_s(NOT_APPLICABLE, ""),
                    apply=_s(NOT_APPLICABLE, ""),
                    read_back=_s(NOT_APPLICABLE, ""),
                    plan=_s(REFUSED, "tools.rcxreturn.writable refuses the "
                                     "layout")),
        NOT_OFFERED, title="Burnout 2", asset_kinds=("b2.car.rcx",
                                                     "b2.car.rcf"),
        why_refused=_layout_refusal),
    Capability(
        "b2.car.project.ps2-other-builds",
        "Make a car project of a Burnout 2 PS2 car of another build",
        _car_stages(plan=_s(PROVEN, _B2_PROJECT),
                    validate=_s(PROVEN, _B2_PROJECT),
                    package=_s(PROVEN, _B2_PROJECT_PACKAGE)),
        EXPERIMENTAL, title="Burnout 2", platforms=("ps2",),
        populations=(_PS2,), source_kinds=(DISC, FOLDER),
        asset_kinds=(B2_CAR_PROJECT,), new_in="RC24",
        note=_B2_OTHER_PROJECT),
    Capability(
        "b3.car.authored.ps2",
        "Author a Burnout 3 PS2 car in Blender, with body parts that "
        "crumple, and install it into a copy of the game",
        _b3_stages(runtime=_s(PROVEN, _RUNTIME_B3)), USER_JOURNEY_CLOSED,
        title="Burnout 3", platforms=("ps2",),
        source_kinds=(DISC, FOLDER), asset_kinds=(B3_PROJECT,),
        journeys=("B3-PS2-AUTHORED-CAR",), new_in="RC12",
        note="RC22 changes what a build writes: detachable parts carry "
             "two-bone crumple weights (a default, or the modeler's "
             "painting) and a car created from a stock car keeps its own."),
    Capability(
        "b2.track.folder.author",
        "Edit a Burnout 2 track in Blender and write its files back",
        collections.OrderedDict([
            ("open", _s(PROVEN, "core.openable on an extracted track")),
            ("identify", _s(PROVEN, "Burnout 2 PS2 build profile")),
            ("source_backing", _s(PROVEN, "bundle.source_ref")),
            ("export", _s(PROVEN, "tools.assetexport")),
            ("blender_import", _s(PROVEN, "BA² track scenes")),
            ("edit", _s(PROVEN, "gameplay, geometry, collision and chevrons")),
            ("blender_export", _s(PROVEN, "blender.sceneread.save")),
            ("plan", _s(PROVEN, "tools.trackreturn.plan; B2 APTL identity and mixed-edit controls")),
            ("write", _s(PROVEN, "tools.trackreturn.publish; PSW/P2W collision fan-out")),
            ("validate", _s(PROVEN, "native BGD/PSS/PSW/P2W readback controls")),
            ("package", _s(NOT_MEASURED, "disc package route not integrated")),
            ("apply", _s(NOT_MEASURED, "local runtime installation not measured")),
            ("read_back", _s(PROVEN, "all emitted files compared with composed bytes")),
            ("runtime", _s(PROVEN, "APTS one-player collision, grid, checkpoint and chevron diagnostics; two-player P2W player-one contact in isolated PCSX2")),
        ]),
        EXPERIMENTAL, title="Burnout 2", platforms=("ps2",),
        source_kinds=(FOLDER,), asset_kinds=("track",),
        note="Extracted track files only; APTS diagnostic runtime is proven in isolated PCSX2, while other tracks, disc integration and hardware remain open."),
    Capability(
        "track.edit.blender",
        "Edit a track in Blender and write it back",
        collections.OrderedDict([
            ("open", _s(PROVEN, "core.openable, inside a disc image or a "
                                "folder")),
            ("identify", _s(PROVEN, "the build's boot executable")),
            ("source_backing", _s(PROVEN, "bundle.source_ref")),
            ("export", _s(PROVEN, "tools.assetexport")),
            ("blender_import", _s(PROVEN, "BA² track scenes")),
            ("edit", _s(PROVEN, "cameras, lanes, triggers, lights, world "
                                "geometry (blender.sceneread)")),
            ("blender_export", _s(PROVEN, "blender.sceneread.save")),
            ("plan", _s(REFUSED, _TRACK)),
            ("write", _s(PROVEN, "tools.trackimport (SDK)")),
            ("validate", _s(PROVEN, "tools.trackimport (SDK)")),
            ("package", _s(NOT_MEASURED, "")),
            ("apply", _s(REFUSED, _TRACK)),
            ("read_back", _s(NOT_MEASURED, "")),
            ("runtime", _s(NOT_MEASURED, "")),
        ]),
        SDK_ONLY, asset_kinds=("track", "track.member"), why_refused=_TRACK),
)


# Bounded native-file returns have their own route kinds. They do not map
# every .bgv extension to a writable car, and confer no disc-install claim.
def _native_file_stages(owner, report):
    stages = collections.OrderedDict(
        (name, _s(PROVEN, owner + "; " + report))
        for name in STAGES[:10])
    stages["package"] = _s(REFUSED, "No native disc replacement journey is certified for this route.")
    stages["apply"] = _s(REFUSED, "Write a separate native file; disc installation is not offered.")
    stages["read_back"] = _s(PROVEN, "Written native file reparsed and independently checked; " + report)
    stages["runtime"] = _s(NOT_MEASURED, "Cold-boot acceptance remains open; " + report)
    return stages

REGISTRY += (
    Capability(
        "legends.vehicle.fixed.psp", "Edit source-bound Legends PSP positions and UVs",
        _native_file_stages("tools.pspvehiclereturn", "PSP_VEHICLE_WRITE_STATE.md"),
        EXPERIMENTAL, title="Burnout Legends", platforms=("psp",),
        populations=("psp-ge-fixed-position-uv-2",),
        source_kinds=(DISC, FOLDER, STANDALONE),
        asset_kinds=("psp.vehicle.fixed",), new_in="frontier-closure",
        note="Ordinary source-bound object route only. Six weighted-only legacy Legends files refuse Blender return. Normal, topology, material and placement changes refuse; runtime unmeasured."),
    Capability(
        "dominator.vehicle.fixed.psp", "Edit source-bound Dominator PSP positions and UVs",
        _native_file_stages("tools.pspvehiclereturn", "PSP_VEHICLE_WRITE_STATE.md"),
        EXPERIMENTAL, title="Burnout Dominator", platforms=("psp",),
        populations=("psp-ge-fixed-position-uv-2",),
        source_kinds=(DISC, FOLDER, STANDALONE),
        asset_kinds=("psp.vehicle.fixed",), new_in="frontier-closure",
        note="Normal, topology, material and placement changes refuse. Existing GE weights and damage bytes are carried; runtime unmeasured."),
    Capability(
        "revenge.vehicle.uv.x360", "Edit source-bound Revenge Xbox 360 UVs",
        _native_file_stages("tools.x360vehiclereturn", "X360_VEHICLE_FRONTIER.md"),
        EXPERIMENTAL, title="Burnout Revenge", platforms=("x360",),
        populations=("x360-fixed-uv0-1",),
        source_kinds=(DISC, FOLDER, STANDALONE),
        asset_kinds=("x360.vehicle.uv-only",), new_in="frontier-closure",
        note="UV0 only in source-object local meshes. Position, normal, topology, material and placement changes refuse. Native shader/rig payload is carried; runtime unmeasured."),
    Capability(
        "revenge.vehicle.fixed.x360", "Edit source-bound Revenge Xbox 360 positions and UVs",
        _native_file_stages("tools.x360vehiclereturn", "X360_VEHICLE_WRITE_STATE.md"),
        EXPERIMENTAL, title="Burnout Revenge", platforms=("x360",),
        populations=("x360-fixed-position-uv0-1",),
        source_kinds=(DISC, FOLDER, STANDALONE),
        asset_kinds=("x360.vehicle.fixed",), new_in="frontier-expansion",
        note="Fixed-size FLOAT3 positions and UV0 in source-object local meshes; each edited vertex stays inside its object's original vertex box and origin distance, so the carried header bounds and object radius stay true. Packed normals, tangents, topology, material, rig and placement are carried or refused; no game runtime exists for this platform."),
)

_BY_ID = collections.OrderedDict((c.id, c) for c in REGISTRY)


def capability(ident):
    """The record named `ident`. `KeyError` for an unknown id."""
    return _BY_ID[ident]


def registry():
    return REGISTRY


# -- what is offered, and what writes it --------------------------------------

#: **The two-direction partition (RC21 C2, brief §5).** For each bundle kind,
#: every edit the export or the add-on offers, and what happens to it: the
#: writer that serializes it, or the stage where it is refused with a reason.
#: `test_rc21_closure.SkinPartition` reads an exported bundle and fails on an
#: offered edit with no row, and on a row whose writer does not exist.
OFFERED = {
    # **RC23**: the faces, the parts, the tag points and the skin are
    # written too; one route (`tools.rcxreturn`) writes them all, through
    # `model.rcxauthor`, `model.rcxtags` and `model.vehicleskinb2`.
    "b2.car": collections.OrderedDict([
        ("geometry", ("tools.rcxreturn", "")),
        ("texture", ("tools.rcxreturn", "")),
        ("uv", ("tools.rcxreturn", "")),
        ("topology", ("tools.rcxreturn", "")),
        ("part-removal", ("tools.rcxreturn", "")),
        ("tags", ("tools.rcxreturn", "")),
        ("frontend-from-race", ("tools.b2carproject", "")),
        ("object-transform", ("", "refused at save by name: a part moved, "
                                  "rotated or scaled in object mode (move its "
                                  "vertices in Edit Mode)")),
        ("placements", ("", "not offered: wheel and part placements import "
                            "as read-only empties")),
    ]),
    # **A Burnout 3 authored car (RC22 rows).** Part crumple weights are
    # offered in Blender (the group, Fill In Part Weights, weight paint) and
    # `model.carbuild` writes them; a stock car's own weights arrive in the
    # same group and are written back the same way.
    "b3.car": collections.OrderedDict([
        ("geometry", ("model.carbuild", "")),
        ("part-weights", ("model.carbuild", "")),
        ("roles-wheels-hinges", ("model.carbuild", "")),
        ("paint", ("model.carbuild", "")),
    ]),
}

#: The other direction: writers the SDK has, and where a person reaches each.
#: `SDK_ONLY` is a statement, not an omission.
SDK_WRITERS = collections.OrderedDict([
    ("tools.rcxreturn", "Explorer: Blender panel > Apply edits… > Write the "
                        "edited car…"),
    ("tools.replacepatch", "Explorer: Blender panel > Build an install "
                           "patch…"),
    ("tools.b2carproject", "Explorer: Blender panel > Make a car project, "
                           "then Build an install patch…"),
    ("model.carbuild", "Explorer: vehicle project > Validate, then Build "
                       "the mod…"),
    ("tools.pspvehiclereturn", "Explorer: Blender panel > Apply edits > write a separate native PSP file"),
    ("tools.x360vehiclereturn", "Explorer: Blender panel > Apply edits > write a separate native Xbox 360 file"),
    ("tools.trackimport", SDK_ONLY),
    ("tools.trackreturn", "Explorer: extracted Burnout 2 PS2 track > Send to Blender > Write the edited track"),
    ("codecs.gen2enviro", SDK_ONLY),
    ("model.vehicletranscode", SDK_ONLY),
])


# Explicit native return partitions; the exporters stamp these route kinds.
for _kind, _writer, _fields in (
        ("psp.vehicle.fixed", "tools.pspvehiclereturn", ("geometry", "uv")),
        ("x360.vehicle.uv-only", "tools.x360vehiclereturn", ("uv",)),
        ("x360.vehicle.fixed", "tools.x360vehiclereturn", ("geometry", "uv"))):
    OFFERED[_kind] = collections.OrderedDict(
        (field, (_writer, "")) if field in _fields else
        (field, ("", "Refused by source-bound native return: " + field + " changes are not supported."))
        for field in ("geometry", "uv", "normals", "topology", "materials", "object-transform"))


def serializers(kind):
    """The edit types a writer serializes for bundle kind `kind`."""
    rows = OFFERED.get(kind) or {}
    return tuple(name for name, (writer, _why) in rows.items() if writer)


# -- measuring a scope ----------------------------------------------------------

def _split(locator):
    host, sep, inner = (locator or "").partition("!")
    return host, (inner if sep else "")


def _is_image(path):
    # `model.gamesource` owns the question and `bin.discimage.EXTENSIONS` the
    # list; a third spelling here is what `test_formats` ratchets against.
    from ..model import gamesource
    return bool(gamesource.is_image(path))


def source_of(locator):
    """`(source kind, the image or build root or "")` for a locator."""
    host, inner = _split(locator)
    if inner and _is_image(host):
        return DISC, host
    from . import title as _title
    try:
        root = _title.build_root_near(host)
    except Exception:                                        # noqa: BLE001
        root = ""
    if root:
        return FOLDER, root
    return STANDALONE, ""


def build_of(locator):
    """`(BuildRef or None, source kind, image or root)` for a locator."""
    kind, where = source_of(locator)
    ref = None
    try:
        if kind == DISC:
            from . import discfs
            ref = discfs.build_ref(where)
        elif kind == FOLDER:
            from . import buildid, title as _title
            boot = _title.boot_file(where)
            if boot:
                ref = buildid.BuildRef.from_identity(buildid.of_path(boot))
    except Exception:                                        # noqa: BLE001
        ref = None
    return ref, kind, where


def _rcx_population(locator, blob=None, model=None):
    """`(platform, population)` from the car's own header."""
    car = model
    if car is None:
        from ..codecs import base as codec_base
        from . import openable
        if blob is None:
            blob = openable.read_bytes(locator)
        car = codec_base.get_codec("rcx").parse(
            blob, codec_base.Context(source=locator))
    return population_of_model(car)


def population_of_model(car):
    """`(platform, population)` of a parsed `.rcx`/`.rcf`.

    **The layout revision decides, not the platform field.** An Xbox car
    parses with `platform` "ps2" and little-endian words (measured: all 26
    DRIVEED/CLASSIC files of both Xbox retail builds) and declares 0x2001; the
    revision is the only field that separates it.
    """
    revision = int(getattr(car, "version", 0) or 0) & 0xFFFF
    endian = getattr(car, "endian", "<")
    if endian != "<":
        platform = "gc"
    elif revision >= 0x2000:
        platform = "xbox"
    else:
        platform = "ps2"
    return platform, "%s-0x%04X" % (platform, revision)


def scope_of(locator, blob=None, model=None):
    """The `Scope` of one file, measured. Never raises."""
    host, inner = _split(locator)
    ext = os.path.splitext(inner or host)[1].lower()
    kind = KIND_OF_EXTENSION.get(ext, "")
    platform = population = ""
    if kind.startswith("b2.car"):
        try:
            platform, population = _rcx_population(locator, blob, model)
        except Exception:                                    # noqa: BLE001
            platform, population = "", ""
    ref, source_kind, _where = build_of(locator)
    title = getattr(ref, "title", "") if ref is not None else ""
    if kind.startswith("b2.car") and not title:
        # A loose car has no build to ask; the format itself is Burnout 2's
        # (`.rcx` is Generation 1 and only Burnout 2 shipped it).
        title = "Burnout 2"
    build = getattr(ref, "identifier", "") if ref is not None else ""
    build_type = getattr(ref, "build_type", "") if ref is not None else ""
    if not platform and ref is not None:
        platform = (ref.platform or "").lower()
    return Scope(title, platform, population, build, build_type, source_kind,
                 kind)


# -- the answer ------------------------------------------------------------------

class Answer(collections.namedtuple(
        "Answer", "available capability release_class sentence missing "
                  "scope blocking")):
    """What the contract says about one operation on one file.

    `capability` is `""` when no record scopes this file; the caller then
    keeps its own answer, because the contract does not invent refusals.
    """

    @property
    def governed(self):
        return bool(self.capability)


def find(scope):
    """The first record whose scope holds `scope`, or None."""
    for cap in REGISTRY:
        if cap.matches(scope):
            return cap
    return None


def _refusal(cap, scope, stage):
    why = cap.why_refused
    if callable(why):
        return why(scope)
    if why:
        return why
    return cap.stages[stage].evidence or (
        "%s is not available here: the %s stage is %s."
        % (cap.label, stage, cap.stages[stage].state))


def answer(locator, operation, blob=None, model=None):
    """`Answer` for `operation` on the file at `locator`."""
    if operation not in OPERATIONS:
        raise KeyError(operation)
    scope = scope_of(locator, blob, model)
    cap = find(scope)
    if cap is None:
        return Answer(True, "", "", "", (), scope, "")
    blocking = cap.blocking(operation)
    if blocking:
        return Answer(False, cap.id, cap.release_class,
                      _refusal(cap, scope, blocking), cap.missing(), scope,
                      blocking)
    sentence = ""
    if cap.release_class == EXPERIMENTAL:
        sentence = "Experimental: %s not yet measured. %s" % (
            ", ".join(cap.missing()) or "a stage", cap.note)
    return Answer(True, cap.id, cap.release_class, sentence.strip(),
                  cap.missing(), scope, "")


def model_refusal(codec_name, model, operation="build"):
    """The refusal for a parsed model, from the population alone, or `""`.

    For `codecs.rcx.RcxCodec.authoring_refusal`: a codec holds the model and
    not the locator, so this answers only what the model can decide — the
    layout — and leaves the source kind to `answer`.
    """
    if codec_name != "rcx" or model is None:
        return ""
    platform, population = population_of_model(model)
    if operation == "rebuild":
        # **The rebuild row is measured, not tabled** (full suite on C2:
        # `test_perfile`, `test_advanced_expert_rows`). Answering it here
        # skipped the attempt, so the row no longer named `NotWritable` or
        # said that the writer was asked. `codecs.rcxwrite` refuses the Xbox
        # and GameCube families itself.
        return ""
    if operation == "build":
        # The substituting writer (`codecs.rcxwrite`) re-emits every PS2
        # layout byte for byte (464 of 464) and refuses the Xbox and GameCube
        # families by name; so does this.
        if platform == "ps2":
            return ""
        return ("SRC's car writer re-emits PlayStation 2 cars, and this one "
                "is the %s layout (revision %s), whose records and payload "
                "differ. It can be opened, previewed and exported."
                % ({"xbox": "Xbox", "gc": "GameCube"}.get(platform, platform),
                   population.rpartition("-")[2]))
    if operation in ("edit", "replace"):
        if population == _PS2:
            return ""
        return _layout_refusal(Scope("Burnout 2", platform, population, "",
                                     "", "", "b2.car.rcx"))
    return ""


def check_registry():
    """`[problem]` — every record internally consistent. Empty when sound."""
    problems = []
    seen = set()
    for cap in REGISTRY:
        if cap.id in seen:
            problems.append("%s is declared twice" % cap.id)
        seen.add(cap.id)
        if cap.release_class not in CLASSES:
            problems.append("%s: release class %r" % (cap.id,
                                                      cap.release_class))
        for name, stage in cap.stages.items():
            if stage.state not in STATES:
                problems.append("%s: %s is %r" % (cap.id, name, stage.state))
            if stage.state == PROVEN and not stage.evidence:
                problems.append("%s: %s is PROVEN with no evidence"
                                % (cap.id, name))
        if cap.release_class == USER_JOURNEY_CLOSED:
            if cap.missing():
                problems.append("%s: USER_JOURNEY_CLOSED with %s not proven"
                                % (cap.id, ", ".join(cap.missing())))
            if not cap.journeys:
                problems.append("%s: USER_JOURNEY_CLOSED names no journey "
                                "certificate" % cap.id)
        if cap.release_class == EXPERIMENTAL and not cap.missing():
            problems.append("%s: EXPERIMENTAL with nothing missing" % cap.id)
    for kind, rows in OFFERED.items():
        for name, (writer, why) in rows.items():
            if not writer and not why:
                problems.append("%s/%s: offered with no writer and no "
                                "refusal" % (kind, name))
            if writer and writer not in SDK_WRITERS:
                problems.append("%s/%s: writer %s has no reachability row"
                                % (kind, name, writer))
    return problems
