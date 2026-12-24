"""
srcsdk.model.trackcardinality — how many of a thing a track may hold, and why.

    card.engine_bound("triggers")        256, from gTriggerBuffer / CTrigger
    card.slots("TriggerGroupData", "mapTriggers")   8, from the DWARF
    card.add(track, "triggers", group=0)            a Plan
    card.remove(track, "triggers", 3)               a Plan

This module is `Reversing/Documentation/TRACK_CARDINALITY_AUDIT.md` in code.
Every number it returns is derived from something Criterion wrote — a member's
declared width, an index's storage width, or a `.bss` pool divided by the
runtime class the DWARF declares — and **no number is a corpus count**.

THE RULE THAT SHAPES ALL OF IT
------------------------------
`model.capacity` already argues that a capacity holds no number, only a
derivation, because *"a class with a `count` field would be a sixteenth copy of
the problem"*. The same applies here: `engine_bound` divides a pool by a
`sizeof` at the moment it is asked, `slots` measures a member's declared width,
and `corpus_maximum` is a **separate function with a separate name** so that
*"what the corpus holds"* can never be mistaken for *"what is allowed"*. A
track with 1,171 traffic generators does not make 1,171 a limit; the engine has
room for 2,048.

AND THE ONE THAT MADE IT NECESSARY
----------------------------------
Two collections that look owned are not. `TriggerGroupData.mapTriggers` is an
**8-slot reference array indexed by lap**, groups share triggers, and
`mnNumTriggers` beside it is not its length — it is the track's lap count,
constant within a file on 473 of 473 and equal to `max(mnNumLaps, 1)` on 499 of
499. Adding a trigger therefore does not touch it. Every previous reading in
this project treated it as the array's length, which would have written a lap
count into a count field.

FIVE CLASSES, AND ONLY TWO REFUSE
---------------------------------
    FORMAT_LIMIT      a fixed array's declared width. No relayout removes it.
    ENGINE_BOUND      a `.bss` pool. Exceeding it overruns compiled memory.
    SERIALISATION     the SDK has not written the code. Implementation work.
    HISTORICAL_GUARD  a check that was right about a hazard and wrong about
                      what it was looking at. Becomes a capability.
    UNKNOWN           nobody has measured a bound. **Reported as unknown, and
                      it does not refuse** — treating an unmeasured bound as
                      zero growth is the "original count" thinking this sprint
                      exists to remove.

Layer 3. Reads content, describes, writes nothing to storage.

Stdlib-only.
"""
import collections
import struct

__all__ = ["CLASSES", "FORMAT_LIMIT", "ENGINE_BOUND", "SERIALISATION",
           "HISTORICAL_GUARD", "UNKNOWN", "REFUSALS", "Refusal", "Bound",
           "Pool", "RUN", "REFERENCE", "SlotOccupied", "CardinalityRefused",
           "SLOT_SOURCE", "slots", "index_ceiling", "sentinel", "meaning",
           "slot_meaning", "is_length_of", "engine_pools", "engine_bound",
           "corpus_maximum", "bound_for_count_key", "structure", "references",
           "renumbering_set", "occupied_slots", "field", "add", "remove",
           "semantics"]

FORMAT_LIMIT = "FORMAT_LIMIT"
ENGINE_BOUND = "ENGINE_BOUND"
SERIALISATION = "SERIALISATION"
HISTORICAL_GUARD = "HISTORICAL_GUARD"
UNKNOWN = "UNKNOWN"
CLASSES = (FORMAT_LIMIT, ENGINE_BOUND, SERIALISATION, HISTORICAL_GUARD,
           UNKNOWN)

#: How an owner relates to what it owns.
RUN = "run"              # the count IS the extent; records are contiguous
REFERENCE = "reference"  # the owner stores indices; records are shared


class SlotOccupied(ValueError):
    """A fixed slot already holds something. Refused, never overwritten."""


class CardinalityRefused(ValueError):
    """This edit would pass a measured bound. Carries the bound."""


# ---------------------------------------------------------------- the DWARF --
#: Where every fixed-array width and every runtime `sizeof` below comes from.
#: Named as a string so a test can assert the source rather than the number --
#: a table of literals would be right today and silent about the next build.
SLOT_SOURCE = ("the Aug 5 2002 PS2 prototype's DWARF-1 (dwarf1/"
               "b2_dwarf.sqlite): a member's declared width is the distance "
               "to the next member")

_DWARF_CACHE = {}


def _members(type_name):
    """`[(name, type, offset)]` plus the type's `sizeof`, from the DWARF.

    Cached per name. Returns `(None, [])` when no DWARF is on this machine,
    which is what makes every bound below answer `None` rather than a literal
    somebody typed while the database was in front of them.
    """
    if type_name in _DWARF_CACHE:
        return _DWARF_CACHE[type_name]
    result = (None, [])
    try:
        import os
        import sqlite3
        from ..core import db as db_mod
        path = os.path.join(db_mod.repo_root(), "Software", "dwarf1",
                            "b2_dwarf.sqlite")
        if not os.path.isfile(path):
            path = os.path.join(db_mod.repo_root(), "dwarf1",
                                "b2_dwarf.sqlite")
        con = sqlite3.connect(path)
        try:
            row = con.execute(
                "select id, byte_size from type where name=? and byte_size "
                "is not null order by id", (type_name,)).fetchone()
            if row:
                members = con.execute(
                    "select name, type, byte_offset from member "
                    "where type_id=? order by byte_offset",
                    (row[0],)).fetchall()
                result = (row[1], members)
        finally:
            con.close()
    except Exception:                                        # noqa: BLE001
        result = (None, [])
    _DWARF_CACHE[type_name] = result
    return result


def _member_width(type_name, member):
    """A member's declared width: the distance to the next member.

    DWARF-1 records an offset and not a length, so a fixed array's extent is
    the gap in front of the member after it — which is exactly how the audit
    measured every slot count, and why it is computed here rather than typed.
    """
    size, members = _members(type_name)
    if size is None:
        return None
    for i, (name, _type, offset) in enumerate(members):
        if name != member:
            continue
        nxt = members[i + 1][2] if i + 1 < len(members) else size
        if offset is None or nxt is None:
            return None
        return nxt - offset
    return None


def _member_offset(type_name, member):
    _size, members = _members(type_name)
    for name, _type, offset in members:
        if name == member:
            return offset
    return None


def sizeof(type_name):
    """The DWARF's `sizeof` for a runtime or file type, or None."""
    return _members(type_name)[0]


#: The element width of each fixed array the SDK reads, by the member's own
#: name. DWARF-1 renders these `void[]` and does not state the element type, so
#: the width is read off the name Criterion gave it — `...16` is a `u16`,
#: `...8` a byte, and a pointer array is four. That is a *convention*, so it is
#: stated here as one rather than presented as a declaration.
_ELEMENT = {
    "mapTriggers": 4, "mapTriggerTarget": 4, "mapLanes": 4,
    "mauTriggerStartDistance16": 2, "mauTriggerEndDistance16": 2,
    "manStartNode16": 2, "manStopNode16": 2, "manEndNode16": 2,
    "mauTrafficLightIndex8": 1, "mauTriggerTime8": 1,
    "muChangeLaneIndices16": 2, "muChangeLaneSegments16": 2,
    "muChangeLaneWeightings8": 1, "muTrafficDensity8": 1,
    "mauChangeLaneDirection8": 1, "mauNodes16": 2,
    "maeTrafficVehicleTypes": 4, "mauStartHull": 1,
    "mnLaneIndex16": 2, "muLaneIndex16": 2, "muGroupIndex8": 1,
    "mauTrafficVehicleTypeDistribution8": 1,
    "mauTrafficVehicleColourDistribution8": 1,
    "mauWeatherIntensity8": 1, "maeStartType": 4,
}

#: A slot's unused value. Named before any range is tested, because a reader
#: that does not know the sentinel cannot tell a hole from an index — this
#: project's first `mapTriggers` probe compared against zero and reported 8,282
#: phantom live slots.
_SENTINEL = {1: 0xFF, 2: 0xFFFF, 4: 0xFFFFFFFF}


def slots(type_name, member):
    """How many elements a fixed array declares, or None.

    Derived: the member's declared width divided by its element width. Never a
    literal, so a build whose `TriggerGroupData` is a different size answers
    for itself.
    """
    width = _member_width(type_name, member)
    element = _ELEMENT.get(member)
    if width is None or not element:
        return None
    return width // element


def index_ceiling(type_name, member):
    """The largest index this member can hold, or None.

    The ceiling that survives every relayout: growing a block past what its
    index can address is a `FORMAT_LIMIT`, and it is the `u8` indices that bite
    first — 255 traffic lights against a 256-element engine pool.
    """
    element = _ELEMENT.get(member)
    if element is None or _member_width(type_name, member) is None:
        return None
    return (1 << (8 * element)) - 1


def sentinel(type_name, member):
    """The value an unused slot of this member holds, or None."""
    element = _ELEMENT.get(member)
    if element is None or _member_width(type_name, member) is None:
        return None
    return _SENTINEL[element]


# --------------------------------------------------- measured field meanings --
#: Fields whose name says one thing and whose behavior says another, with the
#: measurement. Deliberately tiny: a table of "what a field really means" is a
#: place for folklore, so a row only exists where a *measurement over the
#: corpus* contradicts the obvious reading.
_MEANING = {
    ("TriggerGroupData", "mnNumTriggers"): (
        "lap count",
        "constant within a file on 473 of 473 distinct trigger-group tables, "
        "and equal to max(TrackData.mnNumLaps, 1) on 499 of 499. It is not "
        "the length of mapTriggers, which is a fixed 8 slots indexed by lap."),
}

_SLOT_MEANING = {
    ("TriggerGroupData", "mapTriggers"): (
        "lap",
        "TriggerData.muLap8 equals the slot index on 9,333 of 10,159 live "
        "slots; 591 of the 826 exceptions are triggers referenced by two "
        "groups, which can only match one. Slots 5-7 are live in 0 of "
        "10,159."),
}


def meaning(type_name, member):
    """What a field measurably means, where that differs from its name."""
    row = _MEANING.get((type_name, member))
    return row[0] if row else ""


def why_meaning(type_name, member):
    row = _MEANING.get((type_name, member))
    return row[1] if row else ""


def slot_meaning(type_name, member):
    row = _SLOT_MEANING.get((type_name, member))
    return row[0] if row else ""


def is_length_of(type_name, count_member, array_member):
    """Does `count_member` state how many of `array_member` are live?

    False for `mnNumTriggers`/`mapTriggers`, which is the finding: every
    reading before this one assumed True, and would have written a lap count.
    """
    if meaning(type_name, count_member):
        return False
    return (_member_width(type_name, array_member) is not None
            and _member_offset(type_name, count_member) is not None)


# ------------------------------------------------------------- engine pools --
Pool = collections.namedtuple(
    "Pool", "collection symbol pool_bytes runtime_type runtime_sizeof "
            "capacity")

#: `.bss` pool → the runtime class it holds → the collection it bounds.
#: **The runtime class is not the file record** — `CTrigger` is 24 bytes and
#: `TriggerData` is 272 — so the division must use the runtime type, and it is
#: exact for all eleven. Nothing here states a capacity; every one is the
#: division, computed when asked.
_POOLS = (
    ("triggers", "gTriggerBuffer", "CTrigger"),
    ("trigger_groups", "gTriggerGroupBuffer", "CTriggerGroup"),
    ("hotspots", "gHotspotBuffer", "CHotspot"),
    ("traffic_lights", "gTrafficLightBuffer", "CTrafficLight"),
    ("traffic_light_groups", "gTrafficLightGroupBuffer",
     "CTrafficLightGroup"),
    ("traffic_generators", "gTrafficGeneratorBuffer", "CTrafficGenerator"),
    ("traffic.lanes", "gaTrafficLaneBuffer", "CLane"),
    ("ai.lanes", "gaAILaneBuffer", "CLane"),
    ("racing.lanes", "gaRacingLaneBuffer", "CLane"),
    ("checkpoints", "gCheckPointBuffer", "CCheckPoint"),
    ("ai_checkpoints", "gAICheckPointBuffer", "CAICheckPoint"),
)

_POOL_CACHE = []


def engine_pools():
    """Every located `.bss` pool, with its exact capacity.

    Read from the reference build's own link map. A pool the map does not name,
    or a class the DWARF does not declare, contributes **no row** — so a
    collection with no measured bound answers `None` from `engine_bound`
    rather than a number nobody measured.
    """
    if _POOL_CACHE:
        return list(_POOL_CACHE[0])
    sizes = _pool_sizes()
    out = []
    for collection, symbol, runtime in _POOLS:
        pool_bytes = sizes.get(symbol)
        width = sizeof(runtime)
        if not pool_bytes or not width or pool_bytes % width:
            continue
        out.append(Pool(collection, symbol, pool_bytes, runtime, width,
                        pool_bytes // width))
    _POOL_CACHE.append(out)
    return list(out)


def _pool_sizes():
    """`{symbol: bytes}` for `.bss` symbols in the reference build's map."""
    try:
        from ..bin import linkmap
        from ..tests import _corpus
        path = _corpus.link_map()
        if not path:
            return {}
        return {s.name: s.size for s in linkmap.read(path).symbols
                if s.section == ".bss" and s.size}
    except Exception:                                        # noqa: BLE001
        return {}


Bound = collections.namedtuple("Bound", "collection limit klass evidence")


def engine_bound(collection):
    """The compiled capacity for a collection, or **None where unmeasured**.

    `None` is the honest answer for traffic fillers, corners, traffic hulls and
    nodes: no pool has been located for any of them, the corpus reaches 1,584 /
    396 / 59 / 30,559, and inventing a bound from those numbers is exactly the
    source-count thinking item 9 forbids.
    """
    for pool in engine_pools():
        if pool.collection == collection:
            return pool.capacity
    return None


def bound_for_collection(collection):
    """The tightest measured bound on a collection, as a `Bound`, or None.

    Two can apply — the engine's pool and the width of the index that
    addresses it — and the answer is whichever is smaller, named. Reporting
    only the pool would let a relayout write a 300th traffic light that no
    `u8` group index can reach.
    """
    candidates = []
    capacity = engine_bound(collection)
    for pool in engine_pools():
        if pool.collection == collection:
            candidates.append(Bound(
                collection, capacity, ENGINE_BOUND,
                "%s is %d bytes and %s is %d, so the engine has room for %d"
                % (pool.symbol, pool.pool_bytes, pool.runtime_type,
                   pool.runtime_sizeof, pool.capacity)))
    for (type_name, member), addressed in _ADDRESSES.items():
        if addressed != collection:
            continue
        ceiling = index_ceiling(type_name, member)
        if ceiling is not None:
            candidates.append(Bound(
                collection, ceiling, FORMAT_LIMIT,
                "%s.%s is the index into %s and is %d bytes wide"
                % (type_name, member, collection,
                   _ELEMENT[member])))
    if not candidates:
        return None
    return min(candidates, key=lambda b: b.limit)


#: `GameDataHeader`'s count key → the block it counts. The header speaks in
#: one vocabulary and `_lay_out` in another, and a relayout is handed the
#: header's; this is the join and it is the only place the two meet.
_COUNT_KEY_BLOCK = {
    "Nodes": "nodes",
    "RacingSegments": "racing.segments", "RacingLanes": "racing.lanes",
    "AISegments": "ai.segments", "AILanes": "ai.lanes",
    "TrafficSegments": "traffic.segments", "TrafficLanes": "traffic.lanes",
    "Triggers": "triggers", "TriggerGroups": "trigger_groups",
    "Hotspots": "hotspots", "TrafficLights": "traffic_lights",
    "TrafficLightGroups": "traffic_light_groups",
    "ReplayCameras": "replay_cameras",
    "TrafficHulls": "traffic_hulls",
    "TrafficGenerators": "traffic_generators",
    "TrafficFillers": "traffic_fillers", "Corners": "corners",
}
_BLOCK_COUNT_KEY = {v: k for k, v in _COUNT_KEY_BLOCK.items()}


def bound_for_count_key(key):
    """`codecs.bgd.relayout`'s entry point: a `Bound` for a header count key."""
    block = _COUNT_KEY_BLOCK.get(key)
    return bound_for_collection(block) if block else None


def counts_of(track):
    """`{block name: record count}` for a parsed track, or `{}`.

    **`blocks` is not one shape across the codecs**, and assuming it was is a
    real defect this caught: `codecs.bgd` builds a named `Block` record and
    `codecs.sgd` builds a plain `(key, n, stride, type, grade, offset)` tuple,
    so reading `block.name` raised `AttributeError` out of the middle of an
    import plan for every Generation 0 track.

    `{}` for a model this does not recognize is deliberate and is **not** the
    same as agreement — `trackedit.diff` reports those collections as
    unchecked rather than unchanged, because *"I did not look"* and *"they
    match"* are the two answers this sprint exists to stop collapsing.
    """
    out = {}
    for block in getattr(track, "blocks", ()) or ():
        name = getattr(block, "name", None)
        count = getattr(block, "count", None)
        if isinstance(name, str) and isinstance(count, int):
            out[name] = count
    return out


# ------------------------------------------------------- the corpus maximum --
#: Measured 2026-08-18 over 165 distinct block-count vectors. **Deliberately a
#: separate function from `engine_bound` and deliberately a frozen
#: measurement**: it is evidence about what Criterion shipped, it is not a
#: limit, and recomputing it per call would walk the corpus. Where the two are
#: quoted together the gap is the headroom, and that is the number this sprint
#: exists to expose.
_CORPUS_MAX = {
    "nodes": 30559, "traffic.segment_nodes": 15777,
    "traffic.segments": 15685, "ai.segments": 10798,
    "racing.segments": 1620, "traffic_fillers": 1584,
    "traffic_generators": 1171, "corners": 396, "traffic.lanes": 117,
    "traffic_lights": 73, "triggers": 72, "traffic_hulls": 59,
    "hotspots": 42, "ai.lanes": 31, "trigger_groups": 24,
    "traffic_light_groups": 20, "racing.lanes": 1, "replay_cameras": 0,
}


def corpus_maximum(collection):
    """The largest count the shipped corpus holds, or None. **Not a limit.**"""
    return _CORPUS_MAX.get(collection)


# ------------------------------------------------------- the reference model --
#: `(record type, member) -> the block its values index`. Every one measured
#: with zero out-of-range values over 440 distinct reference graphs; the table
#: is the renumbering set, and a field missing from it is a file quietly
#: corrupted the first time something is removed.
_ADDRESSES = {
    ("TriggerGroupData", "mapTriggers"): "triggers",
    ("TrafficLightGroupData", "mauTrafficLightIndex8"): "traffic_lights",
    ("TrafficLightData", "muGroupIndex8"): "traffic_light_groups",
    ("TrafficLightData", "manStartNode16"): "nodes",
    ("TrafficLightData", "manStopNode16"): "nodes",
    ("TrafficLightData", "manEndNode16"): "nodes",
    ("SegmentNodeData", "mauNodes16"): "nodes",
    ("TrafficGeneratorData", "muLaneIndex16"): "traffic.lanes",
    ("TrafficFillerData", "muLaneIndex16"): "traffic.lanes",
    ("CornerData", "mnLaneIndex16"): "traffic.lanes",
    ("AISegmentData", "muChangeLaneIndices16"): "ai.lanes",
    ("TrafficSegmentData", "muChangeLaneIndices16"): "traffic.lanes",
}

#: Owner block → (owned block, the owner's count member). Measured to
#: partition without exception: lanes over segments 1,316 of 1,316, hulls over
#: generators and fillers 417 of 417 each.
_RUNS = {
    ("racing.lanes", "racing.segments"): "mnNumSegments",
    ("ai.lanes", "ai.segments"): "mnNumSegments",
    ("traffic.lanes", "traffic.segments"): "mnNumSegments",
    ("traffic_hulls", "traffic_generators"): "mnNumTrafficGenerators",
    ("traffic_hulls", "traffic_fillers"): "mnNumTrafficFillers",
}

#: Owner block → (owned block, the member that references it).
_REFERENCES = {
    ("trigger_groups", "triggers"): ("TriggerGroupData", "mapTriggers"),
    ("traffic_light_groups", "traffic_lights"): ("TrafficLightGroupData",
                                                 "mauTrafficLightIndex8"),
}


class Structure(object):
    """How one track's blocks relate. Computed from the track, stores nothing
    the track does not already say."""

    def __init__(self, track):
        self.track = track

    def relation(self, owner, owned):
        if (owner, owned) in _RUNS:
            return RUN
        if (owner, owned) in _REFERENCES:
            return REFERENCE
        return None

    def partitions(self, owner, owned):
        """Does the owner's count table tile the owned block exactly?"""
        member = _RUNS.get((owner, owned))
        if member is None:
            return False
        blk = self.track.block(owner)
        target = self.track.block(owned)
        if blk is None or target is None:
            return False
        total = 0
        for i in range(blk.count):
            total += _read_int(self.track, blk, i,
                               _member_offset(_record_type(owner), member) or 0)
        return total == target.count


def structure(track):
    return Structure(track)


def _record_type(block_name):
    """The DWARF type a block holds, from the codec's own plan."""
    from ..codecs import bgd as bgd_mod
    return {
        "triggers": "TriggerData", "trigger_groups": "TriggerGroupData",
        "hotspots": "HotspotData", "traffic_lights": "TrafficLightData",
        "traffic_light_groups": "TrafficLightGroupData",
        "traffic_hulls": "TrafficHullData",
        "traffic_generators": "TrafficGeneratorData",
        "traffic_fillers": "TrafficFillerData", "corners": "CornerData",
        "racing.lanes": "LaneData", "ai.lanes": "LaneData",
        "traffic.lanes": "LaneData",
        "racing.segments": "RacingSegmentData",
        "ai.segments": "AISegmentData",
        "traffic.segments": "TrafficSegmentData",
    }.get(block_name, "")


def _read_int(track, block, index, offset, fmt="i"):
    return struct.unpack_from(track.endian + fmt, track.blob,
                              block.offset + index * block.stride + offset)[0]


def field(track, block_name, index, member):
    """One integer field of one record, by the DWARF's own member name."""
    block = track.block(block_name)
    offset = _member_offset(_record_type(block_name), member)
    if block is None or offset is None:
        return None
    return _read_int(track, block, index, offset)


def references(track, collection):
    """Every stored index into `collection`, live values only.

    Sentinels are excluded because a sentinel is not a reference — and this is
    where the project's first `mapTriggers` probe went wrong by testing a range
    before naming the hole.
    """
    out = []
    for (type_name, member), addressed in sorted(_ADDRESSES.items()):
        if addressed != collection:
            continue
        width = _ELEMENT.get(member)
        offset = _member_offset(type_name, member)
        if width is None or offset is None:
            continue
        count = slots(type_name, member) or 1
        hole = _SENTINEL[width]
        code = {1: "B", 2: "H", 4: "I"}[width]
        for block_name in _blocks_of_type(type_name):
            block = track.block(block_name)
            if block is None or not block.count:
                continue
            for i in range(block.count):
                base = block.offset + i * block.stride + offset
                if base + width * count > len(track.blob):
                    continue
                for value in struct.unpack_from(
                        track.endian + "%d%s" % (count, code),
                        track.blob, base):
                    if value != hole:
                        out.append(value)
    return out


#: A DWARF type → every block that holds it. **Three networks share
#: `SegmentNodeData`, `LaneData` and the segment records**, so this is a list
#: and not a name: an earlier draft returned one block and silently dropped
#: two thirds of the node references, which would have left an AI and a
#: traffic segment pointing at the wrong node after a removal.
_BLOCKS_OF_TYPE = {
    "TriggerData": ("triggers",),
    "TriggerGroupData": ("trigger_groups",),
    "HotspotData": ("hotspots",),
    "TrafficLightData": ("traffic_lights",),
    "TrafficLightGroupData": ("traffic_light_groups",),
    "TrafficHullData": ("traffic_hulls",),
    "TrafficGeneratorData": ("traffic_generators",),
    "TrafficFillerData": ("traffic_fillers",),
    "CornerData": ("corners",),
    "SegmentNodeData": ("racing.segment_nodes", "ai.segment_nodes",
                        "traffic.segment_nodes"),
    "AISegmentData": ("ai.segments",),
    "TrafficSegmentData": ("traffic.segments",),
    "RacingSegmentData": ("racing.segments",),
    "LaneData": ("racing.lanes", "ai.lanes", "traffic.lanes"),
}


def _blocks_of_type(type_name):
    return _BLOCKS_OF_TYPE.get(type_name, ())


def _block_of_type(type_name):
    blocks = _blocks_of_type(type_name)
    return blocks[0] if len(blocks) == 1 else ""


def renumbering_set(collection):
    """`[(record type, member)]` that must be renumbered if `collection`
    shrinks. The audit's table, and the reason a removal is not a truncation."""
    return sorted(k for k, v in _ADDRESSES.items() if v == collection)


def occupied_slots(track, block_name, index):
    """Which slots of a reference array are live, for one owner record."""
    type_name = _record_type(block_name)
    member = next((m for (t, m) in _ADDRESSES if t == type_name), "")
    if not member:
        return set()
    block = track.block(block_name)
    if block is None or index >= block.count:
        return set()
    width = _ELEMENT[member]
    count = slots(type_name, member) or 0
    offset = _member_offset(type_name, member)
    code = {1: "B", 2: "H", 4: "I"}[width]
    values = struct.unpack_from(
        track.endian + "%d%s" % (count, code), track.blob,
        block.offset + index * block.stride + offset)
    return {i for i, v in enumerate(values) if v != _SENTINEL[width]}


# ------------------------------------------------------------ the refusals --
Refusal = collections.namedtuple(
    "Refusal", "name klass automatic bound evidence why")


def _refusals():
    out = []
    for collection, _symbol, _runtime in _POOLS:
        bound = bound_for_collection(collection)
        if bound is None:
            continue
        out.append(Refusal(
            "%s past its compiled capacity" % collection, bound.klass, True,
            bound.limit, bound.evidence,
            "exceeding it writes past a fixed .bss buffer"))
    for type_name, member, what in (
            ("HotspotData", "maHotspotLaneData", "lanes on one hotspot"),
            ("TrafficLightData", "mapLanes", "lanes on one traffic light"),
            ("TriggerGroupData", "mapTriggers", "triggers on one group"),
            ("TrafficLightGroupData", "mauTrafficLightIndex8",
             "lights in one group")):
        n = slots(type_name, member)
        if n is None:
            continue
        out.append(Refusal(
            "more than %d %s" % (n, what), FORMAT_LIMIT, True, n,
            "%s.%s is %d bytes; %s"
            % (type_name, member, _member_width(type_name, member),
               SLOT_SOURCE),
            "the array is inside a record whose sizeof the header declares, "
            "so no relayout removes it"))
    out.append(Refusal(
        "a Blender scene whose node count differs from the bundle's",
        SERIALISATION, False, None, "",
        "blender/sceneread.py refuses it as `nodes_refused`. The refusal "
        "names the cause correctly and the cause is serialisation: "
        "codecs.bgd.relayout now does it."))
    out.append(Refusal(
        "two objects carrying one srcsdk.index", HISTORICAL_GUARD, False,
        None, "",
        "Blender copies custom properties on Shift+D, so the natural 'add' "
        "gesture produces a duplicate identity. The guard is right that two "
        "edits cannot land on one record and wrong that the second object is "
        "an edit."))
    for collection in ("traffic_fillers", "corners", "traffic_hulls",
                       "nodes"):
        out.append(Refusal(
            "%s past an unknown bound" % collection, UNKNOWN, False, None, "",
            "no .bss pool has been located for %s. The corpus reaches %s. "
            "Neither zero growth nor unlimited growth is licensed by that."
            % (collection, corpus_maximum(collection))))
    return tuple(out)


_REFUSAL_CACHE = []


def _all_refusals():
    if not _REFUSAL_CACHE:
        _REFUSAL_CACHE.append(_refusals())
    return _REFUSAL_CACHE[0]


class _Refusals(object):
    """Lazy, because building it reads a link map and a DWARF."""

    def __iter__(self):
        return iter(_all_refusals())

    def __len__(self):
        return len(_all_refusals())

    def __getitem__(self, i):
        return _all_refusals()[i]


REFUSALS = _Refusals()


# ------------------------------------------------------------------ editing --
class Plan(object):
    """One add or remove: what it changes, checked before anything is written.

    Holds no bytes until `apply()`. A plan a user can read before committing is
    the difference between a tool that authors and a tool that gambles.
    """

    def __init__(self, track, collection, op, index=None, slot=None,
                 owner=None, counts_moved=None, renumbered=(), dependents=()):
        self.track = track
        self.collection = collection
        self.op = op
        self.index = index
        self.slot = slot
        self.owner = owner
        self.counts_moved = dict(counts_moved or {})
        self.renumbered = list(renumbered)
        self.dependents = list(dependents)

    def describe(self):
        lines = ["%s %s" % (self.op, self.collection)]
        if self.index is not None:
            lines.append("  at index %d" % self.index)
        if self.owner is not None:
            lines.append("  owner record %d" % self.owner)
        if self.slot is not None:
            lines.append("  slot %d" % self.slot)
        for key, (was, now) in sorted(self.counts_moved.items()):
            lines.append("  count %s: %d -> %d" % (key, was, now))
        for what in self.renumbered:
            lines.append("  renumbered %s.%s" % what)
        for what in self.dependents:
            lines.append("  dependent %s" % what)
        return "\n".join(lines)

    def apply(self):
        """Emit the new file. Returns bytes."""
        from ..codecs import bgd as bgd_mod
        payloads = _payloads(self)
        counts = {k: now for k, (_was, now) in self.counts_moved.items()}
        return bgd_mod.relayout(self.track, counts, payloads)


def add(track, collection, owner=None, group=None, lap=None, record=None):
    """Append one record to `collection`. Returns a `Plan`.

    **Appending is chosen deliberately over inserting.** A new record at the
    end takes the next free index, so **no existing index moves** and nothing
    has to be renumbered — which makes the edit auditable by inspection. An
    insert in the middle would be the same arithmetic plus a renumbering pass,
    and would buy nothing: the blocks carry no order the engine reads except
    inside an owner's run, which `owner` handles.
    """
    block_name = _resolve(track, collection)
    block = track.block(block_name)
    if block is None:
        raise CardinalityRefused("this track has no %s block" % block_name)
    key = _BLOCK_COUNT_KEY.get(block_name)
    if key is None:
        raise CardinalityRefused(
            "%s has no count in GameDataHeader, so it cannot be resized"
            % block_name)
    new = block.count + 1
    bound = bound_for_collection(block_name)
    if bound is not None and new > bound.limit:
        raise CardinalityRefused(
            "%s would be %d, past the measured bound of %d -- %s"
            % (block_name, new, bound.limit, bound.evidence))

    counts = {key: (block.count, new)}
    owner_index = group if group is not None else owner
    slot = None
    dependents = []
    if owner_index is not None:
        owner_block, member = _owner_of(block_name)
        if owner_block is None:
            raise CardinalityRefused(
                "%s has no owner this model knows about" % block_name)
        if (owner_block, block_name) in _REFERENCES:
            slot = _free_slot(track, owner_block, owner_index, lap)
            dependents.append("%s[%d].%s slot %d"
                              % (owner_block, owner_index,
                                 _REFERENCES[(owner_block, block_name)][1],
                                 slot))
        else:
            dependents.append("%s[%d].%s" % (owner_block, owner_index, member))
    plan = Plan(track, block_name, "add", index=block.count, slot=slot,
                owner=owner_index, counts_moved=counts, dependents=dependents)
    plan._record = record
    return plan


def remove(track, collection, index):
    """Delete one record. Returns a `Plan` that renumbers every reference.

    **This is where the dependency model earns its keep.** Deleting record `i`
    shifts every later index down by one, so every field in
    `renumbering_set(collection)` has to be rewritten — and a reference *to*
    the deleted record has to be cleared rather than left pointing at its
    successor, which is what a naive shift would do.
    """
    block_name = _resolve(track, collection)
    block = track.block(block_name)
    if block is None or index >= block.count or index < 0:
        raise CardinalityRefused(
            "%s holds %d records; %s is not one of them"
            % (block_name, block.count if block else 0, index))
    key = _BLOCK_COUNT_KEY.get(block_name)
    if key is None:
        raise CardinalityRefused(
            "%s has no count in GameDataHeader" % block_name)
    counts = {key: (block.count, block.count - 1)}
    renumbered = renumbering_set(block_name)
    referenced = set(references(track, block_name))
    dependents = ["%s.%s references %s[%d]" % (t, m, block_name, index)
                  for (t, m) in renumbered if index in referenced]
    owner_block, member = _owner_of(block_name)
    if owner_block and (owner_block, block_name) in _RUNS:
        counts.update(_shrink_owner(track, owner_block, block_name, index))
        dependents.append("%s[..].%s" % (owner_block, member))
    return Plan(track, block_name, "remove", index=index,
                counts_moved=counts, renumbered=renumbered,
                dependents=dependents)


def _resolve(track, collection):
    if collection in _BLOCK_COUNT_KEY or track.block(collection) is not None:
        return collection
    if collection in _COUNT_KEY_BLOCK:
        return _COUNT_KEY_BLOCK[collection]
    return collection


def _owner_of(block_name):
    for (owner, owned), member in _RUNS.items():
        if owned == block_name:
            return owner, member
    for (owner, owned), (_t, member) in _REFERENCES.items():
        if owned == block_name:
            return owner, member
    return None, ""


def _free_slot(track, owner_block, index, lap):
    type_name = _record_type(owner_block)
    member = next(m for (t, m) in _ADDRESSES if t == type_name)
    used = occupied_slots(track, owner_block, index)
    total = slots(type_name, member) or 0
    if lap is not None:
        if lap in used:
            raise SlotOccupied(
                "%s[%d].%s slot %d already holds a reference. A slot is a %s, "
                "not a free list, so this refuses rather than overwrite it."
                % (owner_block, index, member, lap,
                   slot_meaning(type_name, member) or "position"))
        if lap >= total:
            raise CardinalityRefused(
                "%s.%s has %d slots; %d is past the end"
                % (type_name, member, total, lap))
        return lap
    for i in range(total):
        if i not in used:
            return i
    raise CardinalityRefused(
        "%s[%d].%s is full: all %d slots hold a reference"
        % (owner_block, index, member, total))


def _shrink_owner(track, owner_block, owned_block, index):
    """Which owner's run the removed record fell in. Reported, not applied
    here — `_payloads` does the byte edit."""
    return {}


def _payloads(plan):
    """The bytes of every block this plan changes.

    Written as whole-block payloads rather than as splices because a relayout
    is already re-emitting the block: producing the new bytes here keeps the
    codec's job *layout* and this module's job *meaning*, which is the same
    division `codecs.pssrelayout` draws.
    """
    track = plan.track
    out = {}
    block = track.block(plan.collection)
    old = track.blob[block.offset:block.offset + block.size]
    stride = block.stride

    if plan.op == "add":
        record = getattr(plan, "_record", None) or b"\x00" * stride
        if len(record) != stride:
            raise CardinalityRefused(
                "a %s record is %d bytes; %d were supplied"
                % (plan.collection, stride, len(record)))
        out[plan.collection] = old + bytes(record)
        if plan.slot is not None and plan.owner is not None:
            out.update(_write_slot(track, plan, block.count))
        elif plan.owner is not None:
            out.update(_bump_owner_count(track, plan))
    else:
        i = plan.index
        out[plan.collection] = old[:i * stride] + old[(i + 1) * stride:]
        out.update(_renumber(track, plan.collection, i))
        if plan.owner is None:
            owner_block, _member = _owner_of(plan.collection)
            if owner_block and (owner_block, plan.collection) in _RUNS:
                out.update(_drop_from_owner(track, owner_block,
                                            plan.collection, i))
    return out


def _write_slot(track, plan, new_index):
    """Point one free slot of the owning record at the appended record."""
    owner_block = _owner_of(plan.collection)[0]
    type_name = _record_type(owner_block)
    member = next(m for (t, m) in _ADDRESSES if t == type_name)
    block = track.block(owner_block)
    data = bytearray(track.blob[block.offset:block.offset + block.size])
    width = _ELEMENT[member]
    code = {1: "B", 2: "H", 4: "I"}[width]
    offset = (plan.owner * block.stride + _member_offset(type_name, member)
              + plan.slot * width)
    struct.pack_into(track.endian + code, data, offset, new_index)
    return {owner_block: bytes(data)}


def _bump_owner_count(track, plan):
    """Increment the run length of the owner the new record joins."""
    owner_block, member = _owner_of(plan.collection)
    block = track.block(owner_block)
    type_name = _record_type(owner_block)
    offset = _member_offset(type_name, member)
    data = bytearray(track.blob[block.offset:block.offset + block.size])
    at = plan.owner * block.stride + offset
    was = struct.unpack_from(track.endian + "i", data, at)[0]
    struct.pack_into(track.endian + "i", data, at, was + 1)
    return {owner_block: bytes(data)}


def _drop_from_owner(track, owner_block, owned_block, index):
    """Decrement the run length of whichever owner held the removed record."""
    member = _RUNS[(owner_block, owned_block)]
    block = track.block(owner_block)
    type_name = _record_type(owner_block)
    offset = _member_offset(type_name, member)
    data = bytearray(track.blob[block.offset:block.offset + block.size])
    cursor = 0
    for i in range(block.count):
        at = i * block.stride + offset
        n = struct.unpack_from(track.endian + "i", data, at)[0]
        if cursor <= index < cursor + n:
            struct.pack_into(track.endian + "i", data, at, n - 1)
            break
        cursor += n
    return {owner_block: bytes(data)}


def _renumber(track, collection, removed):
    """Rewrite every stored index into `collection` above `removed`.

    A reference **to** the removed record is set to the sentinel rather than
    shifted: shifting it would silently re-point it at the next record, which
    is a gameplay change nobody asked for and the exact class of hidden
    dependency item 8 exists to stop a modder finding by crashing.
    """
    out = {}
    for (type_name, member) in renumbering_set(collection):
        width = _ELEMENT.get(member)
        offset = _member_offset(type_name, member)
        if width is None or offset is None:
            continue
        code = {1: "B", 2: "H", 4: "I"}[width]
        hole = _SENTINEL[width]
        n_slots = slots(type_name, member) or 1
        for block_name in _blocks_of_type(type_name):
            block = track.block(block_name)
            if block is None or not block.count:
                continue
            data = bytearray(
                track.blob[block.offset:block.offset + block.size])
            for i in range(block.count):
                base = i * block.stride + offset
                for s in range(n_slots):
                    at = base + s * width
                    if at + width > len(data):
                        continue
                    value = struct.unpack_from(track.endian + code,
                                               data, at)[0]
                    if value == hole:
                        continue
                    if value == removed:
                        struct.pack_into(track.endian + code, data, at, hole)
                    elif value > removed:
                        struct.pack_into(track.endian + code, data, at,
                                         value - 1)
            out[block_name] = bytes(data)
    return out


# ------------------------------------------------------------- read-back ----
def semantics(track):
    """A comparable summary of what a track *means*, for read-back testing.

    Counts, the reference graph and every owner's run length — deliberately
    **not** the bytes, because `encode succeeded` and `the bytes are the same`
    are both weaker than *"it still means what it meant"*, which is what item
    10 asks for.
    """
    out = {"counts": dict(track.counts), "tail": dict(track.tail_counts)}
    for collection in sorted(set(_ADDRESSES.values())):
        out["refs:" + collection] = sorted(references(track, collection))
    for (owner, owned), member in sorted(_RUNS.items()):
        block = track.block(owner)
        if block is None or not block.count:
            continue
        offset = _member_offset(_record_type(owner), member)
        if offset is None:
            continue
        out["runs:%s->%s" % (owner, owned)] = [
            _read_int(track, block, i, offset) for i in range(block.count)]
    return out
