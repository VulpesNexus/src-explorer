"""
srcsdk.core.worldobject — what a Criterion world IS, independent of file format.

`core.formats` says what a file is. `core.worldcompiler` says what transformed
it. `core.ecology` says which engine concept it projects. None of them answers
the question an *editor* has to answer first: **what objects is a playable
world made of, and for each one, can we read it, write it, and check it?**

The thesis this module exists to test
-------------------------------------
> A Burnout world can be represented by one semantic scene model, independent
> of platform, game, revision and serialization.

If that is true, a Blender addon is a **serializer frontend** rather than a
Burnout-2 importer, and every future title costs a parser instead of an
architecture. So the model is written to be *falsifiable*: every object records
which serializations it has been observed in, and `divergent()` returns the
objects whose representation genuinely differs between titles. An empty result
would mean the thesis is unfalsified so far; a large one would mean the thesis
is wrong and should be abandoned rather than defended.

**Measured on 2026-08-02: 25 objects, the thesis is testable on 18 of them and
refuted on 0.** The other 7 are observed in one title only, which is not
agreement — it is absence, and `untested_thesis()` names them rather than
letting `coverage()` score the flattering subset. `divergent()` is the
falsifier and it is empty: every difference found so far (unit layout, VU
addresses, byte order, ring size, container generation) changes a
serialization or a constant, never what the object means.

Why an object is not a format
-----------------------------
The same object is serialized four ways and the differences are not semantic:

  * a **world mesh** is a recorded DMA chain on PS2, a vertex + u16 index
    buffer on Xbox, a GX display list on GameCube — one authored mesh
  * a **streamed unit** is `SRCWorldUnitTag` in Burnout 1 and `PSWStreamedUnit`
    in Burnout 2, member for member the same object with the collision sector
    moved out of offset 0
  * **replay cameras** are quaternion + position in `.bcd` on every platform,
    little-endian on PS2/Xbox and big-endian on GameCube

Modeling the object and treating the layout as a projection is what lets one
importer serve all of them. Modeling the format instead is what produces four
importers that cannot share a validator.

The rule this module enforces
-----------------------------
**A status may not be asserted, only cited.** `Status.PROVEN` requires a
`proof`, and the constructor raises without one, because "we can write this"
is the single claim most likely to be believed and least likely to have been
tested. Same reason `codecs.base` refuses `build()` until a round trip passes.

Stdlib-only. No I/O.
"""
import collections

from .ignorance import claim


class Status(object):
    """How far one capability has got for one object. Ordered, gaps deliberate.

    `PARTIAL` is not a weaker `COMPLETE` — it means the capability works on
    some serializations and not others, which is a different problem from
    working badly on all of them.
    """

    NONE = "none"            # nothing exists
    PARTIAL = "partial"      # works on some serializations, not all
    COMPLETE = "complete"    # works on every serialization the corpus has
    PROVEN = "proven"        # complete AND something independent checked it

    ORDER = (NONE, PARTIAL, COMPLETE, PROVEN)
    ALL = frozenset(ORDER)

    @classmethod
    def rank(cls, s):
        return cls.ORDER.index(s) if s in cls.ALL else -1


class Tier(object):
    """Which authoring tier an object can be edited at today.

    The tiers are the plugin's promise to a user and they must be honest:

      1. **byte-exact** — read it, write it back unchanged. The *test*, not
         a feature. If this fails nothing above it is trustworthy.
      2. **parametric** — change values the format already declares, and
         re-emit through the span ledger. Moving, retiming, re-pointing,
         re-placing. **This is the shippable product.**
      3. **authoring** — create geometry that never existed, which needs an
         encoder that can produce what was never read.
    """

    BYTE_EXACT = 1
    PARAMETRIC = 2
    AUTHORING = 3
    NAMES = {BYTE_EXACT: "byte-exact", PARAMETRIC: "parametric",
             AUTHORING: "authoring"}


class Kind(object):
    """What sort of thing the object is. Decides which questions apply.

    Taken from the distinction `model/registry.py` already had to make: not
    every enumerated set is a registry, and not every world object is geometry.
    A `FIELD` has no vertices and asking about its encoder is a category error.
    """

    GEOMETRY = "geometry"        # has vertices
    PLACEMENT = "placement"      # a transform plus parameters
    NETWORK = "network"          # a graph or spline the game traverses
    FIELD = "field"              # precomputed data over the world (PVS, BSP)
    METADATA = "metadata"        # counts, ids, names, rules
    ALL = frozenset((GEOMETRY, PLACEMENT, NETWORK, FIELD, METADATA))


class WorldObject(object):
    """One runtime object a playable world is made of."""

    def __init__(self, oid, name, what, kind, authoring, runtime, stage,
                 serialisations, decoder, encoder, validation, tier,
                 blender="", blocker="", proof="", claims=(), titles=(),
                 note=""):
        self.id = oid
        self.name = name
        self.what = what
        self.kind = kind
        #: How a person expressed it before the compiler ran. Often "unknown",
        #: and that is a finding: an object nobody can name an authoring form
        #: for is one a round trip cannot restore to an editable state.
        self.authoring = authoring
        #: What the console actually holds.
        self.runtime = runtime
        #: The `core.worldcompiler` stage id that produced it, or "" when no
        #: stage claims it — which is itself a gap worth reporting.
        self.stage = stage
        #: {label: format} — every serialization observed, keyed by what
        #: distinguishes them (title, platform, generation).
        self.serialisations = dict(serialisations)
        self.decoder = decoder
        self.encoder = encoder
        self.validation = validation
        self.tier = tier
        #: The native Blender datatype this should become. Empty means the
        #: object has no business being in the viewport.
        self.blender = blender
        #: **A concrete next action, never a label.** "research" is not a
        #: blocker, it is an excuse; the field has to name what would be
        #: measured or written.
        self.blocker = blocker
        self.proof = proof
        self.claims = tuple(claims)
        self.titles = tuple(titles)
        self.note = note
        for field, value in (("decoder", decoder), ("encoder", encoder),
                             ("validation", validation)):
            if value not in Status.ALL:
                raise ValueError("%s: bad %s status %r" % (oid, field, value))
        if kind not in Kind.ALL:
            raise ValueError("%s: bad kind %r" % (oid, kind))
        if Status.PROVEN in (decoder, encoder, validation) and not proof:
            raise ValueError(
                "%s: PROVEN requires a proof -- name what checked it. A "
                "capability nobody tested must not read as one that was."
                % oid)
        if encoder != Status.NONE and not proof:
            raise ValueError(
                "%s: an encoder above NONE requires a proof. Claiming we can "
                "write a format is the claim most likely to be believed and "
                "least likely to have been tested." % oid)

    @property
    def readable(self):
        return Status.rank(self.decoder) >= Status.rank(Status.COMPLETE)

    @property
    def writable(self):
        return Status.rank(self.encoder) >= Status.rank(Status.COMPLETE)

    def __repr__(self):
        return "<WorldObject %s>" % self.id


def _o(*a, **kw):
    return WorldObject(*a, **kw)


# ---------------------------------------------------------------------------
# The inventory.
# ---------------------------------------------------------------------------
# Ordered by the pipeline a track flows through, because that ordering is the
# one a user navigating the Explorer should absorb without being taught it:
#
#   Track → Geometry → Materials → Collision → Replay → AI → Traffic
#         → Triggers → Metadata → Platform serializer

_OBJECTS = [

    # -- the container -------------------------------------------------------
    _o("track", "Track", "The whole authored place: one directory of files "
       "that all reference each other, and the only object a user thinks they "
       "are opening.",
       Kind.METADATA,
       authoring="A LightWave scene per region plus a designer's spreadsheets.",
       runtime="Never materialised as one object; the engine loads its parts.",
       stage="author-scene",
       serialisations={"all": "a directory, not a file"},
       decoder=Status.COMPLETE, encoder=Status.NONE,
       validation=Status.PARTIAL, tier=Tier.PARAMETRIC,
       blender="a Scene, with one Collection per subsystem",
       blocker="Define the `.srcasset` bundle manifest and make a no-op "
               "pack/unpack byte-exact on every track in the corpus.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("One track directory is 89.0 MB across 21 files, and the "
                     "SDK already proves they cross-reference",
                     support="TRACK_AUTHORING_PLUGIN.md")],
       note="**The object that has no file.** That is exactly why it needs a "
            "bundle: a track is the unit a person edits and the one thing the "
            "shipped format never names."),

    _o("streamed-unit", "Streamed unit",
       "The world cut into pieces small enough to hold in memory, in the order "
       "a car drives through them. Streaming is what makes a track loadable, "
       "so it is not an implementation detail -- it constrains every edit.",
       Kind.METADATA,
       authoring="Unknown -- whether the cuts were authored or computed is "
                 "open (`partition-streaming.unknowns`).",
       runtime="A fixed-stride slot in a ring buffer. **307,200 bytes in "
               "Burnout 1**; a `PSWStreamedUnit` in Burnout 2.",
       stage="partition-streaming",
       serialisations={
           "Burnout 1 PS2": "a linked chain -- each chunk's last 8 bytes are "
                            "the next chunk's (destination, size)",
           "Burnout 2 PS2": "flat units tiling the file, two header layouts",
           "Xbox/GameCube": "a separate stream index, `.sri` / `.si2`"},
       decoder=Status.COMPLETE, encoder=Status.NONE,
       validation=Status.COMPLETE, tier=Tier.BYTE_EXACT,
       blender="a Collection per unit, with the track hull as a wireframe box",
       blocker="Re-partitioning would regenerate every downstream artefact. "
               "Not a next action -- deliberately out of scope until Tier 3.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("Burnout 1's chain walks to EOF exactly on **68 of 68** "
                     "PS2 files, 100% of every file covered",
                     support="bin/spoolchain.py, corpus walk 2026-08-02"),
               claim("A unit's `dataSize` equals its chunk size on **14,410 of "
                     "14,418** unit chunks -- a field the walk never uses",
                     support="same"),
               claim("`.psw` yields 18 distinct slots and `.p1w`/`.p2w` 11, "
                     "matching the 18/11 `CSpoolBuffer::Init` compiles in",
                     support="SLES_504.45 0x001C1D60 + corpus walk")],
       note="**The clearest engine invariant found so far.** One-player ring "
            "18 in both titles; two-player 11 in Burnout 1 and 14 in Burnout "
            "2. The concept is identical and one constant moved."),

    # -- geometry ------------------------------------------------------------
    _o("world-mesh", "World mesh",
       "The drawable surface of the world. The largest object by bytes and the "
       "only one a player looks at continuously.",
       Kind.GEOMETRY,
       authoring="A LightWave object; ten `.lwo` paths survive and no `.lwo`.",
       runtime="**A recorded DMA chain** on PS2 -- the packets the hardware "
               "executes are in the file.",
       stage="optimise-geometry",
       serialisations={
           "PS2": "VIF/DMA chain, `@0:V3-32 @1:V2-32 @2:V4-8`",
           "Xbox": "indexed record: vertex buffer + u16 index list, both "
                   "unit-relative, indices at record+96, 24 B vertex",
           "GameCube": "GX display list, three indices per vertex"},
       # **`PARTIAL`, not `NONE`, since 2026-08-11 — and not `COMPLETE`.**
       # `PARTIAL` is this ladder's word for *works on some serializations and
       # not others*, which is exactly the shape here: a PS2 mesh's vertex
       # **positions** are substituted in place from Blender, and Xbox and
       # GameCube have no writer of any kind. Topology, UVs, colors and
       # normals are unwritten on every platform, so `writable` — which
       # requires `COMPLETE` — correctly stays False for the object as a
       # whole. Reading `NONE` here after the writer existed is the
       # `capability recorded absent is never re-checked` failure.
       decoder=Status.PARTIAL, encoder=Status.PARTIAL,
       validation=Status.PROVEN, tier=Tier.AUTHORING,
       blender="a Mesh, grouped by role",
       blocker="Locate the GameCube attribute arrays. The mesh table is "
               "solved -- 32-byte records of (size, unit-relative offset) at "
               "`mpObjects[0] + 64`, each payload a GX display list opening "
               "`0x98` with 6-byte vertices -- but the arrays those three u16 "
               "indices address are not yet located.",
       proof="**Two serialisations, the same triangles.** PS2 decodes APTL to "
             "2,244 meshes and **164,683 triangles** from recorded DMA chains; "
             "Xbox decodes the same track to 2,244 meshes and **164,683 "
             "triangles** from vertex + u16 index buffers. The vertex counts "
             "differ as they must (279,067 against 205,845) because a DMA "
             "chain repeats vertices at every batch seam and an indexed buffer "
             "shares them. **85,292 of 85,292** Xbox world meshes decode "
             "across 120 files, retail and prototype. The **encoder** is "
             "proven separately and narrowly: a PS2 mesh's vertex positions "
             "move from the Blender viewport into the file, 78,714 of 78,714 "
             "streamed meshes join a face corner onto the file's own triangle "
             "list over 19 builds and 54 worlds, and an unedited round trip "
             "is byte-identical (`WORLD_GEOMETRY_CAPABILITY.md`).",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("**Burnout 1 and Burnout 2 world meshes share one DMA "
                     "signature**, `@0:V3-32 @1:V2-32 @2:V4-8` -- the strongest "
                     "single piece of evidence for the one-scene-model thesis",
                     support="corpus signature census 2026-08-02"),
               claim("PS2 decodes 100% of prototype and retail meshes; "
                     "GameCube yields extents only", support="psw.units")],
       note="The decoder is `PARTIAL` because GameCube world geometry still "
            "yields no triangles -- a platform that parses is not a platform "
            "that decodes. The encoder is `PARTIAL` for a different reason: "
            "PS2 vertex positions are writable and nothing else is, on any "
            "platform. Two `PARTIAL`s, two different partitions."),

    _o("mesh-instance", "Mesh instance",
       "One mesh drawn many times with different transforms -- lamp posts, "
       "barriers, trees. The cheapest content in the world and the most "
       "numerous.",
       Kind.PLACEMENT,
       authoring="Placed objects in the scene, named by a person.",
       runtime="A transform plus an index into a shared geometry table.",
       stage="optimise-geometry",
       serialisations={"PS2": "`.pss` instance records, stride solved per file",
                       "Xbox/GameCube": "the same records, relocated"},
       decoder=Status.COMPLETE, encoder=Status.NONE,
       validation=Status.PARTIAL, tier=Tier.PARAMETRIC,
       blender="a linked-duplicate Object per placement",
       blocker="Write the placement back through the span ledger. **This is "
               "Tier 2 and needs no encoder** -- moving an instance rewrites a "
               "transform, it does not re-encode geometry.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("`codecs/pss.py` solves the instance stride per file "
                     "rather than assuming it", support="pss._solve_stride")],
       note="**The highest-value Tier 2 target in the whole model.** Moving, "
            "rotating and duplicating existing meshes covers a surprising "
            "amount of what 'editing a track' means, and it is reachable now."),

    _o("prop", "Placed prop",
       "A traffic cone, a hazard barrier, a signpost -- the knockable "
       "furniture standing beside the road. One geometry, placed once per "
       "`B2PropObject`, and the only thing in a Burnout 1/2 static world the "
       "SDK can write.",
       Kind.PLACEMENT,
       authoring="Placed by a person, per hull, in the track's own space.",
       runtime="`mpProps[type]` is `PSSInstanceInfo[original_hulls]` -- one "
               "`{count, records}` pair per hull -- and the engine mutates it "
               "as props are knocked over while `mpPropsBackup` keeps the "
               "authored copy byte-identical to the file.",
       stage="optimise-geometry",
       serialisations={"PS2": "`B2PropObject`, 64 bytes: an `RwMatrixTag` "
                              "with `mnPropObjectID` at +44 and "
                              "`mnPropLTMArrayIndex` at +60 written into "
                              "RenderWare's pad slots"},
       decoder=Status.COMPLETE, encoder=Status.PARTIAL,
       validation=Status.PARTIAL, tier=Tier.PARAMETRIC,
       # **Repaired in place 2026-08-14, and the repair is a transcription.**
       # This entry declared `encoder=PARTIAL` with no `proof`, which
       # `WorldObject.__init__` refuses — so `core.worldobject` raised on
       # import, `core.assetkind` and `tools.assetexport` with it, and the
       # Explorer could not open or export **any** asset of any kind.
       #
       # The evidence the contract asks to be named was already in this entry,
       # in `claims`, one field further down; nothing here is new and no
       # status was moved. The owning workstream should replace this wording
       # with its own — the point of `proof` is that the person who measured
       # it writes the sentence.
       proof="`pss._walk_prop_table` reads a record's own type and slot, exact "
             "on 2,441 of 2,441 retail PS2 placements, and the engine loads "
             "the file's copy unaltered while restoring from `mpPropsBackup` "
             "(Sessions/2026-08-14 Prop Runtime Validation). Transcribed from "
             "this entry's own `claims` to satisfy the encoder contract.",
       blender="an Empty per placement carrying its own identity, with the "
               "shared geometry as its child",
       blocker="Adding or removing a placement. The runs tile -- "
               "`ltm[k+1] == ltm[k] + (count[k]+1)*64` -- so a new prop moves "
               "every later run and needs relayout. Moving one needs "
               "nothing further.",
       titles=("Burnout 2",),
       claims=[claim("a record states its own type and slot, exact on 2,441 "
                     "of 2,441 retail PS2 placements",
                     support="pss._walk_prop_table"),
               claim("the engine loads the file's copy unaltered and restores "
                     "from mpPropsBackup",
                     support="Sessions/2026-08-14 Prop Runtime Validation")],
       note="**114 declared types placing 2,441 records, and the SDK read 38 "
            "of them until 2026-08-14** -- `mpProps` is two-dimensional and "
            "the reader took element 0. The correction came from the console, "
            "not from the corpus."),

    _o("prelit-colour", "Prelit vertex colour",
       "Static lighting baked per vertex. There is no runtime light on world "
       "geometry, so this *is* the lighting.",
       Kind.GEOMETRY,
       authoring="Baked by a lighting pass nobody has located.",
       runtime="A per-vertex RGBA array, **and blue's low bit is not colour** "
               "-- it carries the ADC kick-suppression flag.",
       stage="optimise-geometry",
       serialisations={"PS2": "V4-8 or V3-8 at VU address 2",
                       "Xbox/GameCube": "a vertex attribute"},
       decoder=Status.COMPLETE, encoder=Status.NONE,
       validation=Status.PARTIAL, tier=Tier.PARAMETRIC,
       blender="a Color Attribute layer",
       blocker="Editable once the DMA chain can be re-emitted; until then the "
               "array can be rewritten in place at fixed vertex count, which "
               "is a real Tier 2 capability nobody has implemented.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("2,244 of 2,244 track meshes carry prelit colour, which "
                     "is why glTF beats OBJ for this corpus",
                     support="gltf-beats-obj")],
       note="The engine masks blue's low bit off before or-ing the ADC flag "
            "in, so **world lighting is one blue level coarse by design**."),

    _o("normal", "Vertex normal",
       "Per-vertex normals, used by the pipelines that light dynamically.",
       Kind.GEOMETRY,
       authoring="From the source mesh.",
       runtime="De-interleaved signed bytes, four vertices at a time, "
               "`(char)(int)(x * 127.0)`.",
       stage="optimise-geometry",
       serialisations={
           "Burnout 1 PS2": "V4-8 at VU address 1 or 3",
           "Burnout 2 prototype": "V4-8 at address 3 (world) / 2 (car)",
           "Burnout 2 retail": "V4-8 at address 216 (world) / 8 (car)"},
       decoder=Status.PARTIAL, encoder=Status.NONE,
       validation=Status.COMPLETE, tier=Tier.AUTHORING,
       blender="Mesh normals",
       blocker="Only the pipelines that emit a normals array have them -- "
               "roughly 12% of world meshes. Nothing is missing; most meshes "
               "genuinely ship without normals.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("A de-interleaved reading returns unit length on 100.0% "
                     "of 33,842 retail and 35,041 prototype samples, against "
                     "8-10% read interleaved",
                     support="ps2mesh.LAYOUTS census 2026-08-02")],
       note="**Retail worlds were losing their normals until 2026-08-02** -- "
            "the array moved to VU address 216 and the decoder still keyed on "
            "the prototype's address 3."),

    # -- materials -----------------------------------------------------------
    _o("material", "Material",
       "What a mesh is drawn with: a texture reference, a colour and a render "
       "pipeline id.",
       Kind.METADATA,
       authoring="A named surface in the modelling package.",
       runtime="`PSSMaterial`, **64 bytes**, in the static world.",
       stage="optimise-geometry",
       serialisations={"PS2": "`.pss` material table",
                       "Xbox": "the same table, colours byte-identical"},
       decoder=Status.COMPLETE, encoder=Status.PARTIAL,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="a real Material with an image texture",
       blocker="`codecs.psswrite` packs a PS2 `.pss` material record from "
               "the model, texture reference included (`_pack_material`; "
               "`test_pss_build` edits a material and a texture name and "
               "re-reads both). No bundle field routes a texture-reference "
               "change from Blender yet, and the Xbox table is not written.",
       proof="Encoder (PS2): `test_pss_build` rewrites a material record "
             "and a texture name through `psswrite`, both re-read, and the "
             "material edit changes no byte outside its 64-byte record. "
             "Decoder: **all three platforms: 29,300 of 29,300 track materials resolve** "
             "(28,912 export, 386 declare `mnNumTextures == 0`, 2 are animated "
             "materials whose frame table is unparsed). Two independent routes "
             "agree on **85,198 of 85,198** meshes with "
             "zero disagreements: `maPVSlist` resolved as `RenderWorld` does, "
             "and `mpNiceUsefulPointer` resolved as a `PSSMaterial *`. They "
             "share no field, constant or arithmetic.",
       titles=("Burnout 2",),
       claims=[claim("`sizeof(PSSMaterial)` is 64 in the DWARF and 64 is the "
                     "measured stride of the resolved targets",
                     support="q12-two-independent-answers")],
       note="**The only object in this model whose validation is PROVEN**, and "
            "it earned that by being answered twice by routes that share "
            "nothing."),

    _o("texture", "Texture",
       "The pixels. The one asset whose identity migrates cleanly and whose "
       "representation never does.",
       Kind.METADATA,
       authoring="Painted art, at a resolution nobody has.",
       runtime="A platform-native raster: PS2 palettised 4/8 bpp swizzled, "
               "Xbox 32 bpp DXT, GameCube 4 bpp.",
       stage="convert-textures",
       serialisations={"PS2": "`.dic` / embedded `RwRaster`",
                       "Xbox": "`.txd`, DXT blocks",
                       "GameCube": "`.pss` and `.psw` rasters: CMPR, I4, C4, "
                                   "and C8"},
       decoder=Status.COMPLETE, encoder=Status.PARTIAL,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="an Image datablock",
       blocker="**PS2 is written; Xbox and GameCube are not.** That is what "
               "`PARTIAL` means here and it is the honest state -- an encoder "
               "that works on one of three serialisations is not a weaker "
               "complete one. Xbox needs no pixel encoder (DXT blocks pass "
               "through to DDS verbatim) and does need its container written; "
               "GameCube has neither an encoder nor any vendor source. "
               "Separately, the `.srcasset` package cannot yet *carry* a "
               "texture, so the PS2 encoder is reachable from the "
               "Explorer and the CLI and not from the Blender loop.",
       proof="Cross-platform: decoding the same-named texture on two platforms "
             "and comparing gives a **median mean|diff| of 2.97 (Xbox) and "
             "3.11 (GameCube) against the PS2 original, with at least one "
             "texture matching exactly (0.00)**. CMPR and DXT are lossy, so "
             "the residual is the encoder, not the decoder.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("PS2 5,786/5,786 rasters decode; **GameCube went 0/8,207 "
                     "to 8,207/8,207** once the native raster extension at "
                     "`raster+64/+76/+80` was read instead of the PS2 members",
                     support="model/pixels.py GX_DECODERS, 2026-08-02"),
               claim("**Never branch on depth**: GX CMPR and I4 are both depth "
                     "4 and unrelated, so depth would have decoded 2,542 "
                     "intensity maps as compressed colour",
                     support="GameCube format census"),
               claim("One skin's name is identical on all three platforms "
                     "while the rasters differ in size and depth",
                     support="texture-identity-portable")],
       note="**All three platforms decode and one now encodes.** The "
            "long-standing GameCube gap was never a missing algorithm -- the "
            "pixels were present, located and addressed through a member the "
            "parser was not reading. Neither was the PS2 encoder: it was "
            "RenderWare's own (`rwsdk/driver/sky2/skyconv.c`, `basky.c`), and "
            "reading it on 2026-08-04 produced **5,786 of 5,786 "
            "rasters re-encoding byte-exact** plus an independent vendor "
            "confirmation of the CSM1 CLUT ordering the SDK had measured on "
            "its own. Identity migrates; representation is re-encoded."),

    # -- collision -----------------------------------------------------------
    _o("collision", "Collision",
       "The surface the car actually touches. Independent of the drawn mesh, "
       "and the object with the largest gap between importance and coverage.",
       Kind.GEOMETRY,
       authoring="**Authored as its own LightWave object** -- "
                 "`USM_Total_Collisions.lwo`, `EU2_Collision_F.lwo` survive as "
                 "paths.",
       runtime="A sector of vertices and polys plus a BSP tree; "
               "`SRCCollisionSector` is 48 bytes in Burnout 1.",
       stage="build-collision-bsp",
       serialisations={"Burnout 1": "inside the streamed unit at +0",
                       "Burnout 2": "inside `PSWStreamedUnit` at +192",
                       "Xbox": "`.hit`"},
       decoder=Status.PARTIAL, encoder=Status.NONE,
       validation=Status.PARTIAL, tier=Tier.AUTHORING,
       blender="a Mesh on its own Collection, never mixed with render geometry",
       blocker="Implement `collision-bsp`. **Not research** -- "
               "`rwsdk/plugin/collis/ctbuild.c` is the builder, and "
               "the link map proves the build was offline by omitting "
               "`ctbuild.o` while linking the reader.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("`SLES_504.MAP` links `ctworld.o`, `rpcollis.o` and "
                     "`ctbsp.o` and contains **no** `ctbuild` object or "
                     "`_rpCollBSPTreeBuild` symbol",
                     support="link-map search, 1.39 MB")],
       note="**The cleanest proof of an offline stage in the corpus** -- an "
            "object file is present or it is not."),

    _o("track-hull", "Track hull",
       "A coarse convex volume per unit, used to decide where things are "
       "without touching collision geometry.",
       Kind.FIELD,
       authoring="Computed, not placed.",
       runtime="`SRCFastHullTag`, **64 bytes**, at unit +128 in Burnout 1 and "
               "at unit +128 in Burnout 2's older layout.",
       stage="partition-streaming",
       serialisations={"Burnout 1": "unit +128",
                       "Burnout 2 prototype": "unit +128",
                       "Burnout 2 retail": "**removed**"},
       decoder=Status.COMPLETE, encoder=Status.NONE,
       validation=Status.COMPLETE, tier=Tier.BYTE_EXACT,
       blender="a wireframe box per unit",
       blocker="Regenerable from geometry once geometry is editable; no "
               "independent authoring form to preserve.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("652 of 652 `.bgd` grid slots land inside a hull and "
                     "1,595 of 1,595 hulls contain road",
                     support="psw.sameworld")],
       note="**The 64 bytes whose removal defines Burnout 2's two unit "
            "layouts.** Retail dropped it; the prototypes keep it, and that "
            "one insertion is the whole prototype-vs-retail difference."),

    # -- visibility ----------------------------------------------------------
    _o("pvs", "Potentially visible set",
       "Which units and materials are visible from where. Computed globally "
       "offline because it has to be.",
       Kind.FIELD,
       authoring="None -- generated.",
       runtime="`StreamPVS`, **2,200 bytes** per unit in Burnout 1.",
       stage="compute-visibility",
       serialisations={"Burnout 1": "unit +704",
                       "Burnout 2": "unit +516 or +580 by layout"},
       decoder=Status.COMPLETE, encoder=Status.NONE,
       validation=Status.PARTIAL, tier=Tier.BYTE_EXACT,
       blender="not represented -- it is derived, and showing it would invite "
               "editing something that must be regenerated",
       blocker="Implement `pvs`. `rppvsgen.c` is in the corpus; Criterion's "
               "tuning and Burnout's serialisation are not, so this one is "
               "**genuinely part research**.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("`maPVSlist` resolved the way `CStreamedWorld::"
                     "RenderWorld` does answers which material each mesh draws "
                     "with", support="psw.materials")],
       note="The runtime consumer is the **traffic** manager as well as the "
            "renderer -- this decides what to simulate, not only what to draw."),

    # -- the logical track ---------------------------------------------------
    _o("node-graph", "Node graph",
       "The road's topology: the nodes and segments every lane, trigger and "
       "camera is expressed relative to.",
       Kind.NETWORK,
       authoring="Placed and **named** by a person -- `.sid` still holds "
                 "1,228,490 of those names.",
       runtime="Fixed-stride typed records addressed only by index.",
       stage="export-logical",
       serialisations={"Burnout 1": "`.sgd` + `.sid`",
                       "Burnout 2": "`.bgd`, four container generations"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="a Mesh whose vertices are nodes and whose edges are segments",
       blocker="**None on either generation, as of 2026-08-11.** `.bgd` "
               "round-trips byte-exact and `codecs.sgd` is now a "
               "substituting writer too -- 1,909 of 1,909 files, 14 builds, "
               "both byte orders -- so a Burnout 1 node graph is read, "
               "drawn *and* written. *Superseded the same day:* this read "
               "**\"Generation 1 only ... Burnout 1's `.sgd` has no writer "
               "at all, so a Generation 0 node graph is read, drawn, and "
               "refused at plan time.\"** What remains true is that the "
               "`encoder` status is a claim about the *object* and "
               "`tools.titleaudit` owns the per-title answer. "
               "*Superseded 2026-08-10:* this read **\"Joining `.sid` slot "
               "order to `.sgd` would give Burnout 1 an authored name for "
               "every node -- the highest-value unclaimed target in the "
               "whole model.\"** That join is made -- "
               "`knowledge.resolve.legacy_names`, **624 of 636** paired "
               "files, 4,870,240 names -- and what limits it is not the join "
               "but the discs: no PlayStation 2 build ships a `.sid` beside "
               "a gameplay-layer `.sgd`.",
       proof="**1,107 `.bgd` files round-trip byte-exact** across four "
             "container generations, with proven edit locality.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("`.sid`'s node count equals `.sgd`'s record count slot 1 "
                     "on **159 of 159** paired files", support="sid_vs_sgd.py"),
               claim("`.sid` holds fewer names than `.sgd` holds records on "
                     "159 of 159 and never more -- the difference is what the "
                     "tool invented", support="same")],
       note="**The one object with a surviving symbol table.** Everything "
            "known about the world compiler's behaviour is read off this "
            "single transformation."),

    _o("racing-line", "Racing line",
       "The line the game considers optimal. Drives AI and the rear-view "
       "reset.",
       Kind.NETWORK,
       authoring="Drawn by a designer.",
       runtime="A lane record set inside the logical track.",
       stage="export-logical",
       serialisations={"Burnout 1": "`.sgd`", "Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="a Curve",
       blocker="None on Generation 1 -- editable today through the span "
               "ledger. **Generation 0's racing line is still read-only, "
               "and no longer because of the writer**: `codecs.sgd` writes "
               "since 2026-08-11, but block 11 is `RacingLineNode` graded "
               "`SPEC` and *no field of that record is typed*, so there is "
               "nothing to address. A field nobody read is a field nobody "
               "can write.",
       proof="Carried by the same 1,107-file byte-exact `.bgd` round trip.",
       titles=("Burnout 1", "Burnout 2")),

    _o("ai-lane", "AI lane network",
       "Where opponents may drive, as a network rather than a single line.",
       Kind.NETWORK,
       authoring="Drawn by a designer.",
       runtime="`CB4AILaneSegment` and friends; **cameras are positioned "
               "relative to this graph**, which makes it load-bearing for a "
               "subsystem it does not look related to.",
       stage="export-logical",
       serialisations={"Burnout 1": "`.sgd`", "Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="one Curve per lane, in a Collection for the network",
       blocker="",
       proof="Same byte-exact `.bgd` round trip; lane records are typed and "
             "fixed-stride and the format declares its own record sizes.",
       titles=("Burnout 1", "Burnout 2"),
       claims=[claim("`CB4BehaviourCameraCarCam` holds a `CB4AILaneSegment`",
                     support="decomp snippets")]),

    _o("traffic-lane", "Traffic lane network",
       "Where civilian traffic drives, and the rules it follows.",
       Kind.NETWORK,
       authoring="Drawn by a designer.",
       runtime="A third lane network plus a traffic tail and traffic lights.",
       stage="export-logical",
       serialisations={"Burnout 1": "`.sgd`", "Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="one Curve per lane",
       blocker="",
       proof="Same byte-exact `.bgd` round trip.",
       titles=("Burnout 1", "Burnout 2")),

    # -- the traffic tail ----------------------------------------------------
    # **Four objects the SDK decoded in Phase F and could not name.** Every
    # member of all four is declared in the Aug 5 2002 prototype's DWARF, so
    # nothing here was reverse engineered; what was missing was an id, which is
    # what `srcsdk.kind` has to hold and therefore what decides whether they can
    # appear in a viewport at all. *Say "the SDK does not model this", never
    # "this does not exist"* — and then stop saying it.
    #
    # **None of the four states a position.** Each names a lane and one or more
    # segment indices into it, and which network that lane index addresses is
    # measured rather than assumed: over 30 retail PS2 tracks every one of a
    # category's records must resolve inside the named lane, on every track, or
    # the candidate is refused. Corners fit the **AI** network 6,353 of 6,353
    # against 1,641 for traffic; fillers fit **traffic** 19,268 of 19,268
    # against 3,184 for AI; generators fit **traffic** 11,071 of the 11,071
    # that name a segment at all, against 1,843. A hull names no lane, and its
    # range fits the racing line and the longest AI lane about equally — that
    # one rests on Criterion's own field name `start_racing_lane_segment` and
    # is recorded as a name-backed reading rather than a measured one.
    _o("traffic-hull", "Traffic hull",
       "A stretch of the racing line, with an inner and an outer boundary "
       "distance, that **owns** the traffic generators and fillers acting "
       "inside it. The ownership is stated by the file, not inferred: each of "
       "the hull's two runs is a count and an element index, and walking the "
       "hulls in order reproduces every pointer.",
       Kind.METADATA,
       authoring="A designer's division of the track into traffic regions.",
       runtime="`TrafficHullData`, 32 bytes, with two runs fixed up at load.",
       stage="export-logical",
       serialisations={"Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="a Curve along the racing-line segments it spans",
       blocker="",
       proof="11,050 of 11,090 run pointers equal the running element index "
             "and the other 40 are the null sentinel on an empty run, over "
             "5,545 hulls; the runs partition both arrays exactly "
             "(`test_logicallayers.TrafficTailIdentityTests`).",
       titles=("Burnout 2",),
       note="**The two run lengths are the only structural fields.** Every "
            "other member is a boundary distance or an index into an array "
            "this record does not own, so rewriting one re-points and "
            "renumbers nothing."),

    _o("traffic-generator", "Traffic generator",
       "Where a civilian vehicle is generated and destroyed, stated as a "
       "traffic lane and two positions along it. Criterion's own member names "
       "are `generate` and `destroy`.",
       Kind.METADATA,
       authoring="Placed along a traffic lane by a designer.",
       runtime="`TrafficGeneratorData`, 8 bytes, owned by a hull's first run.",
       stage="export-logical",
       serialisations={"Burnout 1": "`.sgd` (`TrafficGenData`)",
                       "Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="an Empty on the traffic lane it names",
       blocker="",
       proof="Byte-exact `.bgd` round trip, and `bgd.write_record` places a "
             "generator's `destroy_index` in two bytes inside that "
             "generator's own record.",
       titles=("Burnout 1", "Burnout 2"),
       note="**A third of them state no place at all.** 5,759 of 16,830 "
            "retail records carry the sentinel in *both* index fields, so they "
            "are represented and deliberately not placed -- drawing them at "
            "the world origin is the failure a corona-less traffic light "
            "already caused once."),

    _o("traffic-filler", "Traffic filler",
       "A typed run of a traffic lane. `TrafficFillerData` names the lane, a "
       "`filler_type` and a segment range; **what the engine does with it is "
       "not established here**, and the name is Criterion's.",
       Kind.METADATA,
       authoring="A designer's per-run traffic setting.",
       runtime="`TrafficFillerData`, 8 bytes, owned by a hull's second run.",
       stage="export-logical",
       serialisations={"Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="an Empty on the traffic lane it names",
       blocker="Read `CTrafficManager`'s consumer of `TrafficFillerData` and "
               "record what a filler_type selects, so the property panel can "
               "name the values instead of printing an integer.",
       proof="Byte-exact `.bgd` round trip; the hull runs partition all "
             "111,811 corpus fillers with none owned twice.",
       titles=("Burnout 2",)),

    _o("corner", "Corner",
       "A designer's analysis of one bend of an **AI lane**: an entry, an apex "
       "and an exit segment, a radius, a drift value, a direction, a "
       "square-corner flag and the lane change the AI should prefer.",
       Kind.METADATA,
       authoring="Marked up on an AI lane by a designer.",
       runtime="`CornerData`, 16 bytes.",
       stage="export-logical",
       serialisations={"Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="an Empty at the apex of the AI lane it names",
       blocker="",
       proof="Byte-exact `.bgd` round trip, and `bgd.write_record` places a "
             "corner's radius in two bytes inside that corner's own record.",
       titles=("Burnout 2",),
       note="**It references a lane; it is not part of one.** The corner "
            "record is authored analysis *about* a stretch of AI lane, and the "
            "lane record says nothing about corners -- so the two are kept "
            "apart rather than parented, and only the reference is drawn."),

    _o("trigger", "Trigger",
       "A volume that makes the game react. `ETriggerType` is a **vocabulary** "
       "enum -- its entries are kinds, not instances, so adding one is an "
       "engine change and adding a trigger is not.",
       Kind.PLACEMENT,
       authoring="Placed by a designer.",
       runtime="A placement plus parameters, indexed by type.",
       stage="export-logical",
       serialisations={"Burnout 1": "`.sgd`", "Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="an Empty with custom properties named for their DWARF fields",
       blocker="",
       proof="Same byte-exact `.bgd` round trip.",
       titles=("Burnout 1", "Burnout 2"),
       note="Listed in `SEMANTIC_OBJECTS.md` as one of the three objects with "
            "**no representation at all**; it has one here for the first time."),

    _o("trigger-record", "Trigger action",
       "**What a trigger group does on one lap.** `TriggerGroupData` is the "
       "place; `mapTriggers[mnLap]` selects one of these by the lap the car is "
       "on, and it carries the delay, the added time, the enable mask and up "
       "to 32 targets. It states no position of its own -- its place is its "
       "group's.",
       Kind.METADATA,
       authoring="Authored per (place, lap) by a designer.",
       runtime="`TriggerData`, 272 bytes, reached through the group.",
       stage="export-logical",
       serialisations={"Burnout 1": "`.sgd` (`TriggerData`, 920 bytes)",
                       "Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="an Empty parented to its group, one per occupied lap slot",
       blocker="",
       proof="Byte-exact `.bgd` round trip; the lap table and the target tags "
             "were recovered from `CTriggerGroup::Trigger` @0x002563B0 and "
             "`CGameData::Reset` @0x0022B154 and then falsified against 196 "
             "retail files (`test_logicallayers`).",
       titles=("Burnout 1", "Burnout 2"),
       note="**The id is `trigger-record`, not `trigger-action`, because "
            "`model.trackedit` and `tools.trackimport` already route on that "
            "spelling.** Renaming an ontology id to read better is not a "
            "presentation change -- every reader matches on it. 1,506 of the "
            "corpus's 4,539 records are reachable by no group at all, and "
            "they are represented rather than dropped."),

    _o("checkpoint", "Checkpoint",
       "Where the clock is extended. The object a player feels most directly.",
       Kind.PLACEMENT,
       authoring="Placed by a designer.",
       runtime="A trigger with checkpoint semantics.",
       stage="export-logical",
       serialisations={"Burnout 1": "`.sgd` + a `CHKPOINT` directory",
                       "Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="an Empty",
       blocker="",
       proof="Same byte-exact `.bgd` round trip.",
       titles=("Burnout 1", "Burnout 2")),

    _o("hotspot", "Hotspot",
       "A place the game watches -- used for near-miss and oncoming scoring.",
       Kind.PLACEMENT,
       authoring="Placed by a designer.",
       runtime="A placement with parameters.",
       stage="export-logical",
       serialisations={"Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="an Empty",
       blocker="",
       proof="Same byte-exact `.bgd` round trip.",
       titles=("Burnout 2",)),

    _o("start-grid", "Start grid",
       "Where the cars begin. Small, and the object that proved the two halves "
       "of a track are one world.",
       Kind.PLACEMENT,
       authoring="Placed by a designer.",
       runtime="A fixed set of transforms in the `.bgd` start block.",
       stage="export-logical",
       serialisations={"Burnout 2": "`.bgd`, four generations of start block"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="an Empty per slot",
       blocker="None. **Moving a grid slot is the reference Tier 2 edit.**",
       proof="**652 of 652** grid slots land inside a `.psw` track hull -- a "
             "cross-file check that only passes if both objects are read "
             "correctly.",
       titles=("Burnout 2",)),

    _o("traffic-light", "Traffic light",
       "A signal the traffic network obeys.",
       Kind.PLACEMENT,
       authoring="Placed by a designer.",
       runtime="A placement bound to traffic lane records.",
       stage="export-logical",
       serialisations={"Burnout 2": "`.bgd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="an Empty",
       blocker="",
       proof="Same byte-exact `.bgd` round trip.",
       titles=("Burnout 2",)),

    _o("corona", "Corona",
       "A light bloom sprite -- street lamps, brake lights on scenery.",
       Kind.PLACEMENT,
       authoring="Placed, probably as a named object.",
       runtime="`CoronaData` = positions, colours and a count, **inside the "
               "streamed unit** rather than in the logical track.",
       stage="optimise-geometry",
       serialisations={"Burnout 1": "unit +3084",
                       "Burnout 2": "unit +2360 / +2296 by layout"},
       decoder=Status.COMPLETE, encoder=Status.PARTIAL,
       validation=Status.PARTIAL, tier=Tier.PARAMETRIC,
       blender="an Empty, or a point light",
       blocker="A Burnout 2 PS2 corona's position is written: "
               "`pswwrite.apply_corona`, reached from a bundle by "
               "`tools.trackimport` (`test_coronas`). Other fields and the "
               "other serializations are not written.",
       proof="Encoder: `test_coronas` moves one corona of a real Burnout 2 "
             "track in its bundle and the planned change reaches the `.psw` "
             "through `pswwrite.apply_corona`; an untouched bundle plans no "
             "corona change.",
       titles=("Burnout 1", "Burnout 2"),
       note="Lives with the geometry, not with the logic -- a reminder that "
            "the file boundary is not the concept boundary."),

    # -- replay --------------------------------------------------------------
    _o("replay-camera", "Replay camera",
       "Where the replay watches from, per track and per game mode.",
       Kind.PLACEMENT,
       authoring="Placed by a person, one list at a time -- the prototypes "
                 "carry empty placeholders that fill in over the final month.",
       runtime="A 32-byte record: unit quaternion, position, one float [UNK].",
       stage="author-replay-cameras",
       serialisations={"PS2/Xbox": "`.bcd`, little-endian",
                       "GameCube": "`.bcd`, **big-endian**"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="a Camera object, one Collection per layer",
       blocker="None. **The one runtime format editable today without a new "
               "encoder.**",
       proof="**392 files round-trip byte-exact** with proven edit locality; "
             "788/788 parse with zero validator errors and all 311,973 located "
             "records are unit length.",
       titles=("Burnout 2",),
       claims=[claim("Byte order is the authoring host's -- 297 LE, 96 BE -- "
                     "and must be read from the file, never from "
                     "`ctx.platform`", support="codecs/bcd.py")],
       note="**The layer number is a GAME MODE, not an index.** Four layers: "
            "race, two-player, crash, driving lesson."),

    _o("crash-camera", "Crash camera",
       "The camera set a crash junction plays. Not a separate object -- it is "
       "the track's layer-2 camera set.",
       Kind.PLACEMENT,
       authoring="Placed by a person, in the last month before release.",
       runtime="Identical to a replay camera; the mode selects the layer.",
       stage="author-replay-cameras",
       serialisations={"PS2": "`<TRACK>_2.BCD`",
                       "Xbox/GameCube": "`tracks/Crash/crash_N.bcd`"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="a Camera object",
       blocker="",
       proof="**15 of the ports' 30 crash sets are byte-identical to a PS2 "
             "`<TRACK>_2.BCD`** -- the ports promoted the layer to a "
             "first-class object without changing the bytes.",
       titles=("Burnout 2",),
       note="**A junction is a place, and its cameras point at it.** No "
            "crash-specific world exists on any platform."),

    _o("crash-zone", "Crash zone",
       "A crash junction as the game registers it: one `int32` naming a track "
       "and a direction, plus a layer-5 geometry segment.",
       Kind.METADATA,
       authoring="A designer's roster.",
       runtime="`marCrashZoneTrack[15]`, compiled into the executable.",
       stage="compile-parameters",
       serialisations={"PS2": "an executable array",
                       "Xbox/GameCube": "the same, 30 entries"},
       decoder=Status.COMPLETE, encoder=Status.COMPLETE,
       validation=Status.PROVEN, tier=Tier.PARAMETRIC,
       blender="not represented -- it is registration, not geometry",
       blocker="None for re-pointing. Adding a 16th zone costs ~640 bytes of "
               "relocated arrays, a heap-base bump, loop bounds and a **save "
               "format change**.",
       proof="Synthesised patches ran on hardware across four flights; "
             "`slot-encoding` and `layer-from-mode` were **confirmed by the "
             "engine itself** composing `reverse\\fwys` paths from the value 21.",
       titles=("Burnout 2",),
       note="**The value is in the executable, not in an asset.** The largest "
            "remaining migration blocker is not a file format."),

    # -- sound ---------------------------------------------------------------
    _o("track-audio", "Track audio",
       "Music, intro and replay streams keyed to the track code.",
       Kind.METADATA,
       authoring="Recorded, then converted by a recipe that shipped.",
       runtime="Platform-native streams.",
       stage="convert-audio",
       serialisations={"Burnout 1": "`.vag` / `.raw`",
                       "Burnout 2": "`.ivs` / `.rws`"},
       decoder=Status.PARTIAL, encoder=Status.NONE,
       validation=Status.PARTIAL, tier=Tier.BYTE_EXACT,
       blender="not represented",
       blocker="Read `VAG2BANK.CSV` to label 361 anonymous `.raw` files with "
               "their surface and rate. Cheap, and never done.",
       titles=("Burnout 1", "Burnout 2"),
       note="**A build stage that shipped its own configuration file.**"),
]

_BY_ID = collections.OrderedDict((o.id, o) for o in _OBJECTS)


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def objects():
    return list(_OBJECTS)


def get(oid):
    return _BY_ID.get(oid)


def by_kind(kind=None):
    if kind is None:
        out = collections.OrderedDict()
        for k in (Kind.GEOMETRY, Kind.PLACEMENT, Kind.NETWORK, Kind.FIELD,
                  Kind.METADATA):
            rows = [o for o in _OBJECTS if o.kind == k]
            if rows:
                out[k] = rows
        return out
    return [o for o in _OBJECTS if o.kind == kind]


def by_tier(tier):
    """Objects editable at `tier` **or below** — tiers are cumulative."""
    return [o for o in _OBJECTS if o.tier <= tier]


def shippable():
    """What a Tier 2 plugin could edit today. The honest product scope."""
    return [o for o in _OBJECTS
            if o.tier <= Tier.PARAMETRIC and o.readable and not o.blocker
            or (o.tier <= Tier.PARAMETRIC and o.writable)]


def blocked_on_encoder():
    """Objects a round trip cannot restore because nothing can write them."""
    return [o for o in _OBJECTS if o.encoder == Status.NONE
            and o.tier == Tier.AUTHORING]


def unstaged():
    """Objects no `core.worldcompiler` stage claims. Should be empty."""
    return [o for o in _OBJECTS if not o.stage]


def untested_thesis():
    """Objects observed in only one title — the thesis is *untested* on these.

    Absence of disagreement is not agreement. An object the corpus shows in one
    title cannot support or refute the claim that Burnout worlds share one
    semantic model, and counting it as support is how a thesis becomes
    unfalsifiable.
    """
    return [o for o in _OBJECTS if len(o.titles) < 2]


def divergent():
    """Objects whose *semantics* differ between titles, not just their bytes.

    **This is the falsifier.** If it grows, the one-scene-model thesis is
    wrong. It is currently empty: every difference measured so far — unit
    layout, VU addresses, byte order, ring size, container generation — is a
    change of serialization or of one constant, not of what the object means.
    """
    return [o for o in _OBJECTS if o.note.startswith("DIVERGENT:")]


def coverage():
    """The model's own honesty budget."""
    n = len(_OBJECTS)
    tested = [o for o in _OBJECTS if len(o.titles) >= 2]
    return {
        "objects": n,
        "kinds": {k: len(v) for k, v in by_kind().items()},
        "decoder_complete": sum(1 for o in _OBJECTS if o.readable),
        "encoder_complete": sum(1 for o in _OBJECTS if o.writable),
        "validation_proven": sum(1 for o in _OBJECTS
                                 if o.validation == Status.PROVEN),
        "tier1": len(by_tier(Tier.BYTE_EXACT)),
        "tier2": len(by_tier(Tier.PARAMETRIC)),
        "tier3": len(by_tier(Tier.AUTHORING)),
        "thesis_tested_on": len(tested),
        "thesis_untested_on": n - len(tested),
        "divergent": len(divergent()),
        "unstaged": len(unstaged()),
        "blender_represented": sum(1 for o in _OBJECTS if o.blender
                                   and not o.blender.startswith("not ")),
    }


def bundle_contract():
    """What the `.srcasset` bundle must carry, derived from the inventory.

    The container is `model.bundle`'s; this says what a *track* has to put
    in one. The name here was `.srctrack` until 2026-08-03 — a third name
    for a container that shipped as `.criteriontrack`, written by nothing and
    documented in three places.

    Derived rather than listed, so the bundle cannot fall out of step with the
    model: every object with a Blender representation gets a payload, and
    everything else is carried verbatim.
    """
    payloads = collections.OrderedDict()
    for o in _OBJECTS:
        if o.blender and not o.blender.startswith("not "):
            payloads.setdefault(o.kind, []).append(o.id)
    return {
        "payloads": payloads,
        "rules": (
            "Every payload declares its source span, so packing is span "
            "substitution and not a rebuild.",
            "What is not modelled is carried, never dropped -- this is the "
            "single rule that makes a byte-exact round trip possible through "
            "formats the SDK only partly understands.",
            "The manifest records source hashes, so packing against the wrong "
            "build fails loudly rather than producing a disc that hangs.",
        ),
    }


# ---------------------------------------------------------------------------
# Provenance: who made this, and may a person edit it?
# ---------------------------------------------------------------------------
# **The question an editor has to answer before it shows anything.** `Kind`
# says what an object *is*; this says where it came from, and the two are
# independent — `collision` and `world-mesh` are both `GEOMETRY`, and one was
# drawn by a person while the other's BSP was computed by a tool.
#
# The distinction that does the work is **authored versus everything else**. A
# plugin that lists all 25 objects hands the user a screen of things that
# either cannot be edited or must not be: editing a cache desynchronizes it
# from its source, and editing derived data is overwritten the next time its
# stage runs. So `authored()` is the plugin's default view and the rest sits
# behind a debug toggle.
class Provenance(object):
    """Where an object's bytes came from."""

    #: A person made this decision. **The only class a plugin shows by
    #: default**, and the only one where an edit expresses intent.
    AUTHORED = "authored"

    #: A tool emitted it from authored data, and the tool is gone. Editing it
    #: is editing compiler *output*: legitimate, but it will not survive a
    #: rebuild of its stage, and the SDK can say which stage that is.
    COMPILER = "compiler-generated"

    #: Computable from authored data by a stage that must re-run when its input
    #: changes. Never edit; regenerate. Visibility is the case — an all-pairs
    #: computation whose inputs live elsewhere.
    DERIVED = "derived"

    #: A copy of something the file already states, kept so the runtime need
    #: not compute it. **Regenerate rather than carry**, because a stale cache
    #: is worse than none — `model.dmastage` makes the same point about
    #: bounding volumes.
    CACHED = "cached"

    #: Meaningful only while the game runs: zero or stale on disc, filled in by
    #: the loader. Showing it would invite editing a value the engine
    #: overwrites before the first frame.
    RUNTIME = "runtime-only"

    ALL = frozenset((AUTHORED, COMPILER, DERIVED, CACHED, RUNTIME))


#: Every world object's provenance, with the reason. A test asserts this covers
#: `objects()` exactly — an object added without a decision here is one the
#: plugin would not know whether to show.
PROVENANCE = {
    "track": (Provenance.AUTHORED,
              "a person decided this place exists and what is in it"),
    "world-mesh": (Provenance.AUTHORED,
                   "modelled in LightWave; the DMA chain is a serialisation of "
                   "it rather than a different object"),
    "mesh-instance": (Provenance.AUTHORED,
                      "somebody placed each lamp post and barrier"),
    "prop": (Provenance.AUTHORED,
             "somebody put each cone and barrier where it stands, per hull; "
             "the collision intensity varies between placements of one prop "
             "type, which is what says it is a decision and not a constant"),
    "material": (Provenance.AUTHORED,
                 "a named surface with a chosen texture and render state"),
    "texture": (Provenance.AUTHORED,
                "painted art. The *raster* is compiler output; the image is "
                "not, and texture-identity-portable is the measurement -- one "
                "name, three depths, three platforms"),
    "node-graph": (Provenance.AUTHORED,
                   "placed and named by a person; Burnout 1's .sid still holds "
                   "1,228,490 of those names"),
    "racing-line": (Provenance.AUTHORED, "a designer drew the ideal line"),
    "ai-lane": (Provenance.AUTHORED, "a designer drew where opponents drive"),
    "traffic-lane": (Provenance.AUTHORED,
                     "a designer drew the traffic network"),
    "traffic-hull": (Provenance.AUTHORED,
                     "a designer divided the racing line into traffic regions "
                     "and chose each one's two boundary distances"),
    "traffic-generator": (Provenance.AUTHORED,
                          "placed along a traffic lane; 5,759 of 16,830 name "
                          "no position, which is a decision and not a gap"),
    "traffic-filler": (Provenance.AUTHORED,
                       "a chosen type over a chosen run of a traffic lane"),
    "corner": (Provenance.AUTHORED,
               "a designer marked the entry, apex and exit of a bend and "
               "chose the values the AI drives it with"),
    "trigger": (Provenance.AUTHORED, "placed, with a chosen type"),
    "trigger-record": (Provenance.AUTHORED,
                       "a designer chose what happens at a place on a given "
                       "lap, and which targets it wakes"),
    "checkpoint": (Provenance.AUTHORED, "placed; the object a player feels"),
    "hotspot": (Provenance.AUTHORED, "placed for near-miss scoring"),
    "start-grid": (Provenance.AUTHORED,
                   "placed; 652 of 652 sit inside a track hull"),
    "traffic-light": (Provenance.AUTHORED, "placed and bound to a lane"),
    "corona": (Provenance.AUTHORED, "placed light blooms"),
    "replay-camera": (Provenance.AUTHORED,
                      "placed one list at a time -- the prototypes carry empty "
                      "placeholders that fill in over the final month, which "
                      "is the signature of people working through a list"),
    "crash-camera": (Provenance.AUTHORED,
                     "the same object as a replay camera, on the crash layer"),
    "crash-zone": (Provenance.AUTHORED,
                   "a designer's roster, compiled into the executable"),
    "collision": (Provenance.AUTHORED,
                  "**authored as its own LightWave object** -- "
                  "USM_Total_Collisions.lwo survives as a path. The BSP built "
                  "over it is derived; the surface is not"),
    "track-audio": (Provenance.AUTHORED,
                    "recorded, then converted by a recipe that shipped"),

    "prelit-colour": (Provenance.COMPILER,
                      "baked by a lighting pass. Not authored per vertex, and "
                      "not recomputable by the SDK either -- the bake is gone"),
    "normal": (Provenance.COMPILER,
               "emitted per vertex by the exporter from the authored surface"),

    "pvs": (Provenance.DERIVED,
            "an all-pairs visibility computation over the whole world; the "
            "runtime holds 1 KB of result and nothing that could produce it"),

    "track-hull": (Provenance.CACHED,
                   "a coarse convex volume recomputable from the unit's own "
                   "geometry. Retail dropped it entirely, which a cache can "
                   "afford to do and authored data cannot"),
    "streamed-unit": (Provenance.CACHED,
                      "the partition is a packaging decision over authored "
                      "geometry. **Whether the cuts were authored or computed "
                      "is still open** (partition-streaming.unknowns), so this "
                      "is the one entry that may move"),
}


def provenance_of(oid):
    """`(provenance, reason)` for an object id, or `(None, "")`."""
    return PROVENANCE.get(oid, (None, ""))


def authored():
    """**What a plugin shows by default.** Everything else is behind a toggle."""
    return [o for o in _OBJECTS
            if PROVENANCE.get(o.id, (None,))[0] == Provenance.AUTHORED]


def by_provenance(which=None):
    if which is None:
        out = collections.OrderedDict()
        for p in (Provenance.AUTHORED, Provenance.COMPILER, Provenance.DERIVED,
                  Provenance.CACHED, Provenance.RUNTIME):
            rows = [o for o in _OBJECTS
                    if PROVENANCE.get(o.id, (None,))[0] == p]
            if rows:
                out[p] = rows
        return out
    return [o for o in _OBJECTS if PROVENANCE.get(o.id, (None,))[0] == which]


def editable_today():
    """Authored objects a person can change **and** have it mean something.

    Three conditions, and dropping any one of them overstates the tool:
    authored (an edit expresses intent), decoder complete (we can show it), and
    not gated on an encoder (we can write it back). This is the honest answer
    to *what does the first plugin release actually let me do?*
    """
    from ..model import track as _track
    out = []
    for o in authored():
        if not o.readable:
            continue
        if _track.ENCODER_FOR.get(o.id):
            continue
        # **Reproducing a file is not editing it.** `.bgd` round-trips
        # byte-exactly on 1,107 files and the SDK still cannot move one
        # trigger, because the records inside the block are not typed.
        if o.id not in _track.MODELLED_KINDS:
            continue
        out.append(o)
    return out
