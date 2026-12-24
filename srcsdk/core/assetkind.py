"""
srcsdk.core.assetkind — what is a Burnout asset?

    for kind in assetkind.kinds():
        print(kind.id, kind.label, kind.formats(), kind.state())

**The question every other classifier answers a piece of.** The SDK already
had five taxonomies and none of them answered this one:

    core.formats          what is this *file*?           65 extensions
    core.formatregistry   why is this file not decoded?  113 more
    core.ecology          what *concept* does it project? 33 concepts
    core.worldcompiler    what *stage* produced it?      17 stages
    core.worldobject      what is a *world* made of?     25 objects
    core.role             is it the game, or about it?    4 roles

Every one of those is correct and none of them is a duplicate: they answer
*what is this file*, *what does it mean*, *where did it come from*, *what is
inside a world*, and *does it belong in a listing*. What was missing is the
join a **user** starts from:

    "I want to open a car. What is a car, which files is it, can I edit it,
     and where does it show up?"

Nobody could answer that without reading five modules and holding the result in
their head, which is why the SDK grew a complete authoring pipeline for exactly
one asset kind and named every stage of it after that kind.

Criterion's nouns, not ours
---------------------------
Each kind records **where its name came from**. The engine names most of them
itself, in enums the Aug 5 DWARF declares — `ETrackID`, `ECarID`,
`ECrashZone`, `EGameMode` — or in class names the symbol table carries:
`CGameData`, `CReplayCameraData`, `CGameSound`. A kind whose name we invented
says so in `named_by`, and that is a finding rather than an embarrassment: it
marks the places where the engine's own vocabulary has not been recovered yet.

This is a join, not a sixth table
---------------------------------
`formats()`, `concepts()`, `objects()` and every status are **derived**. The
only things declared here are the identity of a kind, which ecosystem and
concepts it draws on, which file a user opens to reach it, and how we know what
to call it. Declaring the rest would create a table that drifts from the five
it summarizes, which is the failure this module exists to end rather than to
repeat.

The falsifier
-------------
`unclaimed_formats()` lists every extension in the catalog that no kind
claims. It is deliberately not zero and must never be quietly made so: a format
nobody can name an asset for is a format nobody can open, and hiding that would
turn a visible gap into an invisible one.

Layer 0. Stdlib-only. Imports `core` siblings and nothing above them.
"""
import collections

from . import ecology, formats as formats_mod, worldobject


# ---------------------------------------------------------------------------
# How well the SDK holds a kind. Ordered, and each step is a real threshold
# somebody has to cross rather than a grade out of five.
# ---------------------------------------------------------------------------
#: Nothing reads it.
OPAQUE = "opaque"
#: A codec parses it into an object model.
READ = "read"
#: Parsed *and* understood as semantic objects a person could edit.
SEMANTIC = "semantic"
#: Semantic, and a change made to those objects reaches the game's bytes.
EDITABLE = "editable"
#: Editable, and something has taken it out to a frontend and back unchanged.
ROUND_TRIP = "round-trip"

STATES = (OPAQUE, READ, SEMANTIC, EDITABLE, ROUND_TRIP)
STATE_MEANING = {
    OPAQUE: "no codec reads this",
    READ: "a codec parses it; nothing knows what the fields mean",
    SEMANTIC: "its objects are modelled and named",
    EDITABLE: "an edit to those objects reaches the game's bytes",
    ROUND_TRIP: "it leaves for a frontend and comes back unchanged",
}


def _rank(state):
    return STATES.index(state)


#: Where a kind's name came from. `INVENTED` is the one that matters: it marks
#: vocabulary the engine has not been asked about yet.
ENUM = "enum"               # a Criterion enum declares it
CLASS = "class"             # a Criterion class or symbol is named for it
FILENAME = "filename"       # the shipped directory or file naming says it
INVENTED = "invented"       # the SDK made this word up
NAMED_BY = (ENUM, CLASS, FILENAME, INVENTED)


class AssetKind(object):
    """One thing a person opens, edits and puts back.

    Not a file and not a concept: a **unit of authoring**. A track is one kind
    across five files; a wave bank is one kind inside one file; a crash
    junction is one kind that borrows its world from another kind entirely.
    """

    __slots__ = ("id", "label", "what", "ecosystem", "concept_ids", "root",
                 "companions", "object_ids", "named_by", "name_evidence",
                 "bundle", "frontends", "owns", "borrows", "readers", "note",
                 "root_codecs")

    def __init__(self, kid, label, what, ecosystem, concept_ids=(), root=(),
                 companions=(), object_ids=(), named_by=INVENTED,
                 name_evidence="", bundle="", frontends=(), owns=(),
                 borrows=(), readers=(), note="", root_codecs=()):
        self.id = kid
        #: What a user should see this called. Criterion's word where one was
        #: recovered.
        self.label = label
        self.what = what
        self.ecosystem = ecosystem
        self.concept_ids = tuple(concept_ids)
        #: The extension a user opens to reach this asset. A tuple because some
        #: kinds are reachable from more than one file and the choice is real:
        #: a track opens from `.psw` or `.pss` and they are different halves.
        self.root = tuple(e.lower() for e in root)
        #: **Codecs whose claim on a file's *content* roots this kind.**
        #:
        #: An extension is a hint and evidence is bytes — the project's
        #: standing rule — and `root` cannot express a kind whose files carry
        #: a weak extension. A Generation 2/3 track is `STREAMED.DAT` and
        #: `STATIC.DAT`, and rooting the track kind on `.dat` would claim
        #: `ENVIRO.DAT`, `PROPINST.DAT`, the replay and ghost families and PSP
        #: `PBP` packages as tracks: at least eight families share it.
        #:
        #: A codec's `sniff` already separates them structurally and is the one
        #: owner of "do these bytes belong to me". Naming the codec here is
        #: therefore a *reference* to that owner rather than a second test --
        #: the same shape as `core.formats` deriving its `codec` field from
        #: `Codec.ext` instead of restating it.
        self.root_codecs = tuple(root_codecs)
        #: Extensions the asset needs and a user does not open directly.
        self.companions = tuple(e.lower() for e in companions)
        #: `core.worldobject` ids this kind owns, where the object model
        #: reaches. Empty is honest for kinds it has never covered.
        self.object_ids = tuple(object_ids)
        if named_by not in NAMED_BY:
            raise ValueError("%s: bad named_by %r" % (kid, named_by))
        self.named_by = named_by
        #: The symbol, enum or filename the label came from. Required unless
        #: the name was invented, because a claim to be using Criterion's
        #: vocabulary must be checkable.
        self.name_evidence = name_evidence
        if named_by != INVENTED and not name_evidence:
            raise ValueError(
                "%s: claiming Criterion's own name requires the evidence -- "
                "name the enum, class or file. Without it the claim cannot be "
                "checked and is worth less than admitting we invented it."
                % kid)
        #: Which interchange bundle kind carries it, or "" for none yet.
        self.bundle = bundle
        #: Surfaces that render it today. Measured elsewhere; declared here as
        #: the *intent*, and `tools.authoring` is what checks it.
        self.frontends = tuple(frontends)
        #: Data this kind is the authority for.
        self.owns = tuple(owns)
        #: Data it reads and another kind owns. **The field that stops a kind
        #: quietly claiming a byte twice** — a crash junction borrows its
        #: world, and saying so is what keeps ownership single.
        self.borrows = tuple(borrows)
        #: Modules that decode this kind and are **not** codecs. The executable
        #: and the disc are read by `bin.container` and `bin.discimage`, which
        #: predate the codec contract and are the right home for them: a
        #: container is not an asset format. Asking only the codec registry
        #: reported the executable as `OPAQUE` — the single most thoroughly
        #: read artifact in the project.
        self.readers = tuple(readers)
        self.note = note

    # -- derived ------------------------------------------------------------
    def concepts(self):
        """The `core.ecology` concepts this kind is made of."""
        return [c for c in (ecology.get(cid) for cid in self.concept_ids)
                if c is not None]

    def formats(self):
        """Every extension this kind touches, root first then companions.

        Derived from the concepts where they name formats, so a concept that
        gains a serialization reaches every kind that draws on it.
        """
        out = list(self.root)
        for ext in self.companions:
            if ext not in out:
                out.append(ext)
        for concept in self.concepts():
            for ext in concept.formats:
                low = ext.lower()
                if low not in out:
                    out.append(low)
        return tuple(out)

    def codecs(self):
        """Codec names that read this kind's formats. `()` means nothing does."""
        names = []
        for ext in self.formats():
            entry = formats_mod.by_ext(ext)
            if entry is not None and entry.codec and entry.codec not in names:
                names.append(entry.codec)
        return tuple(names)

    def decoders(self):
        """Everything that reads this kind — codecs *and* `bin` readers."""
        return self.codecs() + self.readers

    def objects(self):
        return [o for o in (worldobject.get(oid) for oid in self.object_ids)
                if o is not None]

    def state(self):
        """How far the SDK has taken this kind. Derived, never declared.

        The rule reads bottom-up because each step genuinely depends on the one
        below it, and the weakest link decides: a kind with a codec and no
        semantic model is `READ` however good the codec is.
        """
        if not self.decoders():
            return OPAQUE
        objects = self.objects()
        if not objects:
            return READ
        if not any(o.writable for o in objects):
            return SEMANTIC
        if not self.bundle:
            return EDITABLE
        return ROUND_TRIP

    @property
    def projected(self):
        """Does this kind reach a frontend at all?

        **A separate axis from `state`, and conflating them was a real error.**
        A car projects into a bundle and opens in Blender while nothing models
        what a car is made of — so it is `READ` *and* reachable, and a single
        ladder cannot say both. `state` is about how well the SDK understands
        the kind; this is about whether a person can see it.
        """
        return bool(self.bundle)

    def blocker(self):
        """The one thing standing between this kind and the next state."""
        state = self.state()
        if state == OPAQUE:
            return "nothing reads %s" % ", ".join(self.formats()[:3])
        if state == READ:
            # **Not "worldobject has no entry".** That module is explicitly
            # about what a *world* is made of, so expecting a car's parts or a
            # wave bank's samples in it is a category error, and naming it here
            # sent a reader to the wrong file. The gap is that no semantic
            # model covers this kind at all.
            return ("no semantic object model covers this kind: its bytes "
                    "parse and nothing names what they mean")
        if state == SEMANTIC:
            blocked = [o.id for o in self.objects() if not o.writable]
            return ("no encoder: %s" % ", ".join(sorted(blocked)[:4])
                    if blocked else "no encoder")
        if state == EDITABLE:
            return "no interchange bundle projects it to a frontend"
        return ""

    def as_dict(self):
        return {
            "id": self.id, "label": self.label, "what": self.what,
            "ecosystem": self.ecosystem, "root": list(self.root),
            "formats": list(self.formats()), "codecs": list(self.codecs()),
            "readers": list(self.readers),
            "concepts": list(self.concept_ids),
            "objects": list(self.object_ids),
            "named_by": self.named_by, "name_evidence": self.name_evidence,
            "bundle": self.bundle, "frontends": list(self.frontends),
            "owns": list(self.owns), "borrows": list(self.borrows),
            "state": self.state(), "projected": self.projected,
            "blocker": self.blocker(),
        }

    def __repr__(self):
        return "<AssetKind %s %s>" % (self.id, self.state())


def _k(*a, **kw):
    return AssetKind(*a, **kw)


# ---------------------------------------------------------------------------
# The inventory.
#
# Ordered by how much of the game a kind accounts for, because that is the
# order somebody deciding what to work on next should read it in.
# ---------------------------------------------------------------------------
_KINDS = [

    _k("track", "Track",
       "A place a race happens: its world, the lanes through it, the triggers "
       "that score it and the cameras that watch it.",
       "track",
       concept_ids=("track-world-visual", "track-stream-index",
                    "track-logical-data", "track-racing-line",
                    "traffic-population", "track-symbol-table"),
       root=(".psw", ".p2w", ".p1w", ".pss", ".xbw"),
       # Generation 2/3 replaced the pair with `STREAMED.DAT`/`STATIC.DAT`,
       # whose extension names eight other families. Claimed by content.
       root_codecs=("gen2streamed", "gen2static"),
       companions=(".bgd", ".bcd", ".sgd", ".sid", ".hit"),
       object_ids=("track", "streamed-unit", "world-mesh", "mesh-instance",
                   "prelit-colour", "normal", "material", "texture",
                   "collision", "track-hull", "pvs", "node-graph",
                   "racing-line", "ai-lane", "traffic-lane", "trigger",
                   "checkpoint", "hotspot", "start-grid", "traffic-light",
                   "corona", "track-audio"),
       named_by=ENUM,
       name_evidence="`ETrackID` (Aug 5 DWARF); `CGameData` loads `.bgd` and "
                     "`CTrack::Setup` composes `%s%s.PSS`",
       bundle="track",
       frontends=("Explorer", "3D View", "Blender"),
       owns=("world geometry", "the node graph", "lane networks", "triggers",
             "the start grid", "replay cameras"),
       note="The only kind with a complete round trip, and every stage of "
            "that trip was named after it."),

    _k("vehicle", "Car",
       "A driveable vehicle: its geometry, its damage morph, its skin and the "
       "sound its engine makes.",
       "vehicle",
       concept_ids=("vehicle-geometry", "vehicle-skin", "vehicle-sound-model",
                    "vehicle-handling", "vehicle-attachments"),
       # **Six Generation 0 extensions joined the root on 2026-08-04**, and
       # unlike `.dff` there is nothing ambiguous about them: the file's own
       # `RaceCarHeader` declares a wheel count and a wheel radius, so a
       # `.pc1` is a car in a way a `.dff` never states.
       # **`.bgv`/`.btv` joined on 2026-08-14, and they are the same kind
       # rather than a new one.** Generation 2/3 serializes a car as
       # `CB4VehicleData`; nothing about it is a different *concept* from a
       # `.rcx`, so registering a second kind would have split one idea across
       # two rows and given `vehicle` a rival for every question about cars.
       #
       # **`.btv` is not traffic-only and is not a reduced-detail form of the
       # extension.** Where a car ships both, the `.btv` declares fewer LOD
       # slots — 187 of 187 paired files — and all 187 share their `.bgv`'s
       # version word, so one parser serves both. Corpus-wide the extension
       # decides neither: `.btv` under `pveh/traf` declares four slots (88
       # files) and `.bgv` drops to one (108). So the count is a property of
       # the file, never of its name, and neither extension may be read as
       # "the traffic one".
       #
       # **Declared is not populated, and the two disagree on more than half
       # the corpus**: 1,156 of 2,615 files populate the slots they declare
       # and the other 1,459 populate none at all. On the paired set the
       # `.btv` carries fewer *populated* LODs on 138 of 187, not 187 — so
       # quote the slot count only as what the file declares.
       root=(".rcx", ".rcf",
             ".pc1", ".pc2", ".pcf", ".ac2", ".ac3", ".ac4",
             ".bgv", ".btv"),
       companions=(".dic", ".bsm", ".hsm", ".lsm", ".esm", ".cfg"),
       named_by=ENUM,
       name_evidence="`ECarID` (Aug 5 DWARF); `CRaceCar::Setup` composes the "
                     "`.rcx` path",
       bundle="vehicle",
       frontends=("Explorer", "3D View", "Blender"),
       owns=("car geometry", "the morph pair", "material colours",
             "the embedded skin name"),
       note="Geometry decodes on all three platforms -- PS2 359,152, Xbox "
            "361,058, GameCube 321,810 triangles -- and until 2026-08-03 no "
            "user could get one into Blender: **the largest read/reach gap in "
            "the SDK.** The outward half is closed; 132 cars over three "
            "platforms project with zero failures. It stays `READ` because "
            "the state is about *semantics*, not reach: nothing models what a "
            "car is made of, so there is nothing to edit and nothing to write "
            "back. `projected` and `state` are deliberately separate axes."),

    _k("model", "Model",
       "A standalone RenderWare model: its geometry, its materials and the "
       "names of the textures it binds to.",
       "track",
       root=(".dff",),
       companions=(".dic", ".tag"),
       named_by=CLASS,
       name_evidence="`RpClump` -- RenderWare's own container, chunk id 0x10; "
                     "Burnout 1's DWARF declares `RpAtomic`, `RpGeometry`, "
                     "`RpMorphTarget`, `RpTriangle` and `RpMaterialList` with "
                     "the sizes the files use",
       bundle="model",
       frontends=("Explorer", "3D View", "Blender"),
       owns=("clump geometry", "the frame hierarchy"),
       # **A datum has one owning kind, and the graph test enforces it.** The
       # first version of this entry claimed `material colours` (which
       # `vehicle` owns) and `texture names` (which `texture-dictionary`
       # owns), and `assetkind.contested()` reported both immediately. A
       # model *reads* them; owning them twice is exactly the divergence the
       # ownership rule exists to prevent.
       borrows=("material colours -- the `vehicle` kind owns them, and a "
                "model's `RpMaterial` is the same record",
                "texture names, and the rasters behind them -- those belong "
                "to a texture dictionary, which is its own kind and usually "
                "a different file in a different directory"),
       note="**Registered because `.dff` is not predominantly a car.** The "
            "corpus holds 203: 40 player cars and 69 traffic cars, against 52 "
            "pieces of track scenery, 27 Burnout 2 frontend models, 12 misc "
            "and 3 checkpoints -- 46% of them are not vehicles, so rooting "
            "`.dff` at `vehicle` would have labelled `SKYS.DFF` a Car. It "
            "stays a `vehicle` *format* through the `vehicle-geometry` "
            "concept, which is where `core.ecology` already recorded that "
            "Generation 0 traffic cars stayed plain RenderWare.\n\n"
            "The consequence, stated rather than hidden: a Generation 0 car "
            "exports as a **Model**, not as a **Car**. Nothing inside a "
            "`.dff` says it is a car. What does say so is engine-authored and "
            "unread -- `PLAYCARS/GLOBAL/RC_PALET.TXT` names the ten player "
            "stems and `TRAFCARS/TRAFCARS.CFG` names the eight traffic "
            "models -- so the join exists and nothing consumes it yet."),

    _k("crash-junction", "Crash Zone",
       "A junction a player is scored for crashing into: a layer-5 segment of "
       "a track, its crash cameras and its entry in the zone table.",
       "track",
       concept_ids=("track-logical-data", "replay-camera"),
       root=(".bgd",),
       companions=(".bcd",),
       object_ids=("crash-zone", "crash-camera", "trigger", "node-graph"),
       named_by=ENUM,
       name_evidence="`ECrashZone` = 15 + `eNUM_CRASH_ZONES`, `ECrashGroup`, "
                     "`ECrashMedal` (Aug 5 DWARF); `CCrashForCashData`",
       bundle="track",
       frontends=("Explorer", "Blender"),
       owns=("the zone's layer-5 segment", "its crash camera set"),
       borrows=("the host track's world -- no crash-specific world exists on "
                "any platform",),
       note="A junction is a *place*, not a file: it reuses its track's world "
            "and is selected by `%s%s%1x_%02x.bgd` at layer 5."),

    _k("replay-cameras", "Replay Camera Data",
       "Where the replay camera stands and which way it looks, one set per "
       "game mode.",
       "replay",
       concept_ids=("replay-camera", "camera-definition"),
       root=(".bcd",),
       object_ids=("replay-camera", "crash-camera"),
       named_by=CLASS,
       name_evidence="`CReplayCameraData::Setup(EGameMode)` -- the only code "
                     "site composing a `.bcd` path in either image",
       bundle="track",
       frontends=("Explorer", "Blender"),
       owns=("camera orientation", "camera placement"),
       note="Named for what it is, after months of the project believing the "
            "extension meant collision."),

    _k("wave-bank", "Wave Bank",
       "Recorded audio: the samples, their headers and the dictionary that "
       "names them.",
       "audio",
       concept_ids=("sound-sample-storage", "wave-dictionary",
                    "streamed-music"),
       root=(".rws",),
       named_by=CLASS,
       name_evidence="`CGameSound::Setup` composes `audio\\%.*s.rws`; the "
                     "container is RenderWare Audio",
       frontends=("Explorer", "Audio"),
       owns=("sample data", "sample rate and loop points", "bank names"),
       note="Reads on every platform and no user can put one back."),

    _k("sound-model", "Sound Model",
       "How an engine sounds as it revs: the curves that drive playback rather "
       "than the samples themselves.",
       "vehicle",
       concept_ids=("vehicle-sound-model",),
       root=(".bsm",),
       companions=(".hsm", ".lsm", ".esm"),
       named_by=FILENAME,
       name_evidence="the `.bsm`/`.hsm`/`.lsm`/`.esm` family, one per car, "
                     "beside each `.rcx`",
       frontends=("Explorer",),
       owns=("engine sound curves",)),

    _k("texture-dictionary", "Texture Dictionary",
       "A named set of rasters other assets bind to by name.",
       "vehicle",
       concept_ids=("vehicle-skin",),
       root=(".dic", ".txd"),
       companions=(".tpl",),
       object_ids=("texture",),
       named_by=CLASS,
       name_evidence="RenderWare `RwTexDictionary`; the chunk id is the "
                     "vendor's own",
       frontends=("Explorer", "Image", "Materials"),
       owns=("raster pixels", "palettes", "texture names"),
       note="GameCube pixels ARE in the `.pss`, positionally: 8,207 of "
            "8,207 decode (CMPR 5,653, I4 2,542, RGB5A3 12). Corrected "
            "2026-09-03; this said they were in `.tpl` and that 0 of 8,207 "
            "decode, which was a reader taking the PS2 `cpPixels` member "
            "GameCube does not fill."),

    _k("traffic-library", "Traffic Vehicle Library",
       "The set of civilian vehicles a track may spawn, and their properties.",
       "track",
       concept_ids=("traffic-population",),
       root=(".tra",),
       companions=(".bgd",),
       # **Borrowed objects are not counted.** `traffic-lane` is writable and
       # listing it here made this kind read `EDITABLE`, which claimed the SDK
       # could write a `.TRA`. It cannot: the lanes live in the track's `.bgd`
       # and this file holds the roster, which nothing encodes.
       object_ids=(),
       named_by=FILENAME,
       name_evidence="one `.TRA` per track directory, beside the `.bgd` that "
                     "holds the lanes it drives on",
       frontends=("Explorer",),
       owns=("the vehicle roster",),
       borrows=("the traffic lane network, which the track's `.bgd` owns",)),

    _k("video", "Full-Motion Video",
       "A pre-rendered sequence the game plays back.",
       "video",
       concept_ids=("full-motion-video",),
       root=(".m2v", ".pss"),
       named_by=FILENAME,
       name_evidence="`.m2v` filenames name their own content; the loader "
                     "plays them by path",
       frontends=("Explorer", "Video"),
       owns=("the video elementary stream",),
       note="`.pss` is two unrelated things: a static track world and a Sony "
            "PlayStation Stream. `core.trackasset` is the classifier that "
            "tells them apart."),

    _k("executable", "Executable",
       "The game itself: its code, its compiled tables and the parameters "
       "nobody moved out to a file.",
       "build",
       concept_ids=("debug-symbols", "build-record", "game-rules"),
       root=(".elf", ".xbe", ".dol"),
       named_by=FILENAME,
       name_evidence="the boot executable named by `SYSTEM.CNF`",
       readers=("bin.container", "bin.elf", "bin.dwarf1", "bin.mdebug",
                "bin.linkmap"),
       frontends=("Explorer", "Workbench", "Metadata"),
       owns=("every compiled capacity", "the crash zone table",
             "registration", "menu strings"),
       note="`model.migration` measured it: `engine` -- meaning compiled into "
            "this file -- ties with `solved` as the largest blocker class "
            "across both attempted migrations."),

    _k("disc", "Disc Image",
       "The shipped medium: a filesystem, a layout and the order files were "
       "written in.",
       "streaming",
       concept_ids=("archive-container", "asset-manifest"),
       root=(".iso", ".gcm", ".xiso", ".cso"),
       named_by=FILENAME,
       name_evidence="ISO 9660 / XDVDFS / GCM, each declaring its own "
                     "descriptor",
       readers=("bin.discimage",),
       frontends=("Explorer", "Corpus"),
       owns=("the file layout", "sector order"),
       note="Read on every platform; `model.isoemit` writes one, and a "
            "read-back is not a boot."),

    _k("save-game", "Save Game",
       "A player's progress: profiles, medals, unlocks and settings.",
       "career",
       concept_ids=("save-game",),
       root=(".ps2", ".psu", ".max"),
       named_by=CLASS,
       name_evidence="`CProfile`, `CCrashForCashDataSave` (Aug 5 DWARF)",
       frontends=(),
       owns=("profile slots", "medals", "unlock state"),
       note="**Two `CProfile` layouts exist and they corrupt each other.** "
            "The only kind the SDK can damage a user's data with."),

    _k("frontend", "Front End",
       "Menus, fonts, icons and every string the player reads.",
       "frontend",
       concept_ids=("frontend-package", "localisation", "typography"),
       root=(".fnt", ".mfn", ".pfr"),
       named_by=FILENAME,
       name_evidence="the font and package families under the front-end "
                     "directories",
       frontends=("Explorer",),
       owns=("menu layout", "fonts", "localised strings"),
       note="`ELanguage` is a **dimension**: it multiplies every other set, "
            "which is why adding one crash zone costs fifteen strings."),
]

_BY_ID = collections.OrderedDict((k.id, k) for k in _KINDS)


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------
def kinds():
    return list(_KINDS)


def get(kid):
    return _BY_ID.get(kid)


def by_state(state=None):
    out = collections.OrderedDict((s, []) for s in STATES)
    for k in _KINDS:
        out[k.state()].append(k)
    return out if state is None else out.get(state, [])


def by_ecosystem():
    out = collections.OrderedDict()
    for k in _KINDS:
        out.setdefault(k.ecosystem, []).append(k)
    return out


def for_format(ext):
    """Every kind that touches this extension. Several may."""
    ext = ext.lower()
    return [k for k in _KINDS if ext in k.formats()]


def claimed_formats():
    out = set()
    for k in _KINDS:
        out.update(k.formats())
    return out


def unclaimed_formats():
    """Cataloged extensions that no asset kind claims. **The falsifier.**

    A format here is one a user cannot reach through any asset: the SDK may
    read it perfectly and still have nowhere to put it. Driving this to zero is
    not the goal — some formats genuinely belong to no authoring unit — but
    every entry should be explainable, and one that is not is a gap.
    """
    claimed = claimed_formats()
    out = collections.OrderedDict()
    for entry in formats_mod.all_formats():
        ext = entry.ext.lower()
        if ext in claimed:
            continue
        out[ext] = entry.label
    return out


def named_by(which=None):
    out = collections.OrderedDict((n, []) for n in NAMED_BY)
    for k in _KINDS:
        out[k.named_by].append(k)
    return out if which is None else out.get(which, [])


def invented_names():
    """Kinds the SDK named itself. Each is an unanswered question.

    Criterion named their own subsystems and the symbol tables carry it, so a
    kind we had to invent a word for is one nobody has looked up yet — not a
    kind that has no name.
    """
    return named_by(INVENTED)


def ownership():
    """`{datum: [kind ids]}` over everything a kind claims to own.

    **One authoritative owner, or it is reported.** A datum claimed by two
    kinds is genuine ambiguity: the return path cannot decide who writes it,
    and the span ledger cannot be split between two authorities.
    """
    out = collections.OrderedDict()
    for k in _KINDS:
        for datum in k.owns:
            out.setdefault(datum, []).append(k.id)
    return out


def contested():
    """Data more than one kind claims to own. Should be empty."""
    return collections.OrderedDict(
        (d, ks) for d, ks in ownership().items() if len(ks) > 1)


def bundled():
    return [k for k in _KINDS if k.bundle]


def summary():
    states = by_state()
    return {
        "kinds": len(_KINDS),
        "by_state": collections.OrderedDict(
            (s, len(v)) for s, v in states.items()),
        "projected": len(bundled()),
        "criterion_named": sum(1 for k in _KINDS if k.named_by != INVENTED),
        "invented": len(invented_names()),
        "claimed_formats": len(claimed_formats()),
        "unclaimed_formats": len(unclaimed_formats()),
        "contested": len(contested()),
    }
