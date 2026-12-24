"""
srcsdk.core.worldcompiler — the transformations that produced the runtime data.

`core.formats` says what a file is. `core.formatregistry` says why we do not
understand it. `core.ecology` says which engine concept it projects. None of
them can say **what happened to the data on the way to the disc**.

Every runtime format in this corpus is compiler output. `.sgd` is not a thing
somebody made; it is what a tool emitted after consuming a LightWave scene,
throwing away every name, replacing every reference with an index, and sorting
the result into fixed-stride blocks a console could `memcpy` into place. The
tool is gone. The output is not, and neither is the residue.

What makes this reconstructible rather than speculative
-------------------------------------------------------
Three independent bodies of evidence, none of which is an argument:

1. **`.sid` is a surviving symbol table.** It names 1,228,490 objects that
   `.sgd` addresses only by index, and its `Node` count matches `.sgd`'s record
   count slot 1 on 159 of 159 files. The gap between what it names and what
   `.sgd` holds is a **direct measurement of what a tool generated versus what a
   human placed**.

2. **RenderWare 3.1's full source is in the corpus, and it is Burnout 1's exact
   middleware.** RenderWare ships every plugin in two halves — a runtime half
   and a toolkit half. So for any transformation, the question *"was this done
   offline?"* has a mechanical answer: **is the toolkit object in the shipped
   link map?** `librpcollis.a` contributes `ctworld.o`, `rpcollis.o` and
   `ctbsp.o` to `SLES_504.45`; it does **not** contribute `ctbuild.o`, whose
   source `ctbuild.c` exports `_rpCollBSPTreeBuild`, `FindDividingPlane` and
   `SortPolygons`. The collision BSP was built on a workstation. That is not
   inferred, it is a linker fact.

3. **Burnout 1 shipped pieces of its own pipeline.** `VAG2BANK.CSV` is the audio
   conversion recipe with its columns named (`#name,note,freq.,samples,volume`).
   `GLOSS.TXT` is sixteen RGB triples with a designer's color names beside
   them, typos included. `RC_PALET.TXT` lists per-car palette indices and a
   comment explaining the range. `COPY OF EU4RPC.SGD` and `EUM1WORKING.SGD` are
   somebody's working files. These are stages of the build, on a retail disc.

The falsification rule
----------------------
**A stage is retained only if an attempt to remove it failed.** For each one,
`falsification` records what was tried — usually "explain the data without this
stage" — and `survived` records whether the attempt failed. A stage nobody
tried to remove carries `survived=None` and must not be read as established.

This is deliberately harsher than the rest of the SDK's grading, because a
pipeline reconstruction is the easiest kind of story to make internally
consistent and unfalsifiable at the same time.

Stdlib-only. No I/O.
"""
import collections

from .ignorance import Claim, Grade, claim


class Confidence(object):
    """How well a stage is established. Four values, and the gaps matter.

    `MECHANICAL` is reserved for stages proven by something that cannot be
    argued with — a linker map that does or does not contain an object, a
    shipped artifact that *is* the stage's input or output. It is not a synonym
    for "we are sure".
    """

    MECHANICAL = "mechanical"    # a linker fact or a shipped build artifact
    STRONG = "strong"            # converging measurements, no counter-evidence
    PROBABLE = "probable"        # the data implies it; the tool is not located
    CONJECTURAL = "conjectural"  # the stage would explain things; little else

    ORDER = (CONJECTURAL, PROBABLE, STRONG, MECHANICAL)
    ALL = frozenset(ORDER)

    @classmethod
    def rank(cls, c):
        return cls.ORDER.index(c) if c in cls.ALL else -1


class Where(object):
    """Which machine ran it."""

    WORKSTATION = "workstation"   # an artist's or designer's PC
    BUILD = "build-machine"       # the automated build
    CONSOLE = "console"           # at runtime, on the target
    UNKNOWN = "unknown"

    ALL = frozenset((WORKSTATION, BUILD, CONSOLE, UNKNOWN))


#: One attempt to prove a stage unnecessary.
#:
#: `survived` is True when the attempt **failed** — i.e. the stage is still
#: needed. That reads backward on purpose: the field records the outcome for
#: the *stage*, and a stage survives a falsification attempt.
Falsification = collections.namedtuple("Falsification", "attempt result survived")


class Stage(object):
    """One transformation in the pipeline."""

    def __init__(self, sid, name, purpose, inputs, outputs, where, confidence,
                 claims=(), falsifications=(), tool="", era=(), unknowns=(),
                 sdk_feasible="", note="", pipeline="world", formats=()):
        self.id = sid
        #: Which sub-pipeline this belongs to. The 2026-08-01 completeness
        #: check found the reconstruction covered the *world* pipeline and
        #: almost nothing else — 60 of 65 runtime formats had no producing
        #: stage. Grouping stages makes that measurable per pipeline instead of
        #: hiding it in one total.
        self.pipeline = pipeline
        #: The concrete format keys this stage emits. Distinct from `outputs`,
        #: which may be abstract tokens like `optimised-geometry` that name a
        #: dependency edge rather than a file. Completeness is checked against
        #: *this*, because a graph whose edges are abstractions cannot be
        #: proven complete against a corpus of files.
        self.formats = tuple(formats)
        self.name = name
        self.purpose = purpose
        self.inputs = tuple(inputs)
        self.outputs = tuple(outputs)
        self.where = where
        self.confidence = confidence
        self.claims = tuple(claims)
        self.falsifications = tuple(falsifications)
        #: The actual program, where one is named or located.
        self.tool = tool
        self.era = tuple(era)
        self.unknowns = tuple(unknowns)
        #: Could the SDK ever reproduce this transformation, and what would it
        #: unlock? Feasibility only — this module implements nothing.
        self.sdk_feasible = sdk_feasible
        self.note = note
        if where not in Where.ALL:
            raise ValueError("%s: bad where %r" % (sid, where))
        if confidence not in Confidence.ALL:
            raise ValueError("%s: bad confidence %r" % (sid, confidence))
        if confidence == Confidence.MECHANICAL and not any(
                f.survived for f in self.falsifications):
            raise ValueError(
                "%s: MECHANICAL requires a falsification attempt that the stage "
                "survived -- a linker fact is only mechanical once somebody has "
                "tried to explain the data without it" % sid)

    @property
    def tested(self):
        return bool(self.falsifications)

    def __repr__(self):
        return "<Stage %s>" % self.id


#: A stage input meaning "every artefact no other stage consumes". Exactly one
#: stage may use it — packing — and `validate.compiler` enforces that.
CONSUMES_EVERYTHING = "*"


def _fal(attempt, result, survived=True):
    return Falsification(attempt, result, survived)


# ---------------------------------------------------------------------------
# The stages.
# ---------------------------------------------------------------------------

_STAGES = [

    Stage(
        "author-scene", "Author the scene in LightWave",
        "A track is a road, its furniture, its traffic rules and the places "
        "where the game must react. All of it starts as objects a person "
        "placed and named in a modelling package.",
        inputs=["(a person)"], outputs=["scene"],
        where=Where.WORKSTATION, confidence=Confidence.STRONG,
        tool="NewTek LightWave 3D",
        era=["Burnout 1"],
        pipeline='world', formats=[],
        claims=[
            claim("Every `.sid` opens with a 256-byte LightWave source path, "
                  "and exactly **10 distinct paths** survive across 159 files, "
                  "forming the tree `Objects\\Tracks\\{Europe,USA}\\<region>\\`",
                  support="source-path census, all 159 .sid"),
            claim("`paristrireverse.lwo` sits in the `City1` directory, so the "
                  "track the game ships as `EU2` was called Paris internally -- "
                  "which no shipped asset states",
                  support="same census"),
            claim("`USM_Total_Collisions.lwo`, `EU2_Collision_F.lwo` and "
                  "`eurocol.lwo` are collision geometry authored as LightWave "
                  "objects", support="same census"),
            claim("`freeway_New5.lwo` and `freeway_New8.lwo` are two working "
                  "revisions of one track", support="same census"),
        ],
        falsifications=[
            _fal("Could the paths be a coincidence of the format rather than "
                 "real authoring locations?",
                 "No. They are consistent with each other, form a coherent "
                 "directory tree, use a published DCC extension, and one of "
                 "them names a city the shipped game never names.")],
        unknowns=["Which LightWave version, and whether a Criterion plugin ran "
                  "inside it or the export was a separate program."],
        sdk_feasible="No. The SDK cannot recover geometry that was never "
                     "shipped. What it *can* do is reconstruct the tree and "
                     "join it to shipped track codes.",
        note="**The only stage whose input does not exist anywhere in the "
             "corpus.** Everything below it is recoverable; this one is gone."),

    Stage(
        "export-logical", "Export the logical track data",
        "The runtime needs lanes, nodes, triggers and checkpoints in a form it "
        "can `memcpy` into fixed pools. The exporter walks the authored scene, "
        "emits typed fixed-stride records, and replaces every name with an "
        "index.",
        inputs=["scene"], outputs=[".sgd", ".sid", "spline"],
        where=Where.BUILD, confidence=Confidence.MECHANICAL,
        era=["Burnout 1"],
        pipeline='world', formats=['.sgd', '.sid', '.bgd'],
        claims=[
            claim("`.sgd`'s header declares 12 record sizes that are constant "
                  "on all 143 files and equal the loader's hardcoded strides",
                  support="codecs/sgd.py, LoadGameData at 0x0019AA70"),
            claim("`.sid`'s `Node` count equals `.sgd`'s record count slot 1 on "
                  "**159 of 159** paired files", support="sid_vs_sgd.py"),
            claim("`.sid` holds **fewer** names than `.sgd` holds records on "
                  "159 of 159 and never more -- the exporter emitted records "
                  "nobody named", support="sid_vs_sgd.py"),
            claim("`.sid`'s 32-byte slots are written with `strcpy` and not "
                  "cleared: **55 of 55** two-token slots carry the tail of a "
                  "previous, longer name at the same character offset",
                  support="overwrite-residue test on EU21.SID"),
        ],
        falsifications=[
            _fal("Could `.sgd` have been authored directly, with `.sid` written "
                 "by hand beside it?",
                 "No. The two agree on a record count to the unit across 159 "
                 "files while holding completely different data, `.sgd` "
                 "contains no names at all, and `.sid`'s slots show mechanical "
                 "overwrite residue rather than editing. One program wrote "
                 "both.")],
        unknowns=["Which `.sgd` record types correspond to the unnamed "
                  "remainder; only count slot 1 is joined."],
        sdk_feasible="**Partly, and this is the highest-value target.** Joining "
                     "`.sid` slot order to `.sgd`'s block at count slot 1 would "
                     "give the SDK an authored name for every node in Burnout 1 "
                     "-- semantic editing and dependency reconstruction both "
                     "start there.",
        note="The stage `.sid` proves. Everything known about the world "
             "compiler's *behaviour* -- indices replacing names, fixed strides, "
             "generated records -- is read off this one transformation."),

    Stage(
        "build-collision-bsp", "Build the collision BSP",
        "Testing a car against every polygon in a city is impossible at 60 Hz, "
        "so the polygons are sorted offline into a binary space partition whose "
        "traversal is logarithmic. Choosing the dividing planes is an expensive "
        "search that only has to happen once.",
        inputs=["scene"], outputs=[".hit", "bsp"],
        where=Where.BUILD, confidence=Confidence.MECHANICAL,
        tool="RenderWare `rwsdk/plugin/collis/ctbuild.c`",
        era=["Burnout 1"],
        pipeline='world', formats=['.hit'],
        claims=[
            claim("RenderWare 3.1 -- Burnout 1's exact middleware, full source "
                  "in the corpus -- splits its collision plugin into "
                  "`ctworld.c` / `rpcollis.c` / `ctbsp.c` (traverse, read) and "
                  "`ctbuild.c` (build)",
                  support="rwsdk-v3.1-ps2-main/rwsdk/plugin/collis/"),
            claim("`ctbuild.c` exports `_rpCollBSPTreeBuild`, "
                  "`BuildTreeGenerate`, `FindDividingPlane`, `DivisionScore`, "
                  "`SortPolygons`, `AverageTreeDepth` and `GetClipStatistics` "
                  "-- a heuristic offline tree builder",
                  support="function census of ctbuild.c"),
            claim("`SLES_504.MAP` links `librpcollis.a ctworld.o`, "
                  "`rpcollis.o` and `ctbsp.o`, and **contains no `ctbuild` "
                  "object and no `_rpCollBSPTreeBuild` symbol**",
                  support="link-map search, 1.39 MB"),
            claim("The Burnout 1 executable names `.hit`, `_col.bsp` and "
                  "`.bsp` in one suffix table, and **no `.bsp` file exists in "
                  "any of the 80 build directories**",
                  support="corpus sweep + string table at 0x21f0xx"),
        ],
        falsifications=[
            _fal("Could the BSP have been built on the console at load time?",
                 "No. The builder is not in the image -- the linker omitted the "
                 "only object that contains it. A console cannot run code that "
                 "was not linked."),
            _fal("Could Criterion have written their own runtime builder "
                 "instead of using RenderWare's?",
                 "Not ruled out by the link map alone, but nothing resembling a "
                 "plane-selection search appears in the map's own symbol names, "
                 "and `ctbsp.o` -- the *reader* -- is linked, which is what a "
                 "consumer of precomputed data needs.", True)],
        unknowns=["Whether `.hit` embeds the BSP or references a `.bsp` that "
                  "was stripped at packaging."],
        sdk_feasible="Yes, in principle: the algorithm is first-party source in "
                     "the corpus. It would unlock regenerating collision after "
                     "geometry edits, which is a prerequisite for authoring.",
        note="**The cleanest proof of an offline stage in the whole corpus.** "
             "It needs no interpretation: an object file is present or it is "
             "not."),

    Stage(
        "compute-visibility", "Compute the potentially visible set",
        "Drawing a city block hidden behind a building is the cheapest frame "
        "time to save, and deciding what is hidden from where requires global "
        "knowledge of the world. On 2001 hardware that is an offline "
        "computation by definition.",
        inputs=["scene", "spline"], outputs=["pvs"],
        where=Where.BUILD, confidence=Confidence.STRONG,
        tool="possibly RenderWare `rwsdk/tool/splpvs` (`RtSplinePVS`)",
        era=["Burnout 1"],
        pipeline='world', formats=[],
        claims=[
            claim("`PVS.txt` and `SAC.txt` are named by the Burnout 1 PS2 "
                  "executable inside the `CRenderWorld` suffix table, and "
                  "**neither exists anywhere in the corpus**",
                  support="negative-space scan vs 4,781 filenames"),
            claim("The runtime consumer is Criterion's own: `CTrafficManager.cpp` "
                  "declares `_bGlobalHullPVS` (256 B), `_bGlobalRegionPVS` "
                  "(1,024 B) and their `Old` counterparts -- visibility "
                  "**bitsets**", support="SLES_504.MAP"),
            claim("RenderWare 3.1 ships `rwsdk/tool/splpvs`, whose header "
                  "states its purpose as *'To generate pvs data for a world "
                  "from a spline'* -- and a Burnout track **is** a spline",
                  grade=Grade.EXTERNAL,
                  support="rtsplpvs.h, first-party middleware source"),
            claim("Neither `rpspline` nor any `RtSplinePVS` symbol is linked "
                  "into the shipped image", support="link-map search"),
        ],
        falsifications=[
            _fal("Could the PVS be computed on the console at load time?",
                 "Effectively no. A region-visibility bitset requires "
                 "all-pairs visibility over the whole world; the runtime holds "
                 "1 KB of *result* and nothing that could produce it."),
            _fal("Is `PVS.txt` perhaps an unused leftover string?",
                 "Weaker than the others: it sits in a live suffix table beside "
                 "`.psw`, `.dic` and `.srs`, which are all real. But no call "
                 "site has been traced, so this is `STRONG`, not `MECHANICAL`.",
                 True)],
        unknowns=["What `SAC` stands for -- recorded unexpanded rather than "
                  "guessed.",
                  "Whether Criterion used RenderWare's tool or their own."],
        sdk_feasible="Not usefully. The SDK has no shipped PVS to validate "
                     "against, so a regenerated one could not be checked.",
        note="The runtime consumer being the **traffic** manager rather than "
             "the renderer is worth keeping: this PVS decides which traffic to "
             "simulate, not only what to draw."),

    Stage(
        "optimise-geometry", "Optimise geometry for the render pipeline",
        "A mesh authored for a human is not a mesh a GPU wants. Materials get "
        "merged so that one dispatch draws more triangles, vertices get "
        "reordered for the cache, and strips get built.",
        inputs=["scene"], outputs=["optimised-geometry"],
        where=Where.BUILD, confidence=Confidence.STRONG,
        tool="RenderWare `rwsdk/tool/world` (`RtWorld`), `optimise.c`",
        era=["Burnout 1", "Burnout 2"],
        pipeline='world', formats=['.p1w', '.p2w', '.psw', '.pss', '.xbw', '.sr2', '.dat'],
        claims=[
            claim("RenderWare 3.1 ships `rwsdk/tool/world/optimise.c`, whose "
                  "banner reads *'Optimization of clumps and geometries for "
                  "rendering. Maximize the mesh dispatch size by combining "
                  "materials'*, Copyright 1998 Criterion Software Ltd",
                  grade=Grade.EXTERNAL, support="first-party source"),
            claim("**No `rtworld` or `RtWorld` symbol is linked into the "
                  "shipped Burnout 1 image**", support="link-map search"),
            claim("PS2 world geometry is a **recorded DMA chain**, Xbox a "
                  "vertex plus u16 index buffer, GameCube a GX display list -- "
                  "three serialisations of one authored mesh",
                  support="model/{ps2mesh,xboxmesh,gcmesh}.py"),
            claim("Index topology is triangle strips with degenerate "
                  "stitching: 8 of 9 index counts are not divisible by 3, and "
                  "edges shared by exactly two faces run 57.2% strip against "
                  "2.0% list", support="TRIANGLE_ASSEMBLY.md"),
        ],
        falsifications=[
            _fal("Could stripping and material merging have happened at load "
                 "time?",
                 "No. A PS2 `.psw` is a *pre-recorded DMA chain* -- the packets "
                 "the hardware executes are in the file. Building those on the "
                 "console would mean doing the work twice.")],
        unknowns=["Whether Criterion used `RtWorld` or their own exporter; the "
                  "output format is theirs, not RenderWare's."],
        sdk_feasible="Partly, and the boundary moved on 2026-08-04. The SDK "
                     "decodes all three platforms' geometry and now **does** "
                     "re-emit PS2 DMA chains: `bin.ps2dma.rebuild` reproduces "
                     "85,907 of 85,907 blocks byte-for-byte and "
                     "`model.dmaencode` writes vertex payloads back (Tier 0). "
                     "What it cannot do is change topology -- that needs "
                     "stripification and unit relayout (Tier 1). The former "
                     "'zero encoders' reading was true of authoring and is "
                     "now false of PS2 geometry, rasters and collision.",
        note="The *output* formats are Criterion's own, so `RtWorld` is at most "
             "an ingredient. What is established is that the optimisation "
             "happened offline, not which program did it."),

    Stage(
        "partition-streaming", "Cut the world into streaming segments",
        "A Burnout track does not fit in 32 MB. Somebody has to decide where to "
        "cut it, and the cuts have to line up with the order a car drives "
        "through them.",
        inputs=["optimised-geometry", "spline"],
        outputs=["segments", ".sri", ".si2"],
        where=Where.BUILD, confidence=Confidence.STRONG,
        era=["Burnout 1", "Burnout 2"],
        pipeline='world', formats=['.sri', '.si2', '.gcb', '.iop'],
        claims=[
            claim("Track assets are numbered per segment -- `EU21`..`EU29`, "
                  "`EU31`..`EU39` -- with one `.sgd` and one `.sid` per segment "
                  "and a single `.psw`/`.pss` per track",
                  support="corpus directory listing"),
            claim("The stream index is a separate small file: `.sri` on Xbox, "
                  "`.si2` on GameCube, same magic byte-reversed",
                  support="profile.py over 14 + 25 files"),
            claim("The executable's `CRenderWorld` errors include "
                  "`Out of date stream` and `No stream`, so the runtime "
                  "validates a stream it did not build",
                  support="SLES_504.45 at 0x21eed0"),
            claim("Burnout 2's loader composes segment paths from the template "
                  "`%s%s%1x_%02x.bgd`", support="junction-geometry-is-layer-five"),
        ],
        falsifications=[
            _fal("Could the segmentation be an artefact of how files were "
                 "*named* rather than a real pipeline stage?",
                 "No. The segments have independent record counts, independent "
                 "sizes and their own stream index; and the runtime carries an "
                 "'out of date stream' check, which only makes sense against a "
                 "separately-built artefact.")],
        unknowns=["Whether segment boundaries were authored or computed."],
        sdk_feasible="Not yet. Re-partitioning would require regenerating every "
                     "downstream artefact, which needs the encoders the SDK "
                     "does not have.",
        note=""),

    Stage(
        "convert-audio", "Convert and bank the audio",
        "One recording has to become whatever each console's audio hardware "
        "plays for free. The conversion is lossy and irreversible, so its "
        "parameters have to be recorded somewhere a person can edit.",
        inputs=["source samples"], outputs=["converted-audio"],
        where=Where.BUILD, confidence=Confidence.MECHANICAL,
        tool="named `VAG2BANK` by its own shipped recipe",
        era=["Burnout 1", "Burnout 2"],
        pipeline='audio', formats=['.vag', '.raw', '.ulw', '.wav', '.rws', '.awd', '.hwd', '.lwd', '.hwm', '.swm', '.hdt', '.ivs', '.mus', '.at3', '.wma'],
        claims=[
            claim("**The recipe shipped.** Every Burnout 1 Xbox SFX directory "
                  "carries a `VAG2BANK.CSV` whose header is "
                  "`#name,note,freq.,samples,volume,vol.ch.` and whose rows "
                  "read `2psr01,60,22050,0,1,1,0.1,100` with `#,tarmac` "
                  "comments", support="Assets/AUDIO/SFX/2PN/VAG2BANK.CSV"),
            claim("The file name states the transformation: PS2 `.vag` **to** a "
                  "bank", support="same"),
            claim("`.raw` is therefore 22,050 Hz, and the same rate is the "
                  "trailing float in every PSP `.hwm`/`.swm` record "
                  "(3,075 of 3,075)", support="VAG2BANK.CSV + hwm verification"),
            claim("The same source exists as Sony ADPCM on PS2, headerless PCM "
                  "on Xbox and 8-bit mu-law on GameCube",
                  support="format registry"),
        ],
        falsifications=[
            _fal("Could `VAG2BANK.CSV` be runtime data rather than a build "
                 "recipe?",
                 "No. It is a spreadsheet with `#` comment rows and human "
                 "annotations naming road surfaces; no executable references "
                 "it; and its columns describe a conversion, not a playback "
                 "state.")],
        unknowns=["Whether the `note` column (60) is a MIDI note number."],
        sdk_feasible="Yes, and cheaply. Reading the CSV would let the SDK label "
                     "361 otherwise-anonymous `.raw` files with their surface "
                     "and rate.",
        note="**A build stage that shipped its own configuration file.** There "
             "is no interpretation here: the recipe is on the disc."),

    Stage(
        "compile-parameters", "Compile designer parameters",
        "A designer must change a spring constant without a programmer. Where "
        "that change is applied -- in the game, in the image, or in a database "
        "-- is the single most legible architectural decision in the series.",
        inputs=[".cfg", "`Export/ValueDB` tree"],
        outputs=["parameter-tables"],
        where=Where.BUILD, confidence=Confidence.MECHANICAL,
        era=["Burnout 1", "Burnout 2", "Burnout 3"],
        pipeline='params', formats=['.cfg', '.xml', '.bin', '.rle'],
        claims=[
            claim("Text-asset paths named by each executable: Burnout 1 **36**, "
                  "Burnout 2 prototype and retail **0**, Burnout 3 retail "
                  "**22** -- all of the last being `../Export/ValueDB/**.cfg` "
                  "build-machine paths plus `Data/vdb.xml`",
                  support="string scan of four images"),
            claim("Burnout 1's `.cfg` files carry the member names "
                  "`mSprings[n].mConstant`, `mBoundingBoxBottomAdjust` and are "
                  "read by `CGameRulesTool::ParseConfigFile`",
                  support="SLES_504.45"),
            claim("Two more authored parameter files shipped on Burnout 1 Xbox "
                  "retail: `RC_PALET.TXT` (per-car palette indices, with the "
                  "comment *'These numbers go from 1 to 16 (1 is always "
                  "white)'*) and `GLOSS.TXT` (16 RGB triples with a designer's "
                  "colour names, typos included)", support="the files"),
        ],
        falsifications=[
            _fal("Could Burnout 2 have kept an external parameter file that "
                 "simply is not in this corpus?",
                 "No. Its executable names zero text-asset paths on both the "
                 "prototype and retail. A file it cannot name is a file it "
                 "cannot open.")],
        unknowns=["Whether Burnout 2's in-image tables were generated by a tool "
                  "or hand-written; `valDbOut.h` on the Xbox prototype suggests "
                  "generated."],
        sdk_feasible="Yes for Burnout 3 (`vdb.xml` is XML). For Burnout 2 the "
                     "SDK already locates the `$gp` cells and could emit a "
                     "patch, which it does today.",
        note="**The stage that moved.** The format did not change -- `.cfg` is "
             "read by the *game* in Burnout 1 and by the *build system* in "
             "Burnout 3."),

    Stage(
        "convert-platform", "Convert for the target console",
        "Three consoles want the same data in three shapes and two byte "
        "orders. Doing this per platform at build time is the difference "
        "between a port and a rewrite.",
        inputs=["optimised-geometry", "segments"],
        outputs=["platform-assets"],
        where=Where.BUILD, confidence=Confidence.STRONG,
        era=["Burnout 1", "Burnout 2", "Burnout 3"],
        pipeline='package', formats=[],
        claims=[
            claim("`.sri` and `.si2` are the same magic byte-reversed; "
                  "`streamed.dat` opens `0x00000001` on 141 files and "
                  "`0x01000000` on 37, split exactly along PS2/PSP versus "
                  "Xbox 360/GameCube",
                  support="profile.py; FORMAT_COVERAGE_MATRIX"),
            claim("`.pcf` word 0 is a PS2 EE address on PS2 builds and a "
                  "big-endian GameCube MEM1 address on the GameCube build -- "
                  "**the same structure relocated per console at build time**",
                  support="byext.py over 216 files"),
            claim("A car names its skin identically on all three platforms "
                  "while the rasters differ in size and depth",
                  support="texture-identity-portable"),
        ],
        falsifications=[
            _fal("Could byte order be a format difference rather than a "
                 "conversion stage?",
                 "No -- established independently five times now (RWA wave "
                 "banks, the Value Database container, `.bgd`, `streamed.dat`, "
                 "and `.sri`/`.si2`). It is always platform-specific.")],
        unknowns=["Whether conversion ran from a common intermediate or from "
                  "the authored scene per platform."],
        sdk_feasible="**This is the SDK's stated purpose.** It decodes car "
                     "geometry on all three platforms already; what is missing "
                     "is encoders.",
        note=""),


    # -- the pipelines the first reconstruction missed entirely ------------
    # The 2026-08-01 completeness check found the model covered the *world*
    # pipeline and 5 of 65 runtime formats. Criterion's build system is wider
    # than its world compiler, and these are the branches that were absent.

    Stage(
        "export-vehicle", "Export and relocate vehicle geometry",
        "A car needs several levels of detail, has to be in memory before the "
        "race starts, and is the one asset that deforms. The exporter emits a "
        "blob per detail level with its pointers already fixed up for the "
        "console it will be loaded on.",
        inputs=["scene"], outputs=["vehicle-blobs"],
        pipeline="vehicle",
        formats=[".pcf", ".pc1", ".pc2", ".ac2", ".ac3", ".ac4",
                 ".rcx", ".rcf", ".bgv", ".btv", ".dff", ".tra", ".tag"],
        where=Where.BUILD, confidence=Confidence.MECHANICAL,
        era=["Burnout 1", "Burnout 2", "Burnout 3"],
        claims=[
            claim("`.pcf` word 0 is a **runtime pointer**: PS2 builds hold EE "
                  "addresses (`0x01C60090`), the GameCube build holds "
                  "big-endian MEM1 (`0x810200B0`). The same structure, "
                  "relocated per console at build time.",
                  support="byext.py over all 216 Burnout 1 car files"),
            claim("The relocation base is **constant across every car** on a "
                  "platform (27 of 27 PS2 `.pc1`), so the loader places all "
                  "cars at one address -- a single car slot",
                  support="same"),
            claim("`.rcx` is a relocated `RaceCarStreamStructure`, and the "
                  "header vertex count is the oracle for its geometry",
                  support="rcx-car-geometry"),
            claim("The Xbox car is a **different model**, not the PS2 model "
                  "re-encoded: `coupecs` is 5,441 vertices on PS2 and 7,974 on "
                  "Xbox, and PS2/Xbox UV occupancy never agrees while PS2/GC "
                  "agrees at 1.000 on 22 of 22 cars",
                  support="coverage-is-not-layout"),
        ],
        falsifications=[
            _fal("Could the pointers be written by the game on load rather "
                 "than by a tool?",
                 "No. They differ **by console** in the shipped file -- a PS2 "
                 "disc carries EE addresses and a GameCube disc carries MEM1 "
                 "addresses for the same car. A runtime fixup would leave the "
                 "file identical on both.")],
        unknowns=["Whether the LOD chain was authored or decimated by a tool.",
                  "Why Xbox got a different mesh: re-authored, or a different "
                  "source scene."],
        sdk_feasible="Decoding yes on all three platforms (359,152 / 361,058 / "
                     "321,810 triangles). Re-emitting requires the same "
                     "encoders the world pipeline needs.",
        note="**The largest branch the first reconstruction missed** -- 19 "
             "runtime formats, none of them covered."),


    Stage(
        "author-sound-model", "Author the engine sound model",
        "An engine note is not a recording, it is a set of layers crossfaded "
        "against RPM. Somebody has to draw that curve and name its layers, and "
        "the form they work in is not the form the game loads.",
        inputs=["(a person)"], outputs=[".bsm", ".esm"],
        pipeline="vehicle", formats=[".bsm", ".esm"],
        where=Where.WORKSTATION, confidence=Confidence.STRONG,
        era=["Burnout 1", "Burnout 2"],
        claims=[
            claim("`.bsm` layer names are self-describing and human: `fund`, "
                  "`char`, `exh1`..`exh3`; the numeric ones (`scg2039`, "
                  "`msc1627`) are **RPM points**", support="bsm-sound-model"),
            claim("`.esm` is a **text** file whose own banner reads "
                  "`;***` and which the catalogue records as 'Src Engine Model "
                  "Definition'", support="format registry"),
            claim("`.cfg` and `.esm` share 36 filename stems -- one car "
                  "config beside one engine model", support="stem sweep"),
            claim("`A` models carry 3 layers and `E` models 8 (7 on `ROADCS`, "
                  "6 on `ROAD`) -- per-vehicle variation a generator would not "
                  "produce", support="bsm-sound-model"),
        ],
        falsifications=[
            _fal("Could `.bsm` have been generated from the samples rather "
                 "than authored?",
                 "No. The layer counts vary per vehicle in ways the sample set "
                 "does not, and the layer names are English words a person "
                 "chose. A generator naming a layer `char` for character is "
                 "not a generator.")],
        unknowns=["Which tool produced `.bsm`; `.esm` is plain text and could "
                  "have been typed."],
        sdk_feasible="Yes. `codecs/bsm.py` reads it, the file is "
                     "self-delimiting on 88 of 88, and the layer records are "
                     "name + stride.",
        note="Added 2026-08-01 because the completeness check reported "
             "`bake-sound-model` consuming `.bsm` and `.esm` with **nothing "
             "producing them** -- a dangling input is a missing stage."),

    Stage(
        "bake-sound-model", "Bake the engine sound model into the car",
        "An engine note is layers crossfaded by RPM. Authoring it needs a "
        "separate editable file; loading it needs it beside the car it belongs "
        "to. The build resolves that by copying one into the other.",
        inputs=[".bsm", ".esm"], outputs=["vehicle-blobs"],
        pipeline="vehicle", formats=[".hsm", ".lsm"],
        where=Where.BUILD, confidence=Confidence.MECHANICAL,
        era=["Burnout 1", "Burnout 2", "Burnout 3"],
        claims=[
            claim("`.bsm` is byte-identical to the copy baked into `.rcx` at "
                  "offset 3292 minus a 4-byte version word, in **14 of 16** "
                  "comparisons across four cars, two slots and two builds",
                  support="bsm-sound-model"),
            claim("88 `.bsm` files exist on the Jul 27 and Aug 5 2002 "
                  "prototypes and **retail ships none** -- the authoring form "
                  "stopped shipping once the bake was reliable",
                  support="corpus sweep"),
        ],
        falsifications=[
            _fal("Could `.rcx` be the original and `.bsm` an extract?",
                 "The version word is the tell: the standalone file carries "
                 "one and the baked copy does not. A tool strips a header when "
                 "embedding; it does not invent one when extracting. And the "
                 "standalone form disappears from later builds, which is the "
                 "wrong direction for an extract.")],
        unknowns=["What the third `mapBSMTrees` slot is for; it is null on all "
                  "26 cars checked."],
        sdk_feasible="Yes -- `codecs/bsm.py` reads both forms and the offset is "
                     "fixture-tested. Re-baking is a byte copy.",
        note="**The clearest authoring-to-runtime bake in the corpus**, and the "
             "reason a file type that stops shipping must not be read as cut."),

    Stage(
        "convert-textures", "Convert textures per platform",
        "The same painted skin has to become whatever each console's texture "
        "unit samples for free. Palette depth, swizzling and mip generation "
        "are all console-specific and all irreversible.",
        inputs=["source art"], outputs=["textures"],
        pipeline="texture", formats=[".dic", ".txd", ".tpl"],
        where=Where.BUILD, confidence=Confidence.STRONG,
        tool="RenderWare `rwsdk/tool/{ras,mipmapk}`",
        era=["Burnout 1", "Burnout 2", "Burnout 3"],
        claims=[
            claim("One skin, three rasters: **PS2 512x256 @8bpp, Xbox "
                  "512x512 @32bpp, GameCube 512x256 @4bpp**, on 44 of 44 "
                  "files each, while the *name* is identical across platforms",
                  support="texture-identity-portable"),
            claim("GameCube raster descriptors are in the `.pss` with **null** "
                  "pixel and palette pointers -- 202 of 202 measured zero in "
                  "`aptl.pss`, so the payload is positional, not pointed-to. "
                  "Summing `w*h*bpp/8` plus palettes accounts for 71% of the "
                  "file, and `spans()` interprets 1.1% of it, so the pixels "
                  "are almost certainly present and unmapped. **Not `.tpl`:** "
                  "Burnout 2 GameCube ships exactly two `.tpl` files, "
                  "`banner.tpl` and `icon.tpl`, which are the Nintendo "
                  "save-file banner and icon every GameCube disc carries",
                  support="UNREAD_KNOWLEDGE_REGISTER.md R1/C1"),
            claim("RenderWare 3.1 ships `rwsdk/tool/mipmapk` and "
                  "`rwsdk/tool/ras`; the runtime consumes mip levels it does "
                  "not compute", grade=Grade.EXTERNAL,
                  support="rwsdk-v3.1-ps2-main/rwsdk/tool/"),
            claim("The PS2 encoder exists as first-party source and is unread: "
                  "`RW310/rwsdk/driver/sky2/` registers `_rwSkyRasterSetImage`, "
                  "`_rwSkyRGBToPixel`, `SkyNativeTextureWrite`",
                  grade=Grade.EXTERNAL, support="transformation-readiness"),
        ],
        falsifications=[
            _fal("Could one raster have been shipped and converted on load?",
                 "No. Three different depths and two different dimensions ship "
                 "for one named skin. Converting 32bpp to 4bpp at load would "
                 "cost time and memory the console does not have, and the "
                 "512x512 Xbox raster is not derivable from the 512x256 PS2 "
                 "one at all.")],
        unknowns=["Whether the three rasters came from one source at higher "
                  "resolution or were painted separately."],
        sdk_feasible="**Asymmetric and it reframes every migration.** PS2 "
                     "5,786/5,786 decode, Xbox 200/200, GameCube "
                     "**8,207/8,207** -- corrected 2026-08-04, this read "
                     "0/8,207 for weeks after the GameCube native raster "
                     "extension was solved (`gamecube-pixels-are-not-tpl`) and "
                     "understated a whole stage. Encoding: **PS2 only** "
                     "(swizzle4/8 + CLUT, byte-exact); no GX encoder exists.",
        note=""),

    Stage(
        "author-replay-cameras", "Author the replay camera sets",
        "A replay re-runs the simulation with the camera freed, so somebody "
        "has to decide where those cameras look from -- per track and per game "
        "mode.",
        inputs=["(a person)"], outputs=["camera-sets"],
        pipeline="replay", formats=[".bcd"],
        where=Where.WORKSTATION, confidence=Confidence.STRONG,
        era=["Burnout 2"],
        claims=[
            claim("The only code composing a `.bcd` path in either the retail "
                  "PS2 image or the Aug 5 prototype is "
                  "`CReplayCameraData::Setup(EGameMode)`",
                  support="bcd-is-replay-camera-data"),
            claim("788 of 788 files parse with zero validator errors; 393 "
                  "locate their array and **all 311,973 records are unit "
                  "length** -- these are orientations",
                  support="codecs/bcd.py"),
            claim("**No PS2 prototype has a single non-empty `_2` layer** -- "
                  "all 80-byte placeholders on Jul 27, Aug 5 and the Aug 6 "
                  "demo. Junction cameras were authored in the last month "
                  "before release", support="cross-build audit"),
        ],
        falsifications=[
            _fal("Could camera sets have been generated from the track "
                 "spline?",
                 "The placeholder evidence argues against it: a generator "
                 "would have produced all 17 layers at once, and instead the "
                 "prototypes carry empty placeholders that fill in over the "
                 "final month. That is the signature of people working through "
                 "a list.")],
        unknowns=["The third float in each 32-byte record.",
                  "What `MNTL_0`/`MNTL_1` are; they fit no offset on any "
                  "platform."],
        sdk_feasible="Read yes, byte-exact. **Authoring is realistic here** -- "
                     "the records are quaternion + position and the SDK "
                     "already validates unit length.",
        note="The one runtime format in the corpus that is plausibly editable "
             "today without a new encoder."),

    Stage(
        "build-frontend", "Build the front-end package",
        "Menus load before anything else and have their own textures, fonts "
        "and layout. Packing them into one file is what makes the boot "
        "sequence a single read.",
        inputs=["source art", "textures"], outputs=["frontend-package"],
        pipeline="frontend", formats=[".ps2", ".gcn", ".grd", ".fnt", ".mfn",
                                      ".pfr"],
        where=Where.BUILD, confidence=Confidence.PROBABLE,
        era=["Burnout 1", "Burnout 2", "Burnout 3"],
        claims=[
            claim("`FRONTEND.PS2` and `frontend.gcn` share word 0 = 6 -- **the "
                  "extension is the platform and the format is shared**",
                  support="profile.py"),
            claim("`.fnt` carries a constant word 0 of `0x915` on 29 of 29 "
                  "files, so the font is a generated container rather than an "
                  "authored one", support="profile.py"),
            claim("Burnout Revenge ships `05_BODY.TTF` **beside** its compiled "
                  "`05_BODY.PFR` -- an authoring form next to its runtime form",
                  support="corpus sweep"),
        ],
        falsifications=[
            _fal("Is this a distinct stage, or just `pack-archives` applied to "
                 "menu art?",
                 "Weakly distinct. The package has its own format and its own "
                 "per-platform extension, and it is produced before the disc "
                 "image. But no tool, no intermediate and no recipe survives, "
                 "which is why this is PROBABLE and not STRONG.", True)],
        unknowns=["Everything about the package's internal layout.",
                  "Whether `.grd` is part of it or a sibling."],
        sdk_feasible="No. The package format is undecoded.",
        note="**The weakest stage in the model, and it is labelled so.** It is "
             "included because six runtime formats otherwise have no producer "
             "at all, and an unexplained hole is worse than a hedged stage."),

    Stage(
        "encode-video", "Encode the full-motion video",
        "The attract sequence and credits are pre-rendered, and each console "
        "decodes a different codec in hardware. Nothing about this is "
        "Criterion's own technology.",
        inputs=["source footage"], outputs=["video"],
        pipeline="media", formats=[".m2v", ".xmv", ".pmf", ".mvi"],
        where=Where.BUILD, confidence=Confidence.STRONG,
        era=["Burnout 1", "Burnout 2", "Burnout 3"],
        claims=[
            # **Corrected 2026-08-20; the superseded text is kept below,
            # because both of its errors are ones somebody will make again.**
            # It read: *"Four platform codecs for one role: `.m2v` MPEG-2
            # (PS2, 310 files, 4.5 GB), `.xmv` (Xbox, 254), `.pmf` (PSP, 319),
            # `.mvi` RIFF (DS, 12)"* and *"All four are vendor formats with
            # published encoders; none is Criterion's"*.
            #
            # Three faults. The **counts had no layer** and no denominator
            # anybody could reproduce — re-measured over the corpus with
            # `core.corpus.RESERVED_DIRS` excluded, the *named* population is
            # 2,411 / 1,171 / 713 / 12. **`.mvi` is not "RIFF"**: RIFF is the
            # transport and 4XM is the format, and naming the container as
            # though it were the content is the error `core.identify`'s
            # precedence rule was written to stop. And **4XM has no published
            # encoder anywhere** — not FFmpeg, not 4X Technologies, not
            # anyone — so "all four" was false for one of the four, in the
            # direction that makes a closed problem look open.
            claim("Four platform codecs for one role, by *named* population: "
                  "`.m2v` MPEG-2 (PS2, 2,411 files, 26.5 GB), `.xmv` (Xbox, "
                  "1,171), `.pmf` PSMF (PSP, 713), `.mvi` 4X Technologies "
                  "4XM (DS, 12). Each codec's `video_population()` owns the "
                  "other three layers", support="corpus sweep 2026-08-20"),
            claim("All four are vendor formats and none is Criterion's. "
                  "**Three of the four have public encoders; 4XM has none "
                  "anywhere**, which is why it is the only closed codec in "
                  "the video matrix", grade=Grade.EXTERNAL,
                  support="format registry; VIDEO_WORKSTREAM_FINAL_HANDOFF "
                          "sec.1.6"),
        ],
        falsifications=[
            _fal("Does this belong in a reconstruction of Criterion's build "
                 "system at all?",
                 "Yes, narrowly: the stage is real and it consumed a source "
                 "nobody has. But it teaches nothing about the engine, which "
                 "is why it carries no tool and no unknowns worth chasing.",
                 True)],
        unknowns=[],
        sdk_feasible="Out of scope. Decoding MPEG-2 would not make the SDK "
                     "better at Burnout.",
        note="Included for completeness of the graph, not for its own sake."),

    Stage(
        "pack-archives", "Pack and master",
        "Thousands of small files defeat a 2001 optical drive, and a console "
        "manufacturer requires a specific disc layout.",
        inputs=["*"],
        outputs=["disc"],
        where=Where.BUILD, confidence=Confidence.STRONG,
        era=["Burnout 1", "Burnout 2", "Burnout 3"],
        pipeline='package', formats=['.img', '.iso', '.ccz'],
        claims=[
            claim("`.img` is a PS2 IOPRP ROMDIR archive; `B3MSDEMO.CCZ` is a "
                  "43 KB `CD/DVD-R` mastering script left on a demo disc",
                  support="format registry"),
            claim("zlib's `inflate` is linked into the Burnout 1 image and "
                  "**`deflate` is not** -- compression happened on the build "
                  "machine, decompression on the console",
                  support="toolkit_split.py over rwsdk-v3.1 zlib113"),
            claim("The packaging step had no exclusion rule for build "
                  "artefacts: `COPY OF EU4RPC.SGD`, `EUM1WORKING.SGD`, "
                  "`TESTL.RAW`, `valDbOut.h` and 159 `.sid` all shipped",
                  support="Xbox retail file listing"),
        ],
        falsifications=[
            _fal("Could the compression asymmetry be an accident of linking?",
                 "It is exactly what a build/runtime split predicts, and the "
                 "same asymmetry appears in the collision plugin independently "
                 "(`ctbsp.o` linked, `ctbuild.o` not).")],
        unknowns=["What produced the ISO layout; `.ccz` names the tool's "
                  "output format but not the tool."],
        sdk_feasible="Reading yes -- `codecs/iso9660.py` exists. **Writing an "
                     "ISO is the blocker on every migration**, which the "
                     "pipeline model reports as `degraded`.",
        note="The absence of an exclusion rule is why this whole "
             "reconstruction is possible."),
]

_BY_ID = collections.OrderedDict((s.id, s) for s in _STAGES)


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def stages():
    return list(_STAGES)


def get(sid):
    return _BY_ID.get(sid)


def by_confidence(level=None):
    if level is None:
        out = collections.OrderedDict()
        for c in reversed(Confidence.ORDER):
            rows = [s for s in _STAGES if s.confidence == c]
            if rows:
                out[c] = rows
        return out
    return [s for s in _STAGES if s.confidence == level]


def untested():
    """Stages nobody has tried to remove. Should be empty."""
    return [s for s in _STAGES if not s.tested]


def offline():
    """Stages that provably did not run on the console."""
    return [s for s in _STAGES if s.where in (Where.BUILD, Where.WORKSTATION)]


def produces(output):
    return [s for s in _STAGES if any(output in o for o in s.outputs)]


def consumes(inp):
    return [s for s in _STAGES if any(inp in i for i in s.inputs)]


def chain():
    """[(stage, [downstream stage ids])] — who feeds whom, derived from I/O.

    Never typed. A stage's successors are the stages that consume one of its
    outputs, so the graph cannot disagree with the stage records.
    """
    out = []
    for s in _STAGES:
        nxt = []
        for other in _STAGES:
            if other is s:
                continue
            # A stage may declare `*` to mean "everything nothing else takes".
            # Packing does. Without this the graph reported every producer as
            # terminal, which is how `export-vehicle` came to score highly in
            # the encoder roadmap with zero downstream stages.
            if CONSUMES_EVERYTHING in other.inputs:
                nxt.append(other.id)
                continue
            for o in s.outputs:
                if any(o in i or i in o for i in other.inputs):
                    nxt.append(other.id)
                    break
        out.append((s, sorted(set(nxt))))
    return out


def lost_information():
    """What each stage destroyed, gathered from the stage records.

    The question the whole module exists to make answerable: *what authoring
    information once existed before this asset was compiled?*
    """
    return [
        ("names", "`.sgd` holds no names at all; `.sid` holds 1,228,490. "
                  "Burnout 2's `.bgd` has neither.", "export-logical"),
        ("authored-vs-generated", "`.sid` names fewer objects than `.sgd` has "
                                  "records, on 159 of 159 files. The difference "
                                  "is what the tool invented.", "export-logical"),
        ("source geometry", "Ten `.lwo` paths survive; no `.lwo` does.",
         "author-scene"),
        ("designer intent", "`GLOSS.TXT` colour names and `RC_PALET.TXT` "
                            "comments shipped by accident on one platform only.",
         "compile-parameters"),
        ("units and comments", "Burnout 1's `.cfg` carried member names and "
                               "comments; Burnout 2 compiled them into "
                               "anonymous `$gp` cells.", "compile-parameters"),
        ("mesh topology", "Strips with degenerate stitching cannot be inverted "
                          "to the authored mesh without ambiguity.",
         "optimise-geometry"),
        ("sample fidelity", "ADPCM, mu-law and PCM conversions are lossy and "
                            "one-way.", "convert-audio"),
        ("polygon order", "The BSP build sorts polygons; the original order is "
                          "not recoverable.", "build-collision-bsp"),
    ]


def summary():
    return {
        "stages": len(_STAGES),
        "confidence": dict(collections.Counter(s.confidence for s in _STAGES)),
        "where": dict(collections.Counter(s.where for s in _STAGES)),
        "offline": len(offline()),
        "untested": len(untested()),
        "falsifications": sum(len(s.falsifications) for s in _STAGES),
        "tools_named": sum(1 for s in _STAGES if s.tool),
        "unknowns": sum(len(s.unknowns) for s in _STAGES),
    }
