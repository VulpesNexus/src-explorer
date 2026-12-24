"""
srcsdk.core.ecology — the engine's concepts, and formats as projections of them.

`core.formats` says what a file is. `core.formatregistry` says why we do not
understand it. Neither can answer the question this module exists for:

    *Why did Criterion need this format to exist?*

That question is not about serialization. A format exists because somebody had a
problem — an artist needed to hand geometry to a programmer, a build engineer
needed to know which source files went into a level, a designer needed to change
a spring constant without waiting for a compile. **The format is the residue of a
workflow**, and the workflow is the thing worth recovering, because the source
tree and the tools are gone and the workflow is what the corpus still encodes.

So the entity here is the `Concept` — *vehicle geometry*, *track collision*,
*engine tuning parameters* — and a format is one `Projection` of a concept, at
one `Stage` of one title's pipeline. Three consequences that are the whole point:

- **A concept can outlive every one of its formats.** Vehicle geometry is
  `.pcf` in Burnout 1, `.rcx` in Burnout 2 and `.bgv` in Burnout 3. Keying
  knowledge by extension means learning it three times.
- **A concept can exist with no format at all.** Sixteen particle effects, a
  potentially-visible set and a fog table are named by the Burnout 1 executable
  and **no file in the corpus provides any of them**. That is not an absence of
  evidence; it is evidence of a pipeline stage whose output never shipped.
- **A format can exist with no concept**, and saying so out loud is the honest
  answer for `.jbf` (an artist's image-browser cache) in a way that inventing a
  role for it would not be.

The pipeline this reconstructs
------------------------------
Measured, not assumed, from three executables' own strings:

| title | text asset paths in the executable |
|---|---|
| Burnout 1 (Sep 2001) | **36** — `playcars/*/​*.cfg`, `fxtex/*.txt`, `PVS.txt`, `CAMERA.TXT` |
| Burnout 2 (Aug 5 2002 **and** retail) | **0** |
| Burnout 3 (retail) | **22**, all `../Export/ValueDB/**.cfg` plus `Data/vdb.xml` |

Read in order that is a development history. Burnout 1's *game* parsed designer
text at runtime — instant iteration, at the cost of shipping a parser and the
text. Burnout 2 removed it entirely and compiled parameters into the image,
which is exactly why this project's Burnout 2 Value Database work finds `$gp`
globals and `RegisterValues` loops and no file. Burnout 3 brought the text back
as `.cfg` **on the build machine**, compiled it to `vdb.xml`/`vdb.bin`, and kept
the source paths inside the database as provenance.

**The format did not change. Its consumer moved from the game to the build
system.** No document states that; three string tables do.

What this module is not
-----------------------
It does not decode anything and holds no parsers. It does not restate
`formatregistry`'s claims — it links to them by key, because the project states
a connection once. And it invents no relationship that `knowledge.relations`
could carry instead; what lives here is specifically *concept identity and
pipeline position*, which nothing else models.

Stdlib-only.
"""
import collections

from .ignorance import Claim, Grade, claim


class Stage(object):
    """Where in the development pipeline a projection sits.

    Ordered from the artist's hands to the player's. The order is meaningful:
    `pipeline_gaps()` reports a concept whose projections skip a stage, which is
    usually the signature of a tool whose output the SDK has never seen.
    """

    AUTHORING = "authoring"        # a human made it in a DCC tool or a text editor
    EXPORT = "export"              # a tool emitted it from the authoring form
    INTERMEDIATE = "intermediate"  # exists only between two build steps
    BUILD = "build"                # produced by the build system itself
    ARCHIVE = "archive"            # packed for the disc
    RUNTIME = "runtime"            # the game loads it to play
    REPLAY = "replay"              # recorded from, or played back into, the game
    SAVE = "save"                  # written by the game onto a memory card
    LOCALISATION = "localisation"  # per-language, produced late
    DEBUG = "debug"                # exists to let a developer see inside
    RELEASE = "release"            # mastering, certification, distribution

    ORDER = (AUTHORING, EXPORT, INTERMEDIATE, BUILD, ARCHIVE, RUNTIME, REPLAY,
             SAVE, LOCALISATION, DEBUG, RELEASE)
    ALL = frozenset(ORDER)

    @classmethod
    def rank(cls, stage):
        return cls.ORDER.index(stage) if stage in cls.ALL else -1


class Role(object):
    """How a file came to be on the disc, and who consumed it.

    Distinct from `Stage`: a stage says *when*, a role says *who and why*. The
    two together answer the sprint's checklist — is it runtime, authoring,
    generated, developer-only, shipped accidentally.
    """

    AUTHORED = "authored"              # a person typed or modeled it
    EXPORTED = "exported"              # a tool converted an authored asset
    GENERATED = "generated"            # the build system computed it
    RUNTIME_ONLY = "runtime-only"      # exists solely to be loaded by the game
    TOOL_ONLY = "tool-only"            # consumed by a tool, never by the game
    LEFTOVER = "leftover"              # shipped by accident; nothing reads it
    FOREIGN = "foreign"                # somebody else's, carried by our disc

    ALL = frozenset((AUTHORED, EXPORTED, GENERATED, RUNTIME_ONLY, TOOL_ONLY,
                     LEFTOVER, FOREIGN))

    #: Roles whose files the game does **not** need. A build stripped of these
    #: still boots — which is the test `could_the_game_run_without_it()` applies.
    DISPENSABLE = frozenset((TOOL_ONLY, LEFTOVER, FOREIGN))


#: One format standing in for one concept, in one title.
#:
#: `fmt` is a `formatregistry`/`formats` key, never a duplicated label — the
#: name lives in one place and this points at it.
Projection = collections.namedtuple(
    "Projection", "fmt title platforms stage role note")


class Concept(object):
    """One thing the engine has to represent, independent of any file format.

    `why` is the field that matters and the one a reviewer should read first: it
    states the *problem* whose solution this concept is. A concept whose `why`
    could be written about any engine is not yet understood.
    """

    def __init__(self, cid, ecosystem, label, why, projections=(), claims=(),
                 unserialised=False, note=""):
        self.id = cid
        self.ecosystem = ecosystem
        self.label = label
        self.why = why
        self.projections = tuple(projections)
        self.claims = tuple(claims)
        #: True when the engine demonstrably has this concept and **no file in
        #: the corpus carries it**. Not a gap in our reading — a measured
        #: absence, which is a different and more interesting thing.
        self.unserialised = unserialised
        self.note = note
        for p in self.projections:
            if p.stage not in Stage.ALL:
                raise ValueError("%s: bad stage %r" % (cid, p.stage))
            if p.role not in Role.ALL:
                raise ValueError("%s: bad role %r" % (cid, p.role))
        if unserialised and self.projections:
            raise ValueError(
                "%s: marked unserialised but names %d projections -- an "
                "unserialised concept is one the corpus has no file for"
                % (cid, len(self.projections)))

    @property
    def stages(self):
        return tuple(sorted({p.stage for p in self.projections},
                            key=Stage.rank))

    @property
    def formats(self):
        return tuple(sorted({p.fmt for p in self.projections}))

    @property
    def titles(self):
        return tuple(sorted({p.title for p in self.projections}))

    def could_the_game_run_without_it(self):
        """True when every projection is dispensable.

        Deliberately a question about the *shipped* product, not about the
        development process. `.sid` answers True and was still indispensable to
        whoever had to rebuild a track.
        """
        if self.unserialised:
            return None                # nothing on disc; the question misfires
        return all(p.role in Role.DISPENSABLE for p in self.projections)

    def __repr__(self):
        return "<Concept %s>" % self.id


ECOSYSTEMS = {
    "vehicle": "Everything that is a car: geometry, skin, sound, handling",
    "track": "The world a race happens in, and its logical structure",
    "collision": "What the car can hit and what happens when it does",
    "audio": "Sample storage, banks, dictionaries and streamed music",
    "replay": "Recording a race and playing it back",
    "effects": "Particles, weather and post-processing",
    "visibility": "Deciding what not to draw",
    "parameters": "Numbers a designer changes without a programmer",
    "frontend": "Menus, fonts, icons and language",
    "career": "Progression, unlocks, scores and medals",
    "streaming": "Getting bytes off the disc in time",
    "build": "Turning a source tree into a disc",
    "developer": "Artefacts that existed only to let people work",
    "system": "Console and middleware obligations",
    "video": "Full-motion video",
}


def _p(fmt, title, platforms, stage, role, note=""):
    return Projection(fmt, title, tuple(platforms), stage, role, note)


# ---------------------------------------------------------------------------
# The concepts.
# ---------------------------------------------------------------------------

_CONCEPTS = [

    # ---- vehicle ---------------------------------------------------------
    Concept(
        "vehicle-geometry", "vehicle", "Vehicle geometry",
        "A car has to be drawn at several distances without spending the "
        "polygon budget of the nearest one on the furthest. Every projection "
        "below is a level-of-detail set, and the reason the format keeps "
        "changing is that each console wants its vertices differently.",
        projections=[
            _p(".pcf", "Burnout 1", ["ps2", "gc"], Stage.RUNTIME, Role.EXPORTED,
               "full detail; word 0 is the relocation base"),
            _p(".pc1", "Burnout 1", ["ps2", "gc"], Stage.RUNTIME, Role.EXPORTED),
            _p(".pc2", "Burnout 1", ["ps2", "gc"], Stage.RUNTIME, Role.EXPORTED),
            _p(".ac2", "Burnout 1", ["ps2", "gc"], Stage.RUNTIME, Role.EXPORTED,
               "AI form, roughly half the size of the play-car form"),
            _p(".ac3", "Burnout 1", ["ps2", "gc"], Stage.RUNTIME, Role.EXPORTED),
            _p(".ac4", "Burnout 1", ["ps2", "gc"], Stage.RUNTIME, Role.EXPORTED),
            _p(".rcx", "Burnout 2", ["ps2", "xbox", "gc"], Stage.RUNTIME,
               Role.EXPORTED, "relocated RaceCarStreamStructure"),
            _p(".rcf", "Burnout 2", ["ps2", "xbox", "gc"], Stage.RUNTIME,
               Role.EXPORTED),
            _p(".bgv", "Burnout 3", ["ps2", "xbox", "psp", "x360"],
               Stage.RUNTIME, Role.EXPORTED),
            _p(".btv", "Burnout 3", ["ps2", "xbox", "psp", "x360"],
               Stage.RUNTIME, Role.EXPORTED, "earlier generation of `.bgv`"),
            _p(".dff", "Burnout 1", ["ps2", "xbox", "gc"], Stage.RUNTIME,
               Role.EXPORTED, "traffic cars stayed plain RenderWare"),
        ],
        claims=[
            claim("The relocated-blob idiom is continuous from Burnout 1 to "
                  "Burnout 2: `.pcf` word 0 is a PS2 EE address and a GameCube "
                  "MEM1 address on the respective builds, and `.rcx` is a "
                  "relocated `RaceCarStreamStructure`",
                  support="byext.py over 216 B1 files; rcx-car-geometry"),
            claim("Play-car and AI-car forms load to the **same address** -- "
                  "`.ac2` and `.pc2` share word 0 `0x01CDD090` on all 27 PS2 "
                  "files", support="profile.py"),
        ],
        note="**The concept survives three extension changes and two consoles.** "
             "Anything keyed by extension learns this car three times."),

    Concept(
        "vehicle-skin", "vehicle", "Vehicle skin / livery",
        "Two cars can share a mesh and differ only in paint. The skin is "
        "therefore addressed by *name* rather than by position, which is why "
        "the same identifier survives across platforms whose rasters do not.",
        projections=[
            _p(".dic", "Burnout 1", ["ps2", "xbox", "gc"], Stage.RUNTIME,
               Role.EXPORTED, "texture dictionary"),
            _p(".txd", "Burnout 3", ["ps2", "xbox", "psp", "x360"],
               Stage.RUNTIME, Role.EXPORTED),
            _p(".tpl", "Burnout 1", ["gc"], Stage.RUNTIME, Role.EXPORTED,
               "GameCube pixels live here, not in the world file"),
        ],
        claims=[claim("A car names its skin identically on all three platforms "
                      "while the rasters differ in size and depth",
                      support="texture-identity-portable")]),

    Concept(
        "vehicle-sound-model", "vehicle", "Engine sound model",
        "An engine note is not a sample; it is a set of layers crossfaded by "
        "RPM. Somebody had to author that curve, and the authoring form and the "
        "shipped form are different files.",
        projections=[
            _p(".bsm", "Burnout 2", ["ps2"], Stage.AUTHORING, Role.AUTHORED,
               "88 files, prototypes only; retail ships none"),
            _p(".rcx", "Burnout 2", ["ps2", "xbox", "gc"], Stage.RUNTIME,
               Role.GENERATED, "the model baked in at offset 3292"),
            _p(".esm", "Burnout 1", ["ps2", "gc"], Stage.AUTHORING,
               Role.AUTHORED, "'Src Engine Model Definition', a text file"),
            _p(".hsm", "Burnout 3", ["ps2", "xbox"], Stage.RUNTIME,
               Role.EXPORTED),
            _p(".lsm", "Burnout 3", ["ps2", "xbox"], Stage.RUNTIME,
               Role.EXPORTED),
        ],
        claims=[claim("`.bsm` is byte-identical to the copy baked into `.rcx` "
                      "minus a 4-byte version word, in 14 of 16 comparisons",
                      support="bsm-sound-model")],
        note="**The clearest authoring-to-runtime pair in the corpus.** A file "
             "type that stops shipping was not cut -- it was absorbed."),

    Concept(
        "vehicle-handling", "vehicle", "Vehicle handling parameters",
        "A designer must be able to change a spring constant without a "
        "programmer and without a rebuild. Every generation solves this "
        "differently and the differences are the most legible pipeline change "
        "in the whole corpus.",
        projections=[
            _p(".cfg", "Burnout 1", ["ps2", "gc", "xbox"], Stage.RUNTIME,
               Role.AUTHORED,
               "text, parsed by the GAME: `playcars/<car>/<car>.cfg`"),
            _p(".xml", "Burnout 3", ["ps2", "psp"], Stage.EXPORT,
               Role.GENERATED, "`Data/vdb.xml`, compiled from a .cfg tree"),
            _p(".bin", "Burnout 3", ["ps2", "psp", "xbox", "x360"],
               Stage.RUNTIME, Role.GENERATED, "`vdb.bin`, the compiled form"),
        ],
        claims=[
            claim("Burnout 1's executable names **36** text-asset paths; "
                  "Burnout 2's Aug 5 prototype and its retail image name "
                  "**0**; Burnout 3's retail image names **22**, all of them "
                  "`../Export/ValueDB/**.cfg` build-machine paths plus "
                  "`Data/vdb.xml`",
                  support="string scan of SLES_504.45, SLUS_204.97 x2, "
                          "SLUS_210.50"),
            claim("Burnout 1's `.cfg` files carry the member names "
                  "`mSprings[n].mNaturalLength`, `mConstant`, `mDamping` and "
                  "`mBoundingBoxBottomAdjust`, which appear verbatim as a "
                  "string table in the same executable",
                  support="profile.py + SLES_504.45 at 0x21ec00"),
            claim("Burnout 2's parameters are in-image `$gp` cells populated by "
                  "`RegisterValues` loops, with no parameter file on the disc",
                  grade=Grade.INFERRED, support="value-database, valuedb-singles"),
        ],
        note="**The consumer moved, not the format.** `.cfg` is read by the "
             "*game* in Burnout 1 and by the *build system* in Burnout 3. A "
             "census keyed by extension records one format present in two "
             "titles and misses the entire architectural change."),

    Concept(
        "vehicle-attachments", "vehicle", "Vehicle attachment points",
        "Lights, exhausts and damage anchors have to sit somewhere on a mesh "
        "the artist may re-export tomorrow, so their positions live outside "
        "the mesh and are addressed by index.",
        projections=[
            _p(".tag", "Burnout 1", ["ps2"], Stage.RUNTIME, Role.EXPORTED,
               "43 files, TRAFCARS only, and gone after Nov 2001"),
        ],
        claims=[claim("41 of 43 `.tag` stems sit beside a `.dff` of the same "
                      "name", support="stem co-occurrence sweep"),
                claim("Present in only 2 of 80 builds, both Burnout 1 and both "
                      "2001 -- the shortest-lived format in the corpus",
                      support="build timeline")],
        note="A format that lived for two months. Whatever replaced it did so "
             "before Burnout 1 shipped, and the replacement is [UNK]."),

    # ---- track -----------------------------------------------------------
    Concept(
        "track-world-visual", "track", "Track world geometry",
        "A Burnout track is far too large to fit in memory, so it is cut into "
        "segments that stream. Everything about these formats -- the segment "
        "numbering, the separate index, the per-platform split -- follows from "
        "that one constraint.",
        projections=[
            _p(".p1w", "Burnout 1", ["ps2"], Stage.RUNTIME, Role.EXPORTED,
               "generation 1; Sep 2001 prototype only"),
            _p(".p2w", "Burnout 1", ["ps2"], Stage.RUNTIME, Role.EXPORTED),
            _p(".psw", "Burnout 2", ["ps2", "gc"], Stage.RUNTIME, Role.EXPORTED),
            _p(".pss", "Burnout 2", ["ps2", "gc"], Stage.RUNTIME, Role.EXPORTED,
               "the static half"),
            _p(".xbw", "Burnout 1", ["xbox"], Stage.RUNTIME, Role.EXPORTED),
            _p(".sr2", "Burnout 1", ["gc"], Stage.RUNTIME, Role.EXPORTED),
            _p(".dat", "Burnout 3", ["ps2", "xbox", "psp", "x360"],
               Stage.RUNTIME, Role.EXPORTED,
               "`static.dat` / `streamed.dat` -- the role moved into a stem"),
        ],
        claims=[claim("The Burnout 1 executable lists `.p1w .p2w .psw` as three "
                      "consecutive entries of one `CRenderWorld` suffix table, "
                      "with `Out of date stream` beside them",
                      support="SLES_504.45 at 0x21eed0"),
                claim("`.p2w`+`.psw` share 198 stems and `.pss`+`.psw` share "
                      "189", support="stem co-occurrence sweep")]),

    Concept(
        "track-stream-index", "track", "World stream index",
        "If the world streams, something must say which bytes to fetch for a "
        "given position. That is a separate, small, frequently-read file -- "
        "which is exactly why it is a separate file.",
        projections=[
            _p(".sri", "Burnout 1", ["xbox"], Stage.RUNTIME, Role.GENERATED),
            _p(".si2", "Burnout 1", ["gc"], Stage.RUNTIME, Role.GENERATED),
        ],
        claims=[claim("Magic `02 00 B1 AF` on Xbox and `AF B1 00 02` on "
                      "GameCube -- one format, two byte orders",
                      support="profile.py over 14 + 25 files")],
        note="The executable also names `.src` and `.srs` in the same table and "
             "**neither exists anywhere in the corpus**, so this family is "
             "known to be incomplete."),

    Concept(
        "track-logical-data", "track", "Logical track data",
        "The renderer needs geometry; the game needs to know where the lanes "
        "are, which way is forward and where a junction begins. That is a "
        "different question with a different lifetime, so it is a different "
        "file -- and it is the one Criterion kept refining for six years.",
        projections=[
            _p(".sgd", "Burnout 1", ["ps2", "gc"], Stage.RUNTIME, Role.EXPORTED,
               "SGDVER 7, 116-byte header"),
            _p(".bgd", "Burnout 2", ["ps2", "xbox", "gc"], Stage.RUNTIME,
               Role.EXPORTED, "declares its own record sizes"),
        ],
        claims=[claim("`.sgd` is `.bgd`'s ancestor; both store their own "
                      "`sizeof` values and Burnout 1 ignores them",
                      support="sgd-is-bgd-ancestor, sgd-loader-recovered")]),

    Concept(
        "track-symbol-table", "track", "Track symbol table",
        "`.sgd` addresses everything by index, because `LoadGameData` reads it "
        "straight into fixed-size buffers with hardcoded strides. That is the "
        "right runtime decision and it destroys every name a designer typed. "
        "Somebody still has to be able to answer *which object is record 4,312* "
        "six months later, so the exporter wrote the names into a second file "
        "the game never opens.",
        projections=[
            _p(".sid", "Burnout 1", ["xbox", "ps2"], Stage.BUILD, Role.TOOL_ONLY,
               "159 files: 157 on Xbox retail, 1 each on two PS2 demos"),
        ],
        claims=[
            claim("**159 of 159 `.sid` stems sit beside a `.sgd` of the same "
                  "name and nothing else** -- one pair per track *segment*",
                  support="stem co-occurrence sweep, all builds"),
            claim("Layout: a 256-byte LightWave source path, then 32-byte name "
                  "slots, then a float block on 129 of 159",
                  support="sid_struct2.py"),
            claim("**The `Node` name count equals `.sgd` header count slot 1 on "
                  "159 of 159 paired files**, and the total name count is less "
                  "than the sum of `.sgd`'s record counts on 159 of 159 and "
                  "never more", support="sid_vs_sgd.py"),
            claim("The named kinds are exactly the classes `gamedata.cpp` "
                  "declares -- `CTrigger`, `CCheckPoint`, `CAICheckPoint`, "
                  "`CHotspot`, `CTrafficLight`, `CSpline`",
                  support="sid_names.py joined to SLES_504.MAP"),
            claim("**No executable names `.sid`, no link-map symbol mentions "
                  "it, and no `.sid` name string appears in any image**",
                  support="three independent scans"),
            claim("Neither `.sgd` nor `.bgd` contains a single human name",
                  support="string scan of EU21.SGD and APTL1.BGD"),
        ],
        note="**The closest thing to Criterion's source tree that survives.** "
             "It preserves designer annotations (`warning end of bridge`), "
             "working filenames (`COPY OF EU4RPC`, `EUM1WORKING`) and -- through "
             "`strcpy` overwrite residue in its fixed slots -- the tails of "
             "names that were later changed. Two earlier readings are refuted "
             "on the entry: that it manifests the *visual* world, and that it "
             "is a runtime structure. Report: `SID_FORENSICS.md`."),

    Concept(
        "track-racing-line", "track", "Racing line and corner data",
        "AI traffic and the rubber-banding opponent both need to know the "
        "ideal path, which is authored per track and is not derivable from "
        "geometry at runtime on 2001 hardware.",
        projections=[
            _p(".eds", "Burnout 1", ["xbox"], Stage.RUNTIME, Role.EXPORTED,
               "one file is named `EUMRACINGLINE.EDS`"),
            _p(".crs", "Burnout 1", ["xbox"], Stage.RUNTIME, Role.EXPORTED),
            _p(".sth", "Burnout 1", ["xbox"], Stage.RUNTIME, Role.EXPORTED,
               "word 1 is 0x60 = 96 on 9 of 9 -- a self-declared stride"),
        ],
        claims=[claim("`.xbw`, `.hit`, `.sth`, `.crs` and `.sri` all open with "
                      "the same small integer for the same track (EU2 = 0x30, "
                      "EU3 = 0x33, EUM = 0x64)", support="profile.py")],
        note="Grouped by *co-location and a shared identifier*, not by a "
             "decoded field. The ecosystem claim is stronger than any "
             "individual format claim here, and that ordering is deliberate."),

    Concept(
        "traffic-population", "track", "Traffic vehicle population",
        "Traffic is the game's core hazard, so its models need a container "
        "separate from the player's car pipeline. **The container is global, "
        "not per track** -- one `.TRA` per build holding every vehicle type, "
        "and the *track* selects from it through `.bgd`'s "
        "`TrackData.maeTrafficVehicleTypes`. An earlier revision of this "
        "concept said the container 'can be swapped per track', which the "
        "corpus contradicts: there is exactly one file per build.",
        projections=[
            _p(".tra", "Burnout 1", ["ps2", "gc"], Stage.RUNTIME, Role.EXPORTED,
               "`TRAFCARS/TRAFFIC.TRA` (and GameCube `trafficgcn.tra`); no "
               "banner at all -- offset 0 is already a pointer table"),
            _p(".tra", "Burnout 2", ["ps2", "xbox", "gc"], Stage.RUNTIME,
               Role.EXPORTED,
               "`TRAFFIC/TRAFFIC.TRA`; `TrafficStreamStructure` = 64-byte "
               "header + `TrafficCarStructure[26]`, indexed by EB2VehicleType"),
            _p(".bgd", "Burnout 2", ["ps2", "xbox", "gc"], Stage.RUNTIME,
               Role.AUTHORED,
               "the authored half: which vehicle types this track spawns, at "
               "what weight and in what colours, plus generators, fillers, "
               "hulls, lights and per-segment density"),
        ],
        claims=[claim("**12 files across both titles.** `munDataSize == "
                      "filesize` on 8 of 8 Burnout 2 files; Burnout 1's four "
                      "have no header, which is what the earlier '6 of 11' "
                      "reading was actually measuring",
                      support="codecs/tra.py, corpus sweep 2026-08-03"),
                claim("The two halves are joined by "
                      "`TrackData.mnNumTrafficVehicles`, which bounds the "
                      "registration loop in "
                      "`CTrafficSystemDraw.cpp::FixUpTRA` (0x002518D0)",
                      support="Aug 5 DWARF + disassembly"),
                claim("Every vehicle-type weight (26,612) and every colour "
                      "weight (425,792) in the corpus is 100: the "
                      "distribution machinery ships fully wired and unused",
                      support="1,022 .bgd files with a full TrackData")]),

    # ---- collision -------------------------------------------------------
    Concept(
        "world-collision", "collision", "World collision",
        "The renderer's triangles are the wrong shape for physics queries, so "
        "collision is a separate structure built by a separate tool -- and on "
        "Burnout 1 the shipped form and the named form are different files.",
        projections=[
            _p(".hit", "Burnout 1", ["xbox"], Stage.RUNTIME, Role.GENERATED),
        ],
        claims=[
            claim("The Burnout 1 executable holds a second suffix table -- "
                  "`/`, `.hit`, `_col.bsp`, `.bsp` -- immediately before "
                  "`Out of memory when trying to prelight world`",
                  support="SLES_504.45"),
            claim("`.bsp` and `_col.bsp` are named 30 times across the Burnout "
                  "1 executables and **no file with either name exists in any "
                  "of the 80 build directories**",
                  support="corpus sweep + extension-token scan"),
        ],
        note="`.bcd` is **not** part of this concept. It is replay camera data; "
             "the project believed otherwise for months and the name is what "
             "did it."),

    # ---- replay ----------------------------------------------------------
    Concept(
        "replay-camera", "replay", "Replay camera data",
        "A replay is not a video; it is the same simulation re-run with the "
        "camera freed. Somebody has to author where those cameras look from, "
        "per track and per game mode.",
        projections=[
            _p(".bcd", "Burnout 2", ["ps2", "xbox", "gc"], Stage.RUNTIME,
               Role.AUTHORED),
        ],
        claims=[claim("The only code site composing a `.bcd` path in either the "
                      "retail PS2 image or the Aug 5 prototype is "
                      "`CReplayCameraData::Setup(EGameMode)`",
                      support="bcd-is-replay-camera-data"),
                claim("The layer number is a game mode, not an index",
                      support="bcd-is-replay-camera-data")]),

    Concept(
        "replay-recording", "replay", "Recorded race input",
        "If the simulation is deterministic, a replay is a seed plus inputs, "
        "which is orders of magnitude smaller than recording positions.",
        projections=[
            _p(".dat", "Burnout 1", ["ps2", "xbox", "gc"], Stage.REPLAY,
               Role.GENERATED, "`replay1n.dat`, `Ghost.dat`, `Crash%03d.dat`"),
        ],
        claims=[claim("The engine is deterministic by construction: fixed "
                      "timestep, a per-tick `gCRBHash` fingerprint in 11 "
                      "builds, RNG seeded from the track file",
                      support="engine-is-already-deterministic")]),

    # ---- audio -----------------------------------------------------------
    Concept(
        "sound-sample-storage", "audio", "Sound effect sample storage",
        "The same recording has to exist in whatever format each console's "
        "audio hardware can play without CPU cost. This is the concept where "
        "platform divergence is total and semantic identity is perfect.",
        projections=[
            _p(".vag", "Burnout 1", ["ps2"], Stage.RUNTIME, Role.EXPORTED,
               "Sony ADPCM"),
            _p(".raw", "Burnout 1", ["xbox"], Stage.RUNTIME, Role.EXPORTED,
               "361 files, no header at all"),
            _p(".ulw", "Burnout 1", ["gc"], Stage.RUNTIME, Role.EXPORTED,
               "8-bit mu-law"),
            _p(".wav", "Burnout 1", ["xbox"], Stage.RUNTIME, Role.EXPORTED,
               "1.1 GB of uncompressed music"),
            _p(".csv", "Burnout 1", ["xbox"], Stage.BUILD, Role.TOOL_ONLY,
               "`VAG2BANK.CSV` -- the conversion's own record"),
        ],
        claims=[claim("Three consoles carry the same music in three codecs, "
                      "and the Xbox SFX directory ships the conversion table "
                      "that produced it", support="corpus sweep")],
        note="**`VAG2BANK.CSV` is a build artefact that documents its own "
             "pipeline stage.** It is 19 text files that very likely answer "
             "the 361-file `.raw` question."),

    Concept(
        "wave-dictionary", "audio", "Wave dictionary and bank",
        "A sound is referenced by name at authoring time and by index at "
        "runtime. The dictionary is the thing that turns one into the other, "
        "and it is the most stable audio concept across the series.",
        projections=[
            _p(".rws", "Burnout 2", ["ps2", "xbox"], Stage.RUNTIME,
               Role.EXPORTED, "RenderWare Audio"),
            _p(".awd", "Burnout 3", ["ps2", "xbox"], Stage.RUNTIME,
               Role.EXPORTED),
            _p(".hwd", "Burnout 3", ["ps2", "xbox", "psp"], Stage.RUNTIME,
               Role.EXPORTED),
            _p(".lwd", "Burnout 3", ["ps2", "xbox", "psp"], Stage.RUNTIME,
               Role.EXPORTED),
            _p(".hwm", "Burnout Dominator", ["psp"], Stage.RUNTIME,
               Role.GENERATED, "20-byte records; a manifest, not a bank"),
            _p(".swm", "Burnout Dominator", ["psp"], Stage.RUNTIME,
               Role.GENERATED),
            _p(".hdt", "Burnout Legends", ["psp"], Stage.RUNTIME, Role.FOREIGN,
               "EA's `BNKl`, not Criterion's"),
        ],
        claims=[claim("On PSP the dictionary became a descriptor: `.hwd` means "
                      "0.2 KB where the PS2 file is 187.7 KB, and the audio "
                      "moved into EA's `BNKl` banks",
                      support="format-coverage measurement"),
                claim("`.hwm`/`.swm` are 20-byte records carrying a sequential "
                      "index and the float 22050.0, on 222 of 222 files and all "
                      "3,075 records", support="verification sweep")]),

    Concept(
        "streamed-music", "audio", "Streamed music and dialogue",
        "Music is too large to hold in RAM, so it is read continuously from "
        "the disc, which makes it a streaming problem rather than a sound one.",
        projections=[
            _p(".ivs", "Burnout 2", ["ps2"], Stage.RUNTIME, Role.EXPORTED,
               "405 files, 4.2 GB -- the largest audio class in the corpus"),
            _p(".mus", "Burnout Dominator", ["psp"], Stage.RUNTIME,
               Role.EXPORTED, "standard RIFF/WAVE"),
            _p(".at3", "Burnout Legends", ["psp"], Stage.RUNTIME, Role.FOREIGN,
               "Sony ATRAC3"),
            _p(".wma", "Burnout 2", ["xbox"], Stage.RUNTIME, Role.FOREIGN),
        ]),

    # ---- effects / visibility: the measured negative space ---------------
    Concept(
        "particle-effects", "effects", "Particle effect definitions",
        "Smoke, sparks, glass and debris are the visual language of a crash "
        "game. Each needs a texture, a lifetime and a spawn rule, and in "
        "Burnout 1 a designer authored all of it as text. By Generation 3 the "
        "definitions are gone from the disc and what ships instead is their "
        "*placement*: where in the world an emitter stands and how big it is.",
        projections=[
            _p(".dat", "Burnout Revenge", ["ps2"], Stage.RUNTIME,
               Role.EXPORTED,
               "`STREAMED.DAT`, the high-detail unit's tail -- "
               "`CB4StreamedTrackHighData.mpaParticleEmitterData` -> "
               "`CB4ParticleEmitterData[]` (12 B: emitter radius, trigger "
               "radius, type, particle type, size, quantity) with a "
               "`CGtMatrix` each; 2,387 emitters over 21 of 37 tracks"),
            _p(".dat", "Burnout Dominator", ["ps2"], Stage.RUNTIME,
               Role.EXPORTED,
               "the same tail 1,152 bytes further in; 134 emitters over 10 "
               "of 26 tracks"),
        ],
        claims=[
            claim("The Burnout 1 PS2 executable names **16** effect "
                  "definitions -- `fxtex/blacksmk.txt`, `bodywork`, `debris`, "
                  "`diesmoke`, `dirt`, `dust`, `exsmoke`, `fireflsh`, `glass`, "
                  "`gravel`, `haze`, `litedust`, `sparks`, `spray`, `steam`, "
                  "`tyresmok` -- and **not one of them exists in any of the 80 "
                  "build directories**",
                  support="negative-space scan vs 4,781 distinct filenames"),
            claim("The Xbox build names the same 16 under `misc/` instead of "
                  "`fxtex/`, so the move is a path change and not a redesign",
                  support="DEFAULT.XBE string scan"),
            claim("`CB4ParticleEmitterData` is a `SharedClasses` record with a "
                  "`FixUp` method, and `model.gen2units.particle_emitters` "
                  "reads it: 2,387 emitters on 21 of 37 Revenge PS2 retail "
                  "tracks and 134 on 10 of 26 Dominator PS2 retail tracks",
                  support="gen2units.census over STREAMED.DAT, "
                          "SLUS-21242 and SLUS-21596, 2026-09-03"),
        ],
        note="**Widened 2026-09-03; the flag was wrong and the measurement "
             "was not.** This concept was `unserialised=True` -- *\"a "
             "complete, named subsystem with zero files\"* -- while "
             "`model.gen2units` had been reading `CB4ParticleEmitterData` out "
             "of every Generation 3 high-detail streaming unit. The B1 "
             "negative above still stands exactly as measured: the engine "
             "reads 16 `fxtex/*.txt` paths and the disc provides none of "
             "them, so **Burnout 1's authored particle definitions are still "
             "absent from the corpus**, which is the largest measured hole in "
             "the reconstructed pipeline. What was wrong was reading that "
             "absence as a statement about the whole concept: B1 authored the "
             "*definitions* as text and Generation 3 ships the *placements* "
             "as records. Two different things, and only one of them is "
             "missing. **Scope of the projections:** the reader returns zero "
             "emitters on Burnout 3 (its `CB4StreamedTrackHighData` is 16 "
             "bytes shorter and carries no such tail -- expected) and also on "
             "every Xbox, Xbox 360 and PSP build measured, where whether that "
             "is absence or a reader limit is UNMEASURED; the projections "
             "therefore claim PS2 only. `CRITERION_SOURCE_ARCHITECTURE.md` "
             "§6.3."),

    Concept(
        "visibility-set", "visibility", "Potentially visible set",
        "Drawing a city block that is behind a building is the cheapest frame "
        "time to save, and on 2001 hardware the set has to be precomputed "
        "offline per track.",
        unserialised=True,
        claims=[claim("`PVS.txt` and `SAC.txt` are named by the Burnout 1 PS2 "
                      "executable in the `CRenderWorld` region and neither "
                      "exists anywhere in the corpus",
                      support="negative-space scan"),
                claim("The same region carries `ERROR: Out of memory when "
                      "trying to prelight world`, so lighting was also "
                      "precomputed", support="SLES_504.45")],
        note="`SAC` is [UNK] and is recorded unexpanded rather than guessed at."),

    Concept(
        "atmosphere", "effects", "Per-track fog and atmosphere",
        "Draw distance on this hardware is short, and fog is what makes a "
        "short draw distance look like weather instead of a bug. Burnout 1 "
        "authored it as text a designer edited; from Burnout 3 on it is a "
        "baked per-track record with a minimum and a maximum to interpolate "
        "between.",
        projections=[
            _p(".dat", "Burnout 3", ["ps2", "xbox"], Stage.RUNTIME,
               Role.EXPORTED,
               "`ENVIRO.DAT` -> `CB4EnvironmentData` (176 B): a min/max "
               "`CB4EnvironmentInfo` pair -- fog colour and distance, world "
               "and sky fog intensity, specular, sun corona, precipitation, "
               "stars, overall brightness -- then sun colour and direction"),
            _p(".dat", "Burnout Revenge", ["ps2", "xbox", "x360"],
               Stage.RUNTIME, Role.EXPORTED, "`ENVIRO.DAT`, same record"),
            _p(".dat", "Burnout Legends", ["psp"], Stage.RUNTIME,
               Role.EXPORTED, "`ENVIRO.DAT`, same record"),
            _p(".dat", "Burnout Dominator", ["ps2", "psp"], Stage.RUNTIME,
               Role.EXPORTED, "`ENVIRO.DAT`, same record"),
            _p(".bgd", "Burnout Revenge", ["ps2", "xbox", "x360"],
               Stage.RUNTIME, Role.EXPORTED,
               "`GAMEDATA.BGD` -> `CB4SliceEnvironmentStruct` (24 B), the "
               "per-slice half, in the AI-lane section of every version-7 "
               "lane root; read by `model.gameplay`"),
            _p(".bgd", "Burnout Dominator", ["ps2", "psp"], Stage.RUNTIME,
               Role.EXPORTED, "the same version-7 lane root"),
        ],
        claims=[claim("`/fog.txt` is named by the Burnout 1 PS2 executable and "
                      "no such file exists in the corpus",
                      support="negative-space scan"),
                claim("**1,822 `ENVIRO.DAT` over 72 build directories** and "
                      "four titles -- Burnout 3 (ps2, xbox), Revenge (ps2, "
                      "xbox, x360), Legends (psp), Dominator (ps2, psp) -- "
                      "one per track folder, read by `model.enviro`",
                      support="filename walk of Reversing/Source Files, "
                              "2026-09-03"),
                claim("`CB4EnvironmentInfo.mrOverallBrightness` is 1.0 on all "
                      "1,637 corpus `ENVIRO.DAT` read at the time, both byte "
                      "orders -- the record is measured, not merely opened",
                      support="model.enviro CLAIMS, "
                              "enviro.brightness-is-not-the-missing-gain")],
        note="**Widened 2026-09-03.** This concept was `unserialised=True` on "
             "the strength of B1's missing `/fog.txt` while `model.enviro` "
             "had been reading `ENVIRO.DAT` as `CB4EnvironmentData` and "
             "`model.gameplay` reading `CB4SliceEnvironmentStruct`. The B1 "
             "negative is unchanged and still measured: **Burnout 1's "
             "authored fog text is absent from the corpus.** What changed is "
             "the claim it was being used to support -- an authoring form "
             "missing in one title is not the concept being unserialised "
             "across the corpus. `CRITERION_SOURCE_ARCHITECTURE.md` §6.3."),

    Concept(
        "camera-definition", "replay", "Camera definitions",
        "Chase, bumper and crash cameras are tuning, not code, and they are "
        "iterated on constantly during production.",
        unserialised=True,
        claims=[claim("`CAMERA.TXT` is named by the Burnout 1 executable and "
                      "`Camera.cfg` by the Burnout 3 executable; **neither file "
                      "exists in the corpus**",
                      support="negative-space scan of both images"),
                claim("Burnout 2 instead composes `.bcd` paths from "
                      "`CReplayCameraData::Setup`",
                      support="bcd-is-replay-camera-data")],
        note="A concept whose authoring form is absent in **two** titles six "
             "years apart, while its runtime form is fully decoded in the "
             "title between them."),

    # ---- parameters ------------------------------------------------------
    Concept(
        "value-database", "parameters", "The value database",
        "By Generation 2 there is no per-subsystem parameter file left: one "
        "build step walks an entire `.cfg` tree and bakes every number any "
        "subsystem will ever ask for into a single hashed table, so the "
        "runtime asks for `Mass (Kg)` in section `VehiclePhysics` of file "
        "`.../<car>.cfg` and gets a float back without knowing a file "
        "existed. It is the mechanism that made the authoring text "
        "disappear, and the reason a Burnout 2 image parses no designer text "
        "at all.",
        projections=[
            _p(".xml", "Burnout 3", ["ps2", "xbox"], Stage.RUNTIME,
               Role.GENERATED,
               "`DATA/VDB.XML`, and it is not XML: a "
               "`CGtCommsDatabaseBuffer` -- 20-byte header, sorted "
               "`{f32 value, i32 key}` table, an array region, then a sorted "
               "`{i32 active, i32 key}` table naming the source `.cfg` files"),
            _p(".xml", "Burnout Legends", ["psp"], Stage.RUNTIME,
               Role.GENERATED, "`DATA/VDB.XML`, the same container"),
            _p(".bin", "Burnout Revenge", ["ps2", "xbox", "x360"],
               Stage.RUNTIME, Role.GENERATED,
               "`DATA/VDB.BIN` -- the extension changed and the container did "
               "not"),
            _p(".bin", "Burnout Dominator", ["ps2", "psp"], Stage.RUNTIME,
               Role.GENERATED, "`DATA/VDB.BIN`"),
            _p(".bgv", "Burnout Revenge", ["ps2", "xbox", "psp", "x360"],
               Stage.RUNTIME, Role.GENERATED,
               "a Generation 3 vehicle carries **its own** database baked "
               "into the `.bgv` at `mpcVDB` -- 165 value rows for a Revenge "
               "car"),
            _p(".cfg", "Burnout 3", ["ps2", "xbox", "psp"], Stage.AUTHORING,
               Role.AUTHORED,
               "the source tree the build step consumes; **no `.cfg` ships**, "
               "and the 22 `../Export/ValueDB/**.cfg` paths in the retail "
               "executable are build-machine paths, not disc paths"),
        ],
        claims=[
            claim("**69 databases on disc**, by filename walk over "
                  "`Reversing/Source Files`: 20 `VDB.XML` (Burnout 3 ps2 14, "
                  "xbox 6), 11 `VDB.XML` (Legends psp), 31 `VDB.BIN` "
                  "(Revenge ps2 16, xbox 8, x360 7), 13 `VDB.BIN` (Dominator "
                  "ps2 7, psp 6). One more sits under `Reference Only`",
                  support="filename walk, 2026-09-03"),
            claim("The header declares type **2 on 73 of 73** databases "
                  "measured, and the key is `CGtHash::CalculateHash` -- the "
                  "stock reflected CRC-32 with a signed character load, an "
                  "arithmetic shift and no final XOR -- over "
                  "`name + section + '/' + file`",
                  support="model.b3valuedb, reproduced against shipped "
                          "values (`COMPCAR3` `Mass (Kg)` = 1000.0)"),
            claim("Criterion's tree has one folder for this -- "
                  "`Development/ValueDatabase` -- with clients `B4PhysicsVDB`, "
                  "`B4VehicleReflectivityData::Register` and Burnout 2's "
                  "`SoundValueDB`",
                  grade=Grade.INFERRED,
                  support="CRITERION_SOURCE_ARCHITECTURE.md §6.6, from the "
                          "debug source filenames of four builds"),
        ],
        note="**Added 2026-09-03, and the ecosystem it fills had been empty "
             "since the module was written.** `ECOSYSTEMS['parameters']` "
             "declared *\"Numbers a designer changes without a programmer\"* "
             "and held zero concepts, which is a claim with no population: "
             "nothing could check it and `by_ecosystem('parameters')` "
             "returned an empty list that read as an answer.\n\n"
             "**Deliberately NOT done, against "
             "`CRITERION_SOURCE_ARCHITECTURE.md` §6.6's suggestion:** that "
             "section proposed moving `vehicle-handling`'s Burnout 3 "
             "projections *under* this concept. They stay where they are. "
             "`vdb.bin` genuinely is where a Generation 3 car's spring "
             "constant lives, so removing it from `vehicle-handling` would "
             "make the model assert that no file in the corpus carries "
             "Generation 3 vehicle handling -- false -- and would leave that "
             "concept projecting one title. `for_format` already returns a "
             "list because a format serves several concepts; this is that "
             "case, and the container concept and the values inside it are "
             "not the same thing.\n\n"
             "**A disagreement left visible rather than silently corrected:** "
             "`vehicle-handling` records `.xml` for Burnout 3 on `['ps2', "
             "'psp']` and `.bin` for Burnout 3 on `['ps2', 'psp', 'xbox', "
             "'x360']`. The 2026-09-03 filename walk finds `VDB.XML` on "
             "Burnout 3 ps2 and xbox and on **Legends** psp, and `VDB.BIN` "
             "only on Revenge and Dominator. That entry was not re-audited "
             "here; the projections above are the measured ones."),

    # ---- career / frontend ----------------------------------------------
    Concept(
        "game-rules", "career", "Game rules and score tables",
        "What counts as a win, and what a medal is worth, changes weekly "
        "during production and must not need a programmer.",
        projections=[
            _p(".rle", "Burnout 1", ["ps2", "gc", "xbox"], Stage.RUNTIME,
               Role.AUTHORED, "**RuLEs**, not run-length encoding"),
            _p(".bin", "Burnout 3", ["ps2", "psp"], Stage.RUNTIME,
               Role.GENERATED, "`prgdata.bin`, progression data"),
        ],
        claims=[claim("`grules.rle` and `HiScores.rle` are read by "
                      "`CGameRulesTool::ParseConfigFile`, the same parser that "
                      "reads `scores.cfg`", support="SLES_504.45")]),

    Concept(
        "localisation", "frontend", "Localisation tables",
        "Every shipped string exists once per language, produced late by "
        "people who are not in the studio, so it must be separable from the "
        "build until the last moment.",
        projections=[
            _p(".loc", "Burnout 3", ["ps2", "psp", "x360"], Stage.LOCALISATION,
               Role.GENERATED, "`LOCH` table + `LOCI` index"),
            _p(".idx", "Burnout Dominator", ["psp"], Stage.LOCALISATION,
               Role.GENERATED),
            # `.srl` was projected here until 2026-10-23 as `_p(".srl",
            # "Burnout Legends", ["ds"], Stage.LOCALISATION, Role.GENERATED,
            # "opens with the ASCII `Burnout `")`. `codecs.dsdata` reads it as
            # a DS ROM image, not a string table; see `ORPHANS[".srl"]`.
        ],
        claims=[claim("Adding one crash zone costs fifteen strings, because "
                      "language multiplies every content set",
                      support="not-every-enum-is-a-registry")]),

    Concept(
        "typography", "frontend", "Fonts",
        "A console has no system font. Every glyph the game draws has to be "
        "shipped as pixels or curves.",
        projections=[
            _p(".fnt", "Burnout 1", ["ps2", "gc", "xbox"], Stage.RUNTIME,
               Role.EXPORTED, "word 0 is 0x915 on 29 of 29"),
            _p(".mfn", "Burnout Dominator", ["psp"], Stage.RUNTIME,
               Role.EXPORTED, "magic `FntM`"),
            _p(".ttf", "Burnout Revenge", ["ps2"], Stage.AUTHORING,
               Role.FOREIGN, "the source font, shipped beside its compiled form"),
            _p(".pfr", "Burnout Revenge", ["ps2"], Stage.RUNTIME, Role.FOREIGN,
               "Bitstream Portable Font Resource"),
        ],
        note="`.ttf` beside `.pfr` with the same stem is an **authoring form "
             "shipped next to its runtime form** -- the same accident as "
             "`.sid`, three titles later."),

    Concept(
        "save-game", "career", "Save game and its icon",
        "A memory card is tiny and its format is dictated by the console "
        "vendor, so this concept is half Criterion's and half Sony's.",
        projections=[
            _p(".ico", "Burnout 1", ["ps2"], Stage.SAVE, Role.FOREIGN,
               "Sony's memory-card icon, not Criterion's format: 51 corpus "
               "files across three titles, all read by `codecs/icn.py`"),
            _p(".sys", "Burnout 1", ["ps2"], Stage.SAVE, Role.FOREIGN,
               "`ICON.SYS`, 964 bytes on all 23"),
            _p(".icn", "Burnout 3", ["ps2", "psp"], Stage.SAVE, Role.EXPORTED,
               "12 of 13 are literally PNG; the 13th is the PS2 memory-card "
               "icon `.ico` carries"),
            _p(".xbx", "Burnout Revenge", ["xbox", "x360"], Stage.SAVE,
               Role.EXPORTED, "one XPR0 content on 3 Xbox and 7 Xbox 360 "
               "builds"),
        ],
        claims=[claim("Two `CProfile` layouts (380 B/30 and 372 B/28) exist and "
                      "corrupt each other", support="save-compatibility")]),

    Concept(
        "frontend-package", "frontend", "Front-end package",
        "Menus are their own miniature game with their own textures and "
        "layout, and they load before anything else does.",
        projections=[
            _p(".ps2", "Burnout 2", ["ps2"], Stage.RUNTIME, Role.EXPORTED),
            _p(".gcn", "Burnout 2", ["gc"], Stage.RUNTIME, Role.EXPORTED),
            _p(".grd", "Burnout 2", ["gc"], Stage.RUNTIME, Role.EXPORTED),
        ],
        claims=[claim("`FRONTEND.PS2` and `frontend.gcn` share word 0 = 6 -- "
                      "**the extension is the platform, not the format**",
                      support="profile.py")]),

    # ---- streaming / build ----------------------------------------------
    Concept(
        "asset-manifest", "streaming", "Asset manifest",
        "The streamer needs to know what exists and how big it is before it "
        "reads anything, so a manifest is generated at build time and read "
        "first at runtime.",
        projections=[
            _p(".iop", "Burnout 1", ["ps2"], Stage.RUNTIME, Role.GENERATED),
            _p(".gcb", "Burnout 1", ["gc"], Stage.RUNTIME, Role.GENERATED,
               "the GameCube twin of `.iop`"),
        ]),

    Concept(
        "archive-container", "streaming", "Archive container",
        "Thousands of small files defeat a 2001 optical drive, so related "
        "assets are packed and the pack becomes the unit of I/O.",
        projections=[
            _p(".img", "Burnout 1", ["ps2"], Stage.ARCHIVE, Role.GENERATED,
               "IOPRP ROMDIR"),
            _p(".big", "Burnout Dominator", ["psp"], Stage.ARCHIVE,
               Role.FOREIGN, "EA's BIGF"),
            _p(".iso", "Burnout 2", ["ps2"], Stage.RELEASE, Role.GENERATED),
            _p(".pf", "Burnout 3", ["ps2"], Stage.ARCHIVE, Role.FOREIGN,
               "Sony NETGUI"),
        ]),

    Concept(
        "build-record", "build", "Build records and link maps",
        "A shipped binary is unreadable without the map the linker produced. "
        "Keeping it is how a programmer debugs a crash report from QA.",
        projections=[
            _p(".map", "Burnout 1", ["ps2"], Stage.BUILD, Role.TOOL_ONLY),
            _p(".xma", "Burnout 2", ["ps2"], Stage.BUILD, Role.TOOL_ONLY,
               "an IOP link map, despite the extension"),
            _p(".ast", "Burnout 3", ["ps2"], Stage.DEBUG, Role.LEFTOVER,
               "`B3DEBUG.AST`: the build's `assert()` conditions and messages, "
               "externalized out of the image as NUL-terminated ASCII. Read "
               "2026-08-04; corrected here 2026-09-03 from \"text beginning "
               "`lnValue `\", which was the first eight bytes standing in for "
               "an identification"),
            _p(".ccz", "Burnout 3", ["ps2"], Stage.RELEASE, Role.LEFTOVER,
               "a `CD/DVD-R` mastering script"),
            _p(".cue", "Burnout Revenge", ["ps2"], Stage.RELEASE,
               Role.LEFTOVER, "`0713B4PN.CUE`, 74 bytes at the root of the "
               "2005-07-14 prototype: a cue sheet naming `0713B4PN.ISO` as "
               "one MODE2/2048 track (observed 2026-10-23; read by "
               "`codecs.plaintext`)"),
        ],
        claims=[claim("Three link-map dialects exist; Burnout 3's are binary "
                      "where Burnout 1's and 2's are text",
                      support="three-linkmap-dialects")]),

    Concept(
        "debug-symbols", "build", "Debug symbols",
        "Types, names and line numbers are what make an executable "
        "intelligible, and five of the six titles shipped them by accident.",
        projections=[
            _p(".elf", "Burnout 2", ["ps2"], Stage.DEBUG, Role.LEFTOVER,
               "DWARF-1 in three prototypes"),
            _p(".irx", "Burnout 1", ["ps2"], Stage.RUNTIME, Role.GENERATED,
               "IOP modules; many retain DWARF"),
            _p(".pdb", "Burnout Revenge", ["x360"], Stage.DEBUG, Role.LEFTOVER,
               "`B4Extern.pdb`, read by `bin/msf.py` since 2026-08-04: 941 "
               "streams, 935 modules, 28,035 symbols, of which 761 modules are "
               "Xbox 360 SDK libraries. Corrected here 2026-09-03 from \"the "
               "only missing parser gating evidence\", which the reader "
               "retired a month earlier"),
            _p(".pe", "Burnout Revenge", ["x360"], Stage.DEBUG, Role.LEFTOVER,
               "`B4Extern.pe`, the debug image the `.pdb` describes"),
            _p(".map", "Burnout 3", ["ps2"], Stage.DEBUG, Role.TOOL_ONLY,
               "four Burnout 3 link maps, 11.0 MB, names without types"),
        ],
        claims=[claim("Five of six titles carry type-bearing debug information",
                      support="engine-evidence-survey")]),

    Concept(
        "developer-leftover", "developer", "Developer leftovers",
        "Not every file on a disc was meant to be there. Each one is a small "
        "window onto somebody's working directory.",
        projections=[
            _p(".pls", "Burnout 3", ["ps2"], Stage.AUTHORING, Role.LEFTOVER,
               "52 bytes reading `D:\\alien...`"),
            _p(".jbf", "Burnout 1", ["gc"], Stage.AUTHORING, Role.LEFTOVER,
               "Paint Shop Pro's thumbnail cache"),
            _p(".old", "Burnout 1", ["ps2", "gc", "xbox"], Stage.AUTHORING,
               Role.LEFTOVER, "a rename suffix over five different formats"),
            _p(".new", "Burnout 3", ["xbox"], Stage.AUTHORING, Role.LEFTOVER),
            _p(".h", "Burnout 2", ["xbox"], Stage.BUILD, Role.LEFTOVER,
               "`valDbOut.h`, generated C++"),
            _p(".c", "Burnout 2", ["ps2"], Stage.BUILD, Role.LEFTOVER),
        ],
        note="`pspbrwse.jbf` proves an artist browsed a directory with Paint "
             "Shop Pro on a machine that then produced a GameCube build. That "
             "is a fact about the studio, recovered from a thumbnail cache."),

    # ---- video / system --------------------------------------------------
    Concept(
        "full-motion-video", "video", "Full-motion video",
        "The attract sequence and the credits are pre-rendered, and each "
        "console decodes a different codec in hardware.",
        projections=[
            _p(".m2v", "Burnout 1", ["ps2"], Stage.RUNTIME, Role.FOREIGN),
            _p(".xmv", "Burnout 3", ["xbox"], Stage.RUNTIME, Role.FOREIGN),
            _p(".pmf", "Burnout Legends", ["psp"], Stage.RUNTIME, Role.FOREIGN),
            _p(".mvi", "Burnout Legends", ["ds"], Stage.RUNTIME, Role.FOREIGN),
        ]),

    Concept(
        "console-obligation", "system", "Console and middleware obligations",
        "A console manufacturer requires certain files to exist in certain "
        "places. None of them is a design decision.",
        projections=[
            _p(".cnf", "Burnout 1", ["ps2"], Stage.RELEASE, Role.FOREIGN),
            _p(".sfo", "Burnout Dominator", ["psp"], Stage.RELEASE,
               Role.FOREIGN),
            _p(".bnr", "Burnout 1", ["gc"], Stage.RELEASE, Role.FOREIGN),
            _p(".xbe", "Burnout 1", ["xbox"], Stage.RELEASE, Role.GENERATED),
            _p(".dol", "Burnout 1", ["gc"], Stage.RELEASE, Role.GENERATED),
            _p(".xex", "Burnout Revenge", ["x360"], Stage.RELEASE,
               Role.GENERATED),
            _p(".prx", "Burnout Legends", ["psp"], Stage.RELEASE, Role.FOREIGN),
            _p(".pbp", "Burnout Legends", ["psp"], Stage.RELEASE,
               Role.FOREIGN, "Sony's PBP package. No corpus file is named "
               "`.pbp`: the 10 are `.../data/upload.dat`, where only "
               "`PARAM.SFO` and an encrypted `DATA.PSP` are non-empty; read "
               "by `codecs.pbp` since 2026-10-23"),
        ]),
]

_BY_ID = collections.OrderedDict((c.id, c) for c in _CONCEPTS)

#: Formats that belong to no concept, **with the reason**. The sprint's rule is
#: that every format should belong somewhere and an exception must be explained;
#: this is where the explanations live, so `orphans()` can be a real answer
#: rather than a silence.
ORPHANS = {

    # -- Observed 2026-08-27 by the P-3 census, entered unopened ---
    # `formatregistry` carries the other half of each of these. None
    # is given a concept, because none is established — and a
    # plausible guess here would be worse than the gap, since every
    # projection in this module is a claim about what a file IS.
    # Superseded 2026-10-23: "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. Constant magic `MOIK` on 21 of 21, shared with `.xom`: one container under two names, or one holding two payload kinds -- which, is not established."
    '.bdl': "**Foreign: a Team17 XOM object file** (`MOIK`) of the Lemmings demo carried by the Burnout Legends PAL PSP demo, identified by `codecs.foreign` since 2026-10-23 (TYPE, GUID, SCHM and STRS read; CTNR data carried). Somebody else's game; it describes no engine concept, and other games on demo discs are listed and identified only (decision of 2026-10-23).",
    # Superseded 2026-10-23: "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. Constant magic `MOIK` on 16 of 16, shared with `.bdl`."
    '.xom': "As `.bdl`: a Team17 XOM object file of the Lemmings demo on the Burnout Legends PAL PSP demo, identified by `codecs.foreign` since 2026-10-23. Foreign; no engine concept.",
    # Superseded 2026-10-23: "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. The head begins `AFS` + NUL on the most common of 15 distinct 8-byte heads -- an archive tag, and a container is a *packaging* decision rather than a concept, the same reason `.pak` and `.dic` are not concepts."
    '.afs': "**Foreign: CRI's AFS archive**, carried by the Virtua Tennis World Tour demo on the Burnout Legends PAL PSP demo (19 files under `PSP_GAME/USRDIR/VTWT/`), read by `codecs.afs` since 2026-10-23. Somebody else's game, and a container besides; it describes no engine concept, and other games on demo discs are listed and identified only (decision of 2026-10-23).",
    '.zig': "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. 5 distinct heads over 13 files, no constant magic.",
    # Superseded 2026-10-23: "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. Opens with the ASCII text `; aiedit`, so it is text rather than binary; what it configures is not established."
    '.ed': "A text file on the Burnout Legends PSP demo opening `; aiedit`, shown as text by `codecs.plaintext` since 2026-10-23. What it configures is not established, so it is not placed.",
    '.ste': "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. Constant head and **exactly 32,788 bytes on all 8** -- the strongest structural fact in the batch, and still not a concept.",
    '.paw': "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. Zero-filled head on the most common of 3.",
    # Superseded 2026-10-23: "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. 6 distinct heads over 6 files: every file differs."
    '.msc': "**Foreign: the Mercury demo's sample banks** on the Burnout Legends PAL PSP demo, read and played by `codecs.mercurymsc` since 2026-10-23. Archer Maclean's Mercury, not this engine; no engine concept.",
    # Superseded 2026-10-23: "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. 3 distinct heads over 3 files. The name is among the most reused in games and nothing connects it to any other `.wad`."
    '.wad': "**Foreign: WipEout Pure's archives** on the Burnout Legends PAL PSP demo, identified and listed by `codecs.foreign` since 2026-10-23. No engine concept.",
    # Superseded 2026-10-23: "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. A constant head of 8 zero bytes, which identifies nothing."
    '.sbr': "**Foreign: the Lemmings demo's sound sample data** on the Burnout Legends PAL PSP demo, cut by its `MOIK` `.sbk` and played by `codecs.xomsound` since 2026-10-23. No engine concept.",
    # Superseded 2026-10-23: "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. 2 distinct heads over 2 files."
    '.paq': "**Foreign: the Mercury demo's archives** on the Burnout Legends PAL PSP demo, identified and listed by `codecs.foreign` since 2026-10-23. No engine concept.",
    # Superseded 2026-10-23: "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. Both files open `[General`, an INI-style section header."
    '.ref': "Two INI-style text files on the Burnout Legends PAL PSP demo (they open `[General`), shown as text by `codecs.plaintext` since 2026-10-23. What they configure is not established, so they are not placed.",
    # Superseded 2026-10-23: "Burnout Legends PSP demo, observed 2026-08-27 and never opened. **No concept is claimed because none is established** -- assigning one from the extension would be the invention `formatregistry`'s `unclassified` family exists to refuse. It leaves this list by being read, not by being renamed. One 212-byte file opening `snd_bgm.`; a single specimen establishes nothing."
    '.dir': "One 212-byte text file on the Burnout Legends PAL PSP demo (it opens `snd_bgm.`), shown as text by `codecs.plaintext` since 2026-10-23. A single specimen establishes no concept.",
    '.qkl': "Burnout Revenge PS2, `STREET/DATA/MORE/{FE,GAME4}.QKL`, constant magic `QL01` on 4 of 4, carried identically by the NTSC-U and Asia discs. **Foreign: EA Tiburon's NFL Street 2 demo**, booted from Revenge by `CB4Game::BootNFLStreet2Demo` (`Game/Ps2/B4GamePS2.cpp`) and read by `STREET/DEMO.ELF`, which ships on the same two discs and names `%s%d.qkl` and `fe.qkl`. No concept is claimed because the concept is not this engine's. **Corrected 2026-09-03**; the superseded wording called it *\"the only genuinely undiscovered on-disc content the 2026-08-27 census found\"*, and with this the count of undiscovered on-disc content on the Revenge PS2 discs is zero.",


    # -- Generation 0, accessioned 2026-08-04 -------------------------------
    # TrickStyle's GD-ROM and Deep Fighter's cabinet brought 30 new
    # extensions into the corpus. Most are foreign; the three that are
    # Criterion's are orphans for reasons worth stating rather than
    # concepts nobody can project. `formatregistry` carries the other
    # half of each entry — the two indexes police each other, which is
    # exactly how this list grew.
    '.118': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.acv': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.bks': "InstallShield's own installer tooling, from Deep Fighter's `data1.cab` tree. Not an engine concept.",
    '.cab': "InstallShield's own installer tooling, from Deep Fighter's `data1.cab` tree. Not an engine concept.",
    '.cnt': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.cpl': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.csp': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.ddb': "TrickStyle's compiled table database. **The concept is `tuning-parameters` and no file exists to project** -- the runtime compiles CSV to `.ddb` at load (`forcecsv2ddb`), so this is a format with no artefact, the mirror image of the four `unserialised` concepts.",
    '.dls': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.drv': "Two unrelated things share this suffix: 548 DirectX 6 driver binaries in Deep Fighter's tree, and Sega's `KSOUND/MANATEE.DRV` on TrickStyle. Neither is a Criterion concept, and the collision is itself the reason to record it.",
    '.ex_': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.gdi': 'A Dreamcast GD-ROM track index. Disc packaging, like an ISO 9660 image; the concepts live in the filesystem it describes.',
    '.jpg': "`BURNOUT3.JPG`, 640x480 JFIF at the root of both signings of the Xbox Burnout 3 demo. The coverdisc launcher's title panel -- packaging for a host container, not a projection of any engine concept. Arrived with the August 2026 demo accession.",
    '.hlp': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.inf': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.ins': "InstallShield's own installer tooling, from Deep Fighter's `data1.cab` tree. Not an engine concept.",
    '.lid': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.mlt': "Sega Dreamcast audio middleware (Manatee), carried by TrickStyle. The engine concept it serves is Sega's, not Criterion's -- Burnout's audio lineage runs through `TsSound`, which this predates and does not use.",
    '.mpb': "Sega Dreamcast audio middleware (Manatee), carried by TrickStyle. The engine concept it serves is Sega's, not Criterion's -- Burnout's audio lineage runs through `TsSound`, which this predates and does not use.",
    '.mpd': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.nec': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.pak': "TrickStyle's asset archive. A container is a *packaging* decision, not a concept -- the concepts are the 2,527 files inside it, and they are entered as they are read. Same reason `.dic` is not itself a concept.",
    '.pvr': "Sega's PowerVR raster format, from TrickStyle. The `texture` concept is real and this is one of its projections -- but on **Dreamcast**, a platform no `Projection` in this model covers, so entering it would claim an ecosystem the SDK does not have. Promote it the day a Dreamcast ecosystem exists.",
    '.rlb': "Sega Dreamcast audio middleware (Manatee), carried by TrickStyle. The engine concept it serves is Sega's, not Criterion's -- Burnout's audio lineage runs through `TsSound`, which this predates and does not use.",
    # Superseded 2026-10-23: "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept."
    '.sbk': "Foreign twice over: a SoundFont bank in Deep Fighter's DirectX 6 InstallShield tree, and the Lemmings demo's `MOIK` sound bank on the Burnout Legends PAL PSP demo, which cuts its `.sbr` (`codecs.xomsound`, 2026-10-23). Neither describes an engine concept.",
    '.scw': "InstallShield's own installer tooling, from Deep Fighter's `data1.cab` tree. Not an engine concept.",
    '.ssh': "InstallShield's own installer tooling, from Deep Fighter's `data1.cab` tree. Not an engine concept.",
    '.tgr': "InstallShield's own installer tooling, from Deep Fighter's `data1.cab` tree. Not an engine concept.",
    '.uc': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.vxd': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    '.x86': "Microsoft DirectX 6 redistributable, shipped inside Deep Fighter's InstallShield tree. Somebody else's tooling; it describes no engine concept.",
    ".dsx": "Datel's cheat-device script format, on two third-party Burnout 3 "
            "discs. Somebody else's tooling entirely.",
    ".xps": "A SharkPort save export. The *wrapper* is Datel's; the `CProfile` "
            "payload inside belongs to `save-game`, and lifting it out would "
            "move this format into that concept.",
    ".dd2": "Sony's demo-disc shell. Not our engine's concept at all.",
    ".ddp": "As `.dd2`.",
    ".lnk": "A Windows shortcut this project created while organising the corpus.",
    ".json": "This project's own disc manifests, written by `tools.discimport`.",
    ".dsxe": "Nintendo's SDAT. Belongs to the DS port's audio system, which is "
             "a different codebase and never speaks for this engine.",
    ".eff": "DS port container. See `.dsxe`.",
    ".4x4": "DS port container.", ".ttx": "DS port container.",
    ".bg": "DS port container.", ".nbg": "DS port container.",
    ".nob": "DS port container.", ".mut": "DS port container.",
    ".lst": "DS port container.", ".chr": "DS port glyph data.",
    ".char": "DS port tile data.", ".plt": "DS port palette.",
    ".pag": "DS port font page.", ".ngp": "DS port track package.",
    ".rgd": "DS port record table.", ".con": "DS port record table.",
    ".nds": "DS ROM and DS asset containers sharing one extension.",
    ".pgs": "**Closed and empty.** 23 files of 8 bytes holding {1, 1}. There "
            "is no concept because there is no content.",
    ".helpsri": "Not a format: `.sri` under a longer extension.",
    ".bun": "A Need For Speed Underground module bundle inside a Burnout 3 "
            "prototype. EA's concept, not Criterion's.",
    ".db": "One 713-byte network configuration file. Too little to place.",
    ".des": "A `.BIN.DES` suffix whose role is unestablished.",
    ".xsb": "Microsoft XACT sound bank; Xbox middleware.",
    # Superseded 2026-10-23: "Xbox 360 container, 180 files, role unestablished."
    ".gin": "Ginsu granular engine sound (Xbox 360): a table of engine-cycle grains by RPM step in 4-bit ADPCM, decoded and played by `codecs.ginsu` since 2026-10-23 (1,260 of 1,260). An engine-sound asset, but not the `.bsm` engine sound model, so it is not placed under that concept.",
    ".hwb": "Xbox 360 wave bank.", ".xwb": "Xbox 360 wave bank.",
    ".swd": "PSP wave descriptor; sits with `.hwm`/`.swm` but its own role is "
            "unestablished.",
    ".ldt": "EA `BNKl` bank, low detail.", ".sdt": "EA `BNKl` bank, stream.",
    ".arena": "Dominator PSP arena definition, role unestablished.",
    # Superseded 2026-10-23: "Suspected keyframe sequence; not yet placed with confidence."
    ".kfs": "A slot table of 2,048-byte slots on Burnout 3, Legends and Dominator, read by `codecs.kfs` since 2026-10-23 (64 of 64). Catalogued as a keyframe sequence from debug type names, but what the slots hold is not established, so it is not placed: a projection here is a claim about what a file is.",
    # Superseded 2026-10-23: "Suspected bump map; not yet placed with confidence."
    ".bum": "An animated bump map on Burnout 3 and Revenge Xbox (17 frames of a 128 x 128 du/dv map, inferred), read by `codecs.bumpmap` since 2026-10-23. Which surface it animates is not established, so it is not placed.",
    ".rgb": "Raw RGBA images inside Sony's NETGUI tree.",
    ".hd": "Sony SPU bank header.", ".bd": "Sony SPU bank body.",
    ".dds": "Cube maps and source art; a vendor format, not a concept.",
    ".png": "Source art and PSP icons; a vendor format.",
    ".txt": "Credits and notes; no single concept.",
    ".xml": "Placed under `vehicle-handling` as `vdb.xml`; other uses are "
            "incidental.",
    ".obj": "Wavefront OBJ left in an Xbox 360 prototype's graphics directory.",
    ".ttf": "Placed under `typography`.",
    ".mvi": "Placed under `full-motion-video`.",
    ".p1w": "Placed under `track-world-visual`.",
    ".sr2": "Placed under `track-world-visual`.",
    ".bsp": "Named by the code, zero files. Its concept is `world-collision`; "
            "it has no projection because it has no specimen.",
    ".sri": "Placed under `track-stream-index`.",
    ".si2": "Placed under `track-stream-index`.",
    ".iso": "Placed under `archive-container`.",

    # -- Declared by the 2026-10-23 codecs, and placed nowhere ------
    # Each is an extension a codec claims. Where the corpus carries the
    # format under another name, the concept is projected under that
    # name; where the files are another game's, there is no concept.
    ".srl": "The Legends DS cartridge's own `bol.srl`: a complete DS ROM image (`Burnout DS`, `NTRJ`) inside `game_data`, read by `codecs.dsdata` since 2026-10-23 -- the download-play child program, inferred. It is the DS port's code, a different codebase that never speaks for this engine (see `.dsxe`). Projected under `localisation` until 2026-10-23 on the census label *\"DS localisation blob\"*, which the reading superseded.",
    ".asf": "The ASF container's own extension, declared by `codecs.asf`; **no corpus file carries it** (format census, 2026-10-23). The corpus's ASF files are named `.wma` (placed under `streamed-music`) and `.xmv` (placed under `full-motion-video`), so the concepts are projected under the names the discs use.",
    ".wmv": "Windows Media Video's extension, declared by `codecs.asf`; **no corpus file carries it** (format census, 2026-10-23). The corpus's WMV3 movies are Burnout Revenge Xbox 360 `ovid/*.xmv`, placed under `full-motion-video`.",
    ".otf": "OpenType's extension, declared by `codecs.ttf` beside `.ttf` (one sfnt container); **no corpus file carries it** (format census, 2026-10-23). A vendor format with no specimen; `typography` projects the `.ttf` the discs do carry.",
    ".tif": "**Foreign:** 11 baseline TIFF cursors and font sheets of the TOCA Race Driver 2 demo (`RD2DEMO/`) on the Burnout Legends PAL PSP demo, read by `codecs.tiff` since 2026-10-23. Somebody else's game; it describes no engine concept, and other games on demo discs are listed and identified only (decision of 2026-10-23).",
    ".tiff": "TIFF's long extension, declared by `codecs.tiff` beside `.tif`; **no corpus file carries it** (format census, 2026-10-23). See `.tif`.",
    ".sdat": "Nintendo's SDAT under its own name, declared by `codecs.dssdat`; **no corpus file carries it**: the corpus's 10 SDAT archives are `.dsxe` on the two Legends DS cartridges (format census, 2026-10-23). See `.dsxe`: the DS port's audio system, which never speaks for this engine.",
    ".": "", "": "Xbox 360 system update; Microsoft's obligation.",
}


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def concepts():
    return list(_CONCEPTS)


def get(cid):
    return _BY_ID.get(cid)


def by_ecosystem(name=None):
    if name is None:
        out = collections.OrderedDict()
        for eco in sorted(ECOSYSTEMS):
            rows = [c for c in _CONCEPTS if c.ecosystem == eco]
            if rows:
                out[eco] = rows
        return out
    return [c for c in _CONCEPTS if c.ecosystem == name]


def for_format(ext):
    """[(Concept, Projection)] — every concept this format projects.

    A format may serve more than one concept: `.dat` is a world *and* a replay,
    `.rcx` is geometry *and* the baked sound model. Returning a list rather than
    one answer is the honest shape.
    """
    ext = (ext or "").lower()
    return [(c, p) for c in _CONCEPTS for p in c.projections if p.fmt == ext]


def placed_formats():
    return {p.fmt for c in _CONCEPTS for p in c.projections}


def orphans():
    """[(ext, reason)] — known formats no concept claims, and why.

    Reads the format registry and the catalog for the universe of formats, so
    this list cannot silently miss one that was added elsewhere.
    """
    from . import formatregistry, formats
    universe = set(formatregistry.keys())
    universe |= {f.ext for f in formats.all_formats() if f.ext}
    placed = placed_formats()
    out = []
    for ext in sorted(universe - placed):
        out.append((ext, ORPHANS.get(ext, "")))
    return out


def unexplained_orphans():
    """Orphans with no stated reason. **This list should be empty.**

    "Every format should belong somewhere. If one belongs nowhere, explain
    why." An orphan with a blank reason satisfies neither half.
    """
    return [ext for ext, why in orphans() if not why]


def unserialised():
    """[Concept] — the engine has it and the corpus has no file for it.

    The measured negative space. Each entry is a pipeline stage whose output
    never reached a disc we hold.
    """
    return [c for c in _CONCEPTS if c.unserialised]


def pipeline():
    """{stage: [(concept_id, fmt)]} in pipeline order."""
    out = collections.OrderedDict((s, []) for s in Stage.ORDER)
    for c in _CONCEPTS:
        for p in c.projections:
            out[p.stage].append((c.id, p.fmt))
    for s in out:
        out[s].sort()
    return out


def pipeline_gaps():
    """[(concept, missing_stage)] — a concept whose projections skip a stage.

    Only reported for the authoring → export → runtime spine, because that is
    the sequence every asset must traverse. A concept with a runtime form and no
    authoring form did not spring into existence; the authoring tool's output is
    something the SDK has never seen.
    """
    spine = (Stage.AUTHORING, Stage.EXPORT, Stage.RUNTIME)
    out = []
    for c in _CONCEPTS:
        if c.unserialised or not c.projections:
            continue
        have = {p.stage for p in c.projections}
        if Stage.RUNTIME in have and not (have & {Stage.AUTHORING, Stage.EXPORT}):
            out.append((c, Stage.AUTHORING))
    return out


def genealogy():
    """{concept_id: [(title, [fmt])]} — how each concept was serialized over time.

    Title order is the series order, which is also chronological.
    """
    order = ["Burnout 1", "Burnout 2", "Burnout 3", "Burnout Legends",
             "Burnout Revenge", "Burnout Dominator"]
    out = collections.OrderedDict()
    for c in _CONCEPTS:
        if not c.projections:
            continue
        per = collections.defaultdict(set)
        for p in c.projections:
            per[p.title].add(p.fmt)
        rows = [(t, sorted(per[t])) for t in order if t in per]
        if rows:
            out[c.id] = rows
    return out


def summary():
    return {
        "concepts": len(_CONCEPTS),
        "ecosystems": len(by_ecosystem()),
        "projections": sum(len(c.projections) for c in _CONCEPTS),
        "placed_formats": len(placed_formats()),
        "orphans": len(orphans()),
        "unexplained_orphans": len(unexplained_orphans()),
        "unserialised": len(unserialised()),
        "pipeline_gaps": len(pipeline_gaps()),
        "dispensable": sum(1 for c in _CONCEPTS
                           if c.could_the_game_run_without_it()),
    }
