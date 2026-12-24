"""
srcsdk.model.trackresource — one logical authoring resource, many physical files.

**The distinction this module exists to keep.** A modder edits a *thing*: the
collision surface of Airport Terminal, the triggers of Race 2. The disc stores
*files*, and the two do not correspond one-to-one in either direction:

    one logical resource  ->  many physical consumers   (collision, §1)
    identical physical data  ->  many logical resources (race layers, §2)

Both directions are measured, on the same track, pointing opposite ways. That
is why neither byte equality nor file count may decide ownership on its own,
and why every `Resource` below carries the evidence that settled it rather than
a bare verdict.

1. Collision is one resource with several consumers
---------------------------------------------------
Between `APTL.PSW` and `APTL.P2W` (Generation 1, PS2 retail): 78 of 78 units
carry the same mesh count, **2,244 of 2,244 render payloads are byte-identical**,
both decode 279,067 vertices, and **0 of 2,998,960 collision bytes differ**.
What *does* differ is 1,874 mesh records, 71,039 bytes of unit header and 58% of
the PVS — pointers and visibility, which is exactly what a second streaming
build of one authored world changes. A coincidence does not reproduce two
million bytes of geometry and then disagree about the pointers into it.

Generation 0 says the same thing and needed a different key to say it. A
Burnout 1 world ships **three** builds — `.PSW`, `.P1W`, `.P2W` — and its units
repeat three or four times around a streaming ring, so `unit.index` is a ring
slot rather than a place and matching by it is meaningless. Scored over 16
tracks x 2 variant pairs:

    join key        keys shared    unique within a file
    hull_id           1 of 47      no
    unit bbox        47 of 47      yes
    collision hash   47 of 47      yes

and joining on the bounding box, **2,146 of 2,146 non-empty places carry
identical collision**. The two places that do not join are one degenerate unit
(0 meshes, no collision, all-zero bbox) present in `EU2.PSW` and absent from its
variants. `hull_id` is not a key and was the obvious wrong guess.

2. Byte-identical layers are not one resource
----------------------------------------------
`APTL1_01.BGD` and `APTL2_01.BGD` are byte-identical, and so are their
counterparts on **29 of 30** Generation 1 tracks. The thirtieth is the whole
argument: **`APTS` forward differs**, on PS2 NTSC-U, PAL, NTSC-J, Xbox and
GameCube alike, and the difference is 69 bytes of one block — `trigger_groups`,
the layer's own gameplay content. `P2P2` differs too on Xbox and NTSC-J while
matching elsewhere, so the equality is not even stable across regions.

Layer 1 is `eGAMEMODE_NORMAL` and layer 2 is `eGAMEMODE_CUSTOM_SERIES`
(`model.gamemode`). They are two authored layers that a designer usually left
alike. **Merging them because their bytes match would delete APTS's triggers**,
and `POLICY_INDEPENDENT` is what stops it.

Generation 0 repeats the pattern with a different shape: `{1,5,8}` are identical
on 16 of 16 tracks and `{2,3,4}` on 16 of 16, but `{6,7}` agree on only 4 of 16
and `1` vs `2` on 2 of 16. A family that varies is a family of independent
things.

What this module will not do
----------------------------
It does not infer a resource from a filename, it does not merge two resources
because their bytes match today, and where the evidence is a platform's absence
it says so rather than generalizing the platform that has it. Every claim that
could not be measured is `EVIDENCE_UNKNOWN`, and `POLICY_UNDETERMINED` is a
verdict, not a placeholder to be resolved by convenience.

**Both are currently unused, and that is a result rather than a tidy-up.** The
last `POLICY_UNDETERMINED` row was Generation 0 world geometry, closed
2026-08-11 by measuring it: 43,734 of 43,734 decoded meshes identical across 16
tracks and three builds. The constants stay because the next unmeasured
relationship needs somewhere honest to sit.

3. Generation 2/3 has no sharing question to answer
----------------------------------------------------
`resources("gen2")` returns `()`, and the reason is structural rather than
ignorance: **a Generation 2/3 track directory holds exactly one of each file** --
`STREAMED.DAT`, `STATIC.DAT`, `GAMEDATA.BGD`, `ENVIRO.DAT` and (from Revenge)
`PROPINST.DAT`. Measured over 37 Burnout 3 track directories, 37 Revenge and 27
Dominator: no variant pair exists *inside* a directory, so no resource has a
second consumer and nothing can be left stale. `K1_V1` and `K1_V2` are separate
directories with separate worlds — different routes, the way `APTL` forward and
reverse are separate tracks on Generation 1 too.

So the hazard this module exists to prevent does not arise there, and publishing
a Generation 2/3 ownership table would be describing a structure that has
nothing to own. What is genuinely unmeasured is that generation's *event* model;
it is not needed, because no fan-out is possible.

Stdlib-only. Names no file and opens none: `tools.trackimport` resolves
consumers on disc, this module says what a consumer *is*.
"""
import collections

# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------
#: How widely one resource reaches. **Scope is about authoring, not storage** --
#: collision is `SCOPE_TRACK` because editing it changes every event, whatever
#: file it happens to live in.
SCOPE_TRACK = "track-wide"          # every event on the track sees this
SCOPE_WORLD = "world-wide"          # the streamed world, all its builds
SCOPE_LAYER = "event-layer"         # one gameplay layer only
SCOPE_MODE = "mode-specific"        # one game mode's own document
SCOPE_PLATFORM = "platform-build"   # exists only on some platforms
SCOPE_UNKNOWN = "unknown"

#: What an edit is allowed to do to the resource's physical copies.
#:
#: `POLICY_SPLITTABLE` is the honest answer for most shared resources: the
#: engine consumes one authored thing, *and* a modder may legitimately want the
#: builds to diverge — different collision for two-player, say. Recording that
#: as `POLICY_ALWAYS_SHARED` would forbid a reasonable edit; recording it as
#: `POLICY_INDEPENDENT` would silently leave a consumer stale.
POLICY_ALWAYS_SHARED = "always-shared"
POLICY_SPLITTABLE = "shared-by-default-but-splittable"
POLICY_INDEPENDENT = "independent"
POLICY_UNDETERMINED = "cannot-be-determined"

#: Why two physical copies are equal, when they are. **The grade is the whole
#: point**: `EVIDENCE_INCIDENTAL` and `EVIDENCE_COMPILE_TIME` can look the same
#: in a byte comparison and mean opposite things for an exporter.
EVIDENCE_COMPILE_TIME = "compile-time"   # one source, several builds
EVIDENCE_STRUCTURAL = "structural"       # the format or engine requires it
EVIDENCE_INCIDENTAL = "incidental"       # equal in retail, free to differ
EVIDENCE_NOT_EQUAL = "not-equal"         # the copies genuinely differ
EVIDENCE_UNKNOWN = "unknown"             # not measured

#: How a consumer's records are matched against another consumer's. A resource
#: with more than one consumer and no join key **cannot be fanned out**, and
#: saying so is the difference between a refusal and a corruption.
JOIN_UNIT_INDEX = "unit index"
JOIN_UNIT_BBOX = "unit bounding box"
JOIN_WHOLE_FILE = "whole file"
JOIN_NONE = None

#: Who owns a resource in the authoring hierarchy. **Not the same as scope** --
#: scope says how far an edit reaches, `owner` says where a modder looks for it.
#: Collision is `OWNER_WORLD` and `SCOPE_TRACK`: it lives under the world
#: because that is what holds it, and an edit reaches every event.
OWNER_WORLD = "world"
OWNER_EVENT = "event"
OWNER_TRACK = "track"

#: What the bundle return path can do with it. `writable` means at least one
#: field or geometry payload has a guarded writer; it does not promise that
#: every field, count change, or platform is covered. `DERIVED` is regenerated
#: from something else and must never be copied between builds.
STATE_WRITABLE = "writable"
STATE_DERIVED = "derived"
STATE_READ_ONLY = "read-only"

#: The semantic groups an event's resources fall into, and the whole of the
#: vocabulary — a resource naming a group not in here is refused by
#: `tests/test_hierarchy.py`, because an open-ended set of group names is a
#: hierarchy nobody can read at a glance.
#:
#: **These are concerns, not containers.** They exist because a modder arrives
#: asking *"where is the traffic?"* rather than *"which block of the `.bgd` is
#: that?"*, and every one of them is a question with a different answer for
#: whoever is editing: racing decides where the AI drives, traffic decides what
#: else is on the road, gameplay decides what the game does about it, and
#: presentation decides what the replay looks like.
GROUP_RACING = "Racing"
GROUP_TRAFFIC = "Traffic"
GROUP_GAMEPLAY = "Gameplay"
GROUP_PRESENTATION = "Presentation"
GROUPS = (GROUP_RACING, GROUP_TRAFFIC, GROUP_GAMEPLAY, GROUP_PRESENTATION)

#: The world's two master collections, and the whole of that vocabulary — a
#: resource naming a container not in here is refused by
#: `tests/test_hierarchy.py`, for the same reason `GROUPS` is closed.
#:
#: **`Geometry` is the track and `Environment` is what surrounds it.** The
#: distinction is what a modder is doing, not which file the bytes came from:
#: the streamed road, the collision under it, the instanced scenery beside it
#: and the props on it are one job, and they arrived from two different files
#: with two different writers. The sky, the backdrops and the water are
#: context.
#:
#: A resource with **no** container sits directly under `World`. That is right
#: for the atmosphere, which is a set of values rather than a place, and for
#: everything an event owns.
CONTAINER_GEOMETRY = "Geometry"
CONTAINER_ENVIRONMENT = "Environment"
CONTAINERS = (CONTAINER_GEOMETRY, CONTAINER_ENVIRONMENT)

Resource = collections.namedtuple(
    "Resource",
    "key label scope policy consumers join evidence measured note "
    "owner collection state group container")
#: Every field after `note` has a default, so a resource states only what is
#: not obvious. A resource with no collection is one Blender does not draw;
#: a resource with no `group` sits directly under whatever owns it, which is
#: the right answer for the world's own resources and for the one event
#: resource — the road topology — that belongs to no single concern.
#:
#: `container` is `group`'s counterpart on the **world** side: the master
#: collection this resource's own collection nests inside. `group` answers
#: *"which of the event's concerns?"* and `container` answers *"is this the
#: track or what surrounds it?"*, and they are separate fields because a
#: resource has at most one of them — the world owns no concerns and an event
#: owns no geometry. Empty means "directly under whatever owns it", which is
#: what `Environment` and the logical layers want.
Resource.__new__.__defaults__ = (OWNER_WORLD, None, STATE_READ_ONLY, "", "")

#: A physical consumer: which extension carries it, and on which platforms.
#: `platforms=None` means every platform of the generation.
Consumer = collections.namedtuple("Consumer", "ext role platforms")

_ALL = None



# ---------------------------------------------------------------------------
# The event layer's own resources
# ---------------------------------------------------------------------------
#: A gameplay layer's authored objects, which both generations hold and neither
#: shares. **One builder, two generations**, because the logical concepts are
#: the same and only the container differs — a Burnout 2 track keeps them in
#: `<track><layer>_<zone>.bgd` and a Burnout 1 track in `<track><n>.sgd`. Making
#: these Generation 1 types and retrofitting Generation 0 is exactly the
#: abstraction the standing rule forbids.
#:
#: Every one is `POLICY_INDEPENDENT` and `JOIN_NONE`: one file, one layer, no
#: fan-out. The evidence is `EVIDENCE_INCIDENTAL` — layers are frequently
#: byte-identical and `APTS` forward proves that is content, not ownership.
def _layer_resources(ext, generation):
    """The event-local resources of one generation, as a tuple."""
    def one(key, label, collection, state=STATE_READ_ONLY, note="", group=""):
        return Resource(
            key, label, SCOPE_LAYER, POLICY_INDEPENDENT,
            (Consumer(ext, "one gameplay layer", None),),
            JOIN_NONE, EVIDENCE_INCIDENTAL,
            "Layers are frequently byte-identical and the family varies: "
            "APTS forward differs where 29 of 30 Generation 1 tracks agree, "
            "and Generation 0's identical sets differ per track.",
            note, OWNER_EVENT, collection, state, group)

    writable = STATE_WRITABLE if generation in ("gen0", "gen1") else         STATE_READ_ONLY
    out = [
        # **The one event resource with no group, and that is the finding.**
        # The node array is the substrate *both* lane networks index — an AI
        # lane's center line and a traffic lane's are midpoints of the same
        # nodes — so filing it under Racing would make the traffic network
        # look like a consumer of somebody else's data, and filing it under
        # Traffic would do the reverse. It sits beside the concerns, not
        # inside one.
        one("road-topology", "Road topology", "Road topology", writable,
            "The node array: road-edge sample points, two per segment. **Not "
            "a pathfinding graph** -- it carries no adjacency and the only "
            "thing that indexes it is SegmentNodeData.mauNodes16."),
        one("triggers", "Trigger groups", "Trigger groups", writable,
            "**A group is a place and its eight slots are laps.** "
            "`mapTriggers[mnLap]` fires one trigger, chosen by the lap the "
            "car is on, and `mnNumTriggers` bounds the loader's fixup rather "
            "than counting anything. So the lap slots are drawn inside their "
            "group and never as siblings of it.",
            GROUP_GAMEPLAY),
        one("checkpoints", "Checkpoints", "Checkpoints", writable,
            "A checkpoint is a trigger whose ETriggerType says so; it is the "
            "same records, presented apart because a lap marker and a generic "
            "volume are different things to edit.",
            GROUP_RACING),
        one("traffic-lights", "Traffic lights", "Traffic lights", writable,
            "", GROUP_TRAFFIC),
        one("hotspots", "Hotspots", "Hotspots", STATE_READ_ONLY,
            "Decoded for inspection, but hotspot spline and start-node edits "
            "have no native return route through this bundle. The 336-byte "
            "variant's four lane entries are measured at +16/80; a 448-byte "
            "variant remains unresolved. The separate "
            "cardinality API can rebuild record counts; Blender Apply cannot "
            "author hotspot fields, so a writable label would promise an "
            "output it does not produce.",
            GROUP_GAMEPLAY),
        one("start-grid", "Start grid", "Start grid", writable, "",
            GROUP_RACING),
    ]
    if generation == "gen1":
        out += [
            one("ai-lanes", "AI lanes", "AI lanes", writable,
                "Where racing AI may route. Carries the change-lane tables, "
                "which are the actual routing graph.",
                GROUP_RACING),
            one("racing-line", "Racing line", "Racing line", writable,
                "RacingSegmentData has no change-lane table, so this network "
                "offers no routing choice: it is the line, not a set of "
                "options.",
                GROUP_RACING),
            one("traffic-lanes", "Traffic lanes", "Traffic lanes", writable,
                "Where civilian traffic may route; carries density, speed, "
                "proximity and LOD per segment.",
                GROUP_TRAFFIC),
            # **The traffic tail: four resources, one owner, and the ownership
            # is stated by the file.** A hull carries each of its two runs as a
            # count and an element index, so *"this generator belongs to that
            # hull"* needs no proximity test — 11,050 of 11,090 run pointers
            # equal the running element index and the other 40 are the null
            # sentinel on an empty run.
            one("traffic-hulls", "Traffic hulls", "Traffic hulls", writable,
                "A stretch of the racing line that owns the generators and "
                "fillers acting inside it. Only its two run lengths are "
                "structural; every other member is a boundary distance or an "
                "index into an array the hull does not own.",
                GROUP_TRAFFIC),
            # **This entry read `collection=None`, `STATE_READ_ONLY` and "no
            # Blender representation, because a generator states a lane and two
            # positions along it rather than a place". Both halves were
            # wrong.** Read-only was corrected in Phase F — an index names an
            # existing record, so rewriting it renumbers nothing and
            # `bgd.write_record` places `destroy_index` in two bytes inside the
            # generator's own record. And *a lane and a position along it IS a
            # place*, once the network the index addresses is measured rather
            # than assumed: the **traffic** network, on 11,071 of the 11,071
            # retail records that name a segment at all, against 1,843 for the
            # AI network and 299 for the racing line.
            one("traffic-generators", "Traffic generators",
                "Traffic generators", writable,
                "Named by Criterion `generate` and `destroy`. 5,759 of 16,830 "
                "retail records carry the sentinel in both index fields and "
                "therefore state no place; they are represented and "
                "deliberately not placed.",
                GROUP_TRAFFIC),
            one("traffic-fillers", "Traffic fillers", "Traffic fillers",
                writable,
                "A lane, a `filler_type` and a segment range. What the engine "
                "does with one is not established; the name is Criterion's.",
                GROUP_TRAFFIC),
            # **Racing, not Traffic, and the file decided that.** The obvious
            # filing is beside the other three, because they arrived together
            # and share a decoder. But a corner's `lane_index` addresses the
            # **AI** network — 6,353 of 6,353 records resolve inside the named
            # AI lane against 1,641 of 6,353 inside the named traffic lane --
            # so it is authored analysis of where the *racing* line of the AI
            # runs, and grouping it with traffic would put it under a concern
            # it has no relationship with.
            one("corners", "Corners", "Corners", writable,
                "Authored analysis of a bend of an **AI lane** -- entry, apex, "
                "exit, radius, drift value, preferred lane change. It "
                "references a lane and is not part of one, so the two are "
                "kept apart rather than parented.",
                GROUP_RACING),
        ]
    else:
        out += [
            # **Generation 0's one network is filed under Racing and that is a
            # choice worth stating.** Its splines carry both the racing and the
            # traffic discipline in one array, so either group would be half
            # right; Racing is chosen because a Generation 0 spline is what the
            # AI drives, and the collection keeps Criterion's own neutral name
            # rather than borrowing Generation 1's three.
            one("splines", "Splines", "Splines", writable,
                "Generation 0 ships ONE network where Generation 1 ships "
                "three. A SplineData states a type and a lane discipline, and "
                "nothing measured says which of Generation 1's networks -- if "
                "any -- it corresponds to, so it is not called an AI lane.",
                GROUP_RACING),
            # **This row read `collection=None` and *"not addressable from the
            # bundle: the projection puts them in gameplay_layers, which
            # trackedit._bundle_fields does not walk"*, which was true and was
            # a decoded subsystem quietly losing every edit.** T434, closed in
            # Phase G: they take Generation 1's own key, they are classified
            # per field, `SGD_BLOCK_FOR` routes them, and they draw beside
            # Generation 1's under the same concern.
            one("traffic-generators", "Traffic generators",
                "Traffic generators", writable,
                "A Generation 0 generator names a **spline** and a spawn node "
                "on it, so unlike Generation 1's it resolves a position -- "
                "which is derived from those two fields and not stored, so "
                "moving the point expresses nothing the record can hold.",
                GROUP_TRAFFIC),
        ]
    return tuple(out)


def _world_extras(ext, gen1=False):
    """Resources the resident half carries beside its scenery.

    Both generations keep these in the `.pss`, so both get them from one
    builder. **Crash-event data is deliberately not here**: a crash junction is
    a *gameplay layer* (`EGameModeUniqueTypes` 4, digit 5) and therefore an
    event, not a resource of the world — inventing a "crash data" resource
    would put one event's contents beside the track's.
    """
    return (
        Resource(
            "environment", "Environment", SCOPE_TRACK, POLICY_ALWAYS_SHARED,
            (Consumer(ext, "static half", None),),
            JOIN_WHOLE_FILE, EVIDENCE_STRUCTURAL,
            "One file per track, no variant, so nothing can disagree.",
            ("Generation 1 PS2 fog, weather and light fields return through "
             "the exact-source .PSS writer. Other generations and platforms "
             "remain inspection only. A sun direction is deliberately not "
             "turned into a lamp: the world is already vertex-lit." if gen1
             else "Fog and light are presented for inspection; this generation "
             "has no bundle return route for them."),
            # **`Atmosphere` under `Environment`, not `Environment` under
            # `World`.** It is one empty carrying fog, the light direction
            # and the weather states; grouping it with the sky, the
            # backdrops and the water puts every value describing the air
            # in one place, and keeping the old name would have collided
            # with its own container and been uniquified to
            # `Environment.001` — a name no model contains.
            OWNER_WORLD, "Atmosphere",
            STATE_WRITABLE if gen1 else STATE_READ_ONLY, "",
            CONTAINER_ENVIRONMENT),
        # **Writable since 2026-08-14 (T444), and it was `STATE_READ_ONLY`.**
        # A placed prop's transform goes back through
        # `codecs.psswrite.apply_prop` — into `mpProps` *and* `mpPropsBackup`,
        # 4 bytes for a one-axis move — so calling this read-only is a
        # capability recorded absent that nothing would ever re-check. It also
        # decides presentation: `blender.scenebuild` hides the collections this
        # table calls read-only, so a stale entry here would hide the one
        # editable subsystem in the static world.
        #
        # Its separate collection keeps prop placement identities distinct
        # from the resident meshes. Generation 1 PS2 also writes a prop's
        # shared mesh through the exact-source render-chain route.
        Resource(
            "props", "Props", SCOPE_TRACK, POLICY_ALWAYS_SHARED,
            (Consumer(ext, "static half", None),),
            JOIN_WHOLE_FILE, EVIDENCE_STRUCTURAL,
            "One file per track. A placement is a transform over a mesh the "
            "same file holds, and the record states its own type and slot.",
            "A prop placement has a guarded transform writer. Generation 1 "
            "PS2 also supports exact-source replacement of its shared render "
            "mesh; a mesh edit affects every copy of that prop type. The "
            "writer refuses edits it cannot encode or read back.",
            OWNER_WORLD, "Props", STATE_WRITABLE, "",
            CONTAINER_GEOMETRY),
    )


#: Replay cameras: one document per game mode, never shared between modes.
def _camera_resource(ext, role, note=""):
    return Resource(
        "replay-cameras", "Replay cameras", SCOPE_MODE, POLICY_INDEPENDENT,
        (Consumer(ext, role, None),), JOIN_NONE, EVIDENCE_INCIDENTAL,
        "One file per game mode. The layer a mode reads is decided by a jump "
        "table over EGameMode, not by the track.",
        # **`OWNER_TRACK`, and it read `OWNER_EVENT` until 2026-08-15.**
        # `owner` decides which collection these nest inside, and an "event"
        # here is one **gameplay layer** — `EGameModeUniqueTypes`, the `%1x`
        # of `<track><layer>_<zone>.bgd`. A camera set is not selected by that
        # enum at all: `CReplayCameraData::Setup` switches **`EGameMode`** (22
        # members) onto four `.bcd` layers, which is a different dimension with
        # a different arity.
        #
        # The consequence was visible and wrong. A bundle carries **one**
        # gameplay layer and **all four** camera layers, so nesting the cameras
        # under the event put `layer2.crash` — 1,201 crash replay cameras --
        # inside a collection named `Race`, telling a modder that the crash
        # junction's cameras are part of the race. Owning them at the track is
        # what the file layout already says: `<track>_<mode>.bcd` sits beside
        # the track, one per mode, and no gameplay layer names any of them.
        # **And therefore no `group`.** A concern — `Racing`, `Traffic`,
        # `Gameplay`, `Presentation` — is the *event's* subdivision, which is
        # what `test_a_world_resource_never_claims_an_event_concern` pins, and
        # its stated reason is this one exactly: a resource drawn inside one
        # event's folder while an edit to it reaches every event on the track
        # is the mistake `Collision` under a race already had to be corrected
        # for. Keeping `Presentation` while moving the owner would have
        # reproduced it one level up. The cameras sit directly under the track.
        note, OWNER_TRACK, "Replay cameras", STATE_WRITABLE, "")

# ---------------------------------------------------------------------------
# Generation 0 — Burnout 1
# ---------------------------------------------------------------------------
#: The world-build extensions each platform's **executable** names, which is a
#: stronger statement than what happens to be on a disc. Burnout 1's PS2 binary
#: carries an extension table reading `hit, _col.bsp, bsp, /, .p1w, .p2w, .psw,
#: _x, .bsp, .src, .sri, .dic, .srs, PVS.txt, SAC.txt`; the GameCube binary's
#: same table **has no `.p2w` entry at all**, and the GameCube disc has no such
#: file. The absence is in the code, not just the data.
#:
#: Xbox is a different world format entirely and keeps its collision in a
#: *separate file* — so on Xbox the collision resource has exactly one
#: consumer, and the fan-out question does not arise.
GEN0_WORLD_BUILDS = {
    "ps2": (".psw", ".p1w", ".p2w"),
    "gamecube": (".psw", ".p1w"),
    "xbox": (".xbw",),
}

GEN1_WORLD_BUILDS = {
    "ps2": (".psw", ".p2w"),
    "gamecube": (".psw", ".p2w"),
    "xbox": (".psw", ".p2w"),
}

GENERATION0 = (
    Resource(
        "collision", "World collision", SCOPE_TRACK, POLICY_SPLITTABLE,
        (Consumer(".psw", "streamed world", ("ps2", "gamecube")),
         Consumer(".p1w", "one-player build", ("ps2", "gamecube")),
         Consumer(".p2w", "two-player build", ("ps2",)),
         Consumer(".hit", "collision, its own file", ("xbox",))),
        JOIN_UNIT_BBOX, EVIDENCE_COMPILE_TIME,
        "2,146 of 2,146 non-empty places identical across 16 tracks x 2 "
        "variant pairs, joined on unit bbox; hull_id scored 1 of 47 and is "
        "not a key. The 2 unjoined places are one empty unit.",
        "On Xbox collision is `.hit`, a separate file with one consumer, so "
        "the fan-out question does not arise there.",
        OWNER_WORLD, "Collision", STATE_WRITABLE, "", CONTAINER_GEOMETRY),
    Resource(
        "world-geometry", "World render geometry", SCOPE_WORLD,
        POLICY_SPLITTABLE,
        (Consumer(".psw", "streamed world", ("ps2", "gamecube")),
         Consumer(".p1w", "one-player build", ("ps2", "gamecube")),
         Consumer(".p2w", "two-player build", ("ps2",)),
         Consumer(".xbw", "streamed world", ("xbox",))),
        JOIN_UNIT_BBOX, EVIDENCE_COMPILE_TIME,
        "**43,734 of 43,734 decoded meshes identical** across 16 tracks, 2,146 "
        "places and three builds, joined on unit bbox.",
        "Measured 2026-08-11, and the byte comparison says the exact opposite: "
        "**43,734 of 43,734 raw payloads differ**, because a Generation 0 "
        "render payload stores absolute EE destinations and each build writes "
        "each unit to a different ring slot. Comparing bytes here measures "
        "relocation; comparing decoded vertices measures the geometry. It fans "
        "out **twice** on this generation: to every build of the world, and to "
        "every ring slot that repeats the edited place -- `EU2` place 3 is "
        "units 3, 50, 97 and 144. `writable` is the payload of an existing "
        "chain -- vertex positions, texture coordinates, prelit colours and "
        "normals. The vertex count and the topology are not, because "
        "rebuilding a chain from a triangle list is Tier 1, and Xbox `.xbw` "
        "has no reader at all.",
        OWNER_WORLD, "Streamed units", STATE_WRITABLE, "",
        CONTAINER_GEOMETRY),
    Resource(
        "resident-scenery", "Resident scenery, sky, backdrops", SCOPE_TRACK,
        POLICY_ALWAYS_SHARED,
        (Consumer(".pss", "static half", ("ps2", "gamecube")),),
        JOIN_WHOLE_FILE, EVIDENCE_STRUCTURAL,
        "One file per track, no variant. Xbox ships no `.pss`.",
        "Xbox keeps this as loose `.dff` and `.dic` beside the world. Its "
        "objects do not share one collection: knowledge.resolve."
        "RESIDENT_LAYOUT files each Criterion array under Geometry or "
        "Environment, and this row supplies the provenance -- one owner for "
        "where a thing goes, one for who holds it. The collection named here "
        "is the fallback for a bundle written before that table existed.",
        OWNER_WORLD, "Resident scenery", STATE_READ_ONLY),
    # **A layer's contents are the resources `_layer_resources` builds, not one
    # umbrella row.** An umbrella cannot answer *"is this shared?"* per
    # subsystem and cannot carry a Blender collection. What it recorded that is
    # still true: layers {1,5,8} are byte-identical on 16 of 16 tracks and
    # {2,3,4} on 16 of 16, while {6,7} agree on only 4 of 16 and 1 vs 2 on 2 of
    # 16 — a family that varies. And which mode each Generation 0 digit serves
    # is UNKNOWN, because the Sept 12 2001 DWARF declares the enum types and
    # exports no element list.
    Resource(
        "record-names", "Designer record names", SCOPE_LAYER,
        POLICY_INDEPENDENT,
        (Consumer(".sid", "symbol table", ("xbox",)),),
        JOIN_NONE, EVIDENCE_STRUCTURAL,
        "Index-parallel to its same-stem `.sgd` on 159 of 159 files.",
        "Xbox only. The PS2 and GameCube discs ship no `.sid`, so a name is a "
        "capability one platform has and the others do not.",
        OWNER_EVENT, None, STATE_READ_ONLY),
    Resource(
        "camera-reel", "Replay camera reel", SCOPE_MODE, POLICY_INDEPENDENT,
        (Consumer(".sgd", "<track>RPC.SGD", None),),
        JOIN_NONE, EVIDENCE_STRUCTURAL,
        "The loader formats a second template naming this file on its own, "
        "`%s%s\\%srpc.sgd`, beside the layer template `%s%s\\%s%1x.sgd`.",
        "Shares an extension with the gameplay layers and is a different "
        "document; the filename does not say so, the loader does.",
        # Track-owned and concern-less for the same reason as Generation 1's
        # (see `_camera_resource`): the loader names this file on its own
        # template, no gameplay layer names it, and one generation presenting
        # its cameras inside an event while the other presents them beside it
        # would be a difference in the SDK rather than in the engine.
        OWNER_TRACK, "Replay cameras", STATE_WRITABLE, ""),
) + _world_extras(".pss") + _layer_resources(".sgd", "gen0")


# ---------------------------------------------------------------------------
# Generation 1 — Burnout 2
# ---------------------------------------------------------------------------
GENERATION1 = (
    Resource(
        "collision", "World collision", SCOPE_TRACK, POLICY_SPLITTABLE,
        (Consumer(".psw", "one-player build", None),
         Consumer(".p2w", "two-player build", None)),
        JOIN_UNIT_INDEX, EVIDENCE_COMPILE_TIME,
        "0 of 2,998,960 collision bytes differ on APTL, and 6 of 6 sampled "
        "tracks agree sector for sector. The ownership evidence is separate "
        "from the equality: 2,244 of 2,244 render payloads are byte-identical "
        "while 58% of the PVS differs.",
        "`unit.index` is a sound key here and only here: Generation 1 worlds "
        "have 0 repeated units in 4,785 measured.",
        OWNER_WORLD, "Collision", STATE_WRITABLE, "", CONTAINER_GEOMETRY),
    Resource(
        "world-geometry", "World render geometry", SCOPE_WORLD,
        POLICY_SPLITTABLE,
        (Consumer(".psw", "one-player build", None),
         Consumer(".p2w", "two-player build", None)),
        JOIN_UNIT_INDEX, EVIDENCE_COMPILE_TIME,
        "2,244 of 2,244 mesh payloads byte-identical; 279,067 vertices decoded "
        "in both.",
        "It fans out: an edit is written into every build of the world, and a "
        "sibling that has already diverged is refused rather than overwritten. "
        "Existing Generation 1 PS2 meshes can change positions, texture "
        "coordinates, prelit colours, normals, and triangle counts. Tier 0 "
        "replaces payloads in place; Tier 1 rebuilds a complete render chain "
        "and refuses a mesh whose source layout or streaming hull cannot be "
        "preserved. This does not describe resident .pss meshes. A colour "
        "writer carries blue's low bit, this generation's kick-suppression "
        "flag rather than lighting.",
        OWNER_WORLD, "Streamed units", STATE_WRITABLE, "",
        CONTAINER_GEOMETRY),
    # **Generation 1 only, and the resource says so by existing here.**
    # Burnout 1 carries one 12-byte `CoronaData` per unit where Burnout 2
    # carries four counted `B2CoronaTag` arrays, so `GENERATION0` has no
    # corona row at all — which is the honest shape, because an empty
    # collection there would claim a subsystem that cannot exist.
    Resource(
        "coronas", "Coronas", SCOPE_WORLD, POLICY_SPLITTABLE,
        (Consumer(".psw", "one-player build", None),
         Consumer(".p2w", "two-player build", None)),
        JOIN_UNIT_INDEX, EVIDENCE_STRUCTURAL,
        "167,148 B2CoronaTag across 468 worlds and three platforms. The unit "
        "states both halves -- mnNumCoronas[4] and mpCoronas[4] -- so the "
        "array is self-describing and needs no sibling file. Only 3 of the 4 "
        "arrays are ever used: coronaglow has a 248-corona static budget and "
        "no corpus track places one.",
        "Its own collection, subdivided by the engine's own type names, "
        "because a track carries ~1,900 of them and `type 3` names nothing. "
        "**An Empty, never a mesh**: a corona is a point the engine draws a "
        "camera-facing sprite at, and there is no geometry behind the record "
        "on any platform. Six of its ten fields are writable in place -- a "
        "corona array is a fixed-length run nothing indexes into, so a field "
        "write can invalidate nothing and no relayout is involved.",
        OWNER_WORLD, "Coronas", STATE_WRITABLE, "", CONTAINER_GEOMETRY),
    Resource(
        "pvs", "Potentially visible set", SCOPE_WORLD, POLICY_INDEPENDENT,
        (Consumer(".psw", "one-player build", None),
         Consumer(".p2w", "two-player build", None)),
        JOIN_UNIT_INDEX, EVIDENCE_NOT_EQUAL,
        "285,581 of 491,728 bytes differ between the builds -- 58%.",
        "Derived from the build, not authored. A future writer must "
        "regenerate it per build rather than copy it.",
        OWNER_WORLD, None, STATE_DERIVED),
    Resource(
        "unit-header", "Stream unit headers", SCOPE_WORLD, POLICY_INDEPENDENT,
        (Consumer(".psw", "one-player build", None),
         Consumer(".p2w", "two-player build", None)),
        JOIN_UNIT_INDEX, EVIDENCE_NOT_EQUAL,
        "71,039 of 181,584 bytes differ; 1,874 mesh records differ.",
        "Pointers into the build. Not authored content.",
        OWNER_WORLD, None, STATE_DERIVED),
    Resource(
        "resident-scenery", "Resident scenery, sky, backdrops", SCOPE_TRACK,
        POLICY_ALWAYS_SHARED,
        (Consumer(".pss", "static half", None),),
        JOIN_WHOLE_FILE, EVIDENCE_STRUCTURAL,
        "One file per track on all three platforms, no variant.",
        "Its objects do not share one collection: knowledge.resolve."
        "RESIDENT_LAYOUT files each Criterion array under Geometry or "
        "Environment, and this row supplies the provenance for all of them. "
        "The collection named here is the fallback for a bundle written "
        "before that table existed. Generation 1 PS2 render meshes return "
        "through exact-source chain replacement; a changed source, layout, "
        "or unwritable transform is refused.",
        OWNER_WORLD, "Resident scenery", STATE_WRITABLE),
    # Layer 1 is `eGAMEMODE_NORMAL` and layer 2 `eGAMEMODE_CUSTOM_SERIES`, and
    # they are byte-identical on 29 of 30 tracks — `APTS` forward being the
    # thirtieth, differing by 69 bytes of `trigger_groups`. Two modes, two
    # documents, usually alike; the per-subsystem rows follow.
) + _world_extras(".pss", gen1=True) + _layer_resources(".bgd", "gen1") + (
    _camera_resource(
        ".bcd", "<track>_<mode>.bcd",
        "PS2 ships 4 per-track sets and no shared directory. GameCube ships "
        "4 per-track sets *and* 30 `CRASH_n.BCD`, of which 15 are "
        "byte-identical to a per-track `_2`. Xbox ships only `_0`, `_1`, `_3` "
        "per track and moves the crash set into the shared directory -- one "
        "authoring concept whose physical home moved between platforms. Which "
        "file the GameCube engine reads is UNKNOWN; it ships both, and the "
        "path template `tracks\\crash\\crash_` is in its executable."),
)

#: Physically present, never loadable. **A file is not an event because its
#: name looks like one.** `<track>1.BGD` carries the banner `B2Starts1`; the
#: only banner any shipped executable contains is `B2 Start Info version 3`, so
#: the loader's strcmp rejects it — and the layer template always writes a
#: zone, so no name it composes can ever be `<track>1.BGD`.
DEAD = (
    ("gen1", "<track>1.BGD",
     "Earlier container generation. 33 such files on the PS2 retail disc; no "
     "executable in the corpus contains its banner, and the loader's template "
     "cannot name it."),
)

GENERATIONS = {"gen0": GENERATION0, "gen1": GENERATION1}

#: World build extensions by generation and platform, in one place. The
#: fan-out in `tools.trackimport` resolves siblings from this rather than from
#: its own table.
WORLD_BUILDS = {"gen0": GEN0_WORLD_BUILDS, "gen1": GEN1_WORLD_BUILDS}


def resources(generation):
    """Every logical resource of a generation, or `()` if it is not modeled.

    Returns `()` rather than raising: Generation 2/3 tracks are read by a
    different subsystem and have never been measured for ownership, and an
    empty list is the truthful answer to "what do we know".
    """
    return GENERATIONS.get(generation, ())


def resource(generation, key):
    for r in resources(generation):
        if r.key == key:
            return r
    return None


def builds_for(generation, platform):
    """The world-build extensions this platform actually has.

    **A platform that lacks a build is not a platform whose file is missing.**
    GameCube Burnout 1 has no `.p2w` because its executable has no such string.
    """
    return WORLD_BUILDS.get(generation, {}).get(platform, ())


def sibling_builds(ext):
    """The other world-build extensions that can carry the same authored world.

    Unioned over every generation and platform that declares `ext`, because a
    caller holding one file does not yet know which generation it is — and a
    sibling that does not exist on disc simply is not found. `.p1w` appears
    only in Generation 0 and `.p2w` in both, so the union is what a lookup by
    extension can honestly return.
    """
    ext = ext.lower()
    out = []
    for per_platform in WORLD_BUILDS.values():
        for exts in per_platform.values():
            if ext in exts:
                for other in exts:
                    if other != ext and other not in out:
                        out.append(other)
    return tuple(out)


def consumers_for(res, platform=None):
    """The consumers of `res` present on `platform` (all of them if None)."""
    return tuple(c for c in res.consumers
                 if platform is None or c.platforms is None
                 or platform in c.platforms)


#: Policies under which one edit is *supposed* to reach every consumer.
#: `POLICY_UNDETERMINED` is deliberately absent: an unproven relationship may
#: not drive a writer, and defaulting it to "shared" would fan an edit out on
#: the strength of a guess.
_SHARED = (POLICY_ALWAYS_SHARED, POLICY_SPLITTABLE)


def fans_out(res, platform=None):
    """Does an edit to this resource have to reach more than one file?

    Three conditions, all required, and each has been the one that was missing:

      * more than one consumer **on this platform** — Generation 0 collision
        lists four, but `.hit` is Xbox's and the other three are not, so no
        platform actually holds four;
      * a **proven** sharing policy — `POLICY_UNDETERMINED` must not fan out,
        or an unmeasured relationship starts writing files;
      * a **key** that matches records between consumers. Two consumers and
        `JOIN_NONE` is a resource whose edit cannot be propagated at all, and
        the caller must refuse rather than write one side.
    """
    return (len(consumers_for(res, platform)) > 1
            and res.policy in _SHARED
            and res.join is not JOIN_NONE)


def may_diverge(res):
    """May a modder legitimately make the physical copies differ?"""
    return res.policy in (POLICY_SPLITTABLE, POLICY_INDEPENDENT)


def provenance(res, platform=None, consumers=(), identical=None,
               present=True):
    """One resource's provenance, as JSON-safe data for the bundle manifest.

    **This is the single source of truth, projected.** The add-on is copied out
    of the checkout and cannot import `srcsdk`, so the hierarchy Blender builds
    and the warnings the Explorer prints cannot ask this module directly — they
    read what the exporter wrote. The alternative is the add-on restating the
    ownership model, which is the drift `model.bundle.label_for` already exists
    to prevent.

    `consumers` are the **file names found on disc**, not the extensions this
    module declares: a platform that lacks a build simply has fewer. `identical`
    records whether those copies agreed at import — **an observation, never the
    definition of sharing**, which is why it travels beside `policy` rather than
    instead of it.
    """
    return {
        "id": res.key,
        "label": res.label,
        "owner": res.owner,
        "scope": res.scope,
        "policy": res.policy,
        "collection": res.collection,
        # **The master collection `collection` nests inside, on the world
        # side.** Projected for the same reason `group` is: a second copy of
        # the hierarchy in the add-on would go stale the first time a resource
        # moved container, and `world-geometry` moved the day the brief asked
        # for a dedicated geometry master group.
        "container": res.container,
        # **The parent the add-on nests `collection` under.** Projected rather
        # than restated on the Blender side, for the same reason `label_for`
        # travels in the manifest: the add-on is copied out of the checkout and
        # a second copy of the hierarchy would go stale the first time a
        # resource changed concern — which is exactly what `corners` did once
        # its lane index was measured.
        "group": res.group,
        "state": res.state,
        "consumers": list(consumers),
        "identical_at_import": identical,
        "fans_out": bool(consumers) and len(consumers) > 1
                    and res.policy in _SHARED and res.join is not JOIN_NONE,
        "may_diverge": may_diverge(res),
        "round_trippable": res.state == STATE_WRITABLE,
        "derived": res.state == STATE_DERIVED,
        "read_only": res.state == STATE_READ_ONLY,
        "join": res.join,
        "evidence": res.evidence,
        "present": bool(present),
    }


def sharing_note(entry):
    """The sentence a modder should see for one `provenance()` entry.

    Derived from the same dict the exporter plans from, so the warning and the
    write plan cannot disagree — the brief's *"one source of truth"*, enforced
    by construction rather than by discipline.
    """
    n = len(entry.get("consumers") or ())
    if entry.get("derived"):
        return ("Derived from the build. A writer must regenerate it per "
                "build, never copy it between them.")
    if entry.get("read_only"):
        return "Read-only: the SDK can show this and cannot write it back."
    if entry.get("fans_out"):
        return ("Shared by %d physical files. Editing this changes all %d."
                % (n, n))
    if entry.get("scope") == SCOPE_MODE:
        # **Not copies of one thing.** A track's four `.bcd` are four game
        # modes' camera sets; calling them consumers that "no key joins" would
        # describe a fan-out problem that does not exist.
        return ("One document per game mode -- %d here. Editing one mode's "
                "cameras does not touch another's." % n) if n > 1 else             "One game mode's cameras."
    if n > 1:
        return ("%d physical files hold this and no proven key joins them, so "
                "an edit cannot be fanned out." % n)
    if entry.get("scope") == SCOPE_LAYER:
        return ("Belongs to this event only. Other events may hold identical "
                "data and are not changed by editing this.")
    return "One physical file holds this."


def describe(res, platform=None):
    """One line for a person: what it is, who holds it, what an edit does.

    **Ask per platform.** Without one this counts every consumer any platform
    has, and no platform has them all — Generation 0 collision would read
    "reaches 4 files" when the most any disc holds is three.
    """
    n = len(consumers_for(res, platform))
    if res.policy == POLICY_INDEPENDENT:
        reach = "this file only"
    elif fans_out(res, platform):
        reach = "all %d physical consumers" % n
    elif n > 1 and res.policy == POLICY_UNDETERMINED:
        reach = "%d consumers, but the relationship is unproven" % n
    elif n > 1:
        reach = "%d consumers, and no key joins them" % n
    else:
        reach = "its one file"
    return "%s -- %s, %s; an edit reaches %s" % (
        res.label, res.scope, res.policy, reach)
