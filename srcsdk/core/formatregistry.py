"""
srcsdk.core.formatregistry — every format the corpus is known to contain, and
for each one that is not understood, **why**.

This is not a second copy of `core.formats`. That module answers *what is this
file?* and stops; a reader who wants to know whether anybody has ever opened a
`.sid`, what was tried, what it turned out to be related to and what would move
it forward has nowhere to look. This module is that record, and it is keyed the
same way so the two never disagree about a name.

Why it exists
-------------
The 2026-08-01 sweep walked all 21,013 corpus files without consulting any
document, and found **113 extensions — 4,072 files, 19.4% of the corpus --**
that `core.formats` had never heard of. Some were genuinely foreign. Most were
not: `.pcf`/`.pc1`/`.pc2`/`.ac2`/`.ac3`/`.ac4` are 216 files of Burnout 1 car
data, `.sid` is 159 files naming Criterion's own authoring tree, `.hit`/`.xbw`/
`.sri`/`.sth`/`.crs`/`.eds` are the whole Burnout 1 Xbox track pipeline.

None of that was hidden. `FORMAT_COVERAGE_MATRIX.md` described 66 of these
extensions as *"180 files in total — 2.2% of the corpus … explicitly not a
priority"*. That judgment was defensible when it was made and it was measured
against a corpus of 8,362 files. The corpus is now 21,013, nobody re-ran the
measurement, and a stale denominator turned a reasonable deprioritisation into a
blind spot that grew for two months. **A judgment recorded without the
measurement that justified it cannot expire.** Every `BELIEVED_IRRELEVANT`
blocker in this registry therefore carries the count it was judged against.

What an entry owes the reader
-----------------------------
A format is entered here whether or not anything is known about it. The
minimum is: it exists, this many files, in these titles, and here is the typed
reason nobody has got further. Entries carry `Claim`s separated by `Grade`, so a
measurement and a guess never share a typeface; `Hypothesis` records with
`REFUTED` verdicts, so a wrong idea is killed once rather than annually; typed
`Link`s to neighboring formats; and `Experiment`s naming what would move it.

The registry never invents a relationship or a count. Every `MEASURED` claim
here was produced by a program over stated files and is reproducible with
`python -m srcsdk.tools.hunt`.

Stdlib-only.
"""
import collections

from .ignorance import (Blocker, Edge, Grade, Status, Verdict, claim,
                        experiment, hypothesis, link)

#: One format's complete record.
#:
#: `key`      extension including the dot, lowercased — the same key
#:            `core.formats` uses, so a label never has to be duplicated here.
#: `family`   a short grouping used by the family tree; see `FAMILIES`.
#: `titles`   which games ship it, as measured, not as remembered.
#: `first_seen`  when this project first recorded the format's existence.
Format = collections.namedtuple(
    "Format",
    "key label family titles platforms status blocker first_seen "
    "claims hypotheses links experiments note")


#: The groupings the family tree draws from. A family is a *role*, never a
#: layout: `.psw`, `.xbw` and `.sr2` are one family because they are one game's
#: world on three consoles, and they are three layouts.
FAMILIES = {
    "world": "Track world geometry and its stream index",
    "collision": "Collision, hit and surface data",
    "track-logic": "Logical track data -- lanes, nodes, routes, cameras",
    "vehicle": "Car geometry, LODs and per-car parameters",
    "traffic": "Traffic and AI vehicle data",
    "texture": "Rasters, dictionaries and palettes",
    "audio": "Waves, banks, dictionaries and streams",
    "parameters": "Tuning values, rules and configuration",
    "frontend": "Menus, fonts, localisation and save icons",
    "container": "Archives, disc images and package files",
    "executable": "Programs, modules and their debug information",
    "authoring": "Developer-only artefacts that shipped by accident",
    "video": "Full-motion video",
    "foreign": "Somebody else's format, carried by our discs",
    "ds-port": "Nintendo DS Burnout Legends -- a different codebase",
    # **Added 2026-08-27, and its absence was itself a defect.** Every other
    # family names a *role*, which is a claim about what a format is for. A
    # format nobody has opened has no established role, and forcing one on it
    # -- guessing "audio" from a filename, "texture" from a directory — would
    # put an invention into the one store whose contract is that it never
    # invents. This is what honest ignorance looks like here, and a format
    # leaves this family by being read, not by being renamed.
    "unclassified": "Observed on disc; the role is not established",
}


def _f(key, label, family, titles, platforms, status, blocker,
       first_seen="2026-08-01", claims=(), hypotheses=(), links=(),
       experiments=(), note=""):
    if status not in Status.ALL:
        raise ValueError("%s: unknown status %r" % (key, status))
    if blocker not in Blocker.ALL:
        raise ValueError("%s: unknown blocker %r" % (key, blocker))
    if status == Status.KNOWN and blocker not in Blocker.PERSISTENT:
        raise ValueError(
            "%s: a KNOWN format may not carry the live blocker %r -- "
            "understanding it retires the blocker. Only %s survive being "
            "solved." % (key, blocker, sorted(Blocker.PERSISTENT)))
    return Format(key, label, family, tuple(titles), tuple(platforms), status,
                  blocker, first_seen, tuple(claims), tuple(hypotheses),
                  tuple(links), tuple(experiments), note)


# ---------------------------------------------------------------------------
# Burnout 1 — the largest blind spot the sweep found, and the reason this
# module exists. Every entry below was uncatalogued on 2026-08-01.
# ---------------------------------------------------------------------------

_B1 = [
    _f(".sid", "Symbol table for `.sgd` -- the names the runtime discarded",
       "authoring", ["Burnout 1"], ["xbox", "ps2"], Status.KNOWN, Blocker.NONE,
       claims=[
           claim("159 files, 39.5 MB. **157 are on Burnout 1 Xbox retail**; the "
                 "other two are one file each (`EU3RPC.SID`) on the NTSC-U and "
                 "PAL PS2 demos. An earlier entry said 'three Burnout 1 PS2 "
                 "builds' and was wrong on both the platform and the spread.",
                 support="sid_family.py over all 80 build directories"),
           claim("**Layout, measured on all 159**: a 256-byte header holding a "
                 "NUL-padded LightWave source path, then a table of 32-byte "
                 "NUL-terminated name slots, then on 129 files a trailing "
                 "block of float data. 30 files are header plus names to EOF.",
                 support="sid_struct2.py"),
           claim("**1,228,490 names in total.** They are exactly the entity "
                 "classes `gamedata.cpp` declares: `Node N` (1,205,875), "
                 "`TrafficLight N` (3,890), splines (2,778), `Trigger N` "
                 "(1,342), `Warning...` (1,325), `Checkpoint N` (880), "
                 "`AI Checkpoint N` (599), `Hotspot N` (410), `ReplayCamera*` "
                 "(226), `Racing Line` (90), plus 11,075 custom names",
                 support="sid_names recount + SLES_504.MAP"),
           claim("**Exactly 10 distinct LightWave source paths** survive, and "
                 "together they reconstruct Criterion's track art tree: "
                 "`Objects\\Tracks\\{Europe,USA}\\<region>\\` over seven "
                 "regions. `paristrireverse.lwo` sits in `City1`, so **the "
                 "track the game calls EU2 is Paris** -- which no shipped asset "
                 "states", support="source-path census over all 159"),
           claim("**`.sid`'s `Node` count equals `.sgd` header count slot 1 on "
                 "159 of 159 paired files** -- the two are index-parallel",
                 support="sid_vs_sgd.py"),
           claim("**`.sid` holds fewer names than `.sgd` holds records on 159 "
                 "of 159, and never more** -- it names a *subset* of record "
                 "types", support="sid_vs_sgd.py"),
           claim("**No executable in the corpus contains the string `.sid`**, "
                 "and the 1.39 MB `SLES_504.MAP` contains no `sid`, `lwo` or "
                 "`lightwave` symbol",
                 support="extension-token scan; link-map search"),
           claim("**No `.sid` name string appears in any executable.** The "
                 "`ReplayCamera` hits in the PS2 image are DWARF symbols "
                 "(`mpReplayCameras`, `mNumReplayCameras`), not names",
                 support="probe of SLES_504.45 and DEFAULT.XBE"),
           claim("**Neither `.sgd` nor `.bgd` contains any human name.** The "
                 "names exist only here, and Burnout 2 ships no `.sid` at all",
                 support="string scan of EU21.SGD and APTL1.BGD"),
           claim("**55 of 55 slots holding two tokens have their second token "
                 "matching another name in the same file at the same character "
                 "offset** -- the table is edited in place with `strcpy` and "
                 "the tails of previous, longer names survive",
                 support="overwrite-residue test on EU21.SID"),
       ],
       hypotheses=[
           hypothesis("`.sid` is a runtime index the loader consumes",
                      Verdict.REFUTED,
                      "No Burnout 1 executable, on any platform, contains the "
                      "token. A file the code cannot name is not loaded."),
           hypothesis("`.sid` is the source manifest for the **visual world** "
                      "(`.p2w`/`.psw`)", Verdict.REFUTED,
                      "Measured wrong by the 2026-08-01 stem co-occurrence "
                      "sweep: **159 of 159 `.sid` stems sit beside a `.sgd` of "
                      "the same name and beside nothing else.** The visual "
                      "world is one file per track (`EU2.PSW`); `.sgd` and "
                      "`.sid` are one pair per *segment* (`EU21`..`EU26`). The "
                      "original entry paired it with `.p2w` on directory "
                      "proximity alone, which is exactly the weaker evidence "
                      "the stem test replaces."),
           hypothesis("The internal directory names (`Objects\\Tracks\\Europe\\"
                      "Country2\\`) reconstruct Criterion's art tree and can be "
                      "joined to the shipped track codenames", Verdict.OPEN),
           hypothesis("`.sid` is a streaming index, an optimisation table or "
                      "any other runtime support structure", Verdict.REFUTED,
                      "Three independent tests. No executable names the "
                      "extension; the 1.39 MB link map has no `sid` symbol; and "
                      "no `.sid` name string appears in any image. A runtime "
                      "structure would fail all three tests only by accident."),
           hypothesis("`.sid` is generated by the *game* rather than by an "
                      "authoring tool", Verdict.REFUTED,
                      "The names it holds appear in no executable, so the game "
                      "has no source for them. They are LightWave object names "
                      "and designer annotations (`warning end of bridge`), "
                      "which only the authoring side could know."),
           hypothesis("The trailing float block after the name table holds the "
                      "positions of the named entities", Verdict.OPEN,
                      "Present on 129 of 159 files and absent on 30, which a "
                      "positions-per-entity reading has to explain."),
       ],
       links=[link(Edge.PAIRED_WITH, ".sgd",
                   "159 of 159 stems, measured -- one pair per track segment"),
              link(Edge.AUTHORING_FORM_OF, ".sgd",
                   "names the LightWave objects each segment was built from")],
       experiments=[
           experiment("Join the `Node N` slot order to `.sgd`'s record block at "
                      "count slot 1. The counts already agree on 159 of 159, so "
                      "this converts an index-parallel *count* into an "
                      "index-parallel *record*, and names every node in "
                      "Burnout 1.", cost="low", unlocks=[".sgd"]),
           experiment("Establish what distinguishes the 30 files with no "
                      "trailing float block from the 129 with one.",
                      cost="low"),
       ],
       note="**The symbol table for `.sgd`, and the closest thing to Criterion's "
            "source tree that survives.** `.sgd` is loaded by `LoadGameData` "
            "straight into fixed-size buffers with hardcoded strides, so a name "
            "per record would have cost memory on a 32 MB console for data the "
            "game never reads -- which is *why* this is a second file rather "
            "than a field. It preserves designer annotations "
            "(`warning end of bridge`, `warnin before bridge`), working "
            "filenames (`COPY OF EU4RPC`, `EUM1WORKING`) and, through overwrite "
            "residue, the names of objects that were renamed. Full report: "
            "`SID_FORENSICS.md`."),

    _f(".pcf", "Play-car geometry, full detail (relocated)", "vehicle",
       ["Burnout 1"], ["ps2", "gc"], Status.MOSTLY,
       # **MOSTLY / BLOCKED_BY_FORMAT since 2026-09-03**, and the blocker is
       # scoped to what is actually left. This read `PARTIAL` /
       # `NOT_REVISITED` — "opened once, parked, never returned" — while
       # `codecs/pcf.py` had been shipping for weeks: the 136-byte
       # `RaceCarHeader` is named field by field from `b1_dwarf.sqlite`, the
       # relocation base is solved *and checked* per file, byte order is taken
       # from the file, and geometry comes out through `model.rwinstance` +
       # `model.ps2mesh`. `NOT_REVISITED` describes our conduct and was the
       # wrong statement about a format with a codec.
       Blocker.BLOCKED_BY_FORMAT,
       claims=[
           claim("Current 2026-10-08: all 162 GameCube vehicles decode through "
                 "a 140-byte GC header (+4 texture dictionary) and 176-byte "
                 "first-object base. Shared RW lists and native GX arrays "
                 "produce geometry, normals, UVs and frames; native identity "
                 "reencoding is supported, semantic edits remain refused. "
                 "Earlier 144-byte/zero-atomic and GX-only frontier claims "
                 "below are superseded historical witnesses.",
                 support="B1_GC_VEHICLE_CLOSURE.md; model.rwgcinstance"),
           claim("36 files across 3 PS2 builds and 1 GameCube build, 9 cars each",
                 support="corpus sweep 2026-08-01"),
           claim("**`RaceCarHeader` is 136 bytes and every field is named** "
                 "from Burnout 1's own DWARF: pClump, pClumpLOD, pBodyAtomic, "
                 "pWheelAtomics[10], pBodyLODAtomic, three RpMaterial slots, "
                 "pTags, pCTags, pSubBBox, physicsBBox, modelBBox, "
                 "modelbTagged, wheelRadius. Past it the file is RpClump -> "
                 "RpAtomic -> RpGeometry and not one line of the geometry "
                 "path is new.", support="b1_dwarf.sqlite + codecs/pcf.py"),
           claim("**Byte order is decided by the file, not by the build:** "
                 "162 of 216 corpus files are little-endian and 54 are "
                 "big-endian, and the 54 are the GameCube build's. Eighth "
                 "format settled this way.", support="codecs/pcf.py"),
           claim("Opens with 7 words that are **runtime pointers**, then zeros: "
                 "PS2 files hold values in `0x00CE0000-0x01160000` (EE main RAM), "
                 "GameCube files hold big-endian `0x80xxxxxx`/`0x81xxxxxx` "
                 "(MEM1). The same file, relocated for each console's map.",
                 support="byext.py over all 36"),
           claim("The engine composes the name from the format strings `.pcf`, "
                 "`.pc%d` and `.ac%d`, beside `New car at %p` and "
                 "`We've used %d bytes` -- a blob loaded to an address and fixed "
                 "up", support="SLES_504.45 string table at 0x21ee00"),
       ],
       hypotheses=[
           hypothesis("`.pcf`/`.pc1`/`.pc2` and `.ac2`/`.ac3`/`.ac4` are one "
                      "structure at six levels of detail -- play-car full/1/2 and "
                      "AI-car 2/3/4", Verdict.CONFIRMED,
                      "**Confirmed 2026-09-03 by `codecs/pcf.py`**, which "
                      "parses all six extensions with one reader: one "
                      "136-byte `RaceCarHeader` and one RenderWare image "
                      "behind it. They differ by the slot they stream into "
                      "and at what detail, not by layout -- `.pc1`/`.pc2`/"
                      "`.pcf` are 512,000 bytes and `.ac2`/`.ac3`/`.ac4` are "
                      "307,200, which is `BURNOUT1_UNIT_SIZE`. `.pc2` and "
                      "`.ac2` share the destination `0x01CDD000`, which is "
                      "why a play car and an AI car of the same detail are "
                      "never resident together. This entry said OPEN and "
                      "'not yet confirmed by a decoded mesh' for four weeks "
                      "after the mesh decoded."),
       ],
       links=[link(Edge.ANCESTOR_OF, ".rcx",
                   "Burnout 2's relocated RaceCarStreamStructure is the same "
                   "idea one game later"),
              link(Edge.VARIANT_OF, ".pc1", "detail level"),
              link(Edge.PAIRED_WITH, ".cfg", "same stem, car parameters")],
       experiments=[
           experiment("Apply the `.rcx` reader's approach -- treat word 0 as the "
                      "relocation base and subtract it from every pointer -- and "
                      "check whether the resulting offsets land inside the file.",
                      cost="low", unlocks=[".pc1", ".pc2", ".ac2", ".ac3", ".ac4"],
                      done="`codecs/pcf.py` -- and it went further than the "
                           "proposal: the base is not assumed from word 0 but "
                           "**checked**, every live header pointer having to "
                           "resolve inside the file or the parse refuses. The "
                           "first object sits 144 bytes in on every file "
                           "measured."),
           experiment("Decode the GameCube GX display lists. The structure "
                      "reads on all 54 GameCube files -- clumps, atomics, "
                      "materials, bounding boxes, wheel count -- and only the "
                      "instanced payload is unread; `model.gcmesh` decodes "
                      "that shape for `.rcx`'s layout already.",
                      cost="medium", unlocks=[".pc1", ".pc2", ".ac2", ".ac3",
                                              ".ac4"], done="2026-10-08: header/base correction and "
                      "model.rwgcinstance;162/162native geometry and identity"),
       ],
       note="**Current frontier:** external texture owners and native semantic "
            "editing, tags/damage/collision generation; see B1_GC_VEHICLE_CLOSURE. "
            "GC geometry and identity reencoding are closed. "
            "**Superseded 2026-09-03 residue: GameCube GX geometry.** The codec says so "
            "itself -- the atomics are counted on all 54 GameCube files and "
            "the meshes are not, and its validator reports which. Everything "
            "else about this format is read.\n"
            "\n"
            "Originally blocked by **poor naming plus a wrong prior**: "
            "three-letter extensions in a directory called PLAYCARS read as "
            "configuration, and the project had already decided Burnout 1's "
            "car pipeline was `.dff`. The pointers said otherwise."),

    _f(".pc1", "Play-car geometry, detail 1 (relocated)", "vehicle",
       # One format at six detail levels, so one status: see `.pcf`. Raised
       # from PARTIAL/NOT_REVISITED 2026-09-03, when `codecs/pcf.py` was found
       # to have been reading all six for weeks.
       ["Burnout 1"], ["ps2", "gc"], Status.MOSTLY, Blocker.BLOCKED_BY_FORMAT,
       claims=[claim("36 files; PS2 word0 is `0x01C60090` on all 27 PS2 files, "
                     "GameCube big-endian `0x810200B0` on all 9",
                     support="byext.py"),
               claim("A constant relocation base across every car means the "
                     "loader places all cars at one address -- a single car slot",
                     grade=Grade.INFERRED, support="27/27 identical word0")],
       links=[link(Edge.VARIANT_OF, ".pcf", "detail level"),
              link(Edge.PLATFORM_TWIN, ".pc1", "PS2/GC semantic twins; native geometry/header adapter delta")],
       note="See `.pcf`: one `RaceCarHeader` and one reader serve all six, "
            "and current GC geometry is decoded; semantic native edits remain held."),

    _f(".pc2", "Play-car geometry, detail 2 (relocated)", "vehicle",
       # One format at six detail levels, so one status: see `.pcf`. Raised
       # from PARTIAL/NOT_REVISITED 2026-09-03, when `codecs/pcf.py` was found
       # to have been reading all six for weeks.
       ["Burnout 1"], ["ps2", "gc"], Status.MOSTLY, Blocker.BLOCKED_BY_FORMAT,
       claims=[claim("36 files; PS2 word0 `0x01CDD090` on 27, GameCube "
                     "`0xB0780781` big-endian on 9", support="byext.py")],
       links=[link(Edge.VARIANT_OF, ".pcf", "detail level")],
       note="See `.pcf`: one `RaceCarHeader` and one reader serve all six, "
            "and current GC geometry is decoded; semantic native edits remain held."),

    _f(".ac2", "AI-car geometry, detail 2 (relocated)", "vehicle",
       # One format at six detail levels, so one status: see `.pcf`. Raised
       # from PARTIAL/NOT_REVISITED 2026-09-03, when `codecs/pcf.py` was found
       # to have been reading all six for weeks.
       ["Burnout 1"], ["ps2", "gc"], Status.MOSTLY, Blocker.BLOCKED_BY_FORMAT,
       claims=[claim("36 files; shares `.pc2`'s exact word0 `0x01CDD090` on all "
                     "27 PS2 files -- the AI car and the play car are loaded to "
                     "the same address", support="profile.py"),
               claim("Median 178 KB against `.pc*`'s 311 KB: the AI form is "
                     "roughly half the size", support="corpus sweep")],
       links=[link(Edge.VARIANT_OF, ".pcf", "AI form, detail level 2"),
              link(Edge.SAME_MAGIC, ".pc2", "identical relocation base")],
       note="See `.pcf`: one `RaceCarHeader` and one reader serve all six, "
            "and current GC geometry is decoded; semantic native edits remain held."),

    _f(".ac3", "AI-car geometry, detail 3 (relocated)", "vehicle",
       # One format at six detail levels, so one status: see `.pcf`. Raised
       # from PARTIAL/NOT_REVISITED 2026-09-03, when `codecs/pcf.py` was found
       # to have been reading all six for weeks.
       ["Burnout 1"], ["ps2", "gc"], Status.MOSTLY, Blocker.BLOCKED_BY_FORMAT,
       claims=[claim("36 files; PS2 word0 `0x01D5A090`", support="byext.py")],
       links=[link(Edge.VARIANT_OF, ".pcf", "AI form, detail level 3")],
       note="See `.pcf`: one `RaceCarHeader` and one reader serve all six, "
            "and current GC geometry is decoded; semantic native edits remain held."),

    _f(".ac4", "AI-car geometry, detail 4 (relocated)", "vehicle",
       # One format at six detail levels, so one status: see `.pcf`. Raised
       # from PARTIAL/NOT_REVISITED 2026-09-03, when `codecs/pcf.py` was found
       # to have been reading all six for weeks.
       ["Burnout 1"], ["ps2", "gc"], Status.MOSTLY, Blocker.BLOCKED_BY_FORMAT,
       claims=[claim("36 files; PS2 word0 `0x01DA5090`", support="byext.py")],
       links=[link(Edge.VARIANT_OF, ".pcf", "AI form, detail level 4")],
       note="See `.pcf`: one `RaceCarHeader` and one reader serve all six, "
            "and current GC geometry is decoded; semantic native edits remain held."),

    _f(".cfg", "Car and rules parameters (text)", "parameters",
       ["Burnout 1"], ["ps2", "gc", "xbox"], Status.MOSTLY,
       Blocker.NOT_REVISITED,
       claims=[claim("**Still open:** what each key does in game is named from the debug info, not measured.",
                     support="codecs/carcfg.py (unregistered)"),
              claim("**Read since 2026-10-23** by `codecs.plaintext`: text view and key = value structure. Entered as NOBODY_LOOKED; the format census of the redesign program measured it and the codec reads every corpus file of it.",
                     support="srcsdk/tests/test_plaintext.py"),
              
           claim("48 files; 39 of 48 open `#\\r\\nmBoun...`, 4 open `\\r\\n\\tmNumT`, "
                 "4 open `########`, 1 opens `//Co` -- **all four are text**",
                 support="profile.py over all 48"),
           claim("The member names in the file (`mBoundingBoxBottomAdjust`, "
                 "`mSprings[n].mNaturalLength`, `mSprings[n].mConstant`, "
                 "`mSprings[n].mDamping`) appear verbatim as a string table in "
                 "the Burnout 1 PS2 executable",
                 support="SLES_504.45 at 0x21ec00-0x21eed0"),
           claim("Parsed by `CGameRulesTool::ParseConfigFile`, which reports "
                 "`Error parsing config file`",
                 support="SLES_504.45 string table"),
       ],
       hypotheses=[
           hypothesis("This is what Burnout 1 had **instead of** the Value "
                      "Database -- per-car tuning as human-readable text rather "
                      "than a paged binary table", Verdict.OPEN,
                      "Consistent with the standing finding that Burnout 1 has "
                      "no Value Database; the member names match the springs and "
                      "bounding-box parameters the Value DB later carries."),
       ],
       links=[link(Edge.ANCESTOR_OF, ".bin",
                   "the Value Database container that replaced it"),
              link(Edge.PAIRED_WITH, ".pcf", "same stem, same directory"),
              link(Edge.PAIRED_WITH, ".rle", "same parser")],
       experiments=[
           experiment("Diff the member names in `BUS.CFG` against the Value "
                      "Database parameter list. A name present in both is a "
                      "parameter whose *history* is now two games long, and the "
                      "text form gives it a unit and a comment the binary lost.",
                      cost="low", unlocks=[".bin", ".xml"]),
       ],
       note="**A text file the SDK never opened.** It was uncatalogued because "
            "`.cfg` reads as host configuration -- the SDK's own `.cfg` files "
            "sit in the same repository -- so a filter written to exclude our "
            "tooling excluded Criterion's tuning data with it."),

    _f(".rle", "Game rules / default high-score tables", "parameters",
       ["Burnout 1"], ["ps2", "gc", "xbox"], Status.KNOWN, Blocker.MISNAMED,
       claims=[
           claim("Two files per build, 28 copies over the 14 Burnout 1 builds "
                 "and 6 distinct files: `GRULES.RLE` and `HISCORES.RLE`, one "
                 "each for the 2001-09-12 prototype, the other PS2 and Xbox "
                 "builds, and GameCube (`grulesgcn.rle`, `HiScoresgcn.rle`)",
                 support="SHA-256 of every copy; B1 lane units B1-U1/B1-U2"),
           claim("**Two formats share the extension, one per file role.** "
                 "`GRULES.RLE` is an image of the DWARF type `t_GAMERULES` "
                 "(748 bytes) followed by its `t_REWARD` lists: the u32 "
                 "`Version` member holds 0xDBD9D7CD, and the 13 reward-list "
                 "pointers are stored as file offsets that "
                 "`CGameRules::LoadRulesFile` turns into addresses. GameCube "
                 "writes the same data big-endian",
                 support="LoadRulesFile decoded from the 2001-09-12 prototype; "
                         "the same constant in all 14 executables"),
           claim("`HISCORES.RLE` has **no header and no magic**. It is a raw "
                 "image of `CProfile`'s default score tables, and the reader "
                 "checks only the size: 0x940 bytes in the 2001-09-12 "
                 "prototype (FastestComplete[16], then FastestLaps[16]) and "
                 "0xEAC in every other build (Best and Worst drivers, 8 each; "
                 "FastestLaps[16]; FastestComplete[16]; TimeAttackTimes[16]; "
                 "BiggestCrashes, 8)",
                 support="reader chunk sizes decoded from all 7 PS2 images; "
                         "the Xbox images test the same size (cmp eax, 0xEAC)"),
           claim("The retail PS2/Xbox files (and the GameCube files after "
                 "decoding) carry exactly the values of the `grules.cfg` / "
                 "`hiscores.cfg` text that ships on the Xbox discs: all 215 "
                 "GRULES fields and all 264 HISCORES records. The 2001-09-12 "
                 "prototype files differ and have no text source",
                 support="B1-U1-GRULES and B1-U2-HISCORES comparisons, "
                         "re-derived by the lane's independent verifier"),
       ],
       hypotheses=[
           hypothesis("`.rle` is run-length encoded data", Verdict.REFUTED,
                      "The extension is an abbreviation of **RuLEs**. Nothing "
                      "decompresses these files. `CGame::Init` passes "
                      "`grules.rle` to `CGameRules::LoadRulesFile`, which reads "
                      "the whole file and fixes up its pointers. "
                      "`CGameRules::GetDefaultScores` reads `HiScores.rle` "
                      "straight into the profile. The "
                      "`CGameRulesTool::ParseConfigFile` strings belong to the "
                      "path that compiles `.cfg` into `.rle` ('Failed to create "
                      "rules file'), and no code in the prototype references "
                      "them."),
           hypothesis("`.rle` has two magic groups: `CHR\\0` + version 2 or "
                      "`SJR\\0` + version 3, against `0xCD 0xD7 0xD9 0xDB`",
                      Verdict.REFUTED,
                      "`CHR` and `SJR` are the three-letter name "
                      "(`char[4]`) of the first default high-score record, and "
                      "2 and 3 are that record's car id. The GameCube copy "
                      "decides it: `CHR\\0` stays unswapped while the int "
                      "after it is byte-swapped (00 00 00 02), and the "
                      "GRULES constant is byte-swapped (DB D9 D7 CD). In "
                      "`hiscores.cfg` the first `mBestDrivers` entry is "
                      "Name \"CHR\", Car \"Sabre\" (id 2)."),
           hypothesis("The default score tables were built by the game's own "
                      "`NewScore`", Verdict.OPEN,
                      "Inferred, not decoded: the tables in `HISCORES.RLE` come "
                      "out sorted, which the insertion routine would produce, "
                      "but no trace of the build step that wrote the file is "
                      "held."),
       ],
       links=[link(Edge.PAIRED_WITH, ".cfg",
                   "the text these binaries are compiled from")],
       experiments=[
           experiment("Establish what separates the `CHR`/`SJR` group from the "
                      "high-bit group -- build, mode or genuinely two formats "
                      "sharing an extension.", cost="low",
                      done="On 2026-09-24, from the rules table and the high "
                           "scores of Burnout 1: the file's role decides it"),
       ],
       note="**The clearest naming trap in the corpus.** Three letters that name "
            "a famous compression scheme, attached to a rules table. Nobody "
            "opened it for two months because everybody thought they already "
            "knew what it was."),

    _f(".p1w", "Track world, generation 1", "world",
       ["Burnout 1"], ["ps2"], Status.MOSTLY, Blocker.NOT_REVISITED,
       claims=[
           claim("33 files, 1.2 GB, on the September 2001 PS2 prototype only",
                 support="corpus sweep"),
           claim("**Parsed by `codecs/psw.py` since 2026-08-04** through "
                 "`LAYOUT_BURNOUT1` and `bin.spoolchain`. Re-run 2026-09-03 on "
                 "`EU2.P1W` (34,940,928 B): 152 units, 441 chunks, 71 world "
                 "textures, 47 lap units, validator `ok`, **30,410,752 B "
                 "consumed — 87.0%**",
                 support="`codecs/psw.py`; `TODO.md` T108 (CLOSED 2026-08-04: "
                         "68 of 68 PS2 Burnout 1 world files, 14,418 units, 0 "
                         "validator errors); `GENERATION_0_OWNERSHIP.md` §3, "
                         "§4.4"),
           claim("The executable lists `.p1w`, `.p2w` and `.psw` as three "
                 "consecutive entries of one suffix table under `CRenderWorld`, "
                 "with the errors `CRenderWorld: Out of date stream` and "
                 "`CRenderWorld: No stream` beside them",
                 support="SLES_504.45 at 0x21eed0"),
       ],
       hypotheses=[
           hypothesis("`.p1w` is a *generation* of `.p2w`, not a different role "
                      "-- the loader tries each suffix in turn and rejects a "
                      "stale one with `Out of date stream`", Verdict.REFUTED,
                      "Both carry magic 0xAF22 and the same version byte, and "
                      "on the Sep 2001 prototype EU2.P1W and EU2.P2W are the "
                      "same size to the byte (34,940,928). Two generations of "
                      "one file would not share a version; two cuts of one "
                      "world would. 2026-08-02."),
           hypothesis("`.p1w` and `.p2w` are the one- and two-player cuts of "
                      "one world, the same relationship Burnout 2's "
                      "`.psw`/`.p2w` pair has", Verdict.REFUTED,
                      "Both are the split screen's. `CRenderWorld::Init` "
                      "(0x1BF430 in the PAL prototype of 2001-09-12) tests "
                      "its last argument at 0x1BF504: set, it opens the "
                      "`.p1w` and the `.p2w` into two spool buffers; clear, "
                      "it opens the `.psw` alone. `CTrack::Init` sets it at "
                      "0x1664CC where the game mode is one of the two at "
                      "CGame + 0x5E190 and + 0x5E1B0, and the main menu's "
                      "*Head to Head* selects the first. That is why the two "
                      "differ in their fixed load address (0x01029000 and "
                      "0x0159A000) and `.psw` has its own magic (0xAF20) and "
                      "slot (0x01236000). 2026-12-24; it read CONFIRMED."),
       ],
       links=[link(Edge.PLATFORM_TWIN, ".xbw", "Xbox world"),
              link(Edge.PLATFORM_TWIN, ".sr2", "GameCube world")],
       experiments=[],
       note="**The experiment ran on 2026-08-02 and refuted its own "
            "hypothesis.** `.p1w` and `.p2w` carry the *same* magic (0xAF22) "
            "and the same version byte, differing only in their fixed load "
            "address (0x01029000 vs 0x0159A000), and on the Sep 2001 prototype "
            "EU2.P1W and EU2.P2W are the same size to the byte. So they are "
            "the split screen's two copies, not two generations -- the ancestry "
            "link to `.p2w` was withdrawn. `.psw` is the third file and a "
            "different role, magic 0xAF20."
            "\n\n"
            "**Corrected 2026-09-03.** This record read "
            "`Status.RECOGNISED` / `Blocker.BLOCKED_BY_TOOLING` and its note "
            "ended *\"The codec now claims the extension so all 33 files are "
            "identified and named; the Burnout 1 body is still not parsed, and "
            "the blocker is that no unit record has been found in the 34 MB "
            "payload (T108, WORLD_FORMAT_LINEAGE.md).\"* **T108 closed on "
            "2026-08-04** — `SRCWorldUnitTag` shipped as "
            "`codecs.psw.LAYOUT_BURNOUT1` and the unit record was found — so "
            "the sentence naming the blocker outlived the blocker by a month. "
            "Same day and same cause as `.pdb`'s correction: this module "
            "imports only `collections` and `.ignorance`, so a reader landing "
            "anywhere in the SDK cannot reach a record here. What is genuinely "
            "outstanding is the **13.0% of `EU2.P1W` no span accounts for**, "
            "which is residue rather than a missing parser, so the blocker is "
            "now `NOT_REVISITED` and the status `MOSTLY`."),

    _f(".xbw", "Track world, Xbox", "world",
       ["Burnout 1"], ["xbox"], Status.RECOGNISED, Blocker.BELIEVED_IRRELEVANT,
       claims=[
           claim("16 files, 80 MB, Burnout 1 Xbox retail only; 3.0-11.4 MB each "
                 "-- world-sized", support="corpus sweep"),
           claim("Word 0 is a small integer that is **constant per track across "
                 "five different extensions**: EU2 = 0x30, EU3 = 0x33, "
                 "EUM = 0x64. `.xbw`, `.hit`, `.sth`, `.crs` and `.sri` all open "
                 "with the same value for the same track.",
                 support="profile.py over .hit/.xbw/.sth/.crs/.sri"),
           claim("Everything after word 1 is IEEE floats in plausible world "
                 "coordinate ranges", grade=Grade.INFERRED,
                 support="hex dump of EU2.XBW/EU3.XBW"),
       ],
       hypotheses=[
           hypothesis("Word 0 is a **track identifier** shared by every "
                      "per-track file on Xbox", Verdict.OPEN,
                      "Measured to be constant per track over 5 extensions and "
                      "7 distinct values; not yet joined to a track table in the "
                      "executable."),
       ],
       links=[link(Edge.PLATFORM_TWIN, ".p2w", "PS2 world"),
              link(Edge.PLATFORM_TWIN, ".sr2", "GameCube world"),
              link(Edge.INDEXES, ".sri", "reversed: `.sri` indexes this"),
              link(Edge.PAIRED_WITH, ".hit", "same stem, same directory")],
       experiments=[
           experiment("Resolve the track-ID word against the Burnout 1 Xbox "
                      "executable's track table. One join names seven tracks "
                      "across five formats at once.",
                      cost="low",
                      unlocks=[".hit", ".sth", ".crs", ".sri", ".eds"]),
       ],
       note="Deprioritised as part of a '180-file, 2.2%' tail. That measurement "
            "predated the acquisition of Burnout 1 Xbox retail, which brought "
            "the whole Xbox track pipeline in at once."),

    _f(".hit", "Collision / hit data, Xbox", "collision",
       ["Burnout 1"], ["xbox"], Status.RECOGNISED, Blocker.BELIEVED_IRRELEVANT,
       claims=[
           claim("16 files, 37 MB, Burnout 1 Xbox retail; 0.9-5.2 MB each",
                 support="corpus sweep"),
           claim("The Burnout 1 PS2 executable holds a **second** suffix table "
                 "-- `/`, `.hit`, `_col.bsp`, `.bsp` -- immediately before "
                 "`Out of memory when trying to prelight world`",
                 support="SLES_504.45 at 0x21f0xx"),
           claim("Opens with the same per-track identifier word as `.xbw`",
                 support="profile.py"),
       ],
       hypotheses=[
           hypothesis("`.hit` is Burnout 1's collision world, the role Burnout 2 "
                      "later splits differently", Verdict.OPEN,
                      "The suffix table places it with `_col.bsp` and `.bsp`, "
                      "which are collision names; no `.bsp` or `_col.bsp` file "
                      "exists anywhere in the corpus."),
           hypothesis("`.hit` is Burnout 1's equivalent of Burnout 2's `.bcd`",
                      Verdict.REFUTED,
                      "`.bcd` was established on 2026-08-01 to be replay camera "
                      "data, not collision -- the only code composing a `.bcd` "
                      "path is `CReplayCameraData::Setup`. The two formats have "
                      "unrelated roles and this link must not be re-drawn."),
       ],
       links=[link(Edge.PAIRED_WITH, ".xbw", "same stem"),
              link(Edge.CONTAINS, ".bsp",
                   "the suffix table pairs it with `_col.bsp`")],
       experiments=[
           experiment("Search every Burnout 1 build for a `.bsp` or `_col.bsp` "
                      "file. The executable names both and the corpus holds "
                      "neither -- either they are baked into `.hit`, or a build "
                      "is missing from the collection.",
                      cost="low", unlocks=[".bsp"]),
       ]),

    _f(".sri", "World stream index, Xbox", "world",
       ["Burnout 1"], ["xbox"], Status.PARTIAL, Blocker.BELIEVED_IRRELEVANT,
       claims=[
           claim("14 `.sri` plus 1 `.helpsri`, Burnout 1 Xbox retail; "
                 "49-202 KB", support="corpus sweep"),
           claim("Magic `02 00 B1 AF` on 15 of 15, then the per-track "
                 "identifier word", support="profile.py"),
           claim("**GameCube `.si2` carries the same magic byte-reversed** "
                 "(`AF B1 00 02`) followed by the same track identifier. One "
                 "format, two byte orders, two extensions.",
                 support="profile.py over 14 `.sri` and 25 `.si2`"),
           claim("Carries `0xCCCCCCCC` filler, the MSVC uninitialised-stack "
                 "pattern also seen in `.bcd`", support="hex dump"),
           claim("The executable lists `.src`, `.sri` and `.srs` consecutively "
                 "in the `CRenderWorld` suffix table",
                 support="SLES_504.45 at 0x21eed0"),
       ],
       hypotheses=[
           hypothesis("`.sri` is the **index** into a `.src` stream, and `.srs` "
                      "is a third member of that family", Verdict.OPEN,
                      "Naming and table adjacency support it. Neither `.src` nor "
                      "`.srs` exists anywhere in the corpus, so the family "
                      "cannot yet be closed."),
       ],
       links=[link(Edge.PLATFORM_TWIN, ".si2",
                   "same magic, byte-reversed -- measured"),
              link(Edge.INDEXES, ".xbw", "stream index for the world")],
       experiments=[
           experiment("Decode the 20-byte header (magic, track id, count, 0x14, "
                      "size, 0x310) and test whether the record count tiles the "
                      "file. Doing it once decodes `.si2` for free, because the "
                      "only difference measured so far is byte order.",
                      cost="low", unlocks=[".si2", ".xbw", ".sr2"]),
       ],
       note="`.helpsri` is the same format under a longer extension -- one file, "
            "`USAM.HELPSRI`, identical magic. It is not a separate format and "
            "must not be entered as one."),

    _f(".si2", "World stream index, GameCube", "world",
       ["Burnout 1"], ["gc"], Status.PARTIAL, Blocker.BELIEVED_IRRELEVANT,
       claims=[claim("25 files; magic `AF B1 00 02` big-endian on all 25, then "
                     "the track identifier", support="profile.py"),
               claim("**No GameCube executable contains the token `.si2`** -- "
                     "the loader composes it, or the file is unread",
                     support="extension-token scan")],
       links=[link(Edge.PLATFORM_TWIN, ".sri", "same magic, byte-reversed"),
              link(Edge.INDEXES, ".sr2", "stream index for the world")],
       note="See `.sri`. Decoding either decodes both."),

    _f(".sr2", "Track world, GameCube", "world",
       ["Burnout 1"], ["gc"], Status.RECOGNISED, Blocker.BELIEVED_IRRELEVANT,
       claims=[claim("17 files, 69.5 MB; 2.5-9.4 MB each -- world-sized",
                     support="corpus sweep"),
               claim("Word 0 is the per-track identifier in **big-endian** "
                     "(`00 00 00 30` where Xbox `.xbw` holds `30 00 00 00`), "
                     "then big-endian floats", support="profile.py")],
       links=[link(Edge.PLATFORM_TWIN, ".xbw", "Xbox world"),
              link(Edge.PLATFORM_TWIN, ".p2w", "PS2 world"),
              link(Edge.INDEXES, ".si2", "reversed: `.si2` indexes this")],
       note="The `2` is a generation marker, matching `.p2w` and `.si2`. "
            "Burnout 1 GameCube therefore ships generation-2 world data while "
            "the September 2001 PS2 prototype still ships `.p1w`."),

    # Was "Per-track float table (96-byte records)", PARTIAL / NOBODY_LOOKED;
    # its hypothesis OPEN and its experiment queued (superseded 2026-10-23).
    _f(".sth", "Per-unit hull, four vertical planes (`ExporterHull`)",
       "track-logic",
       ["Burnout 1"], ["xbox"], Status.KNOWN, Blocker.NONE,
       claims=[
           claim("**Read since 2026-10-23** by `codecs.b1tables` (`b1sth`): "
                 "64 files (Burnout 1 Xbox, 32 retail and 32 prototype), all "
                 "parse and validate. A unit count, the word 96, then one "
                 "96-byte `ExporterHull` {SRCExporterPlaneTag[4] {RwV3d "
                 "normal; RwV3d position}} per unit, in the order of the "
                 "`.xbw` unit table (2001-09-12 prototype DWARF); "
                 "`count x 96 + 8 == size` on 64 of 64",
                 support="codecs/b1tables.py; srcsdk/tests/test_b1tables.py"),
           claim("**The planes are the `.xbw` unit's hull planes with x "
                 "negated** (normal and point) on 1,142 of 1,142 units; the "
                 "hull quads converted to world space contain their own "
                 "unit's render vertices",
                 support="codecs/b1tables.py; srcsdk/tests/test_b1tables.py"),
           claim("Word 0 is the unit count, not the per-track identifier the "
                 "2026-08-01 claim below names: the size law holds with it "
                 "as the count on 64 of 64",
                 support="codecs/b1tables.py; srcsdk/tests/test_b1tables.py"),
           claim("9 files, 4.3-15.9 KB, Burnout 1 Xbox retail",
                 support="corpus sweep"),
           claim("Word 0 is the per-track identifier; **word 1 is `0x60` = 96 on "
                 "9 of 9** -- a record size or stride, stated by the file",
                 support="profile.py"),
           claim("The body is IEEE floats in mixed sign and magnitude, "
                 "consistent with positions and directions",
                 grade=Grade.INFERRED, support="hex dump"),
       ],
       hypotheses=[
           hypothesis("96 bytes is a stride and `(filesize - 8) % 96 == 0` on "
                      "every file", Verdict.CONFIRMED,
                      "`count x 96 + 8 == size` on 64 of 64 "
                      "(`codecs/b1tables.py`, 2026-10-23). Superseded note: "
                      "\"Cheap to test and not yet tested.\""),
       ],
       links=[link(Edge.PAIRED_WITH, ".xbw", "same stem")],
       experiments=[experiment("Test the 96-byte stride against all 9 files. A "
                               "self-declared record size is the strongest "
                               "opening a format can give a reader.",
                               cost="low",
                               done="2026-10-23: codecs/b1tables.py over all "
                                    "64 held files")],
       note="**Opened 2026-10-23 by `codecs.b1tables`**; the rest of this "
            "note is the 2026-08-01 text. "
            "A format that **states its own record size in word 1** and was "
            "never opened. This is the pattern `.bgd` made famous in this "
            "project; the SDK simply never looked at the file."),

    # Was "Per-track record table (course/corners)", SUSPECTED /
    # NOBODY_LOOKED, both hypotheses OPEN (superseded 2026-10-23).
    _f(".crs", "Per-unit coronas, light glows (`SRCCorona`)", "track-logic",
       ["Burnout 1"], ["xbox"], Status.KNOWN, Blocker.NONE,
       claims=[claim("**Read since 2026-10-23** by `codecs.b1tables` (`b1crs`): "
                     "20 files (Burnout 1 Xbox, 10 retail and 10 prototype), "
                     "all parse and validate. A unit count, then per unit a "
                     "count and that many 20-byte `SRCCorona` {int type; RwV3d "
                     "centre; RwRGBA colour} (2001-09-12 prototype DWARF); "
                     "the per-unit runs tile 20 of 20, so word 0 is the unit "
                     "count (the 2026-08-01 claim below calls it the "
                     "per-track identifier). What each corona type means is "
                     "unmeasured",
                     support="codecs/b1tables.py; srcsdk/tests/test_b1tables.py"),
               claim("Corona centres lie inside the same folder's `.xbw` unit "
                     "footprints on 3,488 of 3,488 sampled points, where the "
                     "x-mirrored reading lands 24%",
                     support="srcsdk/tests/test_b1tables.py"),
               claim("5 files, 2.7-19.6 KB; word 0 is the per-track identifier, "
                     "word 1 a small count (0, 4, 12)", support="profile.py"),
               claim("Named in the Burnout 1 Xbox executable beside "
                     "`trafcars/`, `envmap3`, `sun` and `plane_c`",
                     support="DEFAULT.XBE string scan"),
               claim("The body is groups of 4 floats with a repeating trailing "
                     "word (`fe e4 81 28`, `ff ff a6 28`)",
                     grade=Grade.INFERRED, support="hex dump")],
       hypotheses=[hypothesis("`.crs` is 'course' -- a racing-line or corner "
                              "table", Verdict.REFUTED,
                              "Its records are `SRCCorona` to the byte -- "
                              "coronas (light glows), grouped per stream unit "
                              "(`codecs/b1tables.py`, 2026-10-23). Superseded "
                              "note: \"Name and float-quadruple body are "
                              "suggestive; nothing has been decoded.\""),
                   hypothesis("`.crs` is related to `.eds`, whose one named file "
                              "is `EUMRACINGLINE.EDS`", Verdict.REFUTED,
                              "Not in role: `.crs` holds coronas, `.eds` "
                              "racing-line nodes (`codecs/b1tables.py`, "
                              "2026-10-23). They share only the folder.")],
       links=[link(Edge.PAIRED_WITH, ".xbw", "same stem")]),

    # Was "Per-track spline/racing-line data", SUSPECTED / NOBODY_LOOKED, its
    # hypothesis OPEN, its experiment queued, and the `.crs` link noted
    # "hypothesised same role" (superseded 2026-10-23).
    _f(".eds", "Racing line, one per file (44-byte nodes)", "track-logic",
       ["Burnout 1"], ["xbox"], Status.MOSTLY, Blocker.NOT_REVISITED,
       claims=[claim("**Still open:** the node's packed bytes, its four words, "
                     "the `sign` (+1 or -1) and the integer-valued `lateral` "
                     "field are unmeasured; the packed bytes' first value runs "
                     "46-58 like `RacingLineNode.mSpeed`, a correspondence "
                     "that is not measured either",
                     support="codecs/b1tables.py"),
               claim("**Read since 2026-10-23** by `codecs.b1tables` (`b1eds`): "
                     "68 files (Burnout 1 Xbox, 34 retail and 34 prototype), "
                     "all parse and validate. A node count, then 44-byte "
                     "nodes: RwV3d position; u8[4] packed; float distance; "
                     "u32[4]; float sign; float lateral. No debug type (the "
                     "prototype's `RacingLineNode` is 80 bytes)",
                     support="codecs/b1tables.py; srcsdk/tests/test_b1tables.py"),
               claim("`distance` is the cumulative arc length: node i's minus "
                     "node i-1's equals their separation to 0.05 on every node "
                     "of every file; nodes lie inside the same folder's `.xbw` "
                     "unit footprints on 10,952 of 10,952 sampled points "
                     "(the x-mirrored reading: 26%)",
                     support="codecs/b1tables.py; srcsdk/tests/test_b1tables.py"),
               claim("16 files, 1-58 KB, Burnout 1 Xbox retail",
                     support="corpus sweep"),
               claim("Word 0 is a **count**, not the track identifier -- the one "
                     "Xbox per-track format that breaks the shared convention",
                     support="profile.py: 11 distinct word0 over 16 files"),
               claim("One file is named `EUMRACINGLINE.EDS`, which names the "
                     "role outright", support="corpus sweep"),
               claim("Word 1 onward is floats", grade=Grade.INFERRED)],
       hypotheses=[hypothesis("`.eds` holds racing lines, one per file, count "
                              "first then float records", Verdict.CONFIRMED,
                              "A node count, then 44-byte nodes whose distance "
                              "is the cumulative arc length on every node of "
                              "68 files (`codecs/b1tables.py`, 2026-10-23). "
                              "Superseded note: \"The filename is the "
                              "strongest evidence and it is one file out of "
                              "sixteen.\"")],
       links=[link(Edge.PAIRED_WITH, ".xbw", "same directory"),
              link(Edge.PAIRED_WITH, ".crs",
                   "same directory; the roles differ (coronas, not a racing "
                   "line)")],
       experiments=[experiment("Divide `(filesize - 4)` by word 0 on all 16 "
                               "files. A constant quotient is the record size "
                               "and effectively decodes the format.",
                               cost="low", unlocks=[".crs"],
                               done="2026-10-23: codecs/b1tables.py, 44-byte "
                                    "nodes on all 68 held files")],
       note="**No executable in the corpus names `.eds`.** Either the loader "
            "composes the extension, or -- like `.sid` -- it never shipped a "
            "reader."),

    _f(".pgs", "Degenerate 8-byte per-track file", "track-logic",
       ["Burnout 1"], ["gc"], Status.KNOWN, Blocker.NONE,
       claims=[claim("23 files, **8 bytes each, all 23**", support="corpus sweep"),
               claim("Contents are two words, both 1, on 23 of 23 -- 16 "
                     "big-endian and 7 little-endian", support="profile.py")],
       hypotheses=[hypothesis("`.pgs` carries per-track data worth decoding",
                              Verdict.REFUTED,
                              "Every file in the corpus is 8 bytes holding "
                              "{1, 1}. There is no content to decode. The format "
                              "is understood and empty -- most likely a "
                              "pre-generated table the GameCube build never "
                              "populated.")],
       note="Entered specifically so nobody spends an afternoon on it again. "
            "**A format can be closed by proving it is empty**, and that answer "
            "is worth recording."),

    # Was "Traffic-car attachment points", family traffic, ps2 only, PARTIAL /
    # NOBODY_LOOKED, its hypothesis OPEN (superseded 2026-10-23).
    _f(".tag", "Car attachment points and coronas (`PositionTag`, "
       "`CoronaTag`)", "vehicle",
       ["Burnout 1"], ["xbox", "ps2"], Status.MOSTLY, Blocker.NOT_REVISITED,
       claims=[claim("**Still open:** the 52-byte records after the tags are "
                     "unmeasured (their count is read)",
                     support="codecs/b1tables.py"),
               claim("**Read since 2026-10-23** by `codecs.b1tables` (`b1tag`): "
                     "166 files, all parse and validate -- 164 Burnout 1 Xbox "
                     "(in `playcars/` and `trafcars/models/`, retail and "
                     "prototype) and 2 on the 2001-09-12 PS2 prototype "
                     "(`TRAFCARS/`). Three counts, then `PositionTag` (16 "
                     "bytes) and `CoronaTag` (32 bytes) records (2001-09-12 "
                     "prototype DWARF), then 52-byte records; "
                     "`12 + 16a + 32b + 52c == size` on 166 of 166, and every "
                     "tag is an `ETag` value (`eTAG_HEADLIGHT`, "
                     "`eTAG_BRAKELIGHT`, `eTAG_EXHAUST`, `eTAG_SMASHGLASS` "
                     "...). The 2026-08-01 reading below (two counts, then "
                     "16-byte groups) is superseded by it",
                     support="codecs/b1tables.py; srcsdk/tests/test_b1tables.py;"
                             " folders from the format census, 2026-10-23"),
               claim("43 files, 204-940 bytes, all in TRAFCARS/",
                     support="corpus sweep"),
               claim("Two leading counts, then 16-byte groups of "
                     "{u32 index, float, float, float} -- indexed 3-vectors",
                     grade=Grade.INFERRED, support="hex dump of BUSE.TAG/BUSO.TAG"),
               claim("The executable holds the bare token `tag` beside the "
                     "car-extension format strings",
                     support="SLES_504.45 at 0x21ee00")],
       hypotheses=[hypothesis("`.tag` names attachment points on a traffic car "
                              "-- lights, exhausts, damage anchors",
                              Verdict.CONFIRMED,
                              "The records are the prototype DWARF's "
                              "`PositionTag` and `CoronaTag`, and their tags "
                              "are `ETag` values: headlight, brake light, "
                              "indicators, smash glass, steam, fire, exhaust, "
                              "running, reverse and strobe lights "
                              "(`codecs/b1tables.py`, 2026-10-23). The files "
                              "also sit beside play cars, not only traffic. "
                              "Superseded note: \"Indexed 3-vectors in a "
                              "per-car file is the shape of an attachment "
                              "table; nothing confirms the semantics.\"")],
       links=[link(Edge.PAIRED_WITH, ".tra", "same directory"),
              link(Edge.PAIRED_WITH, ".dff", "same stem, traffic car model")]),

    _f(".tra", "Traffic vehicle model library", "traffic",
       ["Burnout 1", "Burnout 2"], ["ps2", "xbox", "gc"], Status.MOSTLY,
       # MOSTLY, not KNOWN: every layout and its geometry is read, GameCube's
       # and Xbox's since 2026-12-23 (`codecs/gctraffic.py`,
       # `codecs/traxbox.py`), but no geometry is written back and GameCube
       # has no writer at all.
       #
       # **Corrected 2026-09-03.** This comment also listed "Burnout 1's
       # headerless generation" as unmeasured, which it has not been since
       # `codecs/tra.py` grew its Generation 0 reader: the four header words
       # are named from `PreLoadTRAFile`, the model table is 34 slots by that
       # function's own loop bound, and word 0 resolves to the measured first
       # datum on 7 of 7 PS2 files across five builds. Two of this record's
       # three open questions were answered by a codec that shipped before
       # anybody read the entry back.
       #
       # The remaining gap is not waiting on evidence we lack — the files are
       # in the corpus — so this is work owed, not a wall.
       Blocker.NO_PLATFORM_KNOWLEDGE,
       claims=[claim("**12 files, 45.6 MB.** Burnout 1 puts it at "
                     "`TRAFCARS/TRAFFIC.TRA` (4 files, incl. one GameCube "
                     "`trafficgcn.tra`); Burnout 2 at `TRAFFIC/TRAFFIC.TRA` "
                     "(8 files, PS2 x4 + Xbox x2 + GameCube x1 + demo). An "
                     "earlier revision of this entry said 11 files, PS2 only, "
                     "and gave the Burnout 1 path as though it were universal.",
                     support="corpus sweep 2026-08-03"),
               claim("Burnout 2 is `TrafficStreamStructure`: 64-byte header + "
                     "`TrafficCarStructure mTrafficModels[26]`, both DWARF-1 "
                     "types in the Aug 5 2002 prototype. 25 of 26 slots are "
                     "populated (slot 0 is `eB2VEHICLE_NULL`).",
                     support="dwarf1/b2_dwarf.sqlite + codecs/tra.py"),
               claim("`mxVersionNumber` is `0xB2DA` + a layout revision, the "
                     "same scheme `.rcx` uses with `0xB2CA`: PS2 0x0007 "
                     "(prototypes/demo) and 0x0008 (retail), Xbox 0x2001, "
                     "GameCube 0x2004.", support="8 of 8 Burnout 2 files"),
               claim("**`munDataSize` == filesize on 8 of 8 Burnout 2 files.** "
                     "The earlier '6 of 11' reading counted Burnout 1 files, "
                     "which have **no header at all** -- their offset 0 is "
                     "already a pointer table.", support="codecs/tra.py"),
               claim("PS2 and Xbox share `TrafficCarStructure`: 170/170 and "
                     "174/174 declared pointer slots land in-file and 16-byte "
                     "aligned. **GameCube appends 64 bytes to it**: 3,904-byte "
                     "records with every field at its PS2 offset. Its fleet "
                     "equals PS2's triangle for triangle at all three tiers.",
                     support="codecs/gctraffic.py, tests/test_gctraffic.py"),
               claim("Decoded LOD0 geometry lies inside each model's own "
                     "declared `mBBox` on **25 of 25** models, several matching "
                     "to two decimals (PROP_AIRLINER 80.43 x 24.11 x 72.79).",
                     support="ps2mesh reuse, 11,031 triangles")],
       hypotheses=[hypothesis("Burnout 1's `.TRA` is the same format without "
                              "the banner", Verdict.REFUTED,
                              "**Refuted 2026-09-03 by `codecs/tra.py:196`**, "
                              "which had established it weeks before this "
                              "entry was read back. Burnout 1's `.TRA` is not "
                              "a `TrafficStreamStructure` with the banner "
                              "removed; it is a different container with a "
                              "different header, and the header is named "
                              "rather than guessed. `PreLoadTRAFile` "
                              "(0x00171C20 in the 2001-09-12 PS2 prototype) "
                              "stores its four leading words into "
                              "`CTrafficSystem::mpNormalGlossRaster`, "
                              "`mpPreGlossRaster`, `mpWheelsTexture` and "
                              "`mpUndersideTexture`, and its zeroing loop's "
                              "own bound (`slti $v0, $v1, 34`) makes the "
                              "model table **34 slots** -- against Burnout "
                              "2's 26 `TrafficCarStructure` records behind a "
                              "64-byte banner. A shared shadow at +16 and two "
                              "clump pointer tables at +20 and +156 where "
                              "Burnout 2 has records: not "
                              "the same format, and not a missing banner.")],
       links=[link(Edge.ANCESTOR_OF, ".rcx", "sibling `*StreamStructure` "
                   "container: both open mxVersionNumber/mxLoadedState/"
                   "munDataSize and both are relocated blobs"),
              link(Edge.PAIRED_WITH, ".tag", "same directory (Burnout 1)"),
              link(Edge.PAIRED_WITH, ".bgd", "`.bgd` holds the authored traffic "
                   "layout that selects from this library")],
       experiments=[experiment("Recover the GameCube `TrafficCarStructure` "
                               "layout (revision 0x2004). The header already "
                               "decodes and 9 pointers resolve, so the divergence "
                               "is inside the record.", cost="medium",
                               done="`codecs/gctraffic.py` -- the divergence "
                                    "was the record's size, 3,904 bytes and "
                                    "not 3,840."),
                    experiment("Measure Burnout 1's headerless layout and decide "
                               "whether it is an ancestor generation or a "
                               "different format.", cost="medium",
                               done="`codecs/tra.py` -- the Generation 0 "
                                    "reader, whose offsets are read off "
                                    "`PreLoadTRAFile` and `InitFromTRAFile` "
                                    "rather than fitted to the bytes: "
                                    "GEN0_OFF_SHADOW 16, GEN0_OFF_HIGH 20, "
                                    "GEN0_OFF_LOW 156, header 292, 34 "
                                    "model slots. The verdict is 'a different "
                                    "format', which is why the hypothesis "
                                    "above is REFUTED and not CONFIRMED.")]),

    # Was "Bitmap font", PARTIAL / NOBODY_LOOKED, its experiment queued
    # (superseded 2026-10-23).
    _f(".fnt", "Bitmap font (glyph pieces + RenderWare texture dictionary)",
       "frontend",
       ["Burnout 1"], ["ps2", "gc", "xbox"], Status.MOSTLY,
       Blocker.NOT_REVISITED,
       claims=[claim("**Still open:** what a glyph piece's seven floats mean "
                     "(corners or a corner and a size could not be told apart "
                     "from the pictures), which character each glyph is, and "
                     "where the GameCube fonts' atlases live (none of the "
                     "corpus's 13 `.tpl` files holds one)",
                     support="codecs/bitmapfont.py"),
               claim("**Read since 2026-10-23** by `codecs.bitmapfont` "
                     "(`b1font`): the census holds 65 `.fnt`; **64 parse** "
                     "(52 atlases decoded; the 12 GameCube dictionaries name "
                     "their texture and carry no pixels) and **1 is refused**: "
                     "a Sony demo-disc `FPSP` font on the Burnout Legends PSP "
                     "demo, not Burnout's. Layout: `0x915`, the length of the "
                     "glyph block at +0x0C, the RenderWare version (`0x304` or "
                     "`0x310`), the glyph block, then a RenderWare texture "
                     "dictionary",
                     support="codecs/bitmapfont.py; "
                             "srcsdk/tests/test_bitmapfont.py"),
               claim("**Since 2026-11-15 the `FPSP` file is read too**, by "
                     "its own codec (`fpspfont`, claimed by its signature): "
                     "256 cells of {x, y, width} over a 512 x 256 8-bit "
                     "coverage atlas, bytes in Windows-1252",
                     support="codecs/bitmapfont.py (parse_fpsp); "
                             "srcsdk/tests/test_fontexport_psp.py"),
               claim("29 files, 73-270 KB", support="corpus sweep"),
               claim("**Word 0 is `0x915` on 29 of 29** -- a version or magic "
                     "the format states about itself", support="profile.py"),
               claim("Word 1 varies in a narrow band (`0x1c15`-`0x1c22`), "
                     "consistent with a glyph count or a data offset",
                     grade=Grade.INFERRED)],
       links=[link(Edge.ANCESTOR_OF, ".mfn", "PSP fonts, later titles")],
       experiments=[experiment("Treat word 1 as an offset and check what sits "
                               "there. A constant word 0 across 29 files is a "
                               "magic and the format is otherwise unguarded.",
                               cost="low",
                               done="2026-10-23: codecs/bitmapfont.py b1font; "
                                    "word 1 is the length of the glyph block "
                                    "that starts at +0x0C")]),

    _f(".raw", "Headerless PCM sound effects, Xbox", "audio",
       ["Burnout 1"], ["xbox"], Status.MOSTLY, Blocker.NOT_REVISITED,
       # Was (2026-10-23): "**Still open:** the sample rate of 1,392 of 1,464
       # files (the CSV names 72)" and "... mono at 22,050 Hz; the rate is
       # stated by `VAG2BANK.CSV` for 72 of 1,464 files and unmeasured for
       # the rest."
       claims=[claim("**Rate per file since 2026-10-24**, from the executable: `default.xbe` holds 346 44-byte records (the `VAG2BANK.CSV` columns compiled in) naming 345 waves, and its voice routine builds the buffer format from the record's rate. Same records on all four held Xbox builds; 354 of 366 files per build named (243 at 22,050 Hz, 64 at 11,025, 41 at 44,100, 6 others), so a fixed 22,050 played 111 per build at the wrong rate. The 12 unnamed files keep 22,050 and say so. The GameCube twins state other rates for 57 names over byte-identical samples: kept as a counted contradiction.",
                     support="srcsdk/tests/test_pcmraw.py"),
              claim("**Read since 2026-10-23** by `codecs.pcmraw`: signed 16-bit little-endian mono. Entered as NOBODY_LOOKED; the format census of the redesign program measured it and the codec reads every corpus file of it.",
                     support="srcsdk/tests/test_pcmraw.py"),
              claim("**361 files** -- the largest single uncatalogued class the "
                     "sweep found -- 26 MB, all under AUDIO/SFX/",
                     support="corpus sweep"),
               claim("236 distinct 8-byte openings over 361 files and no "
                     "recurring magic: **there is no header**",
                     support="profile.py"),
               claim("Each SFX directory carries a `VAG2BANK.CSV` naming the "
                     "conversion from PS2 `.vag`", support="corpus sweep"),
       ],
       hypotheses=[hypothesis("`.raw` is the Xbox counterpart of PS2 `.vag`: the "
                              "same sample decoded to linear PCM because the "
                              "Xbox has no ADPCM unit to feed",
                              Verdict.OPEN,
                              "The companion CSV is literally named "
                              "`VAG2BANK`. Sample rate and bit depth are "
                              "unmeasured.")],
       links=[link(Edge.PLATFORM_TWIN, ".vag", "PS2 sound effects"),
              link(Edge.PAIRED_WITH, ".csv", "`VAG2BANK.CSV` conversion table")],
       experiments=[experiment("Read `VAG2BANK.CSV` -- it is text, it is in the "
                               "corpus, and it very likely states the sample "
                               "rate and format outright. **The answer to a "
                               "361-file question may be sitting in a 19-file "
                               "spreadsheet nobody opened.**",
                               cost="low", unlocks=[".raw", ".vag"])],
       note="The name is honest and that is exactly why it was skipped: `.raw` "
            "reads as 'nothing to decode'. 361 files is 1.7% of the corpus."),

    _f(".ulw", "8-bit mu-law audio", "audio",
       ["Burnout 1"], ["gc"], Status.KNOWN, Blocker.FOREIGN,
       claims=[claim("32 files, 181 MB, GameCube `files/audio/music/`",
                     support="corpus sweep"),
               claim("21 of 32 open with a run of `0xFF`, and the body is "
                     "dominated by `0x7F`/`0xFF` -- **`0xFF` is silence in 8-bit "
                     "mu-law**", support="profile.py"),
               claim("`.ulw` is the standard, published extension for headerless "
                     "mu-law", grade=Grade.EXTERNAL)],
       links=[link(Edge.PLATFORM_TWIN, ".vag", "PS2 music"),
              link(Edge.PLATFORM_TWIN, ".wav", "Xbox music")],
       note="Identified from first principles in one profiling pass. It had "
            "been sitting in the 'GameCube oddities' tail for two months."),
]


# ---------------------------------------------------------------------------
# PSP and later titles
# ---------------------------------------------------------------------------

_LATER = [
    _f(".hwm", "Wave manifest, high detail (PSP)", "audio",
       ["Burnout Dominator", "Burnout Legends"], ["psp"], Status.KNOWN,
       Blocker.NONE,
       claims=[
           claim("108 `.hwm` and 114 `.swm`, 160-820 bytes, PSP only",
                 support="corpus sweep"),
           claim("**20-byte records, and the file is exactly a whole number of "
                 "them: 222 of 222 files divide evenly by 20**",
                 support="verification over every `.hwm` and `.swm` in the corpus"),
           claim("The u16 at +14 is a **sequential record index** starting at 0 "
                 "-- correct on 222 of 222 files across all 3,075 records",
                 support="same run"),
           claim("The float at +16 is **22050.0 on all 3,075 records** -- the "
                 "sample rate", support="same run"),
           claim("The u16 at +10 is 100 on every record", support="same run"),
           claim("Bytes 0-7 vary per record with no repetition -- an id or hash",
                 grade=Grade.INFERRED, support="same run"),
       ],
       hypotheses=[
           hypothesis("The constant 8-byte prefix `00 01 00 00 44 00 46 AC` "
                      "previously recorded in PSP `.hwd`/`.swd` is an opaque "
                      "platform signature", Verdict.REFUTED,
                      "It is not opaque and it is not a signature. `44 AC` is "
                      "the middle of the little-endian float `0x46AC4400` = "
                      "**22050.0**, the sample rate, straddling the boundary the "
                      "earlier reading cut it on. The 'constant prefix' was a "
                      "record field misaligned by an off-by-two."),
       ],
       links=[link(Edge.INDEXES, ".hdt",
                   "describes the waves inside EA's BNKl bank"),
              link(Edge.PAIRED_WITH, ".hwd", "same stem, PSP audio set"),
              link(Edge.VARIANT_OF, ".swm", "stream rather than high detail")],
       note="**Decoded on 2026-08-01 from a hex dump and one verification "
            "pass.** It had never been entered in any document. The finding "
            "that matters beyond this format is the refutation: a constant "
            "nobody could explain was a well-known value read at the wrong "
            "offset."),

    _f(".swm", "Wave manifest, streamed (PSP)", "audio",
       ["Burnout Dominator", "Burnout Legends"], ["psp"], Status.KNOWN,
       Blocker.NONE,
       claims=[claim("114 files; identical 20-byte record layout to `.hwm`, "
                     "verified in the same run", support="see `.hwm`")],
       links=[link(Edge.VARIANT_OF, ".hwm", "streamed rather than high detail"),
              link(Edge.INDEXES, ".sdt", "describes the streamed bank")],
       note="See `.hwm`."),

    # Was titles Dominator, Legends and Revenge, MOSTLY / NOBODY_LOOKED
    # (superseded 2026-10-23: the census finds `.mfn` on Dominator only).
    _f(".mfn", "Bitmap font, PSP (`FntM`)", "frontend",
       ["Burnout Dominator"], ["psp"],
       Status.MOSTLY, Blocker.NOT_REVISITED,
       claims=[claim("**Still open:** the glyph record's bytes after its box, "
                     "and the 208 bytes after the image on every file, are "
                     "carried with their meaning unmeasured",
                     support="codecs/bitmapfont.py"),
               claim("**Read since 2026-10-23** by `codecs.bitmapfont` "
                     "(`fntm`): the census holds 60 `.mfn`, all Burnout "
                     "Dominator PSP (`PSP_GAME/USRDIR/EACN/fonts/`, 10 on each "
                     "of 6 builds); **54 parse and decode**, 6 are refused (C++ "
                     "source text named `.mfn`). Glyph records are 16 bytes on "
                     "42 files and 12 on 12; the atlas's alpha lies inside the "
                     "glyph boxes, which is the evidence that they are boxes",
                     support="codecs/bitmapfont.py; "
                             "srcsdk/tests/test_bitmapfont.py; format census "
                             "2026-10-23"),
               claim("30 files under `EACN/fonts/`", support="corpus sweep"),
               claim("27 of 30 open with the magic `FntM`, and **`LE word@4 == "
                     "filesize` on all 27** -- the file states its own length",
                     support="profile.py"),
               claim("The other 3 open `// this ` -- they are C++ source "
                     "comments carrying a `.mfn` extension, not fonts",
                     support="profile.py")],
       hypotheses=[hypothesis("All 30 `.mfn` are one format", Verdict.REFUTED,
                              "3 of the 30 are text beginning `// this `. The "
                              "extension names a role, not a layout -- the same "
                              "arrangement `.dat` has.")],
       links=[link(Edge.PLATFORM_TWIN, ".fnt", "Burnout 1 fonts")],
       note="`EACN` is EA Canada middleware, so the font system is shared "
            "with other EA titles rather than being Criterion's."),

    # Was "Bump / normal map, fixed 43008 bytes", SUSPECTED / NOBODY_LOOKED,
    # its first hypothesis OPEN and its experiment queued (superseded
    # 2026-10-23).
    _f(".bum", "Animated bump map, 17 frames (128 x 128 du/dv)", "texture",
       ["Burnout 3", "Burnout Revenge"], ["xbox"], Status.MOSTLY,
       Blocker.NOT_REVISITED,
       claims=[claim("**Still open:** the last 10,240 bytes of each file are "
                     "not read; their layout is unmeasured and they are "
                     "carried", support="codecs/bumpmap.py"),
               claim("**Read since 2026-10-23** by `codecs.bumpmap`: the census "
                     "holds 255 files, `0.bum` to `16.bum` in each of 15 "
                     "Burnout 3 and Revenge Xbox builds, every one 43,008 "
                     "bytes; **255 parse**, 0 refused, 255 previews. (The "
                     "2026-08-01 claim below names them `0.bum` .. `84.bum`; "
                     "the codec's census finds 17 names per build.)",
                     support="codecs/bumpmap.py; srcsdk/tests/test_bumpmap.py"),
               claim("The first 32,768 bytes are a 128 x 128 map of two signed "
                     "bytes per texel (du, dv) in linear rows: vertical "
                     "neighbors differ least at a 256-byte stride (4.6-4.7 "
                     "against 7.7 or more at every other stride tried), and a "
                     "Morton reading doubles the neighbor difference",
                     grade=Grade.INFERRED,
                     support="codecs/bumpmap.py; srcsdk/tests/test_bumpmap.py"),
               claim("**The 17 files of a build are an animation**: "
                     "consecutive frames differ by 3.3-3.4 per component, "
                     "frames six apart by 14.3-15.0",
                     support="srcsdk/tests/test_bumpmap.py"),
               claim("85 files, **every one exactly 43,008 bytes**, in "
                     "`Graphics/` named `0.bum` .. `84.bum`",
                     support="corpus sweep"),
               claim("Named by the Burnout 3 and Revenge executables",
                     support="extension-token scan"),
               claim("The body is small signed values clustered near 0 and +-1 "
                     "-- the profile of surface normals rather than colour",
                     grade=Grade.INFERRED, support="profile.py")],
       hypotheses=[hypothesis("`.bum` is a bump or normal map and 43,008 bytes "
                              "is one fixed texture size plus its mip chain",
                              Verdict.REFUTED,
                              "The bump-map half stands (inferred, "
                              "`codecs/bumpmap.py`: a 128 x 128 du/dv map in "
                              "the first 32,768 bytes); the mip-chain half "
                              "fails. The remaining 10,240 bytes are exactly a "
                              "64 x 64 and a 32 x 32 level by size, but the "
                              "box-filtered 128 x 128 level agrees with this "
                              "file's \"64 x 64 level\" no better than with "
                              "other frames' (8.8 against 8.5-8.8), and the "
                              "region's best row stride is 64 bytes, not 128 "
                              "(2026-10-23). Superseded note: \"A constant "
                              "file size across 85 files is a strong signal; "
                              "the exact dimensions are unmeasured.\""),
                   hypothesis("43,008 = 128x128x2 plus a mip chain at 2 bytes "
                              "per texel (sums to 43,690, which does **not** "
                              "match)", Verdict.REFUTED,
                              "The arithmetic misses by 682 bytes. Recorded so "
                              "the same wrong factorisation is not retried; the "
                              "right one is still open.")],
       links=[link(Edge.PAIRED_WITH, ".txd", "Burnout 3 texture dictionaries")],
       experiments=[experiment("Factor 43,008 (= 2^9 x 84 = 168 x 256) against "
                               "plausible Xbox texture formats and test the "
                               "candidates by rendering one.",
                               cost="medium",
                               done="2026-10-23: codecs/bumpmap.py (128 x 128 "
                                    "du/dv in the first 32,768 bytes; the "
                                    "10,240-byte tail unmeasured)")]),

    # Was "Keyframe sequence", titles Burnout 3 and Legends, ps2 and psp,
    # SUSPECTED / NOBODY_LOOKED (superseded 2026-10-23).
    _f(".kfs", "Slot table of 2,048-byte slots (catalogued as keyframe "
       "sequence; contents unestablished)", "track-logic",
       ["Burnout 3", "Burnout Legends", "Burnout Dominator"],
       ["ps2", "xbox", "psp"], Status.PARTIAL, Blocker.NOT_REVISITED,
       claims=[claim("**Still open:** what the slots hold is not established "
                     "(`codecs.kfs` does not say it is keyframes), and no rule "
                     "over all 62 non-empty files is known for the slot keys",
                     support="codecs/kfs.py"),
               claim("**Read since 2026-10-23** by `codecs.kfs`: 64 files "
                     "(Burnout 3 PS2 18 and Xbox 14, Dominator PSP 12, "
                     "Legends PSP 20), **64 parse**. u32 slot count (100 on 60 "
                     "files, 106 on 2; two files are 8 zero bytes), u32 0, "
                     "then 16-byte slots {u64 key; u32 size, 2048 on every "
                     "slot; u32 offset} whose offsets are the running sum of "
                     "the sizes on 62 of 62. **Every file stops inside its "
                     "last slot**, 1,368, 1,272 or 1,464 bytes short of "
                     "`count x 2048`",
                     support="codecs/kfs.py; srcsdk/tests/test_gen2platforms.py"),
               claim("20 files: `AFTER.KFS`, `INTRO.KFS` and similar under "
                     "`Assets/DATA/`", support="corpus sweep"),
               claim("Word 0 is `0x64` on 16 of 20 and `0x6A` on 2; **2 files "
                     "are 8 bytes long and empty**", support="profile.py"),
               claim("Named by the Burnout 3 and Legends executables",
                     support="extension-token scan")],
       hypotheses=[hypothesis("`KFS` is 'keyframe sequence' and the files drive "
                              "the intro and outro cameras", Verdict.OPEN,
                              "Stem names (`INTRO`, `AFTER`) and the abbreviation "
                              "agree; nothing is decoded.")],
       links=[link(Edge.SUPERSEDED_BY, ".dat",
                   "`lintron.dat`, Burnout 2's level-intro camera")]),

    _f(".icn", "Save icon", "frontend",
       ["Burnout 3", "Burnout Legends", "Burnout Dominator"], ["ps2", "psp"],
       Status.KNOWN, Blocker.NONE,
       claims=[claim("13 files; **12 of 13 are literally PNG** -- magic "
                     "`89 50 4E 47 0D 0A 1A 0A` at +0, 144x80 truecolour, no "
                     "wrapper. All 12 round-trip byte-exact through "
                     "`codecs/png.py`", support="profile.py"),
               claim("The 13th, `SAVEICON.ICN` on Burnout 3's 2004-07-20 "
                     "prototype, is **Sony's PS2 memory-card icon** -- the "
                     "same format 51 corpus `.ico` files carry -- and is read "
                     "by `codecs/icn.py`", support="codecs/icn.py")],
       hypotheses=[hypothesis("`.icn` is a console-specific icon format needing "
                              "a decoder", Verdict.CONFIRMED,
                              "For 1 of 13 it is exactly that, and the decoder "
                              "is `codecs/icn.py`. For the other 12 it is not: "
                              "they are PNG and the SDK already read them."),
                   hypothesis("The 13th is a Windows `.ico`", Verdict.REFUTED,
                              "**Superseded 2026-08-15.** `00 00 01 00` is a "
                              "Windows ICONDIR *and* the PS2 icon's `fileID`. "
                              "An ICONDIR's third u16 is an image count; here "
                              "it is `animShapes`, and the PS2 reading closes "
                              "the file to the byte while an ICO reader's does "
                              "not.")],
       links=[link(Edge.SAME_MAGIC, ".png", "identical, renamed"),
              link(Edge.VARIANT_OF, ".ico", "the same PS2 memory-card icon")],
       note="Two formats under one name, and the earlier reading of the odd "
            "one out was wrong. Four bytes were enough to identify it and not "
            "enough to identify it correctly."),

    # Was "Raw RGBA image, network GUI", MOSTLY / NOBODY_LOOKED (superseded
    # 2026-10-23).
    _f(".rgb", "Raw 640-wide RGB / RGBA background, network GUI", "frontend",
       ["Burnout 3", "Burnout Revenge"], ["ps2"], Status.KNOWN,
       Blocker.NONE,
       claims=[claim("**Read since 2026-10-23** by `codecs.rawrgb`: 45 files "
                     "(16 `BG.RGB`, 16 `BG2.RGB`, 13 `BG_PAL.RGB`), **45 "
                     "parse**, 0 refused. No header; rows of a 640-pixel-wide "
                     "screen, top-down: `BG.RGB` 640 x 448 x 3, `BG_PAL.RGB` "
                     "640 x 512 x 3, `BG2.RGB` 640 x 448 x 4 with PS2 alpha "
                     "(at most 0x80). The depth is chosen by the rows lining "
                     "up (vertical neighbor difference under 3 for the chosen "
                     "depth, over 150 for the rejected one where one fits)",
                     support="codecs/rawrgb.py; srcsdk/tests/test_rawrgb.py"),
               claim("The width of 640 is the only one at which every file's "
                     "rows line up. The 2026-08-01 factorization below "
                     "(width x 480 x 4 bytes) is superseded by it",
                     grade=Grade.INFERRED, support="codecs/rawrgb.py"),
               claim("8 files under `Assets/NETGUI/`, 860,160-1,146,880 bytes",
                     support="corpus sweep"),
               claim("No header: files open with runs of `00` or `FF FF FF 00`",
                     support="profile.py"),
               claim("983,040 = 512 x 480 x 4 and 860,160 = 448 x 480 x 4 -- "
                     "every size factors cleanly as width x 480 x 4 bytes",
                     grade=Grade.INFERRED, support="arithmetic on all 8")],
       links=[link(Edge.CONTAINS, ".pf", "same NETGUI package")],
       note="`NETGUI` is Sony's network GUI middleware shipped inside the "
            "Burnout 3 tree. The images are Criterion's; the framework is not."),

    _f(".pf", "Sony NETGUI package", "container",
       ["Burnout 3", "Burnout Revenge"], ["ps2"], Status.RECOGNISED,
       Blocker.FOREIGN,
       claims=[claim("7 files, `EUROPEAN.PF` and language variants",
                     support="corpus sweep"),
               claim("**`LE word@8 == filesize` on 7 of 7** -- a self-declared "
                     "container length", support="profile.py")],
       links=[link(Edge.CONTAINS, ".rgb", "NETGUI images")],
       note="Sony middleware. Entered because a reader who finds one is "
            "entitled to know it is not ours before spending time on it."),

    _f(".hd", "Sony SPU sound-bank header", "audio",
       ["Burnout 3", "Burnout Revenge"], ["ps2"], Status.KNOWN, Blocker.FOREIGN,
       claims=[claim("3 `.hd` and 3 `.bd`, always paired, under `NETGUI/`",
                     support="corpus sweep"),
               claim("Magic reads `IECSsreV` = **`SCEI` `Vers`** byte-swapped -- "
                     "Sony Computer Entertainment's standard header",
                     support="profile.py"),
               claim("`LE word@28 == filesize` on 3 of 3", support="profile.py")],
       links=[link(Edge.PAIRED_WITH, ".bd", "header/body pair")],
       note="Sony's documented `.hd`/`.bd` SPU bank pair. Not Criterion's."),

    _f(".bd", "Sony SPU sound-bank body", "audio",
       ["Burnout 3", "Burnout Revenge"], ["ps2"], Status.KNOWN, Blocker.FOREIGN,
       claims=[claim("3 files, all exactly 127,536 bytes", support="corpus sweep")],
       links=[link(Edge.PAIRED_WITH, ".hd", "header/body pair")]),

    _f(".big", "EA BIGF archive", "container",
       ["Burnout 3", "Burnout Revenge", "Burnout Dominator"], ["psp"],
       Status.RECOGNISED, Blocker.NOT_REVISITED,
       claims=[claim("9 files, `EACN/bundle.big` and similar",
                     support="corpus sweep"),
               claim("Magic `BIGF` on 9 of 9 and **`LE word@4 == filesize` on 9 "
                     "of 9**", support="profile.py"),
               claim("`BIGF` is EA's long-published archive format",
                     grade=Grade.EXTERNAL)],
       links=[link(Edge.CONTAINS, ".mfn", "EACN fonts live inside")],
       experiments=[experiment("Write the 20-line BIGF directory reader. It is a "
                               "published format and it is the only thing "
                               "standing between the SDK and the contents of "
                               "`EACN/`.", cost="low", unlocks=[".mfn"])],
       note="**EA tooling, not Criterion's** -- one of the few places the "
            "corpus shows the parent publisher's pipeline reaching into a "
            "Criterion build."),

    # Was "DS track package (`RACE`)", RECOGNISED / NOBODY_LOOKED (superseded
    # 2026-10-23).
    _f(".ngp", "DS track package (race layouts)", "ds-port",
       ["Burnout Legends"], ["ds"], Status.MOSTLY, Blocker.NOT_REVISITED,
       claims=[claim("**Decoded 2026-12-23** from the ARM9 loader and the "
                     "readers of each part (`model.dsraces`): four "
                     "1,204-byte race layouts (word 0 is their count), and "
                     "the routes, road widths, traffic paths with their "
                     "vehicle, camera flights, pickups, crash ends, and road "
                     "objects they name. Every byte of 24 of 24 files is "
                     "owned. The third header line is 8-byte width pairs, "
                     "not points, which corrects the reading below",
                     support="model/dsraces.py; srcsdk/tests/test_dsraces.py"),
               claim("**Still open:** the path a crash names at +0x16C; the "
                     "loader rebases it and no reader of it was found",
                     support="model/dsraces.py"),
               claim("**Read since 2026-10-23** by `codecs.dsdata` (`ds-ngp`): "
                     "24 of 24 parse and validate. A version-like word (4), "
                     "`char name[128]` (\"RACE NORMALE\" on 24 of 24), a "
                     "count, two words, three header polylines, then `count` "
                     "lettered polylines; a polyline is points x {s32 x, y, "
                     "z} in 20.12 fixed point. Every polyline ends inside the "
                     "file, and the first lettered one starts where the first "
                     "header polyline ends on 23 of 24 (`riviera` puts it "
                     "first in the file)",
                     support="codecs/dsdata.py; srcsdk/tests/test_dsdata.py"),
               claim("24 files; word 0 is 4 and bytes 4-7 are the ASCII tag "
                     "`RACE` on **24 of 24**", support="profile.py")],
       links=[link(Edge.PAIRED_WITH, ".eff", "same DS track directories")],
       note="A third DS container magic, alongside `0x87654321` and "
            "`0x12345678`. It is a port and never speaks for the engine."),

    # Was "DS per-track record table", SUSPECTED / NOBODY_LOOKED (superseded
    # 2026-10-23).
    _f(".rgd", "DS track grid with stencils", "ds-port",
       ["Burnout Legends"], ["ds"], Status.MOSTLY, Blocker.NOT_REVISITED,
       claims=[claim("**Decoded 2026-12-23**: a cell is 7,200 world units "
                     "on a side and its number is a record of the file "
                     "beside it, the display list of `l1.lst` for `l1.rgd` "
                     "and the ground record of `l2.nob` for `l2.rgd`, each "
                     "once on 24 of 24 pairs (ARM9 020342C0, 02036680). A "
                     "stencil lists the cells to draw for one of 16 camera "
                     "headings (0203438C)", support="codecs/dsdata.py; "
                     "srcsdk/tests/test_dstrack.py"),
               claim("**Still open:** no reader of an `.rgd` file's own "
                     "stencils was found; the game draws with `cone.con`'s",
                     support="codecs/dsdata.py"),
               claim("**Read since 2026-10-23** by `codecs.dsdata` "
                     "(`ds-grid`): 48 of 48 parse and validate. u16 width, "
                     "u16 height (the \"two u16 values\" below), the "
                     "stencils' offset (76, the `0x4C` below), the grid "
                     "offset, 16 stencil offsets, 16 stencils {u16 n, n x (s8 "
                     "dx, s8 dy)}, then width x height u16 cells. The "
                     "stencils run exactly to the grid offset and the grid "
                     "fills the file to its last byte; every non-empty cell "
                     "has a distinct number (0xFFFF empty), and the grid's "
                     "outline is the track seen from above",
                     support="codecs/dsdata.py; srcsdk/tests/test_dsdata.py"),
               claim("48 files, 3.4-8.0 KB; word 1 is `0x4C` = 76 on 12 of 12 "
                     "distinct openings sampled", support="profile.py"),
               claim("Word 0 is two u16 values that vary per file",
                     grade=Grade.INFERRED)],
       links=[link(Edge.PAIRED_WITH, ".ngp", "same DS track directories")]),

    _f(".des", "PSP asset descriptor", "container",
       ["Burnout Legends"], ["psp"], Status.SUSPECTED, Blocker.NOBODY_LOOKED,
       claims=[claim("7 files, named `<something>.BIN.DES` -- a **suffix on an "
                     "existing filename**, not a replacement extension",
                     support="corpus sweep"),
               claim("Word 0 is 9 on 5 files and 4 on 2", support="profile.py"),
               claim("No PSP executable names `.des`",
                     support="extension-token scan")],
       hypotheses=[hypothesis("`.DES` is a build-time descriptor emitted beside "
                              "each `.BIN` and never read at runtime -- the same "
                              "situation as `.sid`", Verdict.OPEN,
                              "The double extension and the absent code path "
                              "both point that way.")],
       links=[link(Edge.PAIRED_WITH, ".bin", "same stem plus `.DES`")]),
]


# ---------------------------------------------------------------------------
# Formats whose identity was wrong, or whose extension is not a format at all.
# These are the entries that stop an afternoon being spent twice.
# ---------------------------------------------------------------------------

_TRAPS = [
    _f(".xma", "IOP link map (text)", "executable",
       ["Burnout 2"], ["ps2"], Status.KNOWN, Blocker.MISNAMED,
       claims=[claim("5 files, `Assets/IOP/B2STRE~1.XMA` and similar",
                     support="corpus sweep"),
               claim("**All 5 are text beginning `# Link m`** -- they are linker "
                     "map files", support="profile.py")],
       hypotheses=[hypothesis("`.xma` is Xbox Media Audio", Verdict.REFUTED,
                              "The files are ASCII link maps on a PlayStation 2 "
                              "disc. The extension collides with Microsoft's "
                              "audio format and means something else entirely. "
                              "It is almost certainly a truncated 8.3 filename "
                              "(`B2STRE~1`), so the real extension is longer.")],
       links=[link(Edge.SAME_MAGIC, ".map", "the same linker output")],
       note="**A format the SDK would have mis-shelved into the audio "
            "workstream on sight.** These are IOP module link maps, which makes "
            "them evidence about the executable, not about sound."),

    _f(".ast", "Externalized assert table (conditions and messages)",
       "authoring",
       ["Burnout 3"], ["ps2"], Status.KNOWN, Blocker.MISNAMED,
       claims=[claim("2 files, `B3DEBUG.AST` (129,666 B) and `B3INTERN.AST` "
                     "(134,610 B), on the 2004-06-08 Burnout 3 prototype",
                     support="corpus sweep; re-counted 2026-09-03 over the "
                             "69,244-file corpus walk — 2 `.ast`, both there"),
               claim("Both open with the ASCII bytes `lnValue != R`",
                     support="profile.py; hex dump 2026-09-03"),
               claim("**Layout: NUL-terminated ASCII strings padded to a "
                     "4-byte boundary, no header and no index.** Measured "
                     "2026-09-03: every record start is `% 4 == 0` on "
                     "**3,541 of 3,541** records in `B3DEBUG.AST` and "
                     "**3,669 of 3,669** in `B3INTERN.AST`",
                     support="split-on-NUL probe, both files, whole file"),
               claim("The strings are `assert()` **conditions and messages** "
                     "from the build, externalized out of the image — "
                     "**67.8% / 68.5%** of records carry a C operator or a "
                     "call, and the rest are message text such as "
                     "*\"Can't find air ram wave\"*. Distinct: 2,033 + 2,145, "
                     "**2,243 in union**. A `\\bk[a-z]?[A-Z]\\w*` scan finds "
                     "192 constant-shaped identifiers in union — a looser net "
                     "than §4.1's **165 named constants**, and quoted here as "
                     "an upper bound rather than as a competing figure",
                     support="same probe; corroborates "
                             "`DEBUG_COVERAGE_MATRIX.md` §4.1 (2026-08-04) and "
                             "`COMPATIBILITY_CORPUS.md` §I2 (2026-07-25)")],
       hypotheses=[hypothesis("`.ast` is Nintendo's AST audio stream format",
                              Verdict.REFUTED,
                              "The files are text, on a PS2 disc, in a build "
                              "named `B3DEBUG`. Nintendo's AST is big-endian "
                              "binary with a `STRM` magic."),
                   hypothesis("The files are a **value dump** and name Value "
                              "Database parameters directly",
                              Verdict.REFUTED,
                              "**Refuted 2026-08-04, re-checked 2026-09-03.** "
                              "The identification came from the first eight "
                              "bytes: `lnValue` is Criterion Hungarian for a "
                              "*local int* in the asserting function, and the "
                              "first record in full is "
                              "`lnValue != RwInt32MINVAL` — a comparison, not "
                              "a dumped value. Two thirds of the records carry "
                              "an operator or a call, and the parameter names "
                              "are not there: **0 of the 430** names in "
                              "`VALUE_DATABASE_SINGLES.csv` + "
                              "`VALUE_DATABASE_TABLES.csv` appear among the "
                              "**2,741 distinct identifiers** in the two files "
                              "(measured 2026-09-03). Those 430 are Burnout "
                              "**2**'s database against a Burnout **3** disc, "
                              "so the negative is weaker than it looks — it is "
                              "the only parameter list the project holds. What "
                              "the files do name is members, enums and engine "
                              "limits.")],
       links=[link(Edge.PAIRED_WITH, ".map",
                   "the three B3 link maps sit beside them on the same disc")],
       note="A **debug-build leftover on a shipping prototype disc**, which is "
            "the most informative kind of accident. Because Burnout 3 has no "
            "type-bearing executable anywhere in the corpus, these two files "
            "are the only source of Generation 2 member and enum names."
            "\n\n"
            "**Corrected 2026-09-03.** This record was labelled *\"Value-dump "
            "text (`lnValue`)\"*, sat at `Status.RECOGNISED`, linked "
            "`PAIRED_WITH .xml` *\"the Value Database as text\"*, and carried "
            "the open experiment *\"Read `B3DEBUG.AST` end to end. It is 130 KB "
            "of text emitted by a debug build and it very likely names Value "
            "Database parameters directly.\"* (cost low, unlocks `.xml`, "
            "`.bin`). Kept because the prediction is instructive: the "
            "experiment was **run on 2026-08-04** and the prediction was "
            "**wrong**. Every *claim* the record carried was true — 2 files, "
            "~130 KB each, opening with `lnValue ` — and the *label* built on "
            "them was not, because eight bytes identified the format. The "
            "answer lived in `DEBUG_COVERAGE_MATRIX.md` §4.1 for a month and "
            "nothing connected the two."
            "\n\n"
            "**Two counts are in circulation and both are now accounted "
            "for.** §4.1 reports 3,450 / 3,605 assert expressions and "
            "2,032 / 2,144 / 2,242 distinct; the 2026-09-03 split-on-NUL probe "
            "gets 3,541 / 3,669 records and 2,033 / 2,145 / 2,243 distinct. The "
            "totals differ because §4.1 counted *expressions* and the probe "
            "counts *every string*, messages included — two definitions, both "
            "stated, and `ENGINE_SYMBOL_MAP.md` already carries the probe's "
            "3,541. The distinct counts differ by exactly **+1 in all three "
            "places**, and recomputing five ways reproduces §4.1 on exactly "
            "one: **skipping the first record**. That record is "
            "`lnValue != RwInt32MINVAL`, it occurs once per file, and it is "
            "the string this registry named the whole format after. The "
            "corrected distinct figures are 2,033 / 2,145 / **2,243**."),

    _f(".pls", "Developer path leftover (52 bytes)", "authoring",
       ["Burnout 3"], ["ps2"], Status.KNOWN, Blocker.NONE,
       claims=[claim("1 file, `Assets/DATA/DEFAULT.PLS`, **52 bytes**",
                     support="corpus sweep"),
               claim("Contents begin `D:\\alien` -- an absolute path on a "
                     "developer's own machine", support="profile.py"),
               claim("No executable names `.pls`",
                     support="extension-token scan")],
       note="Closed. It is one line of text naming a drive letter. Recorded "
            "because 'we already checked, it is 52 bytes of somebody's path' is "
            "a useful thing for the registry to be able to say."),

    _f(".ccz", "Disc-authoring script (text)", "authoring",
       ["Burnout 3"], ["ps2"], Status.KNOWN, Blocker.NONE,
       claims=[claim("1 file, `B3MSDEMO.CCZ`, 43 KB", support="corpus sweep"),
               claim("Text beginning `CD/DVD-R`", support="profile.py")],
       note="A mastering script left on the demo disc. It describes the disc "
            "layout in the authoring tool's own words."),

    _f(".old", "Backup suffix -- not a format", "container",
       ["Burnout 1", "Burnout 2", "Burnout 3"], ["ps2", "gc", "xbox"],
       Status.UNCLASSIFIABLE, Blocker.NONE,
       claims=[claim("5 files, and **5 different formats**: one PNG, one ELF, "
                     "one Windows ICO and two others",
                     support="profile.py over all 5")],
       hypotheses=[hypothesis("`.old` names a format", Verdict.REFUTED,
                              "Five files, five unrelated magics. It is a "
                              "rename suffix. The SDK must strip it and "
                              "re-identify by content, exactly as it does for "
                              "`.dat`.")],
       note="Entered so the identification path handles it rather than "
            "reporting five mysteries."),

    _f(".ps2", "Burnout 2 frontend package", "frontend",
       ["Burnout 2"], ["ps2"], Status.RECOGNISED, Blocker.NOBODY_LOOKED,
       claims=[claim("7 files, `FRONTEND.PS2`, 2.7-4.6 MB",
                     support="corpus sweep"),
               claim("Word 0 is 6 on 6 of 7", support="profile.py"),
               claim("**`frontend.gcn` on GameCube opens with the identical "
                     "word 0 = 6** -- the extension is the platform name and the "
                     "format is shared", support="profile.py")],
       links=[link(Edge.PLATFORM_TWIN, ".gcn", "same format, GameCube"),
              link(Edge.PAIRED_WITH, ".grd", "same Frontend directory")],
       note="**The extension is the platform, not the format.** Anything that "
            "keys formats by extension will see two mysteries where there is "
            "one format."),

    _f(".gcn", "Burnout 2 frontend package, GameCube", "frontend",
       ["Burnout 2"], ["gc"], Status.RECOGNISED, Blocker.NOBODY_LOOKED,
       claims=[claim("1 file, `Assets/Frontend/frontend.gcn`, 2.9 MB; word 0 "
                     "is 6, matching `FRONTEND.PS2`", support="profile.py")],
       links=[link(Edge.PLATFORM_TWIN, ".ps2", "same format, PS2")]),

    _f(".grd", "Burnout 2 frontend global data", "frontend",
       ["Burnout 2"], ["gc"], Status.UNKNOWN, Blocker.NO_SAMPLES,
       claims=[claim("**1 file in the entire corpus**, "
                     "`Assets/Frontend/global.grd`, 509,952 bytes, GameCube only",
                     support="corpus sweep"),
               claim("Opens with zeros; no magic", support="profile.py"),
               claim("Named by the Burnout 2 executable",
                     support="extension-token scan")],
       links=[link(Edge.PAIRED_WITH, ".gcn", "same directory")],
       note="A single specimen with no PS2 or Xbox counterpart to diff "
            "against. **This is a genuine `NO_SAMPLES` blocker, not neglect** -- "
            "the distinction the registry exists to preserve."),
]


# ---------------------------------------------------------------------------
# The residue the hunt reported once the traps above were entered. These are
# mostly small, and several are genuinely somebody else's — but every one is
# entered, because the hunt's contract is that its undiscovered list reaches
# zero and an extension nobody bothered to write down would keep it non-empty
# forever.
# ---------------------------------------------------------------------------

_RESIDUE = [
    _f(".dat", "Extension carrying at least six formats", "container",
       ["Burnout 1", "Burnout 2", "Burnout 3", "Burnout Dominator",
        "Burnout Legends", "Burnout Revenge"],
       ["ps2", "gc", "xbox", "psp", "x360"], Status.UNCLASSIFIABLE,
       Blocker.NONE, first_seen="2026-07-29",
       claims=[claim("**1,578 files, 6.5 GB, 39 builds -- the largest class in "
                     "the corpus** and nearly a third of its bytes",
                     support="corpus sweep 2026-08-01"),
               claim("349 distinct leading words over 1,578 files",
                     support="hunt census"),
               claim("`core.formats.stem_role` resolves them by **filename "
                     "stem**: `static.dat` is Burnout 3's `.pss`, "
                     "`streamed.dat` its `.psw`, plus `enviro`, `propinst`, "
                     "`dreplay{n,p}`, `lintro{n,p}`, `Ghost`, `Crash%03d` and "
                     "`Replay`", support="core.formats._BY_STEM")],
       hypotheses=[hypothesis("`.dat` names a format", Verdict.REFUTED,
                              "Six distinct roles resolve from the stem and the "
                              "leading words agree with none of each other. The "
                              "engine addresses these by name, so the SDK must "
                              "too -- which is why `describe()` tries the stem "
                              "before the extension.")],
       links=[link(Edge.CONTAINS, ".pss", "`static.dat` is this role in B3+"),
              link(Edge.CONTAINS, ".psw", "`streamed.dat` is this role in B3+")],
       note="Entered as `UNCLASSIFIABLE` rather than left out. **The answer to "
            "'what is `.dat`?' is 'that is the wrong key', and the registry has "
            "to be able to say so** -- otherwise the hunt reports 1,578 files "
            "as undiscovered every run and the real holes drown."),

    _f(".bin", "Extension carrying at least seven formats", "container",
       ["Burnout 1", "Burnout 2", "Burnout 3", "Burnout Dominator",
        "Burnout Legends", "Burnout Revenge"],
       ["ps2", "gc", "xbox", "psp", "x360"], Status.UNCLASSIFIABLE,
       Blocker.NONE, first_seen="2026-07-29",
       claims=[claim("587 files, 1.1 GB, across 48 build directories -- more "
                     "builds than any other extension",
                     support="corpus sweep 2026-08-01"),
               claim("97 distinct leading words", support="hunt census"),
               claim("Resolves by stem into `loadsc`, `rk__v*` (magic `@y0&`), "
                     "`vlist`, `tlist`, `stagehed`, `prgdata`, `vdb` and `boot`",
                     support="core.formats._BY_STEM")],
       hypotheses=[hypothesis("`.bin` names a format", Verdict.REFUTED,
                              "Same situation as `.dat`, with seven roles. "
                              "`vdb.bin` alone is the Value Database.")],
       links=[link(Edge.CONTAINS, ".xml", "`vdb.bin` is `vdb.xml` compiled")],
       note="See `.dat`."),

    _f(".map", "Linker map", "executable",
       ["Burnout 1", "Burnout 2", "Burnout 3"], ["ps2"], Status.KNOWN,
       Blocker.NONE, first_seen="2026-07-24",
       claims=[claim("38 files, 20 MB, beside the PlayStation executables",
                     support="corpus sweep"),
               claim("Read by `bin.linkmap`, which the project has used to "
                     "recover function names since the DWARF workstream",
                     support="srcsdk/bin/linkmap.py")],
       hypotheses=[hypothesis("All 38 `.map` files share one dialect",
                              Verdict.REFUTED,
                              "Burnout 3's `.MAP` files are binary where "
                              "Burnout 1's and 2's are text -- three dialects "
                              "are on record. See `three-linkmap-dialects`.")],
       links=[link(Edge.SAME_MAGIC, ".xma", "IOP link maps, same tool")],
       note="Covered by a reader the SDK already has; it was invisible to the "
            "hunt only because `core.formats` catalogues *assets* and a link "
            "map is evidence about an executable."),

    _f(".xbe", "Xbox executable", "executable", ["Burnout 1", "Burnout 2",
       "Burnout 3", "Burnout Revenge"], ["xbox"], Status.KNOWN, Blocker.NONE,
       first_seen="2026-07-24",
       claims=[claim("34 files across 18 builds, including development builds "
                     "under their own names (`b2_dxbox.xbe`, `b2_xbox.xbe`)",
                     support="corpus sweep"),
               claim("Opened by `bin.container`; the certificate can lie and "
                     "the entry point must be de-obfuscated to identify a build",
                     support="xbe-certificate-can-lie")],
       links=[link(Edge.PLATFORM_TWIN, ".elf", "PS2"),
              link(Edge.PLATFORM_TWIN, ".dol", "GameCube"),
              link(Edge.PLATFORM_TWIN, ".xex", "Xbox 360")]),

    _f(".elf", "PlayStation 2 executable", "executable",
       ["Burnout 1", "Burnout 2", "Burnout 3", "Burnout Revenge"], ["ps2"],
       Status.KNOWN, Blocker.NONE, first_seen="2026-07-24",
       claims=[claim("43 files across 16 builds; opened by `core.executable`, "
                     "not by a codec", support="corpus sweep"),
               claim("Three Burnout 2 prototypes carry **DWARF-1**, which is "
                     "the project's reference evidence",
                     support="dwarf1-workstream")],
       links=[link(Edge.PLATFORM_TWIN, ".xbe", "Xbox"),
              link(Edge.PLATFORM_TWIN, ".dol", "GameCube"),
              link(Edge.PLATFORM_TWIN, ".xex", "Xbox 360")],
       note="**Entered to restore platform neutrality.** `.xbe`, `.dol` and "
            "`.xex` were registered and `.elf` was not, because the catalogue "
            "already named it -- and the asymmetry was invisible until the "
            "Explain facet made registry membership gate a tab. "
            "`test_visibility` caught it: an ELF lit five tabs where an XBE and "
            "a DOL lit six. A knowledge store that covers three of four "
            "platforms is a platform special-case wearing a data shape."),

    _f(".dol", "GameCube executable", "executable",
       ["Burnout 1", "Burnout 2"], ["gc"], Status.KNOWN, Blocker.NONE,
       first_seen="2026-07-24",
       claims=[claim("4 files; opened by `bin.container`", support="corpus sweep")],
       links=[link(Edge.PLATFORM_TWIN, ".xbe", "Xbox")]),

    _f(".xex", "Xbox 360 executable", "executable", ["Burnout Revenge"],
       ["x360"], Status.KNOWN, Blocker.NONE, first_seen="2026-07-24",
       claims=[claim("5 files; **magic `XEX2` on 5 of 5**", support="hunt census")],
       links=[link(Edge.PLATFORM_TWIN, ".xbe", "Xbox")]),

    _f(".nds", "Nintendo DS ROM", "ds-port", ["Burnout Legends"], ["ds"],
       Status.RECOGNISED, Blocker.FOREIGN, first_seen="2026-07-29",
       claims=[claim("20 files; 18 carry the `0x87654321` container magic and "
                     "are *assets*, while `root/ftc/rom.nds` at 33 MB is an "
                     "actual ROM", support="corpus sweep + hunt census"),
               claim("The nine `loading_N.nds` are **screen bitmaps**: each "
                     "decompresses to 98,308 bytes -- a 4-byte header and "
                     "256 x 192 x 2, one full DS screen of 16-bit pixels",
                     support="LZSS implemented and run; 1,212 of 1,212 "
                             "containers in this family decompress to exactly "
                             "their declared size")],
       hypotheses=[hypothesis("Every `.nds` in the corpus is a ROM",
                              Verdict.REFUTED,
                              "18 of 20 are DS asset containers that happen to "
                              "share the extension. Only the 33 MB file is a "
                              "ROM. The extension names neither reliably."),
                   hypothesis("`loading_N.nds` is video or a second ROM",
                              Verdict.REFUTED,
                              "Both readings are invited by the name and both "
                              "are wrong: the payload is 256 x 192 x 2 bytes "
                              "of 16-bit pixels behind a 4-byte header, and "
                              "the DS port's video is the twelve `.mvi` "
                              "(4X Technologies 4XM), which carry no "
                              "`0x87654321` head at all.")],
       links=[link(Edge.SAME_MAGIC, ".eff", "the `0x87654321` container")]),

    _f(".sys", "PlayStation save-icon descriptor", "frontend",
       ["Burnout 1", "Burnout 2", "Burnout 3", "Burnout Dominator",
        "Burnout Revenge"], ["ps2"], Status.KNOWN, Blocker.FOREIGN,
       claims=[claim("23 files, **every one exactly 964 bytes**, all named "
                     "`ICON.SYS`", support="hunt census"),
               claim("Sony's documented memory-card icon descriptor",
                     grade=Grade.EXTERNAL)],
       links=[link(Edge.PAIRED_WITH, ".ico", "the icon geometry it describes")]),

    _f(".sfo", "PSP parameter file (PARAM.SFO)", "frontend",
       ["Burnout Dominator", "Burnout Legends"], ["psp"], Status.KNOWN,
       Blocker.FOREIGN,
       claims=[claim("11 files, 472-2,080 bytes", support="hunt census"),
               claim("Sony's documented PSP metadata format; carries the title "
                     "and disc identifier", grade=Grade.EXTERNAL)],
       note="Foreign, but **evidentially valuable**: it states a build's own "
            "title and serial, which the accession protocol treats as a name "
            "witness."),

    # Was titles Dominator and Revenge, SUSPECTED / NOBODY_LOOKED (superseded
    # 2026-10-23: the census finds `.idx` on Dominator only).
    _f(".idx", "PSP localisation string index", "frontend",
       ["Burnout Dominator"], ["psp"], Status.KNOWN,
       Blocker.NONE,
       claims=[claim("**Read since 2026-10-23** by `codecs.textindex` "
                     "(`strindex`): 12 files, all Burnout Dominator PSP "
                     "(`EACN/Locale/string.idx` and its `TRC/` copy on each of "
                     "6 builds), **12 parse**. u32 0x20040519 on every file "
                     "(meaning unmeasured; it reads as a date), u32 entry "
                     "count, then {u32 key, u32 value} with the keys strictly "
                     "ascending; that the keys are hashes of string names is "
                     "inferred from their spread",
                     support="codecs/textindex.py; "
                             "srcsdk/tests/test_textindex.py; format census "
                             "2026-10-23"),
               claim("**The values index the sibling `English.loc`**: they are "
                     "exactly 0..n-1 for the n strings `codecs.loch` reads "
                     "from that file, on every `string.idx` with an "
                     "`English.loc` beside it (at least 10)",
                     support="srcsdk/tests/test_loch.py"),
               claim("6 files, 424-4,496 bytes, `EACN/Locale/string.idx`",
                     support="corpus sweep")],
       links=[link(Edge.INDEXES, ".loc", "the localisation table")],
       note="Named for its role by its own path. Small, and almost certainly "
            "solved by whoever next opens `.loc`."),

    _f(".bnr", "GameCube disc banner", "frontend",
       ["Burnout 1", "Burnout 2"], ["gc"], Status.KNOWN, Blocker.FOREIGN,
       claims=[claim("3 files, `opening.bnr`", support="corpus sweep"),
               claim("Nintendo's documented banner format",
                     grade=Grade.EXTERNAL)]),

    # Was "DS font page", SUSPECTED / NOBODY_LOOKED (superseded 2026-10-23).
    _f(".pag", "DS font page, read as a 256-color palette", "ds-port",
       ["Burnout Legends"], ["ds"],
       Status.MOSTLY, Blocker.NOT_REVISITED,
       claims=[claim("**Still open:** which tiles the palette colors; the "
                     "font pages' tiles are not identified, and that the "
                     "palette is the font's is inferred from the name",
                     support="codecs/dscontainer.py; codecs/bitmapfont.py"),
               claim("**Read since 2026-10-23** by `codecs.dscontainer` "
                     "(`ds-gfx`, the owner) and `codecs.bitmapfont` (`dspag`, "
                     "weak): 4 of 4 parse as 256 BGR555 colors, and both "
                     "readers read the same 256 words on 4 of 4. The 512 "
                     "bytes are read as a palette from size and content "
                     "(inferred); the inferred tile reading below is "
                     "superseded by it",
                     support="srcsdk/tests/test_dscontainer.py; "
                             "srcsdk/tests/test_bitmapfont.py"),
               claim("4 files, **all exactly 512 bytes**, named "
                     "`font8x16.pag` and similar", support="hunt census"),
               claim("512 bytes is exactly 2 x 8x8 4bpp DS tiles, matching the "
                     "`.char` entry's arithmetic", grade=Grade.INFERRED)],
       links=[link(Edge.PAIRED_WITH, ".char", "DS tile data, same size")]),

    # Was "DS per-object record table", RECOGNISED / NOBODY_LOOKED
    # (superseded 2026-10-23).
    _f(".con", "DS grid with cone stencils (`cone.con`)", "ds-port",
       ["Burnout Legends"],
       ["ds"], Status.MOSTLY, Blocker.NOT_REVISITED,
       claims=[claim("**Still open:** what the cells and the cone stencils are "
                     "for; \"16 headings\" is inferred from the stencils' "
                     "shapes, not measured", support="codecs/dsdata.py"),
               claim("**Read since 2026-10-23** by `codecs.dsdata` "
                     "(`ds-grid`): 2 of 2 parse and validate, as `.rgd`'s grid "
                     "layout with **one byte per cell where `.rgd` has two**; "
                     "its 16 stencils are cones at 16 rotations. The claim "
                     "below that `.con` is `.rgd` under another name holds for "
                     "the header and not for the cell width",
                     support="codecs/dsdata.py; srcsdk/tests/test_dsdata.py"),
               claim("2 files, `cone.con`, **both exactly 5,360 bytes**",
                     support="hunt census"),
               claim("Magic `2A 00 1A 00 4C 00 00 00` -- **the same shape as "
                     "`.rgd`**, whose files carry `<u16> <u16> 0x0000004C`. "
                     "`.con` is `.rgd` under a role-specific name.",
                     support="hunt census cross-read")],
       links=[link(Edge.SAME_MAGIC, ".rgd", "identical header shape")],
       note="**Found by the hunt, not by a person.** The tool printed `.con`'s "
            "constant magic next to `.rgd`'s and the match was visible without "
            "anyone looking for it. That is the argument for reporting a "
            "constant magic on every finding."),

    # Was "DS localisation blob", RECOGNISED / NOBODY_LOOKED (superseded
    # 2026-10-23: the file is a DS ROM image, not a localisation table).
    _f(".srl", "DS ROM image inside the cartridge (`bol.srl`)", "ds-port",
       ["Burnout Legends"], ["ds"],
       Status.KNOWN, Blocker.NONE,
       claims=[claim("**Read since 2026-10-23** by `codecs.dsdata` (`ds-srl`): "
                     "2 of 2 parse. A complete DS ROM image, title `Burnout "
                     "DS`, game code `NTRJ`: header CRC valid, ARM9, ARM7 and "
                     "a banner, no filesystem. The banner's icon and titles "
                     "are decoded; the code is listed, not disassembled",
                     support="codecs/dsdata.py; srcsdk/tests/test_dsdata.py"),
               claim("It is the single-card download-play child program: a "
                     "ROM inside the cartridge's own `game_data`, with no "
                     "files of its own",
                     grade=Grade.INFERRED, support="codecs/dsdata.py"),
               claim("2 files, `bol.srl`, **both exactly 2,282,184 bytes**",
                     support="hunt census"),
               claim("**Opens with the literal ASCII `Burnout `** -- the only "
                     "file in the corpus whose magic is the game's own name",
                     support="hunt census")],
       note="**Superseded 2026-10-23:** the note below read the file as a "
            "localisation candidate; it is a ROM image, so the note's argument "
            "about languages no longer applies. 2026-08-01 note: "
            "Identical size in the NTSC-U and PAL DS builds despite being a "
            "plausible localisation candidate, which argues it holds *all* "
            "languages rather than one."),

    _f(".bun", "IOP module bundle (NFS Underground)", "container",
       ["Burnout 3"], ["ps2"], Status.RECOGNISED, Blocker.FOREIGN,
       claims=[claim("2 files, `Assets/NFSUNDER/IRX281A.BUN`",
                     support="corpus sweep"),
               claim("Word 0 is `0x0003B400` on both", support="profile.py"),
               claim("Named by the Burnout 3 executable",
                     support="extension-token scan")],
       links=[link(Edge.CONTAINS, ".irx", "IOP modules")],
       note="**A Need For Speed Underground directory inside a Burnout 3 "
            "prototype.** Foreign to Criterion but not to the disc, and "
            "evidence about EA's shared IOP tooling."),

    _f(".db", "Network configuration (text)", "parameters", ["Burnout 3"],
       ["ps2"], Status.PARTIAL, Blocker.NO_SAMPLES,
       claims=[claim("**1 file**, `Assets/NETWORK/NET.DB`, 713 bytes",
                     support="corpus sweep"),
               claim("Named by the Burnout 2, 3 and Revenge executables, but "
                     "the file ships on only one prototype",
                     support="extension-token scan")],
       note="A format the code has always known and the discs almost never "
            "carry. One 713-byte specimen is not enough to generalise from."),

    # Was "Xbox 360 save image", x360 only, SUSPECTED / NOBODY_LOOKED, "1 file,
    # `Assets/data/mem/saveimage.xbx`, exactly 4,096 bytes" (hunt census).
    _f(".xbx", "Xbox save image", "frontend", ["Burnout Revenge"],
       ["xbox", "x360"], Status.KNOWN, Blocker.NONE,
       claims=[claim("10 files, **one content** (3 Xbox, 7 Xbox 360 builds): "
                     "the original Xbox's `XPR0`, one 64x64 DXT1 texture; "
                     "read, rebuilt byte-exact 10/10 and PNG-editable by "
                     "`codecs/xbx.py`", support="test_xbx")],
       links=[link(Edge.VARIANT_OF, ".icn", "save icon, another platform")]),

    _f(".pfr", "Bitstream Font Fusion font", "frontend", ["Burnout Revenge"],
       ["ps2"], Status.RECOGNISED, Blocker.FOREIGN,
       claims=[claim("1 file, `Assets/EACN/05_BODY.PFR`, beside "
                     "`05_BODY.TTF`", support="corpus sweep"),
               claim("`.pfr` is Bitstream's Portable Font Resource, a published "
                     "format, and it sits beside the TrueType original",
                     grade=Grade.EXTERNAL)],
       links=[link(Edge.PAIRED_WITH, ".ttf", "same stem, the source font")]),

    _f(".new", "Backup suffix -- not a format", "container", ["Burnout 3"],
       ["xbox"], Status.UNCLASSIFIABLE, Blocker.NONE,
       claims=[claim("1 file, `Data/EA_Games.xmv.new` -- a suffix on a `.xmv`",
                     support="corpus sweep")],
       links=[link(Edge.VARIANT_OF, ".old", "the same kind of rename suffix")],
       note="See `.old`. Strip and re-identify by content."),

    _f(".jbf", "Paint Shop Pro browser cache", "foreign", ["Burnout 1"],
       ["gc"], Status.KNOWN, Blocker.FOREIGN,
       claims=[claim("1 file, `files/misc/pspbrwse.jbf`, 5,049 bytes",
                     support="corpus sweep"),
               claim("`pspbrwse.jbf` is Paint Shop Pro's thumbnail cache, "
                     "written automatically when a directory is browsed",
                     grade=Grade.EXTERNAL)],
       note="**An artist's image browser left a cache file on a GameCube "
            "prototype.** Worthless as a format and genuinely interesting as "
            "evidence: it dates a directory and names a tool in Criterion's "
            "art pipeline. It holds a small JPEG of each picture that was in "
            "the folder, two of the *loading* screen, which "
            "`codecs/foreign.py` reads since 2026-12-24."),

    _f(".helpsri", "World stream index (long extension)", "world",
       ["Burnout 1"], ["xbox"], Status.PARTIAL, Blocker.BELIEVED_IRRELEVANT,
       claims=[claim("1 file, `USAM.HELPSRI`; magic `02 00 B1 AF`, **identical "
                     "to `.sri`**", support="profile.py")],
       links=[link(Edge.VARIANT_OF, ".sri", "same format, longer extension")],
       note="Not a separate format. Entered anyway, because an entry is the "
            "only way to say so where a tool can read it -- a note buried in "
            "`.sri`'s prose left the hunt reporting this as undiscovered."),

    _f(".dd2", "Sony demo-disc configuration", "foreign", [], ["ps2"],
       Status.RECOGNISED, Blocker.FOREIGN,
       claims=[claim("1 file, `SCEE_DD/CONFIG.DD2`, on the Official "
                     "PlayStation 2 Magazine demo disc", support="corpus sweep")],
       note="Reference-only material. Sony's demo-disc shell, not a Burnout "
            "format, and it is in the corpus because the disc carries a "
            "Burnout demo."),

    _f(".ddp", "Sony demo-disc graphics package", "foreign", [], ["ps2"],
       Status.RECOGNISED, Blocker.FOREIGN,
       claims=[claim("1 file, `SCEE_DD/GRAPHICS.DDP`", support="corpus sweep")],
       links=[link(Edge.PAIRED_WITH, ".dd2", "same Sony shell")]),

    _f("", "Extensionless Xbox 360 system update", "foreign",
       ["Burnout Revenge"], ["x360"], Status.RECOGNISED, Blocker.FOREIGN,
       claims=[claim("2 files, `Assets/$systemupdate/su20076000_00000000`, "
                     "1.6-1.7 MB", support="hunt census")],
       note="Microsoft's dashboard update, shipped on the disc as required. "
            "Entered so the hunt's totals close."),

    _f(".xml", "Value Database", "parameters",
       ["Burnout 3", "Burnout Legends", "Black"], ["ps2", "psp", "xbox"],
       Status.RECOGNISED, Blocker.MISNAMED, first_seen="2026-07-30",
       claims=[claim("15 files, `VALUEDB/VDB.XML` or `DATA/VDB.XML`",
                     support="corpus sweep"),
               claim("**Not XML.** Every one of the 15 opens `02 00 00 00`, "
                     "the same version word as `vdb.bin`; 0 begin with a tag",
                     support="2026-08-05 demo intelligence sweep"),
               claim("`.xml` and `.bin` are one format under two names: across "
                     "**30 of 30** files in five titles and four platforms the "
                     "header is `{version=2, f1, f2, f3, data_offset}` and the "
                     "block after `data_offset` is exactly `f3 * 8` bytes",
                     support="2026-08-05 demo intelligence sweep"),
               claim("Burnout Revenge's Xbox 360 copies are big-endian "
                     "(`00 00 00 02`); the other 28 are little-endian",
                     support="revenge-in-corpus")],
       links=[link(Edge.PAIRED_WITH, ".bin",
                   "the same format; Burnout 3 spells it `.xml`, Revenge "
                   "onward spells it `.bin`")],
       note="**Named `.xml` and binary in every copy the corpus holds.** The "
            "earlier entry read the name and recorded *\"standard XML, so it "
            "needs no codec\"*; nothing had opened one. Retail Burnout 3 ships "
            "**no** Value Database at all, so every witness is a prototype or "
            "a demo. Blocked as `MISNAMED`: the container is measured, the "
            "record layout is not, and the extension is the reason nobody "
            "looked."),

    _f(".jpg", "Xbox dashboard title image", "foreign",
       ["Burnout 3"], ["xbox"], Status.KNOWN, Blocker.FOREIGN,
       first_seen="2026-08-05",
       claims=[claim("2 files, `BURNOUT3.JPG` at the root of both signings of "
                     "the Xbox Burnout 3 demo, 96,126 bytes, byte-identical",
                     support="corpus sweep"),
               claim("JFIF, baseline, **640x480** — the coverdisc launcher's "
                     "title panel, not game content",
                     support="2026-08-05 demo intelligence sweep")],
       note="Standard JPEG. Entered because it exists in the corpus and the "
            "registry may not be silent about a format it holds — not because "
            "anything needs decoding. Arrived with the August 2026 demo "
            "accession."),

    _f(".csv", "Audio conversion tables", "audio",
       ["Burnout 1", "Burnout 2", "Burnout Legends"], ["xbox", "ps2", "psp"],
       Status.KNOWN, Blocker.NONE,
       claims=[claim("19 files, of which `VAG2BANK.CSV` recurs in every "
                     "Burnout 1 Xbox `AUDIO/SFX/` directory",
                     support="corpus sweep")],
       links=[link(Edge.PAIRED_WITH, ".raw",
                   "states how each `.vag` became a `.raw`")],
       note="**Text, trivially readable, and quite possibly the answer to the "
            "361-file `.raw` question.** A format needing no work is still worth "
            "an entry when it is the key to one that does."),

    _f(".bsp", "Collision BSP -- named by the code, absent from every disc",
       "collision", ["Burnout 1"], ["ps2", "xbox", "gc"], Status.UNKNOWN,
       Blocker.NO_SAMPLES,
       claims=[claim("**Zero files in the corpus.** No `.bsp` or `_col.bsp` "
                     "exists in any of the 80 build directories",
                     support="corpus sweep 2026-08-01"),
               claim("The Burnout 1 PS2 executable names `.bsp` and `_col.bsp` "
                     "in a three-entry suffix table with `.hit`, and `.bsp` "
                     "again beside `.src`/`.sri` in the render-world table",
                     support="SLES_504.45 at 0x21eed0 and 0x21f0xx"),
               claim("30 mentions of the token across Burnout 1 executables",
                     support="extension-token scan"),
               claim("**The format is specified even though no sample exists.** "
                     "`RW310/rwsdk/plugin/collis/ctbsp.h` declares "
                     "`_rpCollBSPTreeStreamRead`, `_rpCollBSPTreeStreamWrite` "
                     "and `_rpCollBSPTreeStreamGetSize`; `ctbuild.c` is the "
                     "builder. So `no-samples` is the correct blocker and "
                     "`Status.UNKNOWN` overstates it -- a reader could be "
                     "written from the source and validated against a tree the "
                     "SDK builds itself, with no disc file at all",
                     grade=Grade.EXTERNAL,
                     support="RenderWare 3.1 SDK in corpus, 2026-08-02")],
       hypotheses=[hypothesis("`.bsp` was cut before Burnout 1 shipped",
                              Verdict.OPEN,
                              "Cannot yet be separated from the alternative "
                              "below, and the project's standing rule is that a "
                              "name vanishing between builds is more often a "
                              "rename than a cut."),
                   hypothesis("`.bsp` is baked into `.hit` rather than shipped "
                              "as a file", Verdict.OPEN,
                              "The suffix table places the two together, and "
                              "`.bsm`-into-`.rcx` is a precedent for exactly "
                              "this in Burnout 2.")],
       links=[link(Edge.CONTAINS, ".hit", "reversed: `.hit` may embed it")],
       experiments=[experiment("Look for a BSP node structure inside `.hit`. If "
                               "the tree is baked in, both questions close at "
                               "once and the 'cut' hypothesis dies.",
                               cost="medium", unlocks=[".hit"])],
       note="**A format with no files, entered deliberately.** The registry "
            "would be dishonest if it only listed what the discs happen to "
            "carry: the engine names this format 30 times and the SDK should "
            "not have to rediscover that fact from the executable each time."),

    _f(".h", "Generated C++ header (Value Database export)", "authoring",
       ["Burnout 2"], ["xbox"], Status.KNOWN, Blocker.NONE,
       first_seen="2026-07-30",
       claims=[claim("3 files, `valDbOut.h` and variants, at the **root** of "
                     "the Burnout 2 March 2003 Xbox prototype",
                     support="corpus sweep"),
               claim("Generated by the Value Database export step and left on "
                     "the disc", grade=Grade.INFERRED,
                     support="the name, and the 17 Value DB CSVs beside it")],
       links=[link(Edge.AUTHORING_FORM_OF, ".csv",
                   "the same export produced both")],
       note="**A build-system output shipped at a disc's root directory.** It "
            "is one of the reasons Burnout 2's parameter store is recoverable "
            "at all, and it is there by accident."),

    _f(".c", "Generated C source", "authoring", ["Burnout 2"], ["ps2"],
       Status.KNOWN, Blocker.NONE, first_seen="2026-07-30",
       claims=[claim("1 file, `SLUS_204.97.c`, 7.9 MB, beside the executable "
                     "it is named after", support="corpus sweep")],
       note="Almost certainly a disassembly or decompilation artefact rather "
            "than Criterion's source; its 7.9 MB against a 2.5 MB executable "
            "argues generated text, not hand-written code."),

    _f(".dsx", "Datel DSX cheat-script (text)", "foreign", [], ["ps2"],
       Status.KNOWN, Blocker.FOREIGN,
       claims=[claim("14 files on two Burnout 3 cheat-device discs "
                     "(`Action Replay Red Hot Codes`, `PS Mania 2.0`)",
                     support="corpus sweep 2026-08-01"),
               claim("**Text**, self-identifying: every file carries the "
                     "banner `; Datel DSX script file` followed by "
                     "`[TARGET_START]` and `codelist=\"...\"`",
                     support="hex dump of code_screen.dsx, disclaimer.dsx")],
       links=[link(Edge.PAIRED_WITH, ".xps", "same cheat-device ecosystem")],
       note="**Datel's, not Criterion's** -- a third-party cheat device's own "
            "script format. Entered because the corpus now contains it and the "
            "hunt must reach zero, not because it teaches anything about the "
            "engine. Its *codelists* are a different matter: they are "
            "third-party observations of Burnout 3's memory layout and belong "
            "to the community-evidence register rather than to a codec."),

    _f(".xps", "SharkPort / X-Port PS2 save export", "foreign", ["Burnout 3"],
       ["ps2"], Status.RECOGNISED, Blocker.FOREIGN,
       claims=[claim("**1 file**, `Burnout 3 (SLES-52584) - 173 events, 173 "
                     "gold medals.xps`", support="corpus sweep 2026-08-01"),
               claim("Length-prefixed strings from byte 5: `SharkPortSave`, "
                     "then `Burnout 3` twice, then the description -- each "
                     "preceded by a little-endian u32 length",
                     support="hex dump")],
       links=[link(Edge.PAIRED_WITH, ".dsx", "same cheat-device ecosystem"),
              link(Edge.CONTAINS, ".ico", "a PS2 save's icon travels with it")],
       note="**A completed Burnout 3 save, wrapped for PC transfer.** The "
            "wrapper is Datel's; the payload inside is Criterion's `CProfile`, "
            "which makes this the only *finished* save in the corpus and a "
            "genuine oracle for the progression layout. Recorded as an "
            "opportunity, not a codec."),

    _f(".pdb", "Program database (MSF)", "executable", ["Burnout Revenge"],
       ["x360"], Status.MOSTLY, Blocker.FOREIGN,
       first_seen="2026-07-29",
       claims=[claim("**1 file**, `B4Extern.pdb`, 12.4 MB, on the Xbox 360 "
                     "February 2006 prototype", support="corpus sweep; "
                             "re-counted 2026-09-03 over the 69,244-file "
                             "corpus walk: 1 `.pdb`, 12,438,528 B"),
               claim("Microsoft's Multi-Stream Format, publicly documented",
                     grade=Grade.EXTERNAL),
               claim("**Read since 2026-08-04 by `bin/msf.py`** — 941 streams, "
                     "935 modules, 50,744 CodeView type records, 28,035 "
                     "symbols, plus the named streams, the GUID, the linker "
                     "build and the module table's build paths. Re-run "
                     "2026-09-03 on the corpus file: `msf.sniff` True, "
                     "`msf.parse` returns machine 498, GUID "
                     "`2E534D38-9330-4D39-B607-3715DDDA2C81`, age 1, linker "
                     "8.0, 3 named streams",
                     support="`bin/msf.py`; `EXECUTABLE_SUBSYSTEM.md` §3; "
                             "`TODO.md` T69; `ARCHAEOLOGY_ROADMAP.md` §5"),
               claim("The reader was written for the container rather than for "
                     "this one file: the corpus holds **68** MSF 7.00 files, "
                     "213 MB, of which **65 are RenderWare Studio 2.0.1's**",
                     support="`bin/msf.py` lines 5-9; "
                             "`CORPUS_EXTRACTION_MATRIX.md` §4")],
       hypotheses=[hypothesis("`B4Extern.pdb` is the second-richest evidence "
                              "in the project — a `.mdebug` equivalent for "
                              "Revenge's object model",
                              Verdict.REFUTED,
                              "**Refuted 2026-08-04 by reading it.** It "
                              "describes the *external/shell* module: 761 of "
                              "the 935 modules are Xbox 360 SDK libraries and "
                              "51 are game code. Its value is build-tree "
                              "provenance (`d:\\ab\\cg4game360\\`) and "
                              "middleware identification, below `B4EXTERN.MAP` "
                              "for names. `TODO.md` T69.")],
       links=[link(Edge.PAIRED_WITH, ".pe", "same stem, the image it describes"),
              link(Edge.VARIANT_OF, ".map", "the same role, another toolchain")],
       experiments=[experiment("Model the CodeView **type records**. "
                               "`bin/msf.py` counts them, histograms their leaf "
                               "kinds and decodes five named leaves; it does "
                               "not build a type graph, and the per-module line "
                               "streams are located rather than parsed. A type "
                               "model is a second job of DWARF-1 size and "
                               "should be costed after something asks a "
                               "question it would answer.",
                               cost="high")],
       note="Entered because `core.ecology` places it under `debug-symbols` and "
            "a projection may not point at a format the SDK cannot name. The "
            "concept layer found the gap, which is what a second index is for."
            "\n\n"
            "**Corrected 2026-09-03.** This record read "
            "`Status.RECOGNISED` / `Blocker.BLOCKED_BY_TOOLING` and carried the "
            "experiment *\"Write the MSF reader. It is the **only missing "
            "parser gating evidence** in the project: the file holds types and "
            "names for a title whose PS2 side is only `.mdebug`.\"* "
            "(cost high, unlocks `.pe`). That was true when it was written on "
            "2026-07-29 and false from 2026-08-04, when `bin/msf.py` landed and "
            "`core/witness.py` began calling it. The wording is kept because "
            "somebody will re-plan from it. **Why it survived a month:** this "
            "module imports only `collections` and `.ignorance`, so no reader "
            "landing anywhere in the SDK can contradict a record here, and the "
            "one guard that does cross-check — "
            "`test_an_entered_format_is_not_thereby_advertised_as_readable` — "
            "looked at `NOBODY_LOOKED` records against the *codec* registry "
            "only. `.pdb` is neither: its blocker was `BLOCKED_BY_TOOLING` and "
            "its reader lives in `bin/`, which registers no extension. "
            "`FOREIGN` is the residual fact — the format is Microsoft's, and "
            "reading it does not make it Criterion's."),

    _f(".pe", "Portable Executable (Xbox 360 debug image)", "executable",
       ["Burnout Revenge"], ["x360"], Status.RECOGNISED, Blocker.FOREIGN,
       claims=[claim("1 file, `B4Extern.pe`, 7.4 MB, beside `B4Extern.pdb`",
                     support="corpus sweep")],
       links=[link(Edge.PAIRED_WITH, ".pdb", "its symbols")]),

    _f(".ttf", "TrueType font", "frontend", ["Burnout Revenge"], ["ps2"],
       Status.KNOWN, Blocker.FOREIGN,
       claims=[claim("2 files, `Assets/EACN/05_BODY.TTF`",
                     support="corpus sweep")],
       links=[link(Edge.PAIRED_WITH, ".pfr", "the compiled form shipped beside")]),

    _f(".wav", "RIFF/WAVE music", "audio", ["Burnout 1"], ["xbox"],
       Status.KNOWN, Blocker.FOREIGN,
       claims=[claim("16 files, **1.1 GB** -- Burnout 1 Xbox ships its music "
                     "uncompressed", support="corpus sweep")],
       links=[link(Edge.PLATFORM_TWIN, ".ulw", "GameCube music, mu-law"),
              link(Edge.PLATFORM_TWIN, ".vag", "PS2 music, Sony ADPCM")],
       note="Foreign format, **first-party evidence**: three platforms carry "
            "the same music in three codecs, which makes this the cleanest "
            "available control for what the audio pipeline does per console."),
]



# ---------------------------------------------------------------------------
# Generation 0 — TrickStyle (Dreamcast, Aug 1999) and Deep Fighter (PC, Sep
# 1999), accessioned 2026-08-04 by the Criterion Engine Archaeology sprint.
#
# **These entries exist because extracting a disc is a corpus change.** Opening
# TrickStyle's GD-ROM and Deep Fighter's InstallShield cabinet put 1,384 files
# in 30 unknown extensions into the corpus, and the format-census test went red
# -- correctly. An acquisition is not accessioned until the formats it carries
# are entered, and "it exists and nobody has looked" is a complete entry.
#
# Most are **foreign**: Sega's Dreamcast audio middleware, and a Microsoft
# DirectX 6 redistributable tree that shipped inside a Criterion installer.
# Recording them as foreign is the point — it stops a future sweep counting
# 548 `.drv` files as unexplained Criterion data.
#
# Provenance: `Sessions/2026-08-04 TrickStyle opened, and the Ts-Gt handover
# measured.md`, `KNOWLEDGE_CONSUMPTION.md`.
# ---------------------------------------------------------------------------
_GEN0 = [
    _f('.pak', 'TrickStyle asset archive -- PACK plus a directory at the tail',
       'container', ["TrickStyle"], ["dreamcast"], Status.RECOGNISED,
       Blocker.NOBODY_LOOKED, first_seen="2026-08-04",
       claims=[claim("21 archives, **2,527 packed files**. Layout read: 'PACK' | u32 dirOffset | u32 dirSize; entry = char name[56] NUL-padded + u32 offset + u32 size, offsets absolute, names carrying / subpaths. Read in full by a research script -- not an srcsdk.codecs member, so the SDK cannot open one yet.",
                     support="Criterion Engine Archaeology sprint, 2026-08-04")]),
    _f('.ddb', "Compiled table database -- TrickStyle's csv2ddb output",
       'parameters', ["TrickStyle"], ["dreamcast"], Status.SUSPECTED,
       Blocker.NO_SAMPLES, first_seen="2026-08-04",
       claims=[claim("Named by 1ST_READ.BIN's forcecsv2ddb and useddb toggles and by its error strings (Path database %s has no tables). **No .ddb ships** -- the runtime compiles CSV to it at load, so the extension is known and the artefact is not held.",
                     support="Criterion Engine Archaeology sprint, 2026-08-04")]),
    _f('.gdi', 'Dreamcast GD-ROM track index',
       'container', ["TrickStyle"], ["dreamcast"], Status.KNOWN,
       Blocker.NONE, first_seen="2026-08-04",
       claims=[claim('TRICKSTYLE.GDI plus 15 tracks. Text: track number, start LBA, mode (4 = data), sector size, filename. **The file tree spans two data tracks** and every extent is in the last one.',
                     support="Criterion Engine Archaeology sprint, 2026-08-04")]),
    _f('.pvr', 'PowerVR texture (Sega Dreamcast), GBIX header',
       'texture', ["TrickStyle"], ["dreamcast"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("TrickStyle. 677 inside the .PAK archives plus 0GDTEX.PVR at the disc root. Sega's raster format, not Criterion's.",
                     support="TrickStyle GD-ROM extraction, 2026-08-04")],
       note='Foreign -- Sega Dreamcast middleware carried by a Criterion disc.'),
    _f('.mlt', 'Sega Manatee multi-unit tone bank',
       'audio', ["TrickStyle"], ["dreamcast"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim('KSOUND/TRICKSTY.MLT, 1.77 MB. Sega Dreamcast audio middleware.',
                     support="TrickStyle GD-ROM extraction, 2026-08-04")],
       note='Foreign -- Sega Dreamcast middleware carried by a Criterion disc.'),
    _f('.mpb', 'Sega Manatee MIDI program bank',
       'audio', ["TrickStyle"], ["dreamcast"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim('16 files in KSOUND/, one per character and level.',
                     support="TrickStyle GD-ROM extraction, 2026-08-04")],
       note='Foreign -- Sega Dreamcast middleware carried by a Criterion disc.'),
    _f('.rlb', 'Sega Manatee bank list',
       'audio', ["TrickStyle"], ["dreamcast"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim('2 files in KSOUND/, 215 bytes each.',
                     support="TrickStyle GD-ROM extraction, 2026-08-04")],
       note='Foreign -- Sega Dreamcast middleware carried by a Criterion disc.'),
    _f('.cab', 'InstallShield 5 cabinet (ISc()',
       'container', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim('Deep Fighter data1.cab, 191.8 MB, **2,791 entries extracted with 0 failures** by Software/archaeology/containers/iscab.py. Not an srcsdk.codecs member (T110).',
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.drv', 'Driver binary',
       'audio', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("548 in Deep Fighter's DirectX 6 redistributable tree, plus Sega's KSOUND/MANATEE.DRV on TrickStyle -- two unrelated things sharing a suffix.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.inf', 'Windows setup information file',
       'frontend', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("380 in Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.vxd', 'Windows 9x virtual device driver',
       'executable', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("302 in Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.hlp', 'Windows help file',
       'frontend', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.cpl', 'Windows control panel applet',
       'executable', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.dls', 'Downloadable Sounds instrument set',
       'audio', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree -- Microsoft DirectMusic, not Criterion's.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.ex_', 'Compressed executable (Microsoft SZDD)',
       'executable', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.ins', 'InstallShield script',
       'frontend', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's installer.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.x86', 'x86 driver variant',
       'executable', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.nec', 'NEC PC-98 driver variant',
       'executable', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.mpd', 'Miniport driver',
       'executable', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.118', 'Versioned redistributable payload',
       'executable', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.uc', 'Microsoft Unicode table',
       'frontend', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.acv', 'Audio compression codec table',
       'audio', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.csp', 'Codec support profile',
       'audio', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.ssh', 'Setup shell resource',
       'frontend', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's installer.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.bks', 'InstallShield backup script',
       'frontend', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's installer.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.cnt', 'Windows help contents',
       'frontend', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.lid', 'Language identifier table',
       'frontend', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.sbk', 'SoundFont bank',
       'audio', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's DirectX 6 tree.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04"),
               # Added 2026-10-23: the row described only Deep Fighter's file.
               claim("Also the Lemmings demo's `MOIK` sound bank on the Burnout "
                     "Legends PAL PSP demo, which cuts its `.sbr` sample data; "
                     "read by `codecs.xomsound` (97 sounds play). Same "
                     "extension, unrelated format, both foreign",
                     support="codecs/xomsound.py, 2026-10-23")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.scw', 'Setup control workfile',
       'frontend', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's installer.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
    _f('.tgr', 'InstallShield trigger table',
       'frontend', ["Deep Fighter"], ["pc"], Status.RECOGNISED,
       Blocker.FOREIGN, first_seen="2026-08-04",
       claims=[claim("Deep Fighter's installer.",
                     support="Deep Fighter data1.cab extraction, 2026-08-04")],
       note="Foreign -- not Criterion's. Recorded so a future census does not count it as unexplained game data."),
]



# ---------------------------------------------------------------------------
# Observed 2026-08-27 by the P-3 census, and entered unopened.
#
# **Entering a format is not claiming to support it.** Every row here is
# `unclassified` with `NOBODY_LOOKED`, no codec claims any of these
# extensions, and `core.formats` derives `codec` from `Codec.ext` — so the
# supported-format surfaces report them as unread by construction rather
# than by anybody remembering to say so.
#
# What the entries buy is the difference between a format nobody has opened
# and a file nobody has *heard of*. The second is what
# `TestNothingOnDiscIsUnknown` keeps at zero, and that test is unusual on
# purpose: it goes red when the corpus **acquires evidence**, not when code
# regresses. 113 of these 114 files are one accession nobody has looked at.
#
# **Superseded in part 2026-10-23.** The first paragraph above was true when
# it was written and is no longer true of every row: codecs registered that
# day read or identify `.bdl`, `.xom`, `.afs`, `.msc`, `.wad`, `.sbr`, `.paq`
# (all foreign: other games on the Legends PSP demo) and `.ed`, `.ref`,
# `.dir` (text). Each such row carries its own comment quoting what it was.
# ---------------------------------------------------------------------------
_OBSERVED_2026_08_27 = [
    # Was 'Burnout Legends PSP demo -- MOIK container, role unestablished',
    # unclassified, RECOGNISED / NOBODY_LOOKED (superseded 2026-10-23).
    _f('.bdl', "Team17 XOM object file (`MOIK`), Lemmings demo -- not "
       "Criterion's",
       'foreign', ['Burnout Legends'], ['psp'], Status.MOSTLY,
       Blocker.FOREIGN, first_seen="2026-08-27",
       claims=[claim("**Identified since 2026-10-23** by `codecs.foreign` "
                     "(`xom`): the 37 `MOIK` files on the Legends PSP demo "
                     "(`.bdl` 21, `.xom` 16) are Team17 XOM object files of "
                     "the Lemmings demo it carries (`MOIK` is `KIOM` "
                     "reversed). Read: the TYPE table (name, count, GUID), "
                     "GUID, SCHM and the STRS string table (decoded); the "
                     "CTNR data is carried, not decoded. Listed and identified "
                     "only: other games on demo discs are out of scope "
                     "(decided 2026-10-23). The source does not say what "
                     "distinguishes `.bdl` from `.xom`",
                     support="codecs/foreign.py; srcsdk/tests/test_foreign.py"),
              claim("**21 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** Constant magic 4D 4F 49 4B ('MOIK') on 21 of 21. **'.xom' carries the identical magic on 16 of 16**, so these two extensions are one container under two names, or one container holding two kinds of payload -- which of those has not been established. Sizes 178 B to 1.80 MB. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    # Was 'Burnout Legends PSP demo -- MOIK container, role unestablished',
    # unclassified, RECOGNISED / NOBODY_LOOKED (superseded 2026-10-23).
    _f('.xom', "Team17 XOM object file (`MOIK`), Lemmings demo -- not "
       "Criterion's",
       'foreign', ['Burnout Legends'], ['psp'], Status.MOSTLY,
       Blocker.FOREIGN, first_seen="2026-08-27",
       claims=[claim("**Identified since 2026-10-23** by `codecs.foreign` "
                     "(`xom`), as `.bdl`: a Team17 XOM object file of the "
                     "Lemmings demo; TYPE, GUID, SCHM and STRS read, CTNR data "
                     "carried. Listed and identified only (decision of "
                     "2026-10-23: other games on demo discs are out of scope)",
                     support="codecs/foreign.py; srcsdk/tests/test_foreign.py"),
              claim("**16 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** Constant magic 4D 4F 49 4B ('MOIK') on 16 of 16. Shares that magic with '.bdl' -- see that entry. Sizes 1,516 B to 29 KB. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    # Was 'Burnout Legends PSP demo -- AFS archive', unclassified, RECOGNISED /
    # NOBODY_LOOKED (superseded 2026-10-23).
    _f('.afs', "CRI AFS archive, Virtua Tennis World Tour demo -- not "
       "Criterion's",
       'foreign', ['Burnout Legends'], ['psp'], Status.KNOWN,
       Blocker.FOREIGN, first_seen="2026-08-27",
       claims=[claim("**Read since 2026-10-23** by `codecs.afs`: 19 of 19 parse "
                     "and validate, all under `PSP_GAME/USRDIR/VTWT/` on the "
                     "Legends PAL demo (2005-07-08). `AFS\\0`, a count, "
                     "{offset, size} entries, then a name-table pointer (after "
                     "the entries, or in the 8 bytes before the first member) "
                     "or none; 17 archives carry 48-byte names and 2 are keyed "
                     "by index; members lie inside their archives and do not "
                     "overlap. Its audio members are `VAGp` and RIFF/ATRAC3 "
                     "that `codecs.vag` and `codecs.riff` read. Listed and "
                     "identified only (decision of 2026-10-23: other games on demo "
                     "discs are out of scope)",
                     support="codecs/afs.py; srcsdk/tests/test_afs.py"),
              claim("AFS is CRI Middleware's archive, documented by the "
                    "console-modding community", grade=Grade.EXTERNAL),
              claim("**19 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** The most common head begins 41 46 53 00 ('AFS' + NUL); 15 distinct 8-byte heads, because the bytes after the tag differ per archive. Sizes 1 KB to 27.3 MB. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    _f('.zig', 'Burnout Legends PSP demo -- unidentified, no constant head',
       'unclassified', ['Burnout Legends'], ['psp'], Status.UNKNOWN,
       Blocker.NOBODY_LOOKED, first_seen="2026-08-27",
       claims=[claim("**13 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** 5 distinct 8-byte heads over 13 files and no constant magic. Sizes 28 KB to 396 KB. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    _f('.ed', "Burnout Legends PSP demo -- ASCII, opens '; aiedit'",
       'unclassified', ['Burnout Legends'], ['psp'], Status.KNOWN,
       Blocker.NONE, first_seen="2026-08-27",
       claims=[claim("**Read since 2026-10-23** by `codecs.plaintext`: text view. Entered as NOBODY_LOOKED; the format census of the redesign program measured it and the codec reads every corpus file of it.",
                     support="srcsdk/tests/test_plaintext.py"),
              claim("**9 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** The most common head is the ASCII text '; aiedit', so these are text rather than binary; 7 distinct heads, consistent with comment lines that differ per file. Sizes 178 B to 5 KB. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    _f('.ste', 'Burnout Legends PSP demo -- fixed-size record file',
       'unclassified', ['Burnout Legends'], ['psp'], Status.RECOGNISED,
       Blocker.NOBODY_LOOKED, first_seen="2026-08-27",
       claims=[claim("**8 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** Constant head 01 00 00 00 00 00 00 00 on 8 of 8, and **every file is exactly 32,788 bytes**. One size across every specimen is the strongest structural fact recorded here, and is what makes this RECOGNISED rather than UNKNOWN. Sizes 32,788 B on all 8. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    _f('.paw', 'Burnout Legends PSP demo -- unidentified, zero-filled head',
       'unclassified', ['Burnout Legends'], ['psp'], Status.UNKNOWN,
       Blocker.NOBODY_LOOKED, first_seen="2026-08-27",
       claims=[claim("**8 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** The most common head is 8 zero bytes; 3 distinct heads. Sizes 1.42 MB to 4.84 MB. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    # Was 'Burnout Legends PSP demo -- unidentified, no constant head',
    # unclassified, UNKNOWN / NOBODY_LOOKED (superseded 2026-10-23).
    _f('.msc', "Mercury sample bank, Archer Maclean's Mercury demo -- not "
       "Criterion's",
       'foreign', ['Burnout Legends'], ['psp'], Status.KNOWN,
       Blocker.FOREIGN, first_seen="2026-08-27",
       claims=[claim("**Read since 2026-10-23** by `codecs.mercurymsc`: the "
                     "6 banks of the Mercury demo (`MERCURY/data/Audio/sfx/`) "
                     "parse and play. u32 data start (also the header size), "
                     "u32 pad, u32 count, then 16-byte records {size, 0, "
                     "offset from the data start, sample rate} that tile the "
                     "data exactly on 6 of 6. Rates are stated per record: "
                     "22,050 Hz on 62 of the 93, 44,100 on 28, 48,000 on 2, "
                     "11,025 on 1. Sony 4-bit ADPCM. Names and stereo pairs "
                     "come from the same-stem text file; without it the "
                     "channel layout is unmeasured. The first word being the "
                     "header size is why the 2026-08-27 census saw no constant "
                     "head",
                     support="codecs/mercurymsc.py; "
                             "srcsdk/tests/test_mercurymsc.py"),
              claim("**6 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** 6 distinct 8-byte heads over 6 files -- every file differs. Sizes 42 KB to 2.13 MB. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    # Was 'Burnout Legends PSP demo -- unidentified, no constant head',
    # unclassified, UNKNOWN / NOBODY_LOOKED (superseded 2026-10-23).
    _f('.wad', "WipEout Pure WAD archive -- not Criterion's",
       'foreign', ['Burnout Legends'], ['psp'], Status.MOSTLY,
       Blocker.FOREIGN, first_seen="2026-08-27",
       claims=[claim("**Identified since 2026-10-23** by `codecs.foreign` "
                     "(`wad`): the 3 files are the WipEout Pure demo's "
                     "archives. u32 1, a count, then {hash, offset, size, "
                     "size} entries; members inside the file, 64-aligned. "
                     "Members are listed, not decoded. Listed and identified "
                     "only (decision of 2026-10-23: other games on demo discs are "
                     "out of scope)",
                     support="codecs/foreign.py; srcsdk/tests/test_foreign.py"),
              claim("**3 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** 3 distinct heads over 3 files. The name is among the most reused in games and says nothing on its own; nothing here connects it to any other '.wad'. Sizes 2.61 MB to 36 MB. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    # Was 'Burnout Legends PSP demo -- unidentified, zero-filled head',
    # unclassified, UNKNOWN / NOBODY_LOOKED (superseded 2026-10-23).
    _f('.sbr', "Lemmings sound sample data, cut by its `.sbk` -- not "
       "Criterion's",
       'foreign', ['Burnout Legends'], ['psp'], Status.KNOWN,
       Blocker.FOREIGN, first_seen="2026-08-27",
       claims=[claim("**Read since 2026-10-23** by `codecs.xomsound`: "
                     "`SFX.sbr` and `SFX_GameShare1.sbr` of the Lemmings demo "
                     "(`LEMMINGS/Data/PSP/Audio/`) are headerless Sony 4-bit "
                     "ADPCM at the offsets and sizes their paired `MOIK` "
                     "`.sbk` states, each sound opening on a zero block; 97 "
                     "sounds play, at the 22,050 Hz every sound with samples "
                     "states, and 35 of `SFX_GameShare1`'s 66 names have no "
                     "samples. Opened alone, an `.sbr` lists its blocks and "
                     "plays nothing. (The registry's `.sbk` row describes "
                     "Deep Fighter's unrelated DirectX file.) Listed and "
                     "identified only (decision of 2026-10-23: other games on "
                     "demo discs are out of scope)",
                     support="codecs/xomsound.py; "
                             "srcsdk/tests/test_xomsound.py"),
              claim("**2 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** A constant head of 8 zero bytes on 2 of 2, which identifies nothing. Sizes 278 KB to 741 KB. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    # Was 'Burnout Legends PSP demo -- unidentified, no constant head',
    # unclassified, UNKNOWN / NOBODY_LOOKED (superseded 2026-10-23).
    _f('.paq', "Mercury PAQ archive -- not Criterion's",
       'foreign', ['Burnout Legends'], ['psp'], Status.MOSTLY,
       Blocker.FOREIGN, first_seen="2026-08-27",
       claims=[claim("**Identified since 2026-10-23** by `codecs.foreign` "
                     "(`paq`): the 2 files are the Mercury demo's archives. "
                     "u32 2001, a count, the data start, then {hash, size, "
                     "offset, size} entries; members contiguous to the end of "
                     "the file. Members are listed, not decoded. Listed and "
                     "identified only (decision of 2026-10-23: other games on demo "
                     "discs are out of scope)",
                     support="codecs/foreign.py; srcsdk/tests/test_foreign.py"),
              claim("**2 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** 2 distinct heads over 2 files. Sizes 2.81 MB to 9.23 MB. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    _f('.ref', "Burnout Legends PSP demo -- ASCII, opens '[General'",
       'unclassified', ['Burnout Legends'], ['psp'], Status.KNOWN,
       Blocker.NONE, first_seen="2026-08-27",
       claims=[claim("**Read since 2026-10-23** by `codecs.plaintext`: text view (INI-style sections). Entered as NOBODY_LOOKED; the format census of the redesign program measured it and the codec reads every corpus file of it.",
                     support="srcsdk/tests/test_plaintext.py"),
              claim("**2 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** Both files open with the ASCII text '[General', an INI-style section header. Sizes 2,060 B and 2,754 B. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    _f('.dir', "Burnout Legends PSP demo -- ASCII listing, opens 'snd_bgm.'",
       'unclassified', ['Burnout Legends'], ['psp'], Status.KNOWN,
       Blocker.NONE, first_seen="2026-08-27",
       claims=[claim("**Read since 2026-10-23** by `codecs.plaintext`: text view. Entered as NOBODY_LOOKED; the format census of the redesign program measured it and the codec reads every corpus file of it.",
                     support="srcsdk/tests/test_plaintext.py"),
              claim("**1 files, all on the Burnout Legends PAL PSP demo, 2005-07-08.** One file, opening with the ASCII text 'snd_bgm.'. A single specimen is too few to establish anything, which is what NO_SAMPLES would say if anybody had tried. Sizes 212 B. Nothing in this project has opened one; the entry exists so the format is catalogued rather than silently unknown, which is this module's whole contract.",
                     support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files)')]),
    _f('.qkl', "NFL Street 2 pack file (QL01) -- EA Tiburon's, not Criterion's",
       'foreign', ['Burnout Revenge'], ['ps2'], Status.MOSTLY,
       Blocker.FOREIGN, first_seen="2026-08-27",
       claims=[
           claim("4 files, 2 distinct names -- STREET/DATA/MORE/FE.QKL and GAME4.QKL -- carried identically by the NTSC-U (SLUS-21242) and Asia (SLAJ-25066) retail discs. Constant magic 51 4C 30 31 ('QL01') on 4 of 4, at 6,148,311 B and 15,138,580 B, the same two sizes on both discs, and the two copies of each are byte-identical.",
                 support='P-3 corpus census, 2026-08-27 (validate.hunt over Reversing/Source Files); the byte identity re-measured 2026-09-03'),
           claim("**The manager is named.** `CB4Game::BootNFLStreet2Demo` is compiled in `Game/Ps2/B4GamePS2.cpp` on the Revenge PS2 prototype, beside `CB4Game::SetDemoPath`/`GetDemoPath` and `CGTFileSystem::SetDemoPath`; both retail executables carry the string `cdrom0:\\STREET\\DEMO.ELF;1`, and `STREET/SYSTEM/` holds its own `IOPRP280.IMG` and IRX set -- a second bootable game's system folder. The reader is `STREET/DEMO.ELF`, which contains the format strings `%s%d.qkl`, `%s%s%d.qkl` and `fe.qkl`.",
                 support='Revenge PS2 2005-07-14 prototype source_map/functions; SLUS_212.42 and SLAJ_250.66 string scan; STREET/DEMO.ELF string scan'),
           claim("**Criterion's own code never names it.** A search for `QKL`/`QL01`/`Qkl` over the Revenge PS2 prototype's 15,919 functions, 1,053 globals and ELF symtab returns only `DrawQuickLoadScreen`, `QuickJoin*` and `IntervalQuickSort`, and the same search over all 4,247,124 bytes of `SLUS_212.42` and 4,247,252 of `SLAJ_250.66` returns nothing.",
                 support='proven-negative over one prototype symbol store and two whole retail images'),
       ],
       links=[link(Edge.CONTAINS, ".dat",
                   "its `FILS` directory names 55 of NFL Street 2's own "
                   "`.DAT` files, 54 of which also sit loose under "
                   "`STREET/DATA/`")],
       note="**Reclassified 2026-09-03 from `unclassified`/`NOBODY_LOOKED` to "
            "`foreign`/`FOREIGN`.** The superseded claim read: *\"The only "
            "genuinely undiscovered *on-disc* content this census found ... "
            "Semantics unknown and no codec claims it,\"* with the note "
            "*\"Research debt, deliberately not an alpha blocker.\"* Both were "
            "true of what had been looked at and false about the disc: the "
            "demo that reads the format ships on the same two pressings. With "
            "this entry, **undiscovered on-disc content on the Revenge PS2 "
            "discs is zero**. `Status.MOSTLY` rather than `KNOWN` because the "
            "container's `FILS`/`DTLS` tables are read and the payload codec "
            "and the 12-byte `DTLS` record are not -- and neither is this "
            "project's to decode. `core.formats` carries the full derivation; "
            "`CRITERION_SOURCE_ARCHITECTURE.md` §4.1 is the finding."),
]

_RECORDS = (_B1 + _LATER + _TRAPS + _RESIDUE + _GEN0
            + _OBSERVED_2026_08_27)

_BY_KEY = collections.OrderedDict((r.key, r) for r in _RECORDS)


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def get(key):
    """The record for one extension, or None."""
    return _BY_KEY.get((key or "").lower())


def all_records():
    """Every record, ordered by key."""
    return [_BY_KEY[k] for k in sorted(_BY_KEY)]


def keys():
    return sorted(_BY_KEY)


def by_status(status):
    return [r for r in all_records() if r.status == status]


def by_blocker(blocker):
    return [r for r in all_records() if r.blocker == blocker]


def by_family(family):
    return [r for r in all_records() if r.family == family]


def about(key):
    """[(direction, predicate, other_key, note)] — links in **both** directions.

    A consumer almost always arrives from the wrong end. `.si2` records that it
    is `.sri`'s platform twin; a reader who opened `.sri` gets the same fact
    without either entry having to store it twice.
    """
    key = (key or "").lower()
    out = []
    rec = _BY_KEY.get(key)
    if rec is not None:
        for lk in rec.links:
            out.append(("forward", lk.predicate, lk.other, lk.note))
    for other in all_records():
        if other.key == key:
            continue
        for lk in other.links:
            if lk.other == key:
                out.append(("reverse", Edge.REVERSE[lk.predicate], other.key,
                            lk.note))
    return out


def open_questions():
    """[(key, Hypothesis)] — every hypothesis still open, worst-status first."""
    out = []
    for r in sorted(all_records(), key=lambda r: Status.rank(r.status)):
        for h in r.hypotheses:
            if h.verdict == Verdict.OPEN:
                out.append((r.key, h))
    return out


def refutations():
    """[(key, Hypothesis)] — every idea this project has killed.

    The most reusable thing in the registry. A refutation costs one measurement
    and saves every future reader the same afternoon.
    """
    return [(r.key, h) for r in all_records() for h in r.hypotheses
            if h.verdict == Verdict.REFUTED]


def open_experiments(record):
    """`[Experiment]` — the ones still outstanding on this record.

    **Added 2026-09-03.** An experiment whose `done` names what ran it has
    already been answered, and counting it as reach or as cheap work
    overstates the register's own ignorance. Two `.pcf`/`.tra` experiments had
    been run by a shipped codec and were still scoring in `worklist()`.
    """
    return [e for e in record.experiments if not getattr(e, "done", "")]


def completed_experiments():
    """[(key, Experiment)] — every experiment that has been run, and by what.

    The counterpart to `refutations()`: a question this project asked, and the
    module, harness or document that answered it.
    """
    return [(r.key, e) for r in all_records() for e in r.experiments
            if getattr(e, "done", "")]


def unlock_counts():
    """{key: how many other formats an experiment here names as unlocked}.

    Counted from the `Experiment.unlocks` fields and the `links` graph, never
    typed by hand — the same rule `UNKNOWNS_DATABASE.md` applies to its
    `dependents` column, and for the same reason: a number that can be derived
    must never be an opinion.

    Completed experiments are excluded: reach is what an advance would *buy*,
    and an experiment that has already run has spent its purchase.
    """
    counts = collections.Counter()
    for r in all_records():
        named = set()
        for e in open_experiments(r):
            named.update(k for k in e.unlocks if k != r.key)
        # A platform twin is unlocked for free: the only measured difference
        # between `.sri` and `.si2` is byte order.
        for lk in r.links:
            if lk.predicate == Edge.PLATFORM_TWIN:
                named.add(lk.other)
        counts[r.key] = len(named)
    return dict(counts)


def worklist():
    """Unknown formats ordered by **knowledge unlocked**, not by difficulty.

    Returns [(score, key, record)]. Score weights how much is still unknown, how
    many other formats an advance would reach, and whether the blocker is one
    this project can retire by deciding to. A cheap experiment on a format that
    unlocks three others outranks a hard one that unlocks nothing.
    """
    unlocks = unlock_counts()
    out = []
    for r in all_records():
        if r.status in (Status.KNOWN, Status.UNCLASSIFIABLE):
            continue
        ignorance = len(Status.RANK) - Status.rank(r.status)
        reach = unlocks.get(r.key, 0)
        ours = 1 if r.blocker in Blocker.OURS else 0
        cheap = sum(1 for e in open_experiments(r) if e.cost == "low")
        out.append((ignorance + 2 * reach + ours + cheap, r.key, r))
    out.sort(key=lambda t: (-t[0], t[1]))
    return out


def summary():
    """Counts by status and by blocker — the shape of the SDK's ignorance."""
    return {
        "records": len(_RECORDS),
        "status": dict(collections.Counter(r.status for r in _RECORDS)),
        "blocker": dict(collections.Counter(r.blocker for r in _RECORDS)),
        "family": dict(collections.Counter(r.family for r in _RECORDS)),
        "open_hypotheses": len(open_questions()),
        "refutations": len(refutations()),
        # **`experiments` is the queue, not the proposal count.** It used to be
        # every experiment on record, which counted answered questions as
        # outstanding work. `experiments_done` keeps the answered ones visible
        # rather than deleting them.
        "experiments": sum(len(open_experiments(r)) for r in _RECORDS),
        "experiments_done": len(completed_experiments()),
    }
