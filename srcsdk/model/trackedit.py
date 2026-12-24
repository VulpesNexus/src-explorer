r"""
srcsdk.model.trackedit — the return path. A bundle becomes engine files again.

`tools.trackexport` projects a track *out* of the game's files into a
`.criteriontrack` bundle. Nothing brought one back. Both halves of the round
trip already existed — `bgd.build()` rebuilds a `.bgd` byte-exactly and
`trackexport.build()` writes the bundle — and **the join is what was missing**,
which is why the workflow audit called the bundle "write-only".

This module is that join, and it is deliberately not an importer::

    bundle (edited)  +  the original file
             \              /
              `-- diff() --'
                     |
                  EditSet          changes the SDK can make, and
                     |             refusals it cannot, each with a KIND
                  apply()
                     |
             the parsed model, mutated
                     |
                 codec.build()  ->  bytes

**A diff, not a load.** An importer reads a bundle and constructs a file; that
would need an encoder for every subsystem, including the four with none. A
diff needs an encoder only for what actually changed — so moving one trigger
group costs nothing, and the 99.99% of the file nobody touched is carried by
the span ledger exactly as it always was. It is also the only design that can
be *honest*: a field the SDK cannot write becomes a named refusal instead of
silently reverting.

Three vocabularies, all borrowed
--------------------------------
Nothing here invents a scale.

  * **Editability** is `core.spans`' own `EDITABLE` / `DERIVED` / `IMMUTABLE`,
    which the codecs already tag every span with.
  * **An obstacle has a kind**, from `model.registry`: `sdk` ·
    `serialisation` · `implementation` · `unknown` · `engine`. Only `engine`
    means no. A refusal that cannot name its kind is a refusal nobody can plan
    around.
  * **A change is an `Operation`** (`model.transaction`), carrying `before` as
    well as `after`, so a bundle import is reversible by construction rather
    than by a backup file.

What a bundle field IS matters more than what it holds
------------------------------------------------------
`track.json` mixes three things that look alike in JSON and are not alike at
all:

  * **authored** — a trigger group's position. The game stores it; a user may
    move it; the SDK can write it back.
  * **derived** — a lane's `centre` polyline, computed from the node graph and
    the segment array; a checkpoint list, which is a *filter* over trigger
    groups by `ETriggerType`; every `counts` entry. Writing one back would
    either invent data or contradict its source.
  * **structural** — `num_segments`, `num_triggers`, `num_lanes`. Changing one
    relayouts the file, which the span ledger cannot do in place.

`PROJECTION` states which, per field, and `diff()` refuses the last two by
name. Before this table the distinction lived in nobody's code, and an editor
would have been free to write a lane's center line back over the nodes it was
computed from.

Stdlib-only. No I/O — callers pass parsed models and a loaded document.
"""
import collections

from ..core import spans
from . import registry, transaction


# ---------------------------------------------------------------------------
# The projection contract
# ---------------------------------------------------------------------------
#: One field of the bundle: which semantic object it belongs to, whether it is
#: authored, and — when it is — how it gets back into the game's bytes.
#:
#: `writer` is one of:
#:
#:   ``record``   a typed record field; `codecs.bgd.write_record` places it
#:   ``model``    an attribute of the parsed model that `build()` re-encodes
#:   ``none``     the *format* has no encoder at all — see `_unwritable`
#:   ``""``       nothing writes it, which is only valid for non-EDITABLE rows


#: **The authoring state of one field, as a closed word.** `editability` is the
#: ledger's three-value verdict and answers *"can a writer change this?"*; four
#: different facts collapse onto its `IMMUTABLE`, and until this existed the
#: only thing telling them apart was the prose in `note`.
#:
#: That is not a tidiness point. A surface rendering `IMMUTABLE` shows
#: `mrCollisionWorldIntensity` — four bytes in a known slot that invalidate
#: nothing, refused because **nobody has measured what the number does** --
#: exactly like a trigger count, which is refused because writing it would
#: relayout the file. One of those is unblocked by a measurement and the other
#: by T120, and a user told "read-only" about both learns something false about
#: the first.
STATE_EDITABLE = "editable"
STATE_DERIVED = "derived"
STATE_STRUCTURAL = "structural"
STATE_UNWRITABLE = "unwritable"
STATE_UNADDRESSABLE = "unaddressable"
STATE_UNINTERPRETED = "uninterpreted"
STATE_RUNTIME = "runtime-owned"

#: Every state, and what each one means to somebody holding the file. Ordered
#: nearest-to-editable, which is also the order in which they become editable.
#: A seventh entry is a claim that a new *kind* of obstacle exists, and
#: `tests/test_lossledger.py` refuses one that no row uses.
STATE_MEANING = (
    (STATE_EDITABLE,
     "Authored. Change it in Blender and it goes back into the game."),
    (STATE_DERIVED,
     "Computed from another field in this bundle. It comes back identical, "
     "and editing the field it derives from is what changes it."),
    (STATE_UNINTERPRETED,
     "Carried and shown, and nobody has measured what the value does. The "
     "bytes are writable; offering the edit would be offering a control with "
     "no known effect. A measurement unblocks it, not a writer."),
    (STATE_UNADDRESSABLE,
     "The format has a writer and this projection lost the join between the "
     "bundle's list position and the record's own slot. Hours in the "
     "exporter, not a new encoder."),
    (STATE_STRUCTURAL,
     "A count or an index that decides where every later byte sits. Writing "
     "it is a relayout of the file, not a substitution."),
    (STATE_UNWRITABLE,
     "The file it came out of has no writer at all, so nothing can be "
     "written back to it yet."),
    (STATE_RUNTIME,
     "The engine owns this once the world is loaded, so the file's copy is "
     "not the value that decides anything. **This one never becomes "
     "editable** -- unlike every state above it, no measurement and no "
     "encoder unblocks it, which is why it is last."),
)
STATES = tuple(s for s, _why in STATE_MEANING)

#: States no `PROJECTION` row currently carries, each with the reason it stays
#: in the vocabulary anyway.
#:
#: **A state that nothing uses is usually speculative vocabulary and this
#: project deletes it.** `tests/test_authoringscene` has policed that since the
#: table was written, and it was right to: a word nobody applies is a claim
#: that a kind of obstacle exists, made without a case.
#:
#: There is one other way a state can become unused, and it is the opposite of
#: speculation: **its last row was measured and moved on**. That is what
#: happened here. `collision_world_intensity` and `matrix_flags` were
#: `uninterpreted` — carried, shown, and waiting on a measurement — until the
#: 2026-08-22 pass read the only two sites in retail that touch
#: `B2PropObject+28` (`CStaticWorld::AnimateProps` at `0x002552B8` saves and
#: restores it around a matrix rotate; `0x00255494` copies it member-by-member
#: during a swap-with-last removal) and found nothing reads it arithmetically.
#: Both rows became `runtime-owned`, which is what `pswwrite.PROP_REFUSALS` had
#: always called them, and `uninterpreted` emptied.
#:
#: Deleting it then would delete a **correct distinction** — four different
#: reasons for one `IMMUTABLE` verdict, and this is the one whose remedy is a
#: measurement rather than an encoder — from a vocabulary that is *published*
#: to a person holding the file. So the rule is not relaxed, it is made
#: precise: a state may be unused only if it is named here with a reason, and
#: the test also fails if a state named here turns out to be in use, so this
#: list cannot go stale in the flattering direction.
STATES_CURRENTLY_UNUSED = {
    STATE_UNINTERPRETED:
        "Emptied 2026-08-22 rather than never filled: its last two rows, "
        "`collision_world_intensity` and `matrix_flags`, were measured and "
        "became `runtime-owned`. The distinction it draws -- the bytes are "
        "writable and nobody has measured what the value does, so the remedy "
        "is a measurement and not an encoder -- is the one a future carried "
        "field will need first, and it is published to users in "
        "`STATE_MEANING`.",
}

Projected = collections.namedtuple(
    "Projected", "kind editability writer note derives_from state")


def _authored(kind, writer, note=""):
    return Projected(kind, spans.EDITABLE, writer, note, "", STATE_EDITABLE)


def _derived(kind, note, derives_from=""):
    """A field computed from another field, which the table must name.

    **`derives_from` is what tells a loss from a redundancy.** A derived field
    is not information leaving the package — it is the same information
    written twice — *provided the thing it derives from is also in the
    package*. `logical.trigger_groups[].kind` renders `type`, which is right
    beside it and authored, so nothing is lost by refusing to write `kind`
    back. A derived field whose source is **not** carried would be a genuine
    hole, and without this field nobody could tell the two apart:
    `tools.packageaudit` was guessing from prose before this existed.
    """
    return Projected(kind, spans.DERIVED, "", note, derives_from,
                     STATE_DERIVED)


def _unwritable(kind, note):
    """A field of a format the SDK cannot write at all.

    **The same verdict as `_structural` for a different reason, and the reason
    is worth keeping apart.** A structural field is immutable because growing
    its block moves every byte after it — a limit on *authoring*. These are
    immutable because the file they came out of has no `build()` at all.

    > **Rescoped 2026-08-11, and the old text is worth keeping because it is
    > the shape of the claim that went stale.** This helper used to say
    > *"nothing writes `.sgd`"* and classified every Generation 0 gameplay
    > field. `codecs.sgd` is a substituting writer now — 1,909 of 1,909 files
    > byte-exact — so that sentence is false and the rows moved to
    > `_authored`. What is left here is `.sid`, which genuinely has none: it
    > holds the designer's names, the game never opens it, and writing one is
    > `sid-write` in `model.encoders`.

    No new word enters the ledger — `spans.IMMUTABLE` already means *"not by
    substitution"* and that is exactly true here. What this adds is the
    sentence a reader needs when they ask why.
    """
    return Projected(kind, spans.IMMUTABLE, "none", note, "",
                     STATE_UNWRITABLE)


def _unaddressable(kind, note):
    """A field the format can hold and **this projection cannot address**.

    **Not the same as `_unwritable`, and collapsing them would hide the
    cheaper fix.** `.sgd` has a writer; what is missing is the join between a
    bundle list entry and the physical slot it came from.
    `GameData.hotspots()` and `.traffic_lights()` filter their four-slot
    arrays down to the live entries, so `splines[1]` in the bundle may be
    slot 3 in the record — and a write that guessed would move a light onto a
    lane that is not its own, silently, which is worse than not offering the
    edit. `codecs.sgd.SLOT_PROJECTED` carries the same reason at the writer's
    end so the two cannot drift.

    The remedy is a projection change (carry the slot index), not an encoder.
    """
    return Projected(kind, spans.IMMUTABLE, "none", note, "",
                     STATE_UNADDRESSABLE)


def _runtime_owned(kind, note):
    """A field the **engine** owns once the world is loaded.

    **The one state that never becomes editable**, which is why it is worth
    keeping apart from `_uninterpreted`. An uninterpreted field is waiting on
    a measurement; this one is not waiting on anything. `RwMatrixTag.flags` is
    the clean case: the word is a statement to RenderWare about what it may
    skip, not a description of the record, and Criterion spelled the member
    `mMatrixFlagsDONOTTOUCH`.

    Added because `codecs.pswwrite.PROP_REFUSALS` already drew this
    distinction — it classifies a refusal as `derived`, `semantic` or
    `runtime` and says of the last that it *"never becomes writable at all"* --
    while this table had no matching state and filed the same two fields under
    `uninterpreted`. Two registers disagreeing about *why* a field is immutable
    is the kind of drift the cross-check tests exist to catch, and the writer's
    reading is the better one.
    """
    return Projected(kind, spans.IMMUTABLE, "none", note, "",
                     STATE_RUNTIME)


def _uninterpreted(kind, note):
    """A field the SDK carries, shows, and has not measured the meaning of.

    **A fourth reason for the same `IMMUTABLE` verdict, and the reason is the
    whole value of the row.** `_unwritable` means the format has no encoder;
    `_unaddressable` means the projection lost the join; `_structural` means
    writing it would relayout the file. This one means the *bytes* are
    perfectly writable and nobody knows what the number does — so offering
    the edit would be offering a control with no measured effect, which is the
    same failure as naming an enum by resemblance.

    No new word enters the ledger: the verdict is `spans.IMMUTABLE`, which
    already means *"not by substitution"* and is exactly true here. What this
    adds is the sentence that says the remedy is a **measurement**, not an
    encoder — and the field is carried into the bundle and shown read-only in
    the viewport, never dropped, because discarding an authored value the SDK
    merely has not explained is the silent loss this whole layer exists to
    stop.
    """
    return Projected(kind, spans.IMMUTABLE, "", note, "",
                     STATE_UNINTERPRETED)


def _structural(kind, note):
    # IMMUTABLE in the ledger's sense: not "never changes", but "not by
    # substitution". Growing a block moves every byte after it.
    #
    # **A structural field is not lost either.** Its value goes out and comes
    # back identical; what it blocks is *growth* — adding a trigger, adding a
    # lane — which is T120 and is a limit on authoring rather than on
    # fidelity. Reporting it as loss made four preserved subsystems read as
    # degraded.
    return Projected(kind, spans.IMMUTABLE, "", note, "",
                     STATE_STRUCTURAL)


#: **The whole contract, in one table.** Keyed by the bundle's own JSON path so
#: a reader of `track.json` can look a field up without knowing any format.
#:
#: A field absent from this table is not silently accepted: `diff()` reports it
#: as an `unknown` obstacle, because a bundle carrying a field the SDK cannot
#: classify is a bundle the SDK cannot honestly import.
PROJECTION = {
    # -- the node graph ----------------------------------------------------
    # `build()` re-encodes `t.nodes` and preserves each RwV4d's fourth lane
    # from the source, so moving a node is a substitution inside a span the
    # codec already owns.
    "logical.nodes[]": _authored(
        "node-graph", "model",
        "RwV4d xyz; the w lane is carried, nothing has shown what it holds"),

    # -- the start grid ----------------------------------------------------
    "logical.start_grid[].position": _authored("start-grid", "model", ""),
    "logical.start_grid[].direction": _authored("start-grid", "model", ""),

    # -- trigger groups, and checkpoints, which are trigger groups ---------
    "logical.trigger_groups[].position": _authored("trigger", "record", ""),
    "logical.trigger_groups[].plane_normal": _authored("trigger", "record", ""),
    "logical.trigger_groups[].radius": _authored("trigger", "record", ""),
    "logical.trigger_groups[].type": _authored(
        "trigger", "record",
        "ETriggerType; 0 is a checkpoint, so this field decides the kind"),
    "logical.trigger_groups[].num_triggers": _structural(
        "trigger", "the count of the TriggerData records this group owns; "
        "changing it needs those records added or removed"),
    "logical.trigger_groups[].kind": _derived(
        "trigger", "a rendering of ETriggerType; edit `type` instead",
        "logical.trigger_groups[].type"),
    "logical.trigger_groups[].enumerator": _derived(
        "trigger", "the enumerator name behind `type`",
        "logical.trigger_groups[].type"),
    # **The lap table.** `mapTriggers[k]` is the trigger that runs the k-th
    # time a car passes this group — recovered from `CTriggerGroup::Trigger`
    # @0x002563B0, which indexes it by the car's lap. The slots are authored,
    # but writing one back means re-pointing a lap at a different `TriggerData`
    # *index*, and this projection carries no way to say which record a reader
    # meant if the array is renumbered. Same class as the Generation 0 hotspot
    # slots: the remedy is a projection change, not an encoder.
    "logical.trigger_groups[].lap_slots": _unaddressable(
        "trigger",
        "each slot is a TriggerData index and the lap it fires on; a write "
        "would have to name a record, and the bundle addresses records by "
        "position in an array this table cannot renumber"),
    "logical.trigger_groups[].laps_reachable": _derived(
        "trigger", "how many slots fall inside `num_triggers`",
        "logical.trigger_groups[].num_triggers"),

    # -- triggers ----------------------------------------------------------
    # `TriggerData` is what a trigger group *does*; the group is where. Both
    # timing fields are ordinary authored scalars. `lap` is `muLap8`, which
    # `CTrigger::Init` @0x00256350 copies into the runtime `mnLap` — reached
    # through a group it is the lap this trigger forwards to its own targets,
    # and reached as somebody's target it is the gate in `CTrigger::OnTrigger`
    # @0x00256308. One field, two roles, one owner.
    "logical.triggers[].add_time": _authored("trigger-record", "record", ""),
    "logical.triggers[].delay": _authored(
        "trigger-record", "record",
        "mnDelay; > 0 puts the trigger on CTriggerManager's update list "
        "instead of firing it immediately"),
    "logical.triggers[].lap": _authored(
        "trigger-record", "record",
        "muLap8; the lap this trigger forwards to its targets, and the gate "
        "when it is itself a target"),
    "logical.triggers[].sector": _authored(
        "trigger-record", "record",
        "muSector8; 0 on all 4,113 live references in the retail corpus, so "
        "nothing here has ever observed it take another value"),
    "logical.triggers[].target_enable": _authored(
        "trigger-record", "record",
        "mxTriggerTargetEnable; bit i is passed as the first argument of "
        "target i's OnTrigger (CTrigger::Trigger @0x002562A0)"),
    "logical.triggers[].num_targets": _structural(
        "trigger-record", "how many of the 32 target slots the engine walks"),
    "logical.triggers[].targets": _unaddressable(
        "trigger-record",
        "each target is a tagged word naming a record in another array; the "
        "bundle addresses those arrays by position, so a write could not say "
        "which record was meant after a renumber"),
    "logical.triggers[].reachable": _derived(
        "trigger-record",
        "whether any group's lap table reaches this trigger inside "
        "`num_triggers`",
        "logical.trigger_groups[].num_triggers"),

    # -- the traffic tail --------------------------------------------------
    # Four arrays, one classification, one reason: every field is a count or
    # an index into another array. The values return byte-identically; what
    # they block is growth. `runs` and `hull` are the two halves of the same
    # ownership join and are derived from the record's own run pointer.
    "logical.traffic_hulls[].num_traffic_generators": _structural(
        "traffic-hull", "the length of this hull's run in the generator "
        "array; changing it renumbers every later hull's run"),
    "logical.traffic_hulls[].num_traffic_fillers": _structural(
        "traffic-hull", "the length of this hull's run in the filler array"),
    "logical.traffic_hulls[].start_racing_lane_segment": _authored(
        "traffic-hull", "record", ""),
    "logical.traffic_hulls[].end_racing_lane_segment": _authored(
        "traffic-hull", "record", ""),
    "logical.traffic_hulls[].outer_boundary_distance": _authored(
        "traffic-hull", "record", ""),
    "logical.traffic_hulls[].inner_boundary_distance": _authored(
        "traffic-hull", "record", ""),
    "logical.traffic_hulls[].runs": _derived(
        "traffic-hull",
        "(first, count) per owned array, read from the record's own run "
        "pointer; edit the counts, not this",
        "logical.traffic_hulls[].num_traffic_generators"),
    "logical.traffic_generators[].lane_index": _authored(
        "traffic-generator", "record", ""),
    "logical.traffic_generators[].generate_index": _authored(
        "traffic-generator", "record", ""),
    "logical.traffic_generators[].destroy_index": _authored(
        "traffic-generator", "record", ""),
    "logical.traffic_generators[].pad": _authored(
        "traffic-generator", "record",
        "muPad16; declared padding, 0 throughout the corpus, carried"),
    "logical.traffic_generators[].hull": _derived(
        "traffic-generator", "which hull's run contains this record",
        "logical.traffic_hulls[].num_traffic_generators"),

    # -- the same object on Generation 0 -----------------------------------
    # **`TrafficGenData` is a different record and the same concept**, so it
    # takes the same key — the rule `_legacy` already follows. Its fields are
    # not Generation 1's: it names a *spline* and a spawn node on that spline
    # and therefore resolves a position, where a Generation 1 generator names
    # a traffic lane and two segment indices and resolves none.
    #
    # These rows exist because the records did not, until **T434**. They were
    # decoded, typed, drawn and put in `logical.gameplay_layers`, which
    # nothing classifies and nothing walks — so an edit to one passed the
    # whole pipeline and vanished. `model.trackledger` reported it as the only
    # `UNKNOWN` category in either generation. Every one is writable through
    # `codecs.sgd.RECORD_SCHEMA["traffic_generators"]`, which has typed them
    # since the Generation 0 writer landed.
    "logical.traffic_generators[].type": _authored(
        "traffic-generator", "record",
        "TrafficGenData.mType -- which ETrafficGenType this spawner is"),
    "logical.traffic_generators[].spline": _authored(
        "traffic-generator", "record",
        "mpSpline, a spline index fixed up at load; valid on 92,243 of "
        "92,243 corpus records"),
    "logical.traffic_generators[].spawn_node": _authored(
        "traffic-generator", "record",
        "mSpawnNode, an offset **within** the named spline rather than into "
        "the node array -- see codecs.sgd.spline_ranges"),
    "logical.traffic_generators[].seed": _authored(
        "traffic-generator", "record", "mSeed"),
    "logical.traffic_generators[].default_gap": _authored(
        "traffic-generator", "record", "mDefaultGap"),
    "logical.traffic_generators[].generate": _authored(
        "traffic-generator", "record", "mGenerate"),
    "logical.traffic_generators[].fill_spline": _authored(
        "traffic-generator", "record", "mFillSpline"),
    "logical.traffic_generators[].enumerator": _derived(
        "traffic-generator", "the ETrafficGenType name for `type`",
        "logical.traffic_generators[].type"),
    "logical.traffic_generators[].position": _derived(
        "traffic-generator",
        "where the generator sits, resolved from `spline` and `spawn_node` "
        "through the spline table. The record stores no position, exactly as "
        "a Generation 1 generator does not -- moving this point expresses "
        "nothing the file can hold, so change `spawn_node` instead",
        "logical.traffic_generators[].spawn_node"),
    "logical.traffic_fillers[].lane_index": _authored(
        "traffic-filler", "record", ""),
    "logical.traffic_fillers[].filler_type": _authored(
        "traffic-filler", "record", ""),
    "logical.traffic_fillers[].start_filler_index": _authored(
        "traffic-filler", "record", ""),
    "logical.traffic_fillers[].end_filler_index": _authored(
        "traffic-filler", "record", ""),
    "logical.traffic_fillers[].pad": _authored(
        "traffic-filler", "record", "muPad8; declared padding, carried"),
    "logical.traffic_fillers[].hull": _derived(
        "traffic-filler", "which hull's run contains this record",
        "logical.traffic_hulls[].num_traffic_fillers"),
    "logical.corners[].lane_index": _authored("corner", "record", ""),
    "logical.corners[].start_index": _authored("corner", "record", ""),
    "logical.corners[].apex_index": _authored("corner", "record", ""),
    "logical.corners[].end_index": _authored("corner", "record", ""),
    "logical.corners[].radius": _authored("corner", "record", ""),
    "logical.corners[].pref_lane_change": _authored("corner", "record", ""),
    "logical.corners[].drift_value": _authored("corner", "record", ""),
    "logical.corners[].corner_direction": _authored(
        "corner", "record",
        "mxCornerDirection8; takes 0, 1 and 2 across all 33,328 corpus "
        "corners and nothing else"),
    "logical.corners[].square_corner": _authored("corner", "record", ""),
    "logical.corners[].pad": _authored(
        "corner", "record", "mPad; declared padding, 0 throughout, carried"),

    # -- traffic lights ----------------------------------------------------
    "logical.traffic_lights[].corona_position": _authored(
        "traffic-light", "record", ""),
    "logical.traffic_lights[].corona_direction": _authored(
        "traffic-light", "record", ""),
    "logical.traffic_lights[].initial_delay_till_green": _authored(
        "traffic-light", "record", ""),
    "logical.traffic_lights[].time_on_green": _authored(
        "traffic-light", "record", ""),
    "logical.traffic_lights[].time_on_orange": _authored(
        "traffic-light", "record", ""),
    "logical.traffic_lights[].time_on_red": _authored(
        "traffic-light", "record", ""),
    "logical.traffic_lights[].group_index": _authored(
        "traffic-light", "record", ""),
    "logical.traffic_lights[].num_positions": _structural(
        "traffic-light", "how many placements the record carries"),
    "logical.traffic_lights[].num_lanes": _structural(
        "traffic-light", "how many lanes the light governs"),

    # -- lanes -------------------------------------------------------------
    # The polylines are the reason this table exists. `centre` is the midpoint
    # of two node positions, `left`/`right` are those nodes, and `runs` is
    # `centre` split where the SDK measured a discontinuity. All four are
    # views of the node graph: write one back and either the nodes contradict
    # it or the nodes get overwritten by an average of themselves.
    "logical.lanes.*[].centre": _derived(
        "ai-lane", "midpoint of the lane's segment node pairs; move the nodes",
        "logical.nodes[]"),
    "logical.lanes.*[].left": _derived("ai-lane", "the lane's left edge nodes",
                                       "logical.nodes[]"),
    "logical.lanes.*[].right": _derived("ai-lane", "the lane's right edge nodes",
                                        "logical.nodes[]"),
    "logical.lanes.*[].runs": _derived(
        "ai-lane", "`centre` split at measured discontinuities",
        "logical.nodes[]"),
    "logical.lanes.*[].breaks": _derived(
        "ai-lane", "indices where the SDK split the polyline",
        "logical.nodes[]"),
    "logical.lanes.*[].lane_type": _authored("ai-lane", "record", ""),
    "logical.lanes.*[].looped": _authored("ai-lane", "record", ""),
    "logical.lanes.*[].num_sectors": _authored("ai-lane", "record", ""),
    "logical.lanes.*[].num_segments": _structural(
        "ai-lane", "lanes partition the segment array; changing one lane's "
        "share moves every later lane's segments"),

    # -- Generation 0's splines --------------------------------------------
    # **A Burnout 1 lane row is not a Burnout 2 one**, and the fields that
    # differ get their own rows rather than being forced onto a key that would
    # misname them. The two classification words are authored — `codecs.sgd`
    # places them — and the two that state the spline's *share of the node
    # array* are structural for the same reason `num_segments` is one
    # generation later: the splines partition that array, so moving one
    # spline's range moves every later spline's nodes.
    "logical.lanes.*[].spline_type": _authored(
        "ai-lane", "record",
        "SplineData.mType, carried as the number the file states. Over 143 "
        "corpus files it takes 0, 1, 2 and 3, and 3 occurs exactly 143 times "
        "-- once per file -- which is a finding and not a meaning"),
    "logical.lanes.*[].lane_discipline": _authored(
        "ai-lane", "record",
        "SplineData.mLaneDisc; 0 on 12,072 of 12,204 splines"),
    "logical.lanes.*[].first_node": _structural(
        "ai-lane", "the index of the spline's first NodePos. The splines tile "
        "the node array exactly on 1,377 of 1,377 files, so changing one "
        "spline's first node breaks the partition that joins every later "
        "spline to its geometry"),
    "logical.lanes.*[].num_points": _structural(
        "ai-lane", "SplineData.mNumPoints -- the other half of the same "
        "partition"),
    "logical.lanes.*[].name": _unwritable(
        "ai-lane", "the designer's own name for this spline, out of the "
        "sibling .sid -- a file the game never opens and the SDK cannot "
        "write"),

    # -- Generation 0's four record blocks (T334) --------------------------
    # Typed from the build's own DWARF-1, which names every member and its
    # byte offset. Members that DWARF renders as untyped arrays are not read
    # at all, so nothing here is a guess.
    #
    # **Three verdicts, not one.** A scalar or a fixed vector is authored and
    # `codecs.sgd.write_record` places it. A list the reader filtered down to
    # its live slots is `_unaddressable` — the writer exists and the slot
    # index does not survive the projection. A name is `_unwritable`, because
    # it comes out of a `.sid` and nothing writes one.
    "logical.trigger_groups[].name": _unwritable(
        "trigger", "the designer's own name, out of the sibling .sid"),
    "logical.traffic_lights[].name": _unwritable(
        "traffic-light", "the designer's own name, out of the sibling .sid"),
    "logical.hotspots[].name": _unwritable(
        "hotspot", "the designer's own name, out of the sibling .sid"),
    "logical.traffic_lights[].timings": _authored(
        "traffic-light", "record",
        "TrafficLightData.mTimeOnRed, three bytes. Which is which is not "
        "established, so they are deliberately not split into Generation 1's "
        "time_on_green / time_on_orange / time_on_red -- and they go back in "
        "the order they came out, which needs no such decision"),
    "logical.traffic_lights[].splines": _unaddressable(
        "traffic-light", "mpSplines -- the lanes this light governs"),
    "logical.traffic_lights[].start_nodes": _unaddressable(
        "traffic-light",
        "mStartNode, an index **within** each named spline (100,517 of "
        "100,517), not into the node array"),
    "logical.traffic_lights[].stop_nodes": _unaddressable(
        "traffic-light", "mStopNode, spline-relative like mStartNode"),
    # **One datum, one writable path.** A Generation 0 light states its first
    # red lamp twice: as `red[0]` and as `corona_position`, which is the
    # Generation 1 key `blender.sceneread` actually writes when a viewport
    # moves the light. `corona_position` is the authored row (its `_authored`
    # entry is above, shared with Generation 1) and it lands on `mRedPos[0]`;
    # these three stay read-only, because two paths to twelve bytes will
    # disagree the first time somebody uses the other one.
    "logical.traffic_lights[].red": _unaddressable(
        "corona",
        "mRedPos -- mNumPos world-space lamp positions. Slot 0 is writable "
        "as `corona_position`; lamps 1..3 are not addressed at all"),
    "logical.traffic_lights[].amber": _unaddressable("corona", "mAmberPos"),
    "logical.traffic_lights[].green": _unaddressable("corona", "mGreenPos"),
    "logical.traffic_lights[].lane_positions": _derived(
        "traffic-light",
        "where each governed lane's start node sits; resolved through the "
        "spline table from `splines` and `start_nodes`, which are both here",
        "logical.nodes[]"),
    "logical.hotspots[].splines": _unaddressable(
        "hotspot", "mpSplines -- the lanes this hotspot covers"),
    "logical.hotspots[].start_nodes": _unaddressable(
        "hotspot",
        "mStartNode, an index **within** each named spline (33,209 of "
        "33,211), not into the node array"),
    "logical.hotspots[].positions": _derived(
        "hotspot",
        "where each covered lane starts; resolved through the spline table "
        "from `splines` and `start_nodes`. A Generation 1 hotspot has no "
        "stored position either -- CHotspot::marPosition is computed at run "
        "time -- so this is the first place either generation states one",
        "logical.nodes[]"),

    # -- hotspots ----------------------------------------------------------
    # `HotspotData` has 336- and 448-byte variants; the schema reaches only
    # the lane count. The 336-byte lane entries resolve at +16/80, but their
    # fields have no bundle return route and the 448-byte layout is open.
    # A hotspot has no stored position at all — `CHotspot::marPosition` is
    # computed at run time — so there is nothing here for a viewport to move.
    "logical.hotspots[].num_lanes": _structural(
        "hotspot", "the count of HotspotLaneData records inside the record"),

    # -- replay cameras ----------------------------------------------------
    # A different file (`.bcd` on Generation 1, block 7 of a `<stem>RPC.SGD`
    # on Generation 0), and the cheapest meaningful edit the engine has:
    # `model.track.RECOMPILE_FOR` lists nothing for a replay camera.
    "cameras[].cameras[].position": _authored("replay-camera", "model", ""),
    "cameras[].cameras[].quaternion": _authored(
        "replay-camera", "model", "(x, y, z, w), unit length"),
    # **An orientation has two representations and each generation writes its
    # own.** A `.bcd` record stores a unit quaternion; a Generation 0
    # `ReplayCamera` stores a unit direction and declares no roll member, so
    # there is nothing to convert to and no third field to invent. Both rows
    # are authored, and a camera carries exactly one of them — which is what
    # `blender.scenebuild` records in `srcsdk.oriented_by` and
    # `blender.sceneread` asks before writing back.
    #
    # This row was **missing** while `sceneread` was already writing the
    # field, so a Burnout 1 camera rotated in Blender changed the bundle and
    # the diff could not see it: the return path had a writer for a field
    # nothing addressed. Found by asking what an *intentional* camera edit
    # does, which is the other half of the identity property.
    "cameras[].cameras[].direction": _authored(
        "replay-camera", "record",
        "ReplayCamera.mDirection, unit length -- Generation 0's orientation"),

    # -- placed props ------------------------------------------------------
    # **Every one of `B2PropObject`'s eight members has a row here**, which is
    # what lets the loss ledger say the 64 bytes are accounted for rather than
    # that the interesting ones are. The DWARF declares all eight and none is
    # padding, so there is no residue to carry silently.
    #
    # `transform` is the only authored one, and it is one row rather than four
    # because a placement is one gesture: `psswrite.apply_prop` writes the
    # three basis vectors and the position together, into `mpProps` **and**
    # `mpPropsBackup`, and licensing them separately would invite a position
    # written without the rotation it was measured against.
    "logical.props[].transform": _authored(
        "prop", "record",
        "mRight/mUp/mAt/mPos as a 3x4 row-major placement. The basis is "
        "orthogonal and carries a uniform scale -- 1.0, 1.048, 1.112 or "
        "1.204 on 2,441 of 2,441 -- so it is a full transform and not a "
        "rotation"),
    # The three identity numbers. Structural rather than derived: they are not
    # a second copy of something else in the bundle, they are *where the
    # record lives*, and changing one asks for the record to be moved into a
    # different per-hull run — which relayouts the array under the tiling law
    # `ltm[k+1] == ltm[k] + (count[k]+1)*64`. That is T120, not a prop
    # question.
    "logical.props[].type": _structural(
        "prop", "mnPropObjectID -- which mpProps[] array this record is in, "
                "and it restates that index exactly on 2,441 of 2,441"),
    "logical.props[].hull": _structural(
        "prop", "which of the world's original hulls owns this run; the "
                "second dimension of mpProps"),
    "logical.props[].slot": _structural(
        "prop", "mnPropLTMArrayIndex -- the record's position in its hull's "
                "run, exact on 2,441 of 2,441"),
    # The two words the transform does not cover. Both carried, both shown,
    # neither writable, and for two different reasons.
    "logical.props[].collision_world_intensity": _runtime_owned(
        "prop",
        "mrCollisionWorldIntensity. **Authored, not derived** -- seven "
        "distinct values, and it varies between placements of one prop type "
        "on 5 of 11 types, so it is a per-placement decision the author made "
        "and not a constant. It is refused because nothing in the SDK has "
        "measured what the number does: offering it would be a slider with "
        "no units. That is an interpretation gap, not a writer gap -- the "
        "field is four bytes in a known slot that invalidates nothing, so "
        "this row was `_uninterpreted` -- waiting on a measurement -- and is now "
        "`_runtime_owned`, which is what `pswwrite.PROP_REFUSALS` has always "
        "called it. The engine owns the value once the world is loaded: the "
        "only sites in retail that touch B2PropObject+28 either save and "
        "restore it around a matrix rotate (CStaticWorld::AnimateProps, "
        "0x002552B8) or copy it member-by-member during a swap-with-last "
        "removal (0x00255494). Nothing reads it arithmetically, so the file's "
        "copy is not the value that decides anything"),
    "logical.props[].matrix_flags": _runtime_owned(
        "prop",
        "mMatrixFlagsDONOTTOUCH, 0x00020003 on 2,441 of 2,441. It claims "
        "rwMATRIXTYPEORTHONORMAL and the bases carry scale, so the word is a "
        "statement to RenderWare about what it may skip rather than a "
        "description of the record. Criterion's own member name says what to "
        "do about it and this table does it"),

    # -- coronas -------------------------------------------------------------
    #
    # A `B2CoronaTag` is a **placement with no geometry**: the engine draws a
    # camera-facing sprite of `CORONA_TYPES[type]` and there is no mesh
    # anywhere behind the record, so these rows are the whole of its
    # representation rather than a diffable shadow of something in the GLB.
    #
    # **Every writable one is safe for one structural reason**, which is why
    # this block is so much shorter than collision's: a corona array is a
    # fixed-length run of 48-byte records at an offset the unit states,
    # nothing indexes into a tag, and nothing is derived from one. There is no
    # tree to repair and no partition to preserve, so a field write can
    # invalidate nothing. `codecs.pswwrite.CORONA_EDITABLE_FIELDS` states the
    # same contract at the writer's end.
    "logical.coronas[].position": _authored(
        "corona", "record",
        "mPos. Written as one gesture -- 12 bytes at the tag's own offset, "
        "measured, with every neighbouring field byte-identical"),
    "logical.coronas[].view_distance": _authored(
        "corona", "record",
        "mrViewDistance, the cull range. **Authored, not derived** -- 8 "
        "distinct values over 167,148 corpus tags (100, 200, 250, 300, 400, "
        "500, 600, 800), which is a palette an author chose from"),
    "logical.coronas[].size_x": _authored(
        "corona", "record", "mrSizeX, the sprite size; 14 distinct values 1..15"),
    "logical.coronas[].colour": _authored(
        "corona", "record",
        "mrRed/mrGreen/mrBlue, one row because a colour is one gesture. "
        "**The scale is 0..128, not 0..255** -- the GS convention, measured "
        "min 3.01 max 128.00 with no tag exceeding 128 on any channel. A "
        "consumer assuming a byte scale halves every colour"),
    "logical.coronas[].flash_frequency": _authored(
        "corona", "record",
        "mrFlashFrequency. Carried exactly, including the non-finite case: "
        "it is +inf (0x7F800000, one bit pattern, never another) on 82,920 "
        "of 92,860 PS2 tags, and `trackexport` writes that as the token "
        "`\"+inf\"` because JSON has no literal for it"),
    "logical.coronas[].flash_phase": _authored(
        "corona", "record", "mrFlashPhase; 12 distinct values, 0..2"),
    # The two the writer refuses, and **both are interpretation gaps rather
    # than writer gaps** — neither needs a builder written first, and both
    # become `_authored` the day somebody measures them.
    "logical.coronas[].u1": _authored(
        "corona", "codecs.pswwrite.apply_corona",
        "an anonymous union -- `class @class`, which is how this DWARF "
        "renders one, and `u1` is Criterion's own member name rather than a "
        "placeholder this project invented. **A union has no single meaning "
        "by declaration**, so this will never carry one, and looking for a "
        "name for it was looking for something that is not there. What it "
        "has instead is a measured domain: over 74,306 tags in five PS2 "
        "builds every value is a finite float, and the population is "
        "conditioned on corona type -- a 7-value palette on coronaspotglow "
        "(0..5), 3 values on coronastar (0.5, 1, 2), a continuous "
        "1.56..12.05 on coronareflected. That is enough to write it and to "
        "say when a value is unlike anything Criterion shipped, which is "
        "what a bounded unknown means. A value outside the type's own "
        "population is noted, not refused -- these are floats something "
        "compares, not an enumeration. Two readings stay **refuted**, "
        "recorded so nobody re-derives them from the fact that mrSizeX sits "
        "four bytes below: not mrSizeY (equal to mrSizeX on 36 of 167,148), "
        "and not derived from position (equal to mPos.y on 0 of 14,120 "
        "reflected tags, with no dominant ratio or difference)"),
    "logical.coronas[].flash_type": _authored(
        "corona", "codecs.pswwrite.apply_corona",
        "mnFlashType. **No enumeration is declared for it** in any build's "
        "DWARF, so there is still no vocabulary to offer and what each value "
        "DOES is unmeasured -- a caller picks one by copying a corona whose "
        "behaviour they want. What licenses the write is that the domain is "
        "closed and integral: exactly {0, 1, 2, 3, 4} over 74,306 tags in "
        "five PS2 builds, with no value outside it anywhere, so a value the "
        "engine has never been given is REFUSED rather than written. That is "
        "the opposite of the neighbouring `u1`, which is a float something "
        "compares and is noted instead. The per-type populations are uneven "
        "and that is reported too: coronastar is 0 on all 30,022 of its tags. "
        "The tempting reading -- that 0 pairs with the +inf frequency as a "
        "'does not flash' sentinel -- stays refuted: type 0 splits 82,900 "
        "infinite against 66,328 finite, and type 1 carries 20 infinite"),
    # Identity. Structural for the same reason a prop's is: these are not a
    # second copy of something else in the bundle, they are *where the record
    # lives*, and changing one asks for the tag to move between two counted
    # arrays — which changes both their lengths. That is T120.
    "logical.coronas[].unit": _structural(
        "corona", "which streamed unit declares the array this tag is in"),
    "logical.coronas[].type": _structural(
        "corona",
        "the EInGameCoronaType whose mnNumCoronas[k]/mpCoronas[k] pair this "
        "tag was reached through -- proven at 0x00247280, where the caller "
        "loops k over 0..3 and passes it as AddWorldCoronas' second argument"),
    "logical.coronas[].index": _structural(
        "corona", "the tag's position inside its own array"),
    "logical.coronas[].type_name": _derived(
        "corona",
        "the engine's own name for the array -- coronaspotglow, "
        "coronareflected, coronaglow, coronastar, coronaheadlight -- read "
        "from B2CoronaTypeParamsTag maCoronaTypeParams[5] at 0x002B9E10. "
        "Shown so a reader is not left indexing a number",
        derives_from="logical.coronas[].type"),
    # -- instanced scenery ---------------------------------------------------
    #
    # One drawn copy of a `.pss` instanced object. The **geometry** is shared
    # and read-only — moving it would move every copy of that object — and
    # the **placement** is what an author moves, which is why the transform is
    # the row and the mesh is not.
    #
    # Safe for the same structural reason coronas are: a 64-byte matrix in a
    # counted run at an offset the unit states, nothing indexing into it and
    # nothing derived from it.
    "logical.instances[].transform": _authored(
        "instance", "record",
        "the 4x3 row-major placement, written as one gesture. The two arrays "
        "keep their axes in different quadword lanes -- the Criterion record "
        "in slots 0/1/3 with a colour byte in 2, the stock RwMatrixTag in "
        "0/1/2 -- and `psw.INSTANCE_SCHEMA` is the single statement of which"),
    "logical.instances[].colour": _authored(
        "instance", "record",
        "the per-instance RGBA the Criterion record carries, one byte in slot "
        "2 of each quadword. **Present only on an `instance`**: a lit "
        "placement has a pad word there, and emitting a colour for one would "
        "be inventing a value out of padding. Alpha reads 128 on every "
        "measured record -- the PS2 0..128 convention"),
    "logical.instances[].kind": _structural(
        "instance",
        "which of mpInstanced/mpLitInstanced declared this placement. The two "
        "arrays have different lengths and different matrix layouts, so "
        "moving a record between them is a relayout"),
    "logical.instances[].slot": _structural(
        "instance",
        "which .pss instanced object this places -- the record's position in "
        "a PSSInstanceInfo array whose run lengths are mnNumLTMs"),
    "logical.instances[].copy": _structural(
        "instance",
        "the copy's position inside its own slot's run. A slot places its "
        "object mnNumLTMs times, so the kind/unit/slot triple names a run and "
        "only this makes a matrix addressable. **It is deliberately not called "
        "`index`**: `blender.sceneread._by_index` keys every record list on "
        "`index`, and a per-slot number there collides every slot's copy 0"),
    "logical.instances[].unit": _structural(
        "instance", "which streamed unit declares the array this placement "
                    "is in"),
    "logical.instances[].offset": _derived(
        "instance",
        "the matrix's absolute file offset. Carried because a return path "
        "splices at it and because it is the only field that lets a reader "
        "check a row against a hex dump",
        # **`copy`, not `index`.** An instance row's `index` is its position in
        # the bundle list and lives in `REPORT_KEYS`, never in this table --
        # the record's own number inside its slot's run is `copy`, deliberately
        # renamed so `sceneread._by_index` could not collide every slot's copy
        # 0. This string was left pointing at the old name, which made the
        # field an orphaned derivation: a derived value whose source is not in
        # the package is data that leaves and cannot come back, and
        # `test_no_derived_field_is_orphaned` exists to catch exactly that.
        derives_from="logical.instances[].copy"),

    "logical.coronas[].offset": _derived(
        "corona",
        "the tag's absolute file offset. Carried because a return path "
        "splices at it and because it is the only field that lets a reader "
        "check a row against a hex dump",
        derives_from="logical.coronas[].index"),
}

#: Bundle keys that are the SDK's own commentary rather than track content.
#: Present so an unrecognised key is genuinely unrecognised.
#:
#: **`type` used to be here and was wrong to be.** It was added when a record
#: row's declared type name lived under that key, so skipping it skipped
#: commentary. `TriggerGroupData` has a *content* field also called `type` --
#: the `ETriggerType` deciding whether a group is a checkpoint — and it
#: overwrote the metadata in every trigger row. The result was that
#: `logical.trigger_groups[].type` was classified in `PROJECTION` (as authored
#: trigger content, correctly) and then never reached it, because
#: `_walk_records` dropped the field one step earlier. The entry was dead and
#: the field was uneditable, and neither showed up as a gap.
#:
#: `codecs.bgd` now puts the declared type under `record_type`, so the two
#: are distinguishable and each is classified as what it actually is.
REPORT_KEYS = frozenset((
    "track", "projected_from", "source", "gameplay_layer",
    "gameplay_layers_present", "materials", "counts", "unavailable",
    "checkpoints", "files", "index", "record_type", "offset", "file", "layer",
    "mode", "parts",
))


def _lookup(path):
    """The contract for a bundle path, or None if nobody classified it."""
    return PROJECTION.get(path)


def field_states():
    """`{bundle path: {"state", "why", "note", "kind"}}` for every field.

    **The projection's own answer, for a surface to render.** A viewport and an
    Explorer pane both have to tell a user which fields of the thing they have
    selected can be authored, and both were reading `editability` — which
    collapses four different obstacles onto one word. This is the same table
    read at the resolution it was written at.

    `why` is the closed sentence from `STATE_MEANING`; `note` is the row's own
    measured detail. A caller shows the first and reveals the second, so the
    vocabulary is uniform and the evidence still travels.
    """
    why = dict(STATE_MEANING)
    return dict(
        (path, {"state": p.state, "why": why.get(p.state, ""),
                "note": p.note, "kind": p.kind})
        for path, p in PROJECTION.items())


# ---------------------------------------------------------------------------
# Changes and refusals
# ---------------------------------------------------------------------------
class Refusal(object):
    """A difference the SDK will not apply, and the kind of thing stopping it.

    **Refusals are the point, not the residue.** An import that silently drops
    what it cannot write is indistinguishable from one that succeeded, and the
    user finds out when the game does something else.
    """

    __slots__ = ("path", "before", "after", "obstacle")

    def __init__(self, path, before, after, obstacle):
        self.path = path
        self.before = before
        self.after = after
        #: A `registry.Obstacle`. Only `registry.ENGINE` means never.
        self.obstacle = obstacle

    @property
    def kind(self):
        return self.obstacle.kind

    def __repr__(self):
        return "<Refusal %s (%s)>" % (self.path, self.kind)


class Change(object):
    """A difference the SDK can make, bound to the thing that makes it."""

    __slots__ = ("path", "kind", "index", "field", "before", "after",
                 "writer", "block", "target")

    def __init__(self, path, kind, index, field, before, after, writer,
                 block=None, target=""):
        self.path = path
        #: The semantic object kind (`core.worldobject`'s vocabulary).
        self.kind = kind
        self.index = index
        self.field = field
        self.before = before
        self.after = after
        self.writer = writer
        #: The `.bgd` block this record lives in, for a ``record`` writer.
        self.block = block
        #: Which file it lands in — a bundle spans several.
        self.target = target

    @property
    def locator(self):
        """Where this change lands, rendered for a person.

        **An index is not always one number.** A lane is `(network, index)`
        because three parallel blocks share one record type, and a replay
        camera is `(layer, index)` because a track carries one set per game
        mode. Formatting it with `%d` crashed on exactly those two — and
        `transaction_for()` builds an `Operation` for *every* change, so one
        lane edit took the whole transaction with it.
        """
        if isinstance(self.index, tuple):
            where = ".".join(str(part) for part in self.index)
        else:
            where = str(self.index)
        return "%s[%s].%s" % (self.kind, where, self.field)

    def operation(self):
        """This change as a reversible `transaction.Operation`."""
        return transaction.Operation(
            transaction.UPDATE, transaction.ASSET, self.locator,
            after=self.after, before=self.before,
            why="edited in the Criterion Track bundle",
            evidence="bundle path %s" % self.path,
            assumption="the bundle's projection of this field is the field "
                       "the engine reads")

    def __repr__(self):
        return "<Change %s %s -> %s>" % (self.path, self.before, self.after)


class Cardinality(object):
    """A collection gained or lost members. Not a `Change` and not a `Refusal`.

    A `Change` writes a field of a record that exists; this asks for a record
    that does not, or asks for one to stop existing. Squeezing it into either
    was what kept the two invisible: an addition wore a `SERIALISATION`
    refusal, and **a removal produced nothing at all** — a modder deleted a
    checkpoint, exported, and the file came back unchanged with no report.
    Silence is the worst of the three answers.
    """

    __slots__ = ("collection", "was", "now", "delta", "obstacle", "plan",
                 "removed_indices", "added_rows")

    def __init__(self, collection, was, now, obstacle=None, plan=None,
                 removed_indices=(), added_rows=()):
        self.collection = collection
        self.was = was
        self.now = now
        self.delta = now - was
        #: None when the SDK can do it. An `Obstacle` when it cannot, carrying
        #: the measured bound or the reason nobody has measured one.
        self.obstacle = obstacle
        #: A `model.trackcardinality.Plan`, where one could be built.
        self.plan = plan
        #: **Which** records went, highest first — so an applier can delete
        #: them one at a time without its own list going stale under it. A
        #: count alone is not applicable: *"one checkpoint fewer"* does not say
        #: which, and guessing the last one is how a modder loses the wrong
        #: object.
        self.removed_indices = list(removed_indices)
        #: Bundle rows carrying no `index`, which is what a *new* object is:
        #: Blender's importer stamps `srcsdk.index` on everything it creates
        #: and nothing stamps one on an object the user made.
        self.added_rows = list(added_rows)

    @property
    def supported(self):
        return self.obstacle is None

    def __repr__(self):
        return "<Cardinality %s %+d (%d -> %d)%s>" % (
            self.collection, self.delta, self.was, self.now,
            "" if self.supported else " refused")

    def explain(self):
        verb = "added" if self.delta > 0 else "removed"
        return "%s: %d %s (%d -> %d)%s" % (
            self.collection, abs(self.delta), verb, self.was, self.now,
            "" if self.supported else " -- REFUSED: %s" % self.obstacle.what)


class EditSet(object):
    """Everything one bundle asks for, split into what will and will not happen."""

    def __init__(self, changes=(), refusals=(), cardinality=(),
                 uncounted=()):
        self.changes = list(changes)
        self.refusals = list(refusals)
        #: Collections whose size differs. Separate from `changes` because
        #: they are answered by a relayout rather than by a field write, and
        #: separate from `refusals` because most of them are now supported.
        self.cardinality = list(cardinality)
        #: Collections the bundle carries whose file-side count the caller
        #: could not supply. **Not agreement.** A Generation 0 `.sgd` builds a
        #: different `blocks` shape, so its counts are unavailable, and
        #: reporting that as "unchanged" would be the same silence this whole
        #: mechanism was added to break.
        self.uncounted = list(uncounted)

    def __len__(self):
        return len(self.changes)

    @property
    def additions(self):
        return [c for c in self.cardinality if c.delta > 0]

    @property
    def removals(self):
        return [c for c in self.cardinality if c.delta < 0]

    @property
    def empty(self):
        """Nothing to do at all — neither applied nor refused.

        The identity case, and the one the round-trip test pins: exporting a
        track and importing it back unedited must reach here, because anything
        else means the projection is not a faithful view of the file.
        """
        return not self.changes and not self.refusals and not self.cardinality

    def by_kind(self):
        out = collections.OrderedDict()
        for c in self.changes:
            out.setdefault(c.kind, []).append(c)
        return out

    def refusals_by_obstacle(self):
        out = collections.OrderedDict()
        for r in self.refusals:
            out.setdefault(r.kind, []).append(r)
        return out

    def blocked(self):
        """Refusals the engine itself forbids — the only permanent ones."""
        return [r for r in self.refusals if r.kind == registry.ENGINE]

    def targets(self):
        return sorted({c.target for c in self.changes if c.target})

    def transaction_for(self, subject, build):
        """The whole edit set as one explainable, reversible transaction."""
        return transaction.Transaction(
            "apply the edits made to a Criterion Track bundle",
            subject, build,
            operations=[c.operation() for c in self.changes])

    def explain(self):
        lines = []
        for kind, group in self.by_kind().items():
            lines.append("%-16s %d change%s"
                         % (kind, len(group), "" if len(group) == 1 else "s"))
        for kind, group in self.refusals_by_obstacle().items():
            lines.append("%-16s %d refused -- %s"
                         % (kind, len(group), registry.OBSTACLE_MEANING[kind]))
        return "\n".join(lines) or "no differences"


# ---------------------------------------------------------------------------
# Obstacles, stated once each
# ---------------------------------------------------------------------------
def _obstacle_for(projected, path):
    """Why a non-authored field cannot be written back."""
    if projected is None:
        return registry.Obstacle(
            "bundle field %s" % path, registry.UNKNOWN,
            evidence="the field is in the bundle and not in "
                     "trackedit.PROJECTION",
            precedent="")
    if projected.editability == spans.DERIVED:
        return registry.Obstacle(
            "bundle field %s" % path, registry.SDK,
            evidence=projected.note,
            price="write the source this is computed from instead; there is "
                  "nothing to encode here",
            precedent="")
    if projected.writer == "none":
        # **Not a relayout problem, and saying so matters.** The block does
        # not need resizing; the format has no writer at all, so the price is
        # a `build()` and not a span-ledger capability.
        return registry.Obstacle(
            "bundle field %s" % path, registry.SDK,
            evidence=projected.note,
            price="names have no encoder: they live in the .sid, and "
                  "codecs.sid reads every name and has no build(). (codecs.sgd "
                  "does rebuild its own blocks; the name is not in them.)",
            precedent="")
    return registry.Obstacle(
        "bundle field %s" % path, registry.SERIALISATION,
        evidence=projected.note,
        price="the block would have to be resized and every later block "
              "moved; the span ledger substitutes in place and cannot relayout",
        precedent="")


#: Adding or removing a record. Its own obstacle because the price is the same
#: whichever block it is, and because it is the single largest thing standing
#: between this module and authoring rather than editing.
def _count_obstacle(what, was, now):
    return registry.Obstacle(
        what, registry.SERIALISATION,
        evidence="the bundle holds %d where the file holds %d" % (now, was),
        price="`GameDataHeader` declares every block's count and `_lay_out` "
              "derives every offset from them, so a new count is a new "
              "layout: rebuild the header's count table, re-emit each block "
              "and update mnChunkSize. All three are known -- nothing is "
              "reverse engineered -- but none is written.",
        precedent="")


# ---------------------------------------------------------------------------
# The diff
# ---------------------------------------------------------------------------
_EPSILON = 1e-6


def _differs(before, after):
    """Value comparison that survives a JSON round trip.

    `trackexport` rounds a position to four decimals on the way out, so a
    bundle that was never edited holds `-1843.7318` where the file holds
    `-1843.7318115234375`. Comparing those exactly would report every position
    on every track as changed, and an import that rewrites 15,000 unedited
    records is not an import — it is a quantization pass with a diff attached.
    """
    if isinstance(before, (list, tuple)) or isinstance(after, (list, tuple)):
        b = tuple(before or ())
        a = tuple(after or ())
        if len(b) != len(a):
            return True
        return any(_differs(x, y) for x, y in zip(b, a))
    if isinstance(before, bool) or isinstance(after, bool):
        return bool(before) != bool(after)
    if isinstance(before, float) or isinstance(after, float):
        if before is None or after is None:
            return before is not after
        # The bundle's own rounding is the tolerance: anything the exporter
        # could have introduced is not a change, and anything larger is.
        return abs(float(before) - float(after)) > _bundle_quantum(before)
    return before != after


#: `trackexport` rounds positions to 4 decimals and quaternions to 6. Half the
#: last retained decimal is the largest error that rounding can introduce, so
#: it is the right threshold — measured from the exporter, not chosen to make
#: a test pass.
def _bundle_quantum(value):
    return 5e-5 + abs(float(value)) * 1e-7


def _walk_records(rows, path_prefix, kind_default=""):
    """Yield `(path, index, field, value)` for a list of bundle records."""
    for row in rows or []:
        index = row.get("index")
        if index is None:
            continue
        for field, value in row.items():
            if field in REPORT_KEYS:
                continue
            yield ("%s[].%s" % (path_prefix, field), index, field, value)


def diff(doc, current, target="", unwritable="", counts=None):
    """Compare a bundle document against the values read from the file.

    `current` is `{(path, index, field): value}` — what the file says now,
    supplied by the caller because only the caller knows which codec produced
    it. Keeping the read out of this module is what lets the same diff serve
    `.bgd` records, `.bcd` cameras and anything added later.

    **It deliberately takes no parsed model.** An earlier signature accepted
    the `.bgd` and never consulted it, which claims this function knows about a
    format when it knows about neither — and would have made adding a second
    file type look like it needed a second parameter. Everything the diff needs
    about the file is already in `current`.

    **`unwritable` makes "enabled implies appliable" true for a whole
    format**, and **no B1/B2 gameplay format needs it today**. It was written
    for `.sgd`: a Burnout 1 track's node graph and start grid are the same
    semantic objects as a Burnout 2 one's and `PROJECTION` rightly calls them
    authored, but they came out of a file with no encoder, so a change to one
    could never be applied — and reporting it as a change and refusing at the
    end is precisely the lie a disabled button exists to prevent. `codecs.sgd`
    has been a substituting writer since 2026-08-11 (1,909 of 1,909 files
    byte-exact), so `tools.trackimport` passes nothing here now: leaving it
    would be the same lie pointing the other way, a disabled button over an
    edit the SDK can make.

    **The parameter stays**, because the next read-only gameplay format will
    need it and because the argument above is the whole reason it exists. Only
    a caller can supply it — only a caller opened the file and knows which
    codec produced the projection.

    **`counts` is `{block name: how many the file holds}`, and passing it is
    what makes an add or a remove visible at all.** Without it this compared
    only the fields of records that exist on both sides, so a bundle with one
    checkpoint fewer produced *no change and no refusal* — the file came back
    unchanged and nothing said why. A caller that cannot supply it gets no
    cardinality answer rather than a silent agreement.
    """
    changes, refusals = [], []
    for path, index, field, after in _bundle_fields(doc):
        projected = _lookup(path)
        before = current.get((path, index, field), _MISSING)
        if projected is None:
            # **A field nothing classifies is reported whether or not it
            # differs, and that is not the same rule as the one below.**
            #
            # This module's own docstring has promised since it was written
            # that *"a field absent from this table is not silently accepted:
            # `diff()` reports it as an `unknown` obstacle"*. It was not:
            # `projected is None` shared the branch under it, whose guard is
            # `before is not _MISSING` — and an unclassified field is
            # precisely one the re-projection does not produce, so `before`
            # **is** `_MISSING` and the refusal was skipped. A key the SDK has
            # never heard of passed through a plan with nothing said.
            #
            # The guard below is right for what it was written for: a
            # *derived* field exists on both sides, and listing every one on
            # every record would bury the real refusals. An unclassified field
            # exists on one side only, so its absence from the original is
            # what makes it interesting rather than what makes it noise.
            #
            # Found by Phase G's mutation sweep — adding a nonsense key to a
            # record and asking what happened to it. An identity round trip
            # cannot see this: both sides agree that a field nobody models is
            # not there.
            refusals.append(Refusal(
                path, None if before is _MISSING else before, after,
                _obstacle_for(None, path)))
            continue
        if projected.editability != spans.EDITABLE:
            # Only report a refusal for something the user actually changed.
            # Listing every derived field on every record would bury the real
            # ones under thousands of lines about lane polylines.
            if before is not _MISSING and _differs(before, after):
                refusals.append(Refusal(path, before, after,
                                        _obstacle_for(projected, path)))
            continue
        if before is _MISSING:
            refusals.append(Refusal(
                path, None, after,
                registry.Obstacle(
                    # **`%s`, because an index is not always a number.** A
                    # replay camera's index is `(layer, i)`, so `%d` raised
                    # `TypeError` out of the middle of a plan — which by this
                    # project's own rule is a statement about the SDK printed
                    # where a statement about the file belongs. Reached by
                    # applying a bundle beside a track directory that is
                    # missing one of its sibling files.
                    "%s[%s] is in the bundle and not in the file"
                    % (path, index),
                    registry.SERIALISATION,
                    evidence="no record %s exists to hold it" % (index,),
                    price=_count_obstacle("", 0, 0).price)))
            continue
        if not _differs(before, after):
            continue
        if unwritable:
            refusals.append(Refusal(
                path, before, after,
                registry.Obstacle("bundle field %s" % path, registry.SDK,
                                  evidence=unwritable,
                                  price="write the encoder", precedent="")))
            continue
        changes.append(Change(path, projected.kind, index, field,
                              before, after, projected.writer, target=target))
    return EditSet(changes, refusals, cardinality(doc, counts),
                   uncounted(doc, counts))


#: A bundle collection → the `.bgd` block it projects from. The join between
#: the document's vocabulary and the file's, and the only place the two meet --
#: `model.trackcardinality` speaks the file's and `PROJECTION` speaks the
#: document's, and a second copy of this mapping would let them drift.
COLLECTION_BLOCK = {
    "nodes": "nodes",
    "triggers": "triggers",
    "trigger_groups": "trigger_groups",
    "hotspots": "hotspots",
    "traffic_lights": "traffic_lights",
    "traffic_hulls": "traffic_hulls",
    "traffic_generators": "traffic_generators",
    "traffic_fillers": "traffic_fillers",
    "corners": "corners",
}


def cardinality(doc, counts=None):
    """Which collections the bundle sizes differently from the file.

    `counts` is `{block name: count in the file}`, supplied by the caller for
    the same reason `current` is: only the caller opened the file and knows
    which codec produced it, and building it here would put a parser in a
    module whose whole design is not to have one.

    **Returns `[]` when `counts` is None.** A caller that cannot say what the
    file holds gets no cardinality answer rather than a guessed one — and
    crucially not an empty *agreement*, because "I did not look" and "they
    match" are the two things this sprint exists to stop collapsing.
    """
    if counts is None:
        return []
    logical = doc.get("logical") or {}
    out = []
    for name, block in sorted(COLLECTION_BLOCK.items()):
        if block not in counts:
            continue
        rows = logical.get(name)
        if rows is None:
            # The bundle does not carry this collection at all, which is not
            # the same as carrying an empty one. Projecting "absent" as zero
            # would report every un-exported subsystem as wholly deleted.
            continue
        was, now = int(counts[block]), len(rows)
        removed, added = _which(rows, was)
        if was == now and not removed and not added:
            continue
        out.append(Cardinality(name, was, now,
                               obstacle=_cardinality_obstacle(block, was,
                                                              now),
                               removed_indices=removed, added_rows=added))
    return out


def _which(rows, was):
    """`([removed index, highest first], [added row])` for one collection.

    **A count is not applicable; an index is.** *"One checkpoint fewer"* does
    not say which one, and an applier that deleted the last record would take
    the wrong object away silently — which is precisely the class of hidden
    dependency this sprint exists to surface rather than create.

    Two kinds of collection, and conflating them broke the identity property:

    **Keyed** — rows are records carrying their own `index`. A removal is a
    file index no row claims; an addition is a row with no index at all,
    because nothing stamps one on an object the user made. Both can happen at
    once, which matters: a bundle that deleted two records and added two has
    an unchanged count and is not an unchanged track.

    **Positional** — the row *is* the value and its index is its place in the
    list. `logical.nodes[]` is the case: `_bundle_fields` yields
    `("logical.nodes[]", i, "position", node)` where `node` is `[x, y, z]`.
    Asking such a row for an `index` gets None, so the keyed reading called
    all 13,494 of them additions **and** all 13,494 file indices removals --
    on an untouched export. That reached `trackimport.apply`, which duly wrote
    a `.bgd` for a bundle nobody had edited, and `test_collisionfanout` caught
    it. Here the count is the only signal there is, and when it has not moved
    there is nothing to report.
    """
    keyed = all(isinstance(r, dict) for r in rows) if rows else True
    if not keyed:
        now = len(rows)
        removed = sorted(range(now, was), reverse=True)
        added = list(rows[was:]) if now > was else []
        return removed, added
    claimed, added = set(), []
    for row in rows:
        index = row.get("index")
        if isinstance(index, int):
            claimed.add(index)
        else:
            added.append(row)
    # A keyed collection whose rows carry no index at all is positional in
    # disguise — the projection simply does not publish one. Treating every
    # row as new would be the same defect one layer along.
    if not claimed and added:
        now = len(rows)
        return sorted(range(now, was), reverse=True), (
            list(rows[was:]) if now > was else [])
    removed = sorted((i for i in range(was) if i not in claimed),
                     reverse=True)
    return removed, added


def uncounted(doc, counts=None):
    """Collections the bundle carries that `counts` says nothing about.

    Reported so a surface can say *"cardinality was not checked for X"*. The
    alternative — treating an absent count as a match — is how a subsystem
    comes to look verified because nobody measured it.
    """
    logical = doc.get("logical") or {}
    if counts is None:
        return sorted(n for n in COLLECTION_BLOCK
                      if logical.get(n) is not None)
    return sorted(n for n, block in COLLECTION_BLOCK.items()
                  if logical.get(n) is not None and block not in counts)


def _cardinality_obstacle(block, was, now):
    """None when the SDK can do this, else why not.

    Asks `model.trackcardinality` for the bound rather than deciding here:
    that module owns *how many*, this one owns *what changed*. Where no bound
    has been measured the answer is None — **an unmeasured bound is not a
    refusal**, which is the whole of item 9 and the reason `_count_obstacle`
    below no longer fires for a growth the relayout can serve.
    """
    try:
        from . import trackcardinality
    except Exception:                                        # noqa: BLE001
        return _count_obstacle("%s cannot be resized" % block, was, now)
    if now < 0:
        return _count_obstacle("%s cannot be negative" % block, was, now)
    bound = trackcardinality.bound_for_collection(block)
    if bound is not None and now > bound.limit:
        return registry.Obstacle(
            "%s would be %d, past a measured bound of %d"
            % (block, now, bound.limit),
            registry.ENGINE if bound.klass == trackcardinality.ENGINE_BOUND
            else registry.SERIALISATION,
            evidence=bound.evidence,
            price="none -- this is a bound, not missing work",
            precedent="")
    if block not in trackcardinality._BLOCK_COUNT_KEY:
        return _count_obstacle(
            "%s has no count in GameDataHeader" % block, was, now)
    return None


class _Missing(object):
    def __repr__(self):
        return "<not in the file>"


_MISSING = _Missing()


def _bundle_fields(doc):
    """Every addressable field of a bundle document, as canonical paths.

    The paths are the ones `PROJECTION` is keyed by, so classification is a
    dictionary lookup and never a chain of `if`s that can disagree with the
    table.
    """
    logical = doc.get("logical") or {}

    for i, node in enumerate(logical.get("nodes") or []):
        yield ("logical.nodes[]", i, "position", node)

    for i, slot in enumerate(logical.get("start_grid") or []):
        yield ("logical.start_grid[].position", i, "position",
               slot.get("position"))
        yield ("logical.start_grid[].direction", i, "direction",
               slot.get("direction"))

    for name in ("trigger_groups", "traffic_lights", "hotspots",
                 "triggers", "traffic_hulls", "traffic_generators",
                 "traffic_fillers", "corners", "props"):
        for item in _walk_records(logical.get(name), "logical." + name):
            yield item

    # **Coronas get their own walk because their `index` is not unique.**
    # `_walk_records` keys a change on `row["index"]`, which is right for every
    # other record list here — a trigger's index addresses it in one array. A
    # corona's `index` is its position inside *its own* `EInGameCoronaType`
    # array, and a track has three populated types each starting at 0, so
    # `APTL` alone yields index 0 three times. Routed through `_walk_records`
    # the three would collide and two of every such triple would be silently
    # dropped by the diff's `{(path, index, field): value}` dictionary.
    #
    # The list position is used instead, and `tools.trackimport.
    # _corona_identities` maps it back to the `(unit, type, index)` triple the
    # file states, through the same projection the bundle was written with.
    for i, row in enumerate(logical.get("coronas") or []):
        for field, value in row.items():
            if field in REPORT_KEYS:
                continue
            yield ("logical.coronas[].%s" % field, i, field, value)

    # Instances key on the list position for the same reason coronas do: their
    # `index` is per-slot, so a track yields index 0 once per slot and
    # `_walk_records` would collide them.
    for i, row in enumerate(logical.get("instances") or []):
        for field, value in row.items():
            if field in REPORT_KEYS:
                continue
            yield ("logical.instances[].%s" % field, i, field, value)

    for network, lanes in sorted((logical.get("lanes") or {}).items()):
        for row in lanes or []:
            index = row.get("index")
            if index is None:
                continue
            for field, value in row.items():
                if field in REPORT_KEYS:
                    continue
                yield ("logical.lanes.*[].%s" % field,
                       (network, index), field, value)

    for entry in doc.get("cameras") or []:
        layer = entry.get("layer")
        for i, cam in enumerate(entry.get("cameras") or []):
            yield ("cameras[].cameras[].position", (layer, i), "position",
                   cam.get("position"))
            yield ("cameras[].cameras[].quaternion", (layer, i), "quaternion",
                   cam.get("quaternion"))
            # Yielded unconditionally, like `quaternion` beside it. A camera
            # that has neither in the bundle nor in the file compares None to
            # None and produces nothing; a camera that gained one is a real
            # difference and must be visible, which is exactly how the
            # invented-quaternion defect was caught.
            yield ("cameras[].cameras[].direction", (layer, i), "direction",
                   cam.get("direction"))


# ---------------------------------------------------------------------------
# Coverage — the guard that stops the two directions drifting apart
# ---------------------------------------------------------------------------
def unclassified(doc):
    """Bundle paths `PROJECTION` does not classify.

    **The exporter and this table are two statements of the same contract**,
    and nothing structurally prevents them diverging — `trackexport` composes
    `track.json` inline. Until they share one definition, this function is the
    join: a test runs it over a real bundle, and adding a field to the exporter
    without classifying it fails the build rather than becoming an `unknown`
    obstacle a user meets at import time.
    """
    seen = collections.OrderedDict()
    for path, _index, _field, _value in _bundle_fields(doc):
        if path not in PROJECTION:
            seen.setdefault(path, 0)
            seen[path] += 1
    return seen
