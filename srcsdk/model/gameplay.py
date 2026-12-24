"""srcsdk.model.gameplay — what a Generation 2/3 track's game data *means*.

`model/gamedata.py` owns the container: the version word, the stage table, the
section offsets and each stage's slice of each section. It stops there, and
T250 recorded why — a slice size is a sector-padded allocation, so nothing in
the *file* says how many records a section holds.

This module answers that from the **executable** instead of from the bytes.
Burnout Revenge 2005-07-14 ships a `.mdebug` section, and `CB4GameData::Prepare`
is 2,528 bytes of it:

    CB4GameData::Prepare                        0x2aa1f0
      CB4MemoryManager::AcquireBlock            0x112268
      CGTFileSystem::Open                       0x2e0f50
      ... IsFileStreamReady, once per section ...
      CB4TrackDataStruct::Fixup(RwUInt32)       0x2427f8
      CB4TrafficDataStruct::Fixup(RwUInt32)     0x241798
      CB4TrafficLanesStruct::Fixup(RwUInt32)    0x241988
      CB4World::SetCarNumbers                   0x2d3218
      CB4AILanesDataStruct::Fixup()             0x241c58
      CB4CameraMovieManager::Prepare(CGTFile*)  0x273df0
      CB4StartPoint::Prepare(CB4StartPositionStruct*)
      CB4StartFinishLine::Prepare(CB4PlanarTriggerStruct*, bool)
      CB4SplitTimeCheckpoint::Prepare(CB4PlanarTriggerStruct*)
      CB4CrashRamp::Prepare(CB4CrashModeRampStruct*)

and `Fixup` is ten instructions:

    lw   v0, 1136(a0)      ; mpSignatureTakedowns
    lw   v1, 1140(a0)      ; mpCrashModePickups
    lw   a2, 1144(a0)      ; mpCrashModeRamps
    addu v0, v0, a1        ; += base
    ...

**So a section's pointer members hold offsets relative to the slice**, and the
counts sit beside them in the same record. That is the missing arithmetic:
a section is a root record followed by its arrays, and the root declares both
where each array starts and how long it is. `CB4AILanesDataStruct::Fixup` takes
no base at all and adds `this`, which says the same thing more strongly — the
AI-lane offsets are relative to the root record itself.

Nothing here is guessed. Every field name, offset and `sizeof` below is quoted
from `gen3_mdebug.sqlite`, and where a build ships a layout no witness covers
this module **declines and says which** rather than reading it at the nearest
declared offset. Two such refusals are live: the Generation 2 traffic root
(`TRAFFIC_UNWITNESSED`) and Dominator PSP's (`T277`).

Stdlib-only.
"""
import bisect
import collections
import struct

from ..core import gtid as gtid_mod
from ..core import provenance
from ..core.counts import counted, plural

#: Sizes the engine's own `sizeof` gives, for records this module reads. A
#: reading whose stride disagrees with one of these is a bug in this module,
#: never a fact about the file — `validate` checks the arithmetic closes.
SIZEOF = {
    "CB4TrackDataStruct": 1184,
    "CB4StartPositionStruct": 80,
    "CB4PlanarTriggerStruct": 32,
    "CB4CrashModeWindStruct": 8,
    "CB4SignatureTakedownStruct": 80,
    "CB4CrashModePickupStruct": 32,
    "CB4CrashModeRampStruct": 80,
    "CB4TrafficDataStruct": 192,
    "CB4StopJunctionStruct": 88,
    "CB4TrafficLightPositionStruct": 24,
    "CB4TrafficValvePositionStruct": 16,
    "CB4TrafficSplitterPositionStruct": 8,
    "CB4TriggerStruct": 88,
    "CB4StationaryTrafficStruct": 80,
    "CB4TrafficVehicleWeightStruct": 24,
    "CB4CrashTrafficDestructorStruct": 4,
    "CB4TrafficHullStruct": 24,
    "CB4TrafficLightCoronaStruct": 32,
    "CB4TrafficLanesStruct": 12,
    "CB4TrafficLaneStruct": 20,
    "CB4AILanesDataStruct": 184,
    "CB4AILaneStruct": 16,
    "CB4SliceStruct": 8,
    "CB4SliceEnvironmentStruct": 24,
    "CB4AICornerStruct": 12,
    "CB4AICrossoverSliceStruct": 8,
    "CB4AICheckpoint": 16,
    "CB4AIDriverStruct": 152,
    "CB4AIRungStruct": 4,
    "CB4AISegmentDimensionStruct": 8,
    "CB4AISegmentStruct": 10,
    "CB4SegmentNodeStruct": 4,
    "CB4TrafficSegmentStruct": 18,
    #: The detour chain. All four are declared by both debug witnesses.
    "CB4DetourListStruct": 8,
    "CB4DetourDataStruct": 8,
    "CB4RouteDataStruct": 12,
    "CB4AILaneSectionStruct": 6,
    "CBoTrackDataStruct": 7904,
    "CBoStartPositionStruct": 80,
    "CBoPlanarTriggerStruct": 32,
    "CBoSigShortcutStruct": 160,
    "CBoBloomTriggerStruct": 48,
    "CBoZoneStruct": 144,
    #: Solved rather than declared — see `TRACK_FIXED_GEN2`.
    "(Generation 2 track record)": 1024,
    #: Solved rather than declared — see `RECORDS["(Generation 2 trigger record)"]`.
    "(Generation 2 trigger record)": 88,
    "(Revenge demo track record)": 1180,
}

# ---------------------------------------------------------------------------
# Field kinds
# ---------------------------------------------------------------------------
#: `(struct code, byte width)` for the scalars Criterion's records use. `id`
#: and the geometric types are handled separately because they are composite.
SCALARS = {"i32": ("i", 4), "u32": ("I", 4), "i16": ("h", 2), "u16": ("H", 2),
           "i8": ("b", 1), "u8": ("B", 1), "f32": ("f", 4)}

#: Composite kinds, with the byte width the debug database declares.
COMPOSITES = {"id": 8, "v3d": 16, "sphere": 16, "matrix": 64, "obox": 64}


def _decode(blob, endian, off, kind, count=1):
    """One field. Returns a scalar, a tuple, or a decoded GtID string."""
    if kind in SCALARS:
        code, width = SCALARS[kind]
        if off + width * count > len(blob):
            return None
        v = struct.unpack_from("%s%d%s" % (endian, count, code), blob, off)
        return v[0] if count == 1 else v
    if kind == "id":
        raw = blob[off:off + 8]
        if len(raw) != 8 or not any(raw):
            return ""
        try:
            return gtid_mod.decode_bytes(
                raw, endian="big" if endian == ">" else "little") or ""
        except Exception:                                    # noqa: BLE001
            return ""
    if kind in ("v3d", "sphere"):
        if off + 16 > len(blob):
            return None
        return struct.unpack_from(endian + "4f", blob, off)
    if kind in ("matrix", "obox"):
        if off + 64 > len(blob):
            return None
        return struct.unpack_from(endian + "16f", blob, off)
    if kind == "bytes":
        return tuple(blob[off:off + count])
    raise ValueError("unknown field kind %r" % kind)


#: Every record this module decodes, as `(offset, name, kind, count)` exactly
#: as `gen3_mdebug.sqlite` declares it. Transcribed, never inferred: the
#: reproduction line for any row here is
#: `python -m srcsdk.tools.gen3query type <name>`.
RECORDS = {
    # -- TrackData ------------------------------------------------------
    "CB4StartPositionStruct": (
        (0, "mMatrix", "matrix", 1),
        (64, "mnStreamUnitIndex", "i32", 1),
        (68, "mnAILaneIndex", "i32", 1),
        (72, "mnAILaneSegmentIndex", "i32", 1)),
    "CB4PlanarTriggerStruct": (
        (0, "mSphere", "sphere", 1),
        (16, "mPlaneNormal", "v3d", 1)),
    "CB4CrashModeWindStruct": (
        (0, "mnDirection", "i32", 1),
        (4, "mnSpeed", "i32", 1)),
    "CB4SignatureTakedownStruct": (
        (0, "mSigTDBox", "obox", 1),
        (64, "meType", "i32", 1)),
    "CB4CrashModePickupStruct": (
        (0, "mPosition", "v3d", 1),
        (16, "meType", "u8", 1),
        (17, "mu8Flags", "u8", 1)),
    "CB4CrashModeRampStruct": (
        (0, "mMatrix", "matrix", 1),
        (64, "meType", "i32", 1)),
    # -- TrafficData ----------------------------------------------------
    "CB4StopJunctionStruct": (
        (0, "manLaneIndices", "i32", 6),
        (24, "manControlSectionStartNodes", "i32", 4),
        (40, "manControlSectionStopNodes", "i32", 4),
        (56, "manExclusionZoneEndNodes", "i32", 6),
        (80, "mnNumControlZones", "i32", 1),
        (84, "mnNumExclusionZoneLanes", "i32", 1)),
    "CB4TrafficLightPositionStruct": (
        (0, "mpnStartSegments", "i32", 1),
        (4, "mpnStopSegments", "i32", 1),
        (8, "mpnEndSegments", "i32", 1),
        (12, "mpnLanesIndices", "i32", 1),
        (16, "mau8CoronaIndices", "bytes", 4),
        (20, "mu8NumCoronas", "u8", 1),
        (21, "mu8NumLanes", "u8", 1)),
    "CB4TrafficValvePositionStruct": (
        (0, "mpnLanes", "i32", 1),
        (4, "mpnSegments", "i32", 1),
        (8, "mnNumLanes", "i32", 1),
        (12, "mx8IsAGenerator", "u8", 1),
        (13, "mx8Specials", "u8", 1)),
    "CB4TrafficSplitterPositionStruct": (
        (0, "mnLaneIndex", "i32", 1),
        (4, "mnSegmentIndex", "i32", 1)),
    "CB4TriggerStruct": (
        # The fourteen sub-array offsets (T283). The exporter writes the arrays
        # in this file order, each 16-byte aligned: mpKillFillers
        # (CB4TrafficFillerStruct, 6 B), mpValveLaneFlows (28 B), the two flow
        # index arrays, mpValveLaneSpeeds (4 B), the two speed index arrays,
        # mpValveLaneFormations (20 B, then the RwReal blocks they point at),
        # the two formation index arrays, mpSplitterFlows (72 B), the splitter
        # indices, mpTrafficLightTimings (16 B), the light indices.
        (0, "mpKillFillers", "i32", 1),
        (4, "mpValveLaneSpeeds", "i32", 1),
        (8, "mpu8ValveSpeedChangeIndices", "i32", 1),
        (12, "mpu8ValveLaneSpeedChangeIndices", "i32", 1),
        (16, "mpValveLaneFlows", "i32", 1),
        (20, "mpu8ValveFlowChangeIndices", "i32", 1),
        (24, "mpu8ValveLaneFlowChangeIndices", "i32", 1),
        (28, "mpValveLaneFormations", "i32", 1),
        (32, "mpu8ValveFormationsChangeIndices", "i32", 1),
        (36, "mpu8ValveLaneFormationChangeIndices", "i32", 1),
        (40, "mpSplitterFlows", "i32", 1),
        (44, "mpu8SplitterFlowChangeIndices", "i32", 1),
        (48, "mpTrafficLightTimings", "i32", 1),
        (52, "mpu8TrafficLightIndices", "i32", 1),
        (56, "mpCrashJunctionSequences", "i32", 1),
        (60, "mnNumCrashJunctionSequences", "i32", 1),
        (64, "mnNumValveSpeedChanges", "i32", 1),
        (68, "mnNumValveFlowChanges", "i32", 1),
        (72, "mnNumValveFormationChanges", "i32", 1),
        (76, "mrTriggerTime", "f32", 1),
        (80, "mu16TriggerSlice", "u16", 1),
        (82, "mu8TriggerLap", "u8", 1),
        (83, "mu8DetourIndex", "u8", 1),
        (84, "mu8IsDetourTrigger", "u8", 1),
        (85, "mu8KillFillerCounts", "u8", 1),
        (86, "mu8NumSplitterFlowChanges", "u8", 1),
        (87, "mu8NumTrafficLightTimingChanges", "u8", 1)),
    #: Record version 8's trigger: `CB4TriggerStruct` without `mu8DetourIndex`
    #: and `mu8IsDetourTrigger` — Revenge introduced detours — so the three
    #: bytes after `mu8TriggerLap` move up by two. **Solved, not declared**
    #: (T251: no Generation 2 debug witness), by the trigger's own sub-array
    #: chaining, which only the right counts close: with the counts read here,
    #: `align16(mpKillFillers + 6 * mu8KillFillerCounts) == mpValveLaneFlows`,
    #: `align16(mpSplitterFlows + 72 * n) == mpu8SplitterFlowChangeIndices`,
    #: `align16(that + n) == mpTrafficLightTimings` and
    #: `align16(mpTrafficLightTimings + 16 * m) == mpu8TrafficLightIndices` hold on
    #: **12,370 of 12,370** version-8 triggers (Burnout 3 PS2 and Xbox, Legends
    #: PSP, Dominator PSP); read at the declared +85/+86/+87 they hold on 1,467,
    #: exactly the triggers whose counts are all zero. Version 16 holds the
    #: declared offsets on 16,235 of 16,235. Read with the declared record, a
    #: Burnout 3 trigger reported its splitter count as `mu8IsDetourTrigger`
    #: (external-recompilation harvest 2026-10-12, lane imd-traffic,
    #: receipts/traffic_census.json; the ctyl-consult lane had flagged the
    #: shift). `mu16TriggerSlice` and `mu8TriggerLap` keep their offsets: no
    #: link tests them.
    "(Generation 2 trigger record)": (
        (0, "mpKillFillers", "i32", 1),
        (4, "mpValveLaneSpeeds", "i32", 1),
        (8, "mpu8ValveSpeedChangeIndices", "i32", 1),
        (12, "mpu8ValveLaneSpeedChangeIndices", "i32", 1),
        (16, "mpValveLaneFlows", "i32", 1),
        (20, "mpu8ValveFlowChangeIndices", "i32", 1),
        (24, "mpu8ValveLaneFlowChangeIndices", "i32", 1),
        (28, "mpValveLaneFormations", "i32", 1),
        (32, "mpu8ValveFormationsChangeIndices", "i32", 1),
        (36, "mpu8ValveLaneFormationChangeIndices", "i32", 1),
        (40, "mpSplitterFlows", "i32", 1),
        (44, "mpu8SplitterFlowChangeIndices", "i32", 1),
        (48, "mpTrafficLightTimings", "i32", 1),
        (52, "mpu8TrafficLightIndices", "i32", 1),
        (56, "mpCrashJunctionSequences", "i32", 1),
        (60, "mnNumCrashJunctionSequences", "i32", 1),
        (64, "mnNumValveSpeedChanges", "i32", 1),
        (68, "mnNumValveFlowChanges", "i32", 1),
        (72, "mnNumValveFormationChanges", "i32", 1),
        (76, "mrTriggerTime", "f32", 1),
        (80, "mu16TriggerSlice", "u16", 1),
        (82, "mu8TriggerLap", "u8", 1),
        (83, "mu8KillFillerCounts", "u8", 1),
        (84, "mu8NumSplitterFlowChanges", "u8", 1),
        (85, "mu8NumTrafficLightTimingChanges", "u8", 1)),
    "CB4StationaryTrafficStruct": (
        (0, "mMatrix", "matrix", 1),
        (64, "meClass", "i32", 1),
        (68, "mbIsTargetVehicle", "i32", 1)),
    "CB4TrafficVehicleWeightStruct": (
        (0, "mVehicleID", "id", 1),
        (8, "mau8ColourWeights", "bytes", 8),
        (16, "mnWeighting", "i32", 1)),
    "CB4CrashTrafficDestructorStruct": (
        (0, "mu16SegmentIndex", "u16", 1),
        (2, "mu8LaneIndex", "u8", 1)),
    "CB4TrafficHullStruct": (
        (0, "mpTrafficFillers", "i32", 1),
        (4, "mnStartSlice", "i32", 1),
        (8, "mnEndSlice", "i32", 1),
        (12, "mpu16ExtraSegments", "i32", 1),
        (16, "mpu8ValveIndices", "i32", 1),
        (20, "mu8NumTrafficFillers", "u8", 1),
        (21, "mu8NumValveIndices", "u8", 1)),
    "CB4TrafficLightCoronaStruct": (
        (0, "mPos", "v3d", 1),
        (16, "mAt", "v3d", 1)),
    # -- TrafficLanesData -----------------------------------------------
    "CB4TrafficLaneStruct": (
        (0, "mpSegmentNodeData", "i32", 1),
        (4, "mpSegmentDimensions", "i32", 1),
        (8, "mpTrafficSegmentData", "i32", 1),
        (12, "mpNodes", "i32", 1),
        (16, "mnNumSegments", "i32", 1)),
    # -- AILanesData ----------------------------------------------------
    "CB4AILaneStruct": (
        (0, "mpRungsArray", "i32", 1),
        (4, "mpSegmentDimensionsArray", "i32", 1),
        (8, "mpSegmentsArray", "i32", 1),
        (12, "mu16SegmentCount", "u16", 1),
        (14, "mu8Looped", "u8", 1)),
    "CB4SliceStruct": (
        (0, "mrCumulativeLength", "f32", 1),
        (4, "mu8Indicator", "u8", 1),
        (5, "mu8WeatherIntensity", "u8", 1)),
    "CB4SliceEnvironmentStruct": (
        (0, "mnSliceIndex", "i32", 1),
        (4, "mau8SkyBloomColourRGB", "bytes", 3),
        (7, "mu8SkyColourIntensity", "u8", 1),
        (8, "mau8SpecularColourRGB", "bytes", 3),
        (11, "mu8SpecularIntensity", "u8", 1),
        (12, "mau8CloudColourRGB", "bytes", 3),
        (15, "mu8WorldBrightnessIntensity", "u8", 1),
        (16, "mu8BloomThreshold", "u8", 1),
        (17, "mu8WorldBloomIntensity", "u8", 1),
        (18, "mu8EnvironmentMapIntensity", "u8", 1),
        (19, "mu8CloudIntensity", "u8", 1),
        (20, "mx8Flags", "u8", 1)),
    "CB4AICornerStruct": (
        (0, "mu16StartIndex", "u16", 1),
        (2, "mu16ApexIndex", "u16", 1),
        (4, "mu16EndIndex", "u16", 1),
        (6, "mu16Radius", "u16", 1),
        (8, "mu8LaneIndex", "u8", 1),
        (9, "mn8DriftValue", "i8", 1),
        (10, "mx8CornerDirection", "i8", 1)),
    "CB4AICrossoverSliceStruct": (
        (0, "mpaCrossoverArray", "i32", 1),
        (4, "mu16SliceIndex", "u16", 1),
        (6, "mu16NumCrossovers", "u16", 1)),
    "CB4AICheckpoint": (
        (0, "mrDistance", "f32", 1),
        (4, "mrMinTime", "f32", 1),
        (8, "mrMaxTime", "f32", 1),
        (12, "mu16Slice", "u16", 1)),
    # -- one lane's own geometry ----------------------------------------
    "CB4AIRungStruct": (
        (0, "mau16Nodes", "u16", 2),),
    "CB4AISegmentDimensionStruct": (
        (0, "mrCumulativeLength", "f32", 1),
        (4, "mrWidth", "f32", 1)),
    "CB4AISegmentStruct": (
        (0, "mn16SliceIndex", "i16", 1),
        (2, "mu8CornerIndex", "u8", 1),
        (3, "mx8TypeFlags", "u8", 1),
        (4, "mau8ChangeLaneIndices", "bytes", 2),
        (6, "mau16ChangeLaneSegments", "u16", 2)),
    "CB4SegmentNodeStruct": (
        (0, "mau16Nodes", "u16", 2),),
    "CB4TrafficSegmentStruct": (
        (0, "mau16NeighbourLaneSegments", "u16", 6),
        (12, "mau8NeighbourLaneIndices", "bytes", 6)),
    # -- Dominator's additions ------------------------------------------
    "CBoStartPositionStruct": (
        (0, "mMatrix", "matrix", 1),
        (64, "mnStreamUnitIndex", "i32", 1),
        (68, "mnAILaneIndex", "i32", 1),
        (72, "mnAILaneSegmentIndex", "i32", 1)),
    "CBoPlanarTriggerStruct": (
        (0, "mSphere", "sphere", 1),
        (16, "mPlaneNormal", "v3d", 1)),
    "CBoSigShortcutStruct": (
        (0, "mStartOfWall", "v3d", 1),
        (16, "mEndOfWall", "v3d", 1),
        (32, "mCameraPos1", "v3d", 1),
        (48, "mCameraPos2", "v3d", 1),
        (64, "mCameraPos3", "v3d", 1),
        (80, "mStartOfWallReverse", "v3d", 1),
        (96, "mEndOfWallReverse", "v3d", 1),
        (112, "mCameraPos1Reverse", "v3d", 1),
        (128, "mCameraPos2Reverse", "v3d", 1),
        (144, "mCameraPos3Reverse", "v3d", 1)),
    "CBoBloomTriggerStruct": (
        (0, "mSphere", "sphere", 1),
        (16, "mPlaneNormal", "v3d", 1),
        (32, "mnIntensity", "i32", 1),
        (36, "mnBloomIntensity", "i32", 1),
        (40, "mnBloomThreshold", "i32", 1)),
    "CBoZoneStruct": (
        (128, "meZoneType", "i32", 1),
        (132, "mnZoneTargetScore", "i32", 1),
        (136, "mu16ZoneLapNumber", "u16", 1),
        (138, "mu16ZoneIndex", "u16", 1)),
}

#: Enumerators the records above hold, as Criterion declares them. Used only
#: to name a value that has been read — never to decide whether to read it.
ENUMS = {
    "ECrashModeRampType": (
        "eCrashModeRampSmall", "eCrashModeRampLarge", "eCrashModeRampScrewLeft",
        "eCrashModeRampScrewRight"),
    "ECrashModePickupType": (
        "eCrashModePickupBoost", "eCrashModePickupScoreSmall",
        "eCrashModePickupScoreMedium", "eCrashModePickupScoreLarge",
        "eCrashModePickupNegativeMultiplier",
        "eCrashModePickupMultiplierSmall", "eCrashModePickupMultiplierLarge",
        "eCrashModePickupCrashbreaker", "eCrashModePickupScoreStealer",
        "eCrashModePickupBoostSegment"),
    "EB4SignatureTakedownType": (
        "eSignatureTakedownType0", "eSignatureTakedownType1",
        "eSignatureTakedownType2"),
    "ETrafficVehicleCategories": (
        "eVehicleCategoryNull", "eVehicleCategoryCar", "eVehicleCategoryVan",
        "eVehicleCategoryLorry", "eVehicleCategoryArticulatedCab",
        "eVehicleCategoryBus", "eVehicleCategorySpecialHelicopter",
        "eVehicleCategorySpecialLTrain", "eVehicleCategorySpecialTram",
        "eVehicleCategorySpecialMonoRail", "eVehicleCategorySpecialPlane",
        "eVehicleCategoryArticulatedTrailer"),
    "EBoZoneType": (
        "eZoneType_Drift", "eZoneType_NearMiss", "eZoneType_Oncoming",
        "eZoneType_Air", "eZoneType_MaxSpeed", "eZoneType_AvSpeed",
        "eZoneType_BoostChain", "eZoneType_Reckless", "eZoneType_Damage"),
}

#: `(record, field) -> enum`. A record field that names an enumerator.
ENUM_FIELDS = {
    ("CB4CrashModeRampStruct", "meType"): "ECrashModeRampType",
    ("CB4CrashModePickupStruct", "meType"): "ECrashModePickupType",
    ("CB4SignatureTakedownStruct", "meType"): "EB4SignatureTakedownType",
    ("CB4StationaryTrafficStruct", "meClass"): "ETrafficVehicleCategories",
    ("CBoZoneStruct", "meZoneType"): "EBoZoneType",
}


#: Which field of a record carries a position, and how to get one out of it.
#: `CGtMatrix3x4` is `mRight/mUp/mAt/mPos` and its translation is **mPos at
#: +48**, which the debug database states rather than this project assuming
#: the last row; `CGtOrthogonalBox` is one `CGtMatrix3x4`, so the same rule
#: applies to it. A `CGtSphere` is `(x, y, z, radius)`.
#:
#: A record absent from this table has no position, which is a fact about the
#: record — a traffic valve is a lane and a segment index, not a place.
POSITIONS = {
    "CB4StartPositionStruct": ("mMatrix", "matrix"),
    "CBoStartPositionStruct": ("mMatrix", "matrix"),
    "CB4CrashModeRampStruct": ("mMatrix", "matrix"),
    "CB4StationaryTrafficStruct": ("mMatrix", "matrix"),
    "CB4SignatureTakedownStruct": ("mSigTDBox", "matrix"),
    "CB4PlanarTriggerStruct": ("mSphere", "point"),
    "CB4CrashModePickupStruct": ("mPosition", "point"),
    "CB4TrafficLightCoronaStruct": ("mPos", "point"),
    "CBoPlanarTriggerStruct": ("mSphere", "point"),
    "CBoBloomTriggerStruct": ("mSphere", "point"),
    "CBoSigShortcutStruct": ("mStartOfWall", "point"),
}


def position(record, row):
    """`(x, y, z)` for a decoded record, or None when it names no place."""
    field = POSITIONS.get(record)
    if field is None or row is None:
        return None
    value = row.get(field[0])
    if not value:
        return None
    if field[1] == "matrix":
        return tuple(value[12:15])          # CGtMatrix3x4.mPos, at +48
    return tuple(value[:3])


def enum_name(record, field, value):
    """Criterion's enumerator for a value, or "" when none is declared."""
    names = ENUMS.get(ENUM_FIELDS.get((record, field), ""), ())
    if isinstance(value, int) and 0 <= value < len(names):
        return names[value]
    return ""


def read_record(blob, endian, offset, type_name):
    """One record as an ordered mapping, or None if it does not fit."""
    fields = RECORDS.get(type_name)
    if fields is None or offset < 0 or offset + SIZEOF[type_name] > len(blob):
        return None
    out = collections.OrderedDict()
    for off, name, kind, count in fields:
        out[name] = _decode(blob, endian, offset + off, kind, count)
    return out


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------
#: A gameplay layer: one array of one record type, at a known place, with a
#: known length, owned by a named member of a named struct.
Layer = collections.namedtuple(
    "Layer", "name record offset count stride owner grade note")

#: One block of one lane's own geometry. A lane record is itself a root with
#: three offsets and a count, fixed up by the same arithmetic as the section
#: root above it — `CB4AILaneStruct::Fixup` and `CB4TrafficLaneStruct::Fixup`
#: are two of the leaf routines `CB4AILanesDataStruct::Fixup` calls.
#:
#: **A block states an extent, not a record count**, and that is a measured
#: refusal rather than laziness. `mu16SegmentCount` is *not* the length of all
#: three arrays: on a Revenge lane of 402 segments the dimensions occupy
#: exactly 402 x 8 bytes, the rungs occupy 404 x 4, and the segments have 4,016
#: bytes for what 402 x 10 would need 4,020 of. Reading `count x sizeof` for
#: each therefore overlaps the next array by a few bytes — 76,298 times across
#: the corpus, which is what the span ledger's overlap check is for. So the
#: extent is bounded by the next array start, the declared count travels
#: beside it, and **what `mu16SegmentCount` counts for each array is T278**.
Block = collections.namedtuple(
    "Block", "lane record offset size owner declared")

#: One section, once read. `layers` is the semantic list; `blocks` is the
#: per-lane geometry beneath it, which is most of a section's bytes and far too
#: many rows to be layers of its own — Dominator's `01_V1` has 121 lanes and
#: would contribute 363.
SectionRead = collections.namedtuple(
    "SectionRead", "name root offset size fields layers blocks note")

#: What `CB4GameData::Prepare` does with each section, in call order. The
#: right-hand side is the symbol, not a description: these are the readers.
LOADERS = (
    ("TrackData", "CB4TrackDataStruct::Fixup(RwUInt32)"),
    ("TrafficData", "CB4TrafficDataStruct::Fixup(RwUInt32)"),
    ("TrafficLanesData", "CB4TrafficLanesStruct::Fixup(RwUInt32)"),
    ("AILanesData", "CB4AILanesDataStruct::Fixup()"),
    ("CameraData", "CB4CameraMovieManager::Prepare(CGTFile*)"),
    ("SingleRaceData", "CB4GameData::mpSingleDataStruct"),
    ("DetourData", "CB4DetourDataStruct::Fixup"),
)

#: Ordinal → name for a file with this many sections. **The head is what a
#: short file drops, not the tail** — measured, and it corrects the reading
#: `gamedata.SECTIONS` gives by position. In the 23 four-section files the
#: AI-lane root sits at ordinal 3 and in the 1,022 longer ones at ordinal 4,
#: while the tail sections are present at the higher ordinals throughout; and
#: the Burnout 3 demo's four sections are byte-identical to sections 1..4 of
#: the retail file of the same track.
SECTION_ORDER = {
    4: ("TrackData", "TrafficData", "TrafficLanesData", "AILanesData"),
}

#: A count no section can exceed. Its only job is to reject a root record that
#: is not one, not to say what a Burnout track looks like.
MAX_COUNT = 1 << 20


class GameplayError(Exception):
    """This slice does not hold the section root it is supposed to."""

    def __init__(self, message, offset=None):
        Exception.__init__(self, message)
        self.message = message
        self.offset = offset


def section_names(count):
    """The section names for a file that declares `count` of them."""
    named = SECTION_ORDER.get(count)
    if named is not None:
        return named
    from . import gamedata as gamedata_mod
    names = gamedata_mod.SECTIONS[:count]
    return tuple(names) + tuple("Section%d" % i
                               for i in range(len(names), count))


def _layer(name, record, base, off, count, owner, grade=provenance.OBS,
           note=""):
    return Layer(name, record, base + off, count, SIZEOF[record], owner,
                 grade, note)


# -- TrafficLanesData -------------------------------------------------------

def read_traffic_lanes(blob, endian, base, size):
    """`CB4TrafficLanesStruct` and the lane array it points at.

    Three words: `mpLanes`, `mpNodes`, `mnNumLanes`. The lane records are
    `CB4TrafficLaneStruct`, 20 bytes, and `CB4TrafficLanesStruct::Fixup` walks
    exactly `mnNumLanes` of them at stride 20 — `addiu s1, s1, 20` in the
    loop — writing the shared node base into each lane's `mpNodes` as it goes.
    """
    if base + SIZEOF["CB4TrafficLanesStruct"] > len(blob):
        raise GameplayError("the traffic-lane slice is shorter than "
                            "CB4TrafficLanesStruct", base)
    lanes_at, nodes_at, count = struct.unpack_from(endian + "3i", blob, base)
    if not 0 < count <= MAX_COUNT:
        raise GameplayError("mnNumLanes is %d" % count, base + 8)
    stride = SIZEOF["CB4TrafficLaneStruct"]
    if not (0 < lanes_at and lanes_at + count * stride <= size):
        raise GameplayError(
            "mpLanes + %d x %d does not fit the %d-byte slice"
            % (count, stride, size), base)
    fields = collections.OrderedDict(
        (("mpLanes", lanes_at), ("mpNodes", nodes_at), ("mnNumLanes", count)))
    layers = [_layer("traffic lanes", "CB4TrafficLaneStruct", base, lanes_at,
                     count, "CB4TrafficLanesStruct.mpLanes")]
    blocks = _lane_blocks(blob, endian, base, size, lanes_at, count,
                          "CB4TrafficLaneStruct", (lanes_at, nodes_at),
                          [(x.offset, x.offset + x.count * x.stride)
                           for x in layers])
    # `mpNodes` addresses a shared node pool whose length nothing declares:
    # every lane is given the same base and indexes into it. Its extent is
    # therefore a property of the lanes, not of the pool, and is left unread.
    return SectionRead("TrafficLanesData", "CB4TrafficLanesStruct", base, size,
                       fields, layers, blocks,
                       "mpNodes is a shared pool; its length is not declared")


#: A lane record's own arrays: `(member offset, record, member name)`, walked
#: `mnNumSegments` times each. The strides are the debug database's `sizeof`
#: and the file's arithmetic agrees exactly — on a Revenge lane of 402
#: segments the rungs end at `144 + 402*4 = 1752`, the dimensions begin at
#: 1760 (the next 16-byte boundary) and end at `1760 + 402*8 = 4976`, which is
#: precisely where the segments begin.
AI_LANE_ARRAYS = ((0, "CB4AIRungStruct", "mpRungsArray"),
                  (4, "CB4AISegmentDimensionStruct",
                   "mpSegmentDimensionsArray"),
                  (8, "CB4AISegmentStruct", "mpSegmentsArray"))
TRAFFIC_LANE_ARRAYS = ((0, "CB4SegmentNodeStruct", "mpSegmentNodeData"),
                       (4, "CB4AISegmentDimensionStruct",
                        "mpSegmentDimensions"),
                       (8, "CB4TrafficSegmentStruct", "mpTrafficSegmentData"))


#: `(arrays, count offset, count kind, record-relative)` per lane family.
#:
#: **The two families fix up against different bases, and the loader says so.**
#: `CB4AILaneStruct::Fixup` at 0x241c20 adds **`a0`** — the lane record's own
#: address — and takes no base argument at all; `CB4TrafficLaneStruct::Fixup`
#: at 0x241a20 adds **`a1`**, the base its parent passes down. Reading both as
#: slice-relative puts an AI lane's arrays `16 * index` bytes early, and that
#: is what made `mu16SegmentCount` look like the wrong length: corrected, the
#: dimensions chain into the segments on **2,569 of 2,569** lanes and the
#: segments chain into the next lane's rungs on **2,525 of 2,525**, exactly.
#: Same lesson as T245, in the same family: a record names where its payload
#: starts *relative to itself*.
LANE_FAMILIES = {
    "CB4AILaneStruct": (AI_LANE_ARRAYS, 12, "u16", True),
    "CB4TrafficLaneStruct": (TRAFFIC_LANE_ARRAYS, 16, "i32", False),
}


def _lane_blocks(blob, endian, base, size, lanes_at, lanes, lane_record,
                 section_starts=(), reserved=()):
    """Each lane's three arrays, at the base its own `Fixup` uses.

    `mu16SegmentCount` **is** the length — of the dimensions exactly, of the
    segments exactly, and of the rungs to within the 16-byte alignment step
    (an open lane needs one more node than it has segments, and the padding
    hides which). A block that would leave the slice is **dropped, not
    clamped**, and so is one landing inside a region the section root already
    accounts for: a lane's geometry cannot live inside the lane records
    themselves, and a pointer saying it does is one this reader has no
    business dereferencing.
    """
    arrays, count_at, count_kind, record_relative = LANE_FAMILIES[lane_record]
    stride = SIZEOF[lane_record]
    found = []
    for i in range(lanes):
        rec = base + lanes_at + i * stride
        if rec + stride > len(blob):
            break
        n = _decode(blob, endian, rec + count_at, count_kind)
        if not n or n < 0 or n > MAX_COUNT:
            continue
        origin = rec if record_relative else base
        for off, record, member in arrays:
            at, = struct.unpack_from(endian + "i", blob, rec + off)
            start = origin + at
            if not (base < start < base + size):
                continue
            if any(lo <= start < hi for lo, hi in reserved):
                continue
            found.append((start, i, record,
                          "%s[%d].%s" % (lane_record, i, member), n))
    edges = sorted(set(a for a, _i, _r, _o, _n in found)
                   | set(base + x for x in section_starts if 0 < x <= size)
                   | set([base + size]))
    out = []
    for start, lane, record, owner, n in sorted(found):
        # The count is the length; the next edge is the ceiling that catches a
        # file whose arithmetic does not close.
        j = bisect.bisect_right(edges, start)
        ceiling = edges[j] if j < len(edges) else base + size
        span = min(n * SIZEOF[record], ceiling - start)
        if span > 0:
            out.append(Block(lane, record, start, span, owner, n))
    return out


#: A node is a `CGtV3d`: 16 bytes, `w` zero on every one measured. **Solved,
#: not declared** — the exporter did not record the element type of
#: `mpNodesArray`, and the pool's own arithmetic settles it: on Revenge
#: `K1_V1` the pool runs from `mpNodesArray` to `mpLanesArray`, 50,960 bytes,
#: and the highest index any rung references is **3,184**. `50960 / 16 =
#: 3185.00` exactly and 3,185 is exactly `3184 + 1`; every other plausible
#: stride leaves slack or does not fit. The decoded positions land inside the
#: same world box as the start grid, and each lane's rung midpoints form a
#: smooth polyline.
NODE_BYTES = 16


def nodes(blob, endian, section):
    """The shared node pool as `[(x, y, z)]`, or `[]`.

    The pool's length is not declared anywhere — every lane indexes into it --
    so it is bounded by the next array the section root points at, which is
    what the engine's own allocation does.
    """
    # The two sections name the same thing differently:
    # `CB4AILanesDataStruct.mpNodesArray` and `CB4TrafficLanesStruct.mpNodes`.
    member = ("mpNodesArray" if "mpNodesArray" in section.fields
              else "mpNodes")
    at = section.fields.get(member)
    if not at:
        return []
    start = section.offset + at
    ends = [section.offset + v for k, v in section.fields.items()
            if k.startswith("mp") and k != member
            and section.offset + v > start]
    stop = min(ends) if ends else section.offset + section.size
    count = (stop - start) // NODE_BYTES
    if count <= 0 or start + count * NODE_BYTES > len(blob):
        return []
    raw = struct.unpack_from(endian + "%df" % (count * 4), blob, start)
    return [tuple(raw[i * 4:i * 4 + 3]) for i in range(count)]


#: One lane's center line, its width and what it belongs to.
Lane = collections.namedtuple(
    "Lane", "index kind segments looped points widths")


def lanes(blob, endian, section, pool=None):
    """Every lane of a section as a polyline through the node pool.

    **A lane's center line is the midpoint of two node positions**, which is
    the same construction Generation 1's `.bgd` uses — a rung is
    `mau16Nodes[2]`, the left and right edge of the road at that station, and
    the racing line runs between them. So this is *derived*, not authored, and
    `model.trackedit` classifies the Generation 1 equivalent `DERIVED` for
    exactly that reason: writing a center line back would invent nodes or
    overwrite them with an average of themselves.
    """
    if section is None:
        return []
    family = ("CB4AILaneStruct" if section.name == "AILanesData"
              else "CB4TrafficLaneStruct")
    arrays, count_at, count_kind, record_relative = LANE_FAMILIES[family]
    lanes_at = section.fields.get(
        "mpLanesArray" if family == "CB4AILaneStruct" else "mpLanes")
    total = section.fields.get(
        "mnLaneCount" if family == "CB4AILaneStruct" else "mnNumLanes") or 0
    if not lanes_at or not total:
        return []
    if pool is None:
        pool = nodes(blob, endian, section)
    stride = SIZEOF[family]
    rung_stride = SIZEOF[arrays[0][1]]
    dim_stride = SIZEOF["CB4AISegmentDimensionStruct"]
    out = []
    for i in range(total):
        rec = section.offset + lanes_at + i * stride
        if rec + stride > len(blob):
            break
        n = _decode(blob, endian, rec + count_at, count_kind)
        if not n or n <= 1:
            continue
        origin = rec if record_relative else section.offset
        rungs_at, = struct.unpack_from(endian + "i", blob, rec)
        dims_at, = struct.unpack_from(endian + "i", blob, rec + 4)
        looped = bool(_decode(blob, endian, rec + 14, "u8")) \
            if family == "CB4AILaneStruct" else False
        points, widths = [], []
        # A traffic lane has one more rung than it has segments, and the file
        # says so exactly: `mpSegmentDimensions - mpSegmentNodeData` is
        # `4 * (n + 1)` on 4,814 of 4,814 lanes (Burnout 3 and Revenge PS2
        # retail; the arrays are packed at 4, so no padding hides it), and
        # `mrCumulativeLength[n - 1]` is the polyline length up to rung `n` on
        # 4,780 of them (within 1%). Reading `n` rungs dropped each lane's last
        # segment. AI lanes keep `n`: their rung count is still T278's question.
        rung_count = n + 1 if family == "CB4TrafficLaneStruct" else n
        for k in range(rung_count):
            at = origin + rungs_at + k * rung_stride
            if at + rung_stride > len(blob):
                break
            a, b = struct.unpack_from(endian + "2H", blob, at)
            if a >= len(pool) or b >= len(pool):
                break
            pa, pb = pool[a], pool[b]
            points.append(tuple((pa[j] + pb[j]) / 2.0 for j in range(3)))
            d = origin + dims_at + k * dim_stride
            if k < n and d + dim_stride <= len(blob):
                widths.append(struct.unpack_from(endian + "2f", blob, d)[1])
        if len(points) > 1:
            out.append(Lane(i, "ai" if family == "CB4AILaneStruct"
                            else "traffic", n, looped, points, widths))
    return out


# -- AILanesData ------------------------------------------------------------

#: `CB4AILanesDataStruct` in the two shapes the corpus ships. The record
#: carries its **own** version word, independent of the file's: every Revenge
#: and Dominator file measured says 7 and every Burnout 3 and Legends file
#: says 3, across five file versions.
#:
#: Version 3 declares five scalars and four arrays; version 7 adds the two
#: features Revenge introduced — per-slice environment and lane crossovers --
#: as two more counts and two more arrays. Version 3's shape is **solved, not
#: quoted**: no Generation 2 debug witness exists (T251), and the arithmetic
#: that settles it is `mpSlices + mnSliceCount * 8 == mpCorners`, which holds
#: exactly on Burnout 3 PS2 and Legends PSP and to within one 16-byte
#: alignment step on Burnout 3 Xbox.
AI_LAYOUTS = {
    7: (("mnLaneCount", "mnSliceCount", "mnSliceEnvironmentCount",
         "mnCornerCount", "mnCheckpointCount", "mnCrossoverSliceCount"),
        (("mpLanesArray", "CB4AILaneStruct", "mnLaneCount"),
         ("mpSlicesArray", "CB4SliceStruct", "mnSliceCount"),
         ("mpSliceEnvironmentArray", "CB4SliceEnvironmentStruct",
          "mnSliceEnvironmentCount"),
         ("mpCornersArray", "CB4AICornerStruct", "mnCornerCount"),
         ("mpCrossoverSlicesArray", "CB4AICrossoverSliceStruct",
          "mnCrossoverSliceCount"),
         ("mpNodesArray", None, None)),
        52, provenance.OBS),
    #: ~~`cp_at` is **None**: version 3's checkpoint array is not located. The
    #: five scalars and four offsets end at +36 and the first lane array
    #: begins at +160, so 124 bytes hold what version 7 spends 128 on — the
    #: array is either shorter, elsewhere, or of a different record, and
    #: reading eight `CB4AICheckpoint` at +36 overlaps the lanes by four bytes
    #: on 83 files. Declining is the answer until a witness says which.~~
    #:
    #: **SUPERSEDED 2026-10-12 (external-recompilation harvest, lane
    #: imd-bgd): `cp_at` is 36.** Re-measured with this reader on every held
    #: version 3 root (728: Burnout 3 PS2/Xbox, Legends PSP, demos), the lowest
    #: array offset is **+176 on 728 of 728** (`mpNodesArray`), never +160, so
    #: eight 16-byte checkpoints at +36 end at +164 and overlap nothing. They
    #: are checkpoints by content, not by fit: on 727 of 727 roots whose count
    #: is 2..8 the `mrDistance` of the used entries sums to the lap length
    #: (last `CB4SliceStruct.mrCumulativeLength`) within 0.959..1.051, and
    #: their `mu16Slice` strictly increase. Version 7 gives the same sums
    #: (0.958..1.035, 845 roots). Witnesses that agree on +36: the Burnout
    #: wiki export in Community Data (`CB3AILanesDataStruct.maCheckpoints` at
    #: 0x24) and an independent porting project's notes ("8 zone slots").
    3: (("mnLaneCount", "mnSliceCount", "mnCornerCount", "mnCheckpointCount"),
        (("mpLanesArray", "CB4AILaneStruct", "mnLaneCount"),
         ("mpSlicesArray", "CB4SliceStruct", "mnSliceCount"),
         ("mpCornersArray", "CB4AICornerStruct", "mnCornerCount"),
         ("mpNodesArray", None, None)),
        36, provenance.SUP),
}

#: The two bytes after `maCheckpoints[8]`: `mn8ColourOccluded` (+0xB4) and
#: `mn8ColourVisible` (+0xB5) in version 7, declared by `gen3_mdebug.sqlite`;
#: +0xA4/+0xA5 in version 3 by the same arithmetic (`cp_at + 8 * 16`).
#: **Reader**: `CB4SkyDomeRenderer::Prepare` (prototype 2005-07-14 0x13992C;
#: retail SLUS_212.42 0x13CBBC, same instruction position) loads both through
#: `gWorld.mpAIData` and builds a 256-byte table
#: `t[i] = ((occ + ((i * (vis - occ)) >> 8)) & 0xFF) >> 1`, falling back to
#: `t[i] = i >> 1` when no AI data is loaded. Measured: 128/128 on every
#: version 7 root except Revenge AS/L2_V1 and AS/L2_V2 (0/0, all 19 builds);
#: 0/0 on 728 of 728 version 3 roots.
AI_COLOUR_BYTES = 8 * 16

#: Where each layout's `maCheckpoints[8]` begins, and how many it holds. The
#: array is fixed-length in the declaration and `mnCheckpointCount` says how
#: many are used.
AI_CHECKPOINT_SLOTS = 8


def read_ai_lanes(blob, endian, base, size):
    """`CB4AILanesDataStruct`: the racing line, its geometry and its lighting.

    `CB4AILanesDataStruct::Fixup` takes no base — it adds `this` to each of
    the six offsets — so everything here is relative to the root record.
    """
    if base + 36 > len(blob):
        raise GameplayError("the AI-lane slice is shorter than the root", base)
    version, = struct.unpack_from(endian + "I", blob, base)
    layout = AI_LAYOUTS.get(version)
    if layout is None:
        raise GameplayError(
            "mnLaneDataVersion is %d; this project has read 3 (Generation 2) "
            "and 7 (Generation 3) and has no witness for others" % version,
            base)
    counts, arrays, cp_at, grade = layout
    words = struct.unpack_from(endian + "%di" % (1 + len(counts) + len(arrays)),
                               blob, base)
    fields = collections.OrderedDict((("mnLaneDataVersion", version),))
    for i, name in enumerate(counts):
        fields[name] = words[1 + i]
    for i, (name, _rec, _cnt) in enumerate(arrays):
        fields[name] = words[1 + len(counts) + i]
    if not 0 < fields["mnLaneCount"] <= MAX_COUNT:
        raise GameplayError("mnLaneCount is %d" % fields["mnLaneCount"], base)
    for name, value in fields.items():
        if name.startswith("mn") and not 0 <= value <= MAX_COUNT:
            raise GameplayError("%s is %d" % (name, value), base)
        if name.startswith("mp") and not 0 < value <= size:
            raise GameplayError("%s is %d, outside a %d-byte slice"
                                % (name, value, size), base)
    if cp_at is not None and base + cp_at + AI_COLOUR_BYTES + 2 <= len(blob):
        occ, vis = struct.unpack_from("2B", blob, base + cp_at + AI_COLOUR_BYTES)
        fields["mn8ColourOccluded"] = occ
        fields["mn8ColourVisible"] = vis
    layers = []
    for name, record, count_name in arrays:
        off = fields[name]
        if record is None:
            # The node pool. Every lane indexes into it and nothing declares
            # its length, exactly as in the traffic lanes.
            continue
        n = fields[count_name]
        if n <= 0:
            continue
        if off + n * SIZEOF[record] > size:
            raise GameplayError(
                "%s holds %d x %s but runs past the %d-byte slice"
                % (name, n, record, size), base)
        layers.append(_layer(_AI_LABELS[name], record, base, off, n,
                             "CB4AILanesDataStruct." + name, grade))
    used = fields.get("mnCheckpointCount", 0)
    if cp_at is not None and 0 < used <= AI_CHECKPOINT_SLOTS:
        layers.append(_layer("AI checkpoints", "CB4AICheckpoint", base, cp_at,
                             used, "CB4AILanesDataStruct.maCheckpoints", grade,
                             "%d of %d declared slots used"
                             % (used, AI_CHECKPOINT_SLOTS)))
    blocks = _lane_blocks(
        blob, endian, base, size, fields["mpLanesArray"],
        fields["mnLaneCount"], "CB4AILaneStruct",
        [v for k, v in fields.items() if k.startswith("mp")]
        + [x.offset - base for x in layers],
        [(x.offset, x.offset + x.count * x.stride) for x in layers])
    note = ("mnLaneDataVersion %d" % version)
    if version == 3:
        note += (" -- layout solved from the file's arithmetic (no "
                 "Generation 2 debug witness); checkpoints at +36 by the "
                 "lap-length sum")
    return SectionRead("AILanesData", "CB4AILanesDataStruct", base, size,
                       fields, layers, blocks, note)


#: Human labels for the AI arrays. The engine's member name is carried
#: separately on every layer, so these never replace it.
_AI_LABELS = {
    "mpLanesArray": "AI lanes",
    "mpSlicesArray": "track slices",
    "mpSliceEnvironmentArray": "slice environment (lighting)",
    "mpCornersArray": "AI corners",
    "mpCrossoverSlicesArray": "lane crossovers",
    "mpNodesArray": "lane node pool",
}


# -- TrafficData ------------------------------------------------------------

#: `CB4TrafficDataStruct`'s arrays, in declared order: `(record, label,
#: member)`. Every one is a `(pointer, count)` pair except the six vehicle
#: weightings, which carry a third word — the weighting total — so the
#: offsets are computed from this list rather than written down twice.
#: The strides are corroborated by the loop increments in
#: `CB4TrafficDataStruct::Fixup`: traffic lights 24, valves 16, triggers 88,
#: hulls 24.
TRAFFIC_ARRAYS = (
    ("CB4StopJunctionStruct", "stop junctions", "mpStopJunctions", 2),
    ("CB4TrafficLightPositionStruct", "traffic lights", "mpTrafficLights", 2),
    ("CB4TrafficValvePositionStruct", "traffic valves", "mpTrafficValves", 2),
    ("CB4TrafficSplitterPositionStruct", "traffic splitters",
     "mpTrafficSplitters", 2),
    ("CB4TriggerStruct", "traffic triggers", "mpTriggers", 2),
    ("CB4StationaryTrafficStruct", "stationary vehicles",
     "mpStationaryVehicles", 2),
    ("CB4TrafficVehicleWeightStruct", "car weightings", "mpCarWeightings", 3),
    ("CB4TrafficVehicleWeightStruct", "van weightings", "mpVanWeightings", 3),
    ("CB4TrafficVehicleWeightStruct", "bus weightings", "mpBusWeightings", 3),
    ("CB4TrafficVehicleWeightStruct", "lorry weightings",
     "mpLorryWeightings", 3),
    ("CB4TrafficVehicleWeightStruct", "artic-cab weightings",
     "mpArticCabWeightings", 3),
    ("CB4TrafficVehicleWeightStruct", "artic-trailer weightings",
     "mpArticTrailerWeightings", 3),
    ("CB4CrashTrafficDestructorStruct", "crash-traffic destructors",
     "mpCrashTrafficDestructors", 2),
    ("CB4TrafficHullStruct", "traffic hulls", "mpTrafficHulls", 2),
    ("CB4TrafficLightCoronaStruct", "traffic-light coronas",
     "mpTrafficLightCoronas", 2),
)

#: The five special-vehicle GtIDs the record opens with.
TRAFFIC_IDS = ((0, "mHelicopterID"), (8, "mLTrainID"), (16, "mTramID"),
               (24, "mMonoRailID"), (32, "mPlaneID"))

#: Where the pairs begin — immediately after `mu32VersionNumber` at +40.
TRAFFIC_ARRAYS_AT = 44

#: The traffic record in the two shapes the corpus ships, by its own version
#: word at +40. **16 is quoted** from `gen3_mdebug.sqlite`. **8 is solved**:
#: it is 16 with `mpStationaryVehicles` absent, which the file's arithmetic
#: settles rather than a preference for the newer feature being the new one.
#: The six vehicle-weighting arrays are contiguous at 24 bytes each and their
#: pointers chain exactly — car → van → lorry → artic-cab → bus →
#: artic-trailer, in that non-monotone file order in **both** versions — and
#: `mpTrafficSplitters` chains into `mpTriggers` at 8 bytes a splitter. Shift
#: the assignment by one pair and both chains break. Measured on Burnout 3
#: PS2 and Dominator PSP independently.
TRAFFIC_LAYOUTS = {
    16: (TRAFFIC_ARRAYS, provenance.OBS, ""),
    # Version 8 also carries its own trigger record: see
    # `RECORDS["(Generation 2 trigger record)"]`.
    8: (tuple(("(Generation 2 trigger record)",) + a[1:]
              if a[0] == "CB4TriggerStruct" else a
              for a in TRAFFIC_ARRAYS
              if a[2] != "mpStationaryVehicles"), provenance.SUP,
        "record version 8: CB4TrafficDataStruct without mpStationaryVehicles, "
        "and CB4TriggerStruct without the two detour bytes -- both solved from "
        "the file's arithmetic, no Generation 2 debug witness exists"),
}

#: What the engine does with the traffic record, read in the Revenge
#: 2005-07-14 executable (`SLUS_212.42`, symbols from gen3_mdebug.sqlite;
#: external-recompilation harvest 2026-10-12, lane imd-traffic, receipts
#: dis_*.txt). Names only: nothing in this module consumes them yet.
#:
#: `mx8Flags` bits, as `CB4TrafficSystem::Prepare` copies them (0x2c615c..):
#: 0x1 -> `mbIsOnline`, 0x2 -> `mbIsRightSideDriving`, 0x4 -> `mbIsCrashMode`
#: (0x4 also resets every valve's crash data). In Revenge data, 0x4 is set on
#: exactly the sets carrying crash-traffic destructors (353 of 353, none
#: without), and 0x2 is clear on every non-crash Asia set and set on every
#: Europe / US set. Burnout 3 data sets 0x2 on most Asia sets, so the bit does
#: not track the driving side there (no Generation 2 code witness reads it).
TRAFFIC_FLAG_BITS = ((0x1, "mbIsOnline"), (0x2, "mbIsRightSideDriving"),
                     (0x4, "mbIsCrashMode"))

#: `mu8UsedSpecialVehicles` bit -> the special-vehicle GtID it enables, the
#: order `CB4TrafficValve::GetSpecialGtID` / `GetSpecialCategory` test them
#: (categories 6..10). In the corpus the bitmask is exactly the set of non-empty
#: GtID slots and `mu8NumSpecialVehicles` its popcount on 2,763 of 2,763 sets.
SPECIAL_VEHICLE_BITS = ((0x01, "mHelicopterID"), (0x02, "mLTrainID"),
                        (0x04, "mTramID"), (0x08, "mMonoRailID"),
                        (0x10, "mPlaneID"))

#: `CB4TrafficValveLaneFlowStruct.marFlowValues[7]` is indexed by
#: `ETrafficVehicleCategories`: `CB4TrafficValve::GetRandomVehicleCategory`
#: walks slots 0..5 and returns the slot index as the category, and
#: `UpdateGeneration` uses slot 6 alone when the valve's `mx8IsAGenerator` has
#: bit 0x2 (a special-vehicle generator, category from `GetSpecialCategory`).
#: `CalcNextGenerationTime` schedules the next vehicle of a slot at
#: `now + (60 / flow) * (1 + 0.3 u)`, u uniform in [-1, 1): a flow is vehicles
#: per 60 units of the traffic clock. Corpus: slot 0 is zero on every entry,
#: and slot 6 is non-zero only on generator-0x2 valves.
FLOW_SLOT_CATEGORIES = ("eVehicleCategoryNull", "eVehicleCategoryCar",
                        "eVehicleCategoryVan", "eVehicleCategoryLorry",
                        "eVehicleCategoryArticulatedCab", "eVehicleCategoryBus",
                        "(special: GetSpecialCategory)")

#: `CB4TrafficSystem::GetRandomVehicleID` (0x2c83f0): category -> the weighting
#: list it draws from, by its jump table at 0x4ae020. Not the declared member
#: order: Lorry and ArticulatedCab come before Bus, which is the order the
#: exporter writes the six arrays in the file. Special categories 6..10 have
#: no list; their GtID comes from the record's head.
CATEGORY_WEIGHTINGS = (
    ("eVehicleCategoryCar", "mpCarWeightings"),
    ("eVehicleCategoryVan", "mpVanWeightings"),
    ("eVehicleCategoryLorry", "mpLorryWeightings"),
    ("eVehicleCategoryArticulatedCab", "mpArticCabWeightings"),
    ("eVehicleCategoryBus", "mpBusWeightings"),
    ("eVehicleCategoryArticulatedTrailer", "mpArticTrailerWeightings"),
)


def _traffic_offsets(arrays):
    """`[(pointer offset, count offset, record, label, member)]`."""
    out, at = [], TRAFFIC_ARRAYS_AT
    for record, label, member, words in arrays:
        out.append((at, at + 4, record, label, member))
        at += words * 4
    return out


def read_traffic(blob, endian, base, size):
    """`CB4TrafficDataStruct`: the traffic network and what drives on it."""
    if base + 48 > len(blob):
        raise GameplayError("the traffic slice is shorter than the root", base)
    version, = struct.unpack_from(endian + "I", blob, base + 40)
    layout = TRAFFIC_LAYOUTS.get(version)
    if layout is None:
        raise GameplayError(
            "mu32VersionNumber is %d; this project reads 16 (declared) and "
            "8 (solved) and has no witness for others" % version, base + 40)
    arrays, grade, note = layout
    tail = _traffic_offsets(arrays)[-1][1] + 4
    if base + tail + 4 > len(blob):
        raise GameplayError("the traffic slice is shorter than its root", base)
    fields = collections.OrderedDict()
    for off, name in TRAFFIC_IDS:
        fields[name] = _decode(blob, endian, base + off, "id")
    fields["mu32VersionNumber"] = version
    layers = []
    for poff, coff, record, label, member in _traffic_offsets(arrays):
        at, = struct.unpack_from(endian + "i", blob, base + poff)
        n, = struct.unpack_from(endian + "i", blob, base + coff)
        fields[member] = at
        if not 0 <= n <= MAX_COUNT:
            raise GameplayError("the count beside %s is %d" % (member, n),
                                base + coff)
        if n == 0:
            # An empty array's pointer is never dereferenced, and measured it
            # is not always a sane offset. Reading it would invent a layer.
            continue
        if not (0 < at and at + n * SIZEOF[record] <= size):
            raise GameplayError(
                "%s holds %d x %s but runs past the %d-byte slice"
                % (member, n, record, size), base + poff)
        layers.append(_layer(label, record, base, at, n,
                             "CB4TrafficDataStruct." + member))
    # The flags and special-vehicle bytes follow the last (pointer, count)
    # pair, so they move with the layout: +188 in the declared version 16,
    # +180 in the solved version 8 (no mpStationaryVehicles). On version 8 the
    # +181 bitmask names exactly the non-empty GtID slots on 18 of 18 tracks
    # (external-recompilation harvest 2026-10-11, lane ctyl-consult).
    flags, specials_used, specials, _pad = struct.unpack_from(
        endian + "4B", blob, base + tail)
    fields["mx8Flags"] = flags
    fields["mu8UsedSpecialVehicles"] = specials_used
    fields["mu8NumSpecialVehicles"] = specials
    return SectionRead("TrafficData", "CB4TrafficDataStruct", base, size,
                       fields, layers, (), note)


# -- TrackData --------------------------------------------------------------

#: `CB4TrackDataStruct`'s fixed arrays, `(offset, slots, record, label)`. The
#: engine keeps the full array and uses `mnNum...` of it, so both numbers are
#: reported: a slot count is a capacity, not a reading.
TRACK_FIXED = (
    (0, 6, "CB4StartPositionStruct", "start positions", None,
     "maStartPositionStructs"),
    (480, 4, "CB4PlanarTriggerStruct", "start lines", 1160,
     "maStartLineStructs"),
    (608, 4, "CB4PlanarTriggerStruct", "finish lines", 1164,
     "maFinishLineStructs"),
    (736, 12, "CB4PlanarTriggerStruct", "split-time checkpoints", 1168,
     "maSplitTimeCheckpointStructs"),
    (1120, 2, "CB4CrashModeWindStruct", "crash-mode wind", None, "maWind"),
)

#: `CB4TrackDataStruct`'s three pointer/count pairs. `Fixup` adds the slice
#: base to exactly these three words and nothing else.
TRACK_ARRAYS = (
    (1136, 1172, "CB4SignatureTakedownStruct", "signature takedowns",
     "mpSignatureTakedowns"),
    (1140, 1176, "CB4CrashModePickupStruct", "crash-mode pickups",
     "mpCrashModePickups"),
    (1144, 1180, "CB4CrashModeRampStruct", "crash-mode ramps",
     "mpCrashModeRamps"),
)

#: The record's own version word, at +1148, which is **not** the file's: a
#: version-17 file carries track data version 8.
TRACK_RECORD_VERSIONS = (7, 8, 9)

#: Burnout Dominator replaced the record wholesale. `CBoTrackDataStruct` is
#: 7,904 bytes, holds **no pointer members at all** — every array is fixed --
#: and puts its version word at +7872 followed by six counts. It also adds the
#: three features Dominator introduced: near-miss triggers, signature
#: shortcuts and scored zones.
TRACK_FIXED_BO = (
    (0, 6, "CBoStartPositionStruct", "start positions", None,
     "maStartPositionStructs"),
    (480, 2, "CBoPlanarTriggerStruct", "start lines", 7876,
     "maStartLineStructs"),
    (544, 2, "CBoPlanarTriggerStruct", "finish lines", 7880,
     "maFinishLineStructs"),
    (608, 12, "CBoPlanarTriggerStruct", "split-time checkpoints", 7884,
     "maSplitTimeCheckpointStructs"),
    (992, 32, "CBoPlanarTriggerStruct", "near-miss triggers", 7888,
     "maNearMissTriggerStructs"),
    (2016, 3, "CBoSigShortcutStruct", "signature shortcuts", None,
     "maSigShortcutStructs"),
    (2496, 16, "CBoBloomTriggerStruct", "bloom triggers", 7892,
     "maBloomTriggerStructs"),
    (3264, 32, "CBoZoneStruct", "scored zones", 7896, "maZones"),
)
TRACK_COUNTS_BO = ("mnNumStartLines", "mnNumFinishLines",
                   "mnNumSplitTimeCheckpoints", "mnNumNearMissTriggers",
                   "mnNumBloomTriggers", "mnNumZones")
TRACK_RECORD_VERSIONS_BO = (10, 11, 12, 13)

#: Generation 2's track record, **solved**: 1,024 bytes, no wind array, two
#: pointer slots whose counts this project has not located, a version word of 5
#: and three counts. No `CB3` debug witness exists (T251), so the layout rests
#: on the file's own arithmetic and on a falsifiable prediction:
#:
#:     start lines      2 slots at +480
#:     finish lines     2 slots at +544
#:     split checkpoints 12 slots at +608   → 608 + 12*32 = 992, the pointers
#:
#: A `CB4PlanarTriggerStruct` slot is non-zero **exactly** when its array's
#: count uses it — measured on **581 of 581** version-5 records, zero
#: exceptions. A wrong slot count or a wrong boundary would leave a used slot
#: past the count or a hole before it, and neither occurs.
TRACK_FIXED_GEN2 = (
    (0, 6, "CB4StartPositionStruct", "start positions", None,
     "maStartPositionStructs"),
    (480, 2, "CB4PlanarTriggerStruct", "start lines", 1004,
     "maStartLineStructs"),
    (544, 2, "CB4PlanarTriggerStruct", "finish lines", 1008,
     "maFinishLineStructs"),
    (608, 12, "CB4PlanarTriggerStruct", "split-time checkpoints", 1012,
     "maSplitTimeCheckpointStructs"),
)
TRACK_RECORD_VERSIONS_GEN2 = (3, 4, 5)

#: The Revenge demo's record: `CB4TrackDataStruct` with **two** pointer slots
#: instead of three, so its version word and counts sit four bytes earlier and
#: everything before them is unchanged. Which of the three pointers is absent
#: is not stated anywhere and is not guessed at.
TRACK_FIXED_V16 = tuple(
    (off, slots, record, label,
     None if count_at is None else count_at - 4, member)
    for off, slots, record, label, count_at, member in TRACK_FIXED)
TRACK_RECORD_VERSIONS_V16 = (7,)

#: The Generation 2 record's two pointer/count pairs: Crash mode pickups and
#: ramps (2026-12-11, *observed*). Until then the two slots were "named by
#: position" and read as empty, because the pointer equals the record's own
#: `sizeof` on every slice; that is an array that starts right after the
#: record, and its count is elsewhere, at +1016 and +1020.
#:
#: * Burnout 3 retail `SLUS_210.50` reads `[track+0x3E0]` as 32-byte records
#:   bounded by `[track+0x3F8]` (loads at `0x0014F950` and `0x0014FA18`) and
#:   `[track+0x3E4]` as 80-byte records bounded by `[track+0x3FC]`
#:   (`0x0014FA88`, `0x0014FABC`).
#: * Over the 136 distinct track slices of the 36 held NTSC-U `GAMEDATA.BGD`:
#:   the first count is 11..16 on 100 slices and 0 on 36, the second pointer
#:   equals the first plus 32 x count on 100 of 100, and both arrays end
#:   inside the slice on 136 of 136.
#: * The records hold the laws of Revenge's field layout: 1,333 of 1,333
#:   pickup positions are finite with a zero fourth word, type bytes 0..8,
#:   and zero after +18; 81 of 81 ramp matrices have unit, orthogonal rows and
#:   a type of 0..3. So Revenge's record names are used. Element 15 of a ramp
#:   matrix is not 1.0 here, as on Burnout 3's prop placements.
#:
#: That the callees are `CB3CrashPickup::Prepare` and `CB3CrashRamp::Prepare`
#: rests on names carried from the June 2004 link maps.
TRACK_ARRAYS_GEN2 = (
    (992, 1016, "CB4CrashModePickupStruct", "crash-mode pickups",
     "mpCrashModePickups"),
    (996, 1020, "CB4CrashModeRampStruct", "crash-mode ramps",
     "mpCrashModeRamps"),
)

#: `(root, version offset, accepted versions, fixed arrays, counts offset,
#:   count names, pointer arrays)`. Tried in order; the first whose version
#: word reads is the file's.
TRACK_LAYOUTS = (
    ("CB4TrackDataStruct", 1148, TRACK_RECORD_VERSIONS, TRACK_FIXED, 1160,
     ("mnNumStartLines", "mnNumFinishLines", "mnNumSplitTimeCheckpoints",
      "mnNumSignatureTakedowns", "mnNumCrashModePickups",
      "mnNumCrashModeRamps"), TRACK_ARRAYS),
    ("CBoTrackDataStruct", 7872, TRACK_RECORD_VERSIONS_BO, TRACK_FIXED_BO,
     7876, TRACK_COUNTS_BO, ()),
    ("(Revenge demo track record)", 1144, TRACK_RECORD_VERSIONS_V16,
     TRACK_FIXED_V16, 1156,
     ("mnNumStartLines", "mnNumFinishLines", "mnNumSplitTimeCheckpoints"),
     ()),
    ("(Generation 2 track record)", 1000, TRACK_RECORD_VERSIONS_GEN2,
     TRACK_FIXED_GEN2, 1004,
     ("mnNumStartLines", "mnNumFinishLines", "mnNumSplitTimeCheckpoints"),
     TRACK_ARRAYS_GEN2),
)

#: The two pointer slots in the Revenge demo record. They are **named by
#: position, not by guess**: the Generation 3 record has three
#: (`mpSignatureTakedowns`, `mpCrashModePickups`, `mpCrashModeRamps`) and
#: nothing says which two survive here. An unknown name beats an invented one.
#: The Generation 2 record's two slots were listed here until 2026-12-11;
#: they are `TRACK_ARRAYS_GEN2` now, and the earlier reading of them as empty
#: arrays was wrong.
TRACK_UNNAMED_POINTERS = {
    "(Revenge demo track record)": ((1136, "pointer slot 0"),
                                    (1140, "pointer slot 1")),
}


def read_track_data(blob, endian, base, size):
    """The track record: where a race starts, ends and is measured.

    Two declared layouts, one per generation of the engine, told apart by the
    version word each puts at its own offset. A file that answers to neither
    is refused by name — reading it at the nearer offsets would report counts
    the file never declared.
    """
    tried = []
    for (root, vat, versions, fixed, cat, count_names,
         pointers) in TRACK_LAYOUTS:
        if base + SIZEOF[root] > len(blob) or size < SIZEOF[root]:
            tried.append("%s needs %d bytes" % (root, SIZEOF[root]))
            continue
        version, = struct.unpack_from(endian + "I", blob, base + vat)
        if version not in versions:
            tried.append("%s's muVersionNumber at +%d reads %d, not %s"
                         % (root, vat, version,
                            "/".join(str(v) for v in versions)))
            continue
        return _read_track(blob, endian, base, size, root, version, fixed,
                           cat, count_names, pointers)
    # The version word is *inside* the record, so a file whose track record
    # has a different sizeof does not put one anywhere this reader looked.
    raise GameplayError(
        "no declared track record fits: " + "; ".join(tried)
        + ". Generation 2's track record has a different sizeof and no "
          "debug witness covers it", base)


def _read_track(blob, endian, base, size, root, version, fixed, counts_at,
                count_names, pointers):
    counts = struct.unpack_from(endian + "%di" % len(count_names), blob,
                                base + counts_at)
    if not all(0 <= c <= MAX_COUNT for c in counts):
        raise GameplayError("a count in %s is out of range" % root,
                            base + counts_at)
    fields = collections.OrderedDict((("muVersionNumber", version),))
    if root == "CB4TrackDataStruct":
        fields["manIntroSequences"] = struct.unpack_from(endian + "2i", blob,
                                                         base + 1152)
    for at, name in TRACK_UNNAMED_POINTERS.get(root, ()):
        fields[name] = struct.unpack_from(endian + "i", blob, base + at)[0]
    for name, value in zip(count_names, counts):
        fields[name] = value
    if pointers is TRACK_ARRAYS_GEN2:
        (fields["mnNumCrashModePickups"],
         fields["mnNumCrashModeRamps"]) = struct.unpack_from(
            endian + "2i", blob, base + 1016)
    layers = []
    for off, slots, record, label, count_at, member in fixed:
        used = slots
        note = "%d declared slots" % slots
        if count_at is not None:
            used = struct.unpack_from(endian + "i", blob, base + count_at)[0]
            note = "%d of %d declared slots used" % (used, slots)
            used = max(0, min(used, slots))
        if used:
            layers.append(_layer(label, record, base, off, used,
                                 root + "." + member, provenance.OBS, note))
    for poff, coff, record, label, member in pointers:
        at, = struct.unpack_from(endian + "i", blob, base + poff)
        n, = struct.unpack_from(endian + "i", blob, base + coff)
        fields[member] = at
        if n == 0:
            continue
        if not (0 < at and at + n * SIZEOF[record] <= size):
            raise GameplayError(
                "%s holds %d x %s but runs past the %d-byte slice"
                % (member, n, record, size), base + poff)
        layers.append(_layer(label, record, base, at, n, root + "." + member))
    return SectionRead("TrackData", root, base, size, fields, layers, (), "")


# -- DetourData -------------------------------------------------------------

#: The detour chain, and it is four serialized types deep:
#:
#:     CB4DetourListStruct   8   mpaDetours +0, mu8NumDetours +4
#:       CB4DetourDataStruct 8   mpaRoutes  +0, mu8NumRoutes  +4
#:         CB4RouteDataStruct 12 mpaTriggerLaneSections  +0
#:                               mpaBlockingLaneSections +4
#:                               mu8NumTriggerLaneSections  +8
#:                               mu8NumBlockingLaneSections +9
#:           CB4AILaneSectionStruct 6  start segment, end segment, lane index,
#:                                     original type flags
#:
#: **The root is `CB4DetourListStruct`, not `CB4DetourDataStruct`.**
#: `gamedata.SECTION_LOADER` named the second, which is the *element* type --
#: the head record is a list of detours and each detour is a list of routes.
#: Every pointer is relative to the record holding it, like the rest of this
#: file.
DETOUR_LIST_BYTES = 8
DETOUR_BYTES = 8
ROUTE_BYTES = 12
LANE_SECTION_BYTES = 6

#: A detour count this reader will not follow. `mu8NumDetours` is a byte, so
#: 255 is the format's own ceiling and anything at all above it is a misread.
MAX_DETOURS = 256

#: `(parent, member, record)` for the detour chain, so the ownership graph
#: joins to this module rather than restating it. Every one of these four
#: types has a fix-up the compiler **inlined**, so no call edge to any of them
#: exists in any build and this is the only evidence there will be.
DETOUR_ARRAYS = (
    ("CB4DetourListStruct", "mpaDetours", "CB4DetourDataStruct"),
    ("CB4DetourDataStruct", "mpaRoutes", "CB4RouteDataStruct"),
    ("CB4RouteDataStruct", "mpaTriggerLaneSections", "CB4AILaneSectionStruct"),
    ("CB4RouteDataStruct", "mpaBlockingLaneSections", "CB4AILaneSectionStruct"),
    ("CB4AICrossoverSliceStruct", "mpaCrossoverArray", "CB4AICrossoverStruct"),
)


def read_detours(blob, endian, base, size):
    """`CB4DetourListStruct`: where a track's alternate routes are.

    **This section was recorded as always empty and it is not.** The parity
    table carried *"every corpus `DetourData` section is zero-length, so there
    is nothing to read yet"*; measured over the corpus, 561 are zero-length
    and **305 are not**, from 2,048 to 20,480 bytes. The claim came from a
    sample that happened to hold only the empty ones.
    """
    if size <= 0:
        raise GameplayError("this file's DetourData section is zero-length",
                            base)
    if base + DETOUR_LIST_BYTES > len(blob):
        raise GameplayError("the detour slice is shorter than "
                            "CB4DetourListStruct", base)
    at, = struct.unpack_from(endian + "i", blob, base)
    count, = struct.unpack_from(endian + "I", blob, base + 4)
    if not 0 < count < MAX_DETOURS:
        raise GameplayError("mu8NumDetours is %d" % count, base + 4)
    if not (0 < at and at + count * DETOUR_BYTES <= size):
        raise GameplayError(
            "mpaDetours + %d x %d does not fit the %d-byte slice"
            % (count, DETOUR_BYTES, size), base)
    fields = collections.OrderedDict(
        (("mpaDetours", at), ("mu8NumDetours", count)))
    layers = [_layer("detours", "CB4DetourDataStruct", base, at, count,
                     "CB4DetourListStruct.mpaDetours")]
    routes = sections = unresolved = 0
    route_at = None
    for i in range(count):
        d = base + at + i * DETOUR_BYTES
        rel, = struct.unpack_from(endian + "i", blob, d)
        n, = struct.unpack_from(endian + "I", blob, d + 4)
        # **A detour whose route array does not resolve is counted, not
        # skipped.** The first version dropped it silently, and Xbox 360 --
        # which declares 26 to 110 detours per section against PS2's 1 or 4 --
        # then reported those counts beside zero routes with nothing saying
        # the two disagreed. A declared count that leads nowhere is the
        # finding, so it is in the note.
        if not rel or not 0 < n < MAX_DETOURS:
            unresolved += 1
            continue
        start = d + rel
        if start + n * ROUTE_BYTES > len(blob):
            unresolved += 1
            continue
        route_at = start if route_at is None else min(route_at, start)
        routes += n
        for j in range(n):
            r = start + j * ROUTE_BYTES
            t_rel, b_rel = struct.unpack_from(endian + "2i", blob, r)
            t_n, b_n = struct.unpack_from(endian + "2B", blob, r + 8)
            for rel2, n2 in ((t_rel, t_n), (b_rel, b_n)):
                if rel2 and n2 and r + rel2 + n2 * LANE_SECTION_BYTES <= len(blob):
                    sections += n2
    if routes:
        layers.append(_layer("detour routes", "CB4RouteDataStruct", route_at,
                             0, routes, "CB4DetourDataStruct.mpaRoutes"))
    note = ("%s over %s, %s"
            % (counted(routes, "route"), counted(count, "detour"),
               counted(sections, "lane section")))
    if unresolved:
        note += ("; %d of %d detours %s a route array that does not "
                 "resolve -- this section is NOT read"
                 % (unresolved, count,
                    plural(unresolved, "declares", "declare")))
    return SectionRead(
        "DetourData", "CB4DetourListStruct", base, size, fields, layers, (),
        note)


#: Which reader owns which section. A section absent from this table has a
#: reader in the engine that this project has not followed yet; the inventory
#: says which symbol, so the gap is a named piece of work rather than a blank.
READERS = {
    "TrackData": read_track_data,
    "TrafficData": read_traffic,
    "TrafficLanesData": read_traffic_lanes,
    "AILanesData": read_ai_lanes,
    "DetourData": read_detours,
}


# ---------------------------------------------------------------------------
# The whole thing
# ---------------------------------------------------------------------------
class Gameplay(object):
    """Every gameplay section of one stage, read or refused with a reason."""

    __slots__ = ("stage", "sections", "refusals")

    def __init__(self, stage):
        self.stage = stage
        self.sections = []
        #: `{section name: message}` — a section whose root did not read.
        self.refusals = collections.OrderedDict()

    @property
    def layers(self):
        out = []
        for s in self.sections:
            out.extend(s.layers)
        return out

    def section(self, name):
        for s in self.sections:
            if s.name == name:
                return s
        return None

    def layer(self, name):
        for x in self.layers:
            if x.name == name:
                return x
        return None

    def records(self, layer, blob, endian, limit=0):
        """Decode a layer's records. `limit` 0 means all of them."""
        n = layer.count if not limit else min(limit, layer.count)
        out = []
        for i in range(n):
            row = read_record(blob, endian, layer.offset + i * layer.stride,
                              layer.record)
            if row is None:
                break
            out.append(row)
        return out

    def _asdict(self):
        return {"stage": self.stage,
                "sections": [s.name for s in self.sections],
                "layers": [{"name": x.name, "record": x.record,
                            "count": x.count, "owner": x.owner}
                           for x in self.layers],
                "refused": dict(self.refusals)}


def slices_for(g, stage=None):
    """`[(name, offset, size)]` for one stage, or for the file's sections.

    A stage names its own slice of each section; a Generation 2 file has no
    stage record (T251) and every stage shares the section, so the section
    table is the answer there. The names come from `section_names`, which
    corrects the by-ordinal reading for four-section files.
    """
    names = section_names(len(g.sections))
    table = [(names[i], s.offset, max(0, s.end - s.offset))
             for i, s in enumerate(g.sections)]
    if stage is None or not stage.sets:
        return table
    by_name = dict((n, (o, sz)) for n, o, sz in table)
    out = []
    for st in stage.sets:
        # `Stage.sets` names are the stage record's, which drop the "Data"
        # suffix on two of the five. Normalize to the section table's.
        name = st.name if st.name in by_name else st.name + "Data"
        out.append((name, st.offset, st.size))
    for name, off, size in table:
        if not any(x[0] == name for x in out):
            out.append((name, off, size))
    return out


def read(g, stage=None):
    """Read every gameplay section this project has a reader for.

    Never raises: a section that will not read is recorded in `refusals` with
    the engine's own field name and the value that refused it, because
    "this file carries a record no witness declares" is an answer and a
    traceback is not.
    """
    out = Gameplay(stage.index if stage is not None else None)
    for name, offset, size in slices_for(g, stage):
        reader = READERS.get(name)
        if reader is None:
            continue
        if size <= 0:
            # A stage that declares an empty slice genuinely has none of that
            # section — Revenge's S7_V1 declares no AI lanes at all, in all
            # 25 builds that carry it. Not a refusal.
            continue
        try:
            out.sections.append(reader(g.blob, g.endian, offset, size))
        except GameplayError as exc:
            out.refusals[name] = exc.message
    return out


# ---------------------------------------------------------------------------
CLAIMS = (
    provenance.Claim(
        "gameplay.fixup-is-slice-relative",
        "A `.bgd` section's pointer members hold offsets relative to the "
        "slice, and the count sits beside each one in the same record. "
        "`CB4TrackDataStruct::Fixup(RwUInt32)` at 0x2427f8 is ten "
        "instructions that load +1136, +1140 and +1144, add the base "
        "argument and store them back; `CB4AILanesDataStruct::Fixup()` at "
        "0x241c58 takes no base and adds `this`.",
        provenance.OBS,
        builds=("Burnout Revenge (Prototype) (NTSC-U) (2005-07-14) (PS2)",),
        evidence="SLUS_212.42 disassembly, addresses from gen3_mdebug.sqlite",
        reproduce="python -m srcsdk.tools.gameplaydump <GAMEDATA.BGD>",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:bgd/gen23-sections"),
    provenance.Claim(
        "gameplay.section-record-strides",
        "The record strides are in the loader, not inferred from the data: "
        "`CB4TrafficDataStruct::Fixup` increments by 24 over traffic lights, "
        "16 over valves, 88 over triggers and 24 over hulls, and "
        "`CB4TrafficLanesStruct::Fixup` by 20 over lanes. Each matches the "
        "`sizeof` the debug database declares for that record.",
        provenance.OBS,
        builds=("Burnout Revenge (Prototype) (NTSC-U) (2005-07-14) (PS2)",),
        evidence="0x241798, 0x241988, 0x241c58 disassembled",
        reproduce="python -m srcsdk.tools.gameplaydump <GAMEDATA.BGD>",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:bgd/gen23-sections"),
    provenance.Claim(
        "gameplay.lane-data-versions-itself",
        "`CB4AILanesDataStruct` carries `mnLaneDataVersion`, which is not the "
        "file's version word: every Revenge and Dominator file says 7 and "
        "every Burnout 3 and Legends file says 3, across file versions 9, 11, "
        "16, 17, 18 and 19. Version 7 adds the two counts and two arrays "
        "Revenge introduced -- per-slice environment and lane crossovers.",
        provenance.SUP,
        evidence="1,022 GAMEDATA.BGD with a readable AI-lane root",
        reproduce="python -m srcsdk.tools.gameplaydump --census",
        tier=provenance.STRUCTURAL, witnesses=(provenance.REVERSED,),
        about="format:bgd/gen23-sections"),
    provenance.Claim(
        "gameplay.short-files-drop-the-head",
        "A `.bgd` that declares fewer sections is missing the *first* one, "
        "not the last. The AI-lane root, identified by content, sits at "
        "ordinal 3 in every four-section file and ordinal 4 in every longer "
        "one, while the later sections keep their places; and the Burnout 3 "
        "demo's four sections are byte-identical to sections 1-4 of the "
        "retail file of the same track.",
        provenance.SUP,
        evidence="1,610 GAMEDATA.BGD across 5 titles, versions 7 to 19",
        reproduce="python -m srcsdk.tools.gameplaydump --census",
        tier=provenance.STRUCTURAL, witnesses=(provenance.REVERSED,),
        about="format:bgd/gen23-header"),
    provenance.Claim(
        "gameplay.a-gameplay-record-may-name-a-place",
        "Eleven of the gameplay records carry a position: a "
        "`CGtMatrix3x4`'s translation is `mPos` at +48, a `CGtSphere` is "
        "(x, y, z, radius) and a `CGtV3d` is a point. So a Generation 2/3 "
        "`.bgd` draws as a point cloud of start grids, start and finish "
        "lines, split-time checkpoints, crash pickups and ramps, signature "
        "takedowns and shortcuts, near-miss and bloom triggers, stationary "
        "vehicles and traffic-light coronas.",
        provenance.OBS,
        evidence="gen3_mdebug.sqlite CGtMatrix3x4; every corpus GAMEDATA.BGD "
                 "produces a non-empty scene",
        reproduce="python -m srcsdk.tools.gameplaydump <file>",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:bgd/gen23-sections"),
    provenance.Claim(
        "gameplay.slice-environment-is-per-track-lighting",
        "Per-slice environmental lighting is declared in GAMEDATA.BGD, not "
        "only in ENVIRO.DAT: `CB4SliceEnvironmentStruct` is 24 bytes in the "
        "AI-lane section and names sky-bloom, specular and cloud color with "
        "six intensities, among them `mu8WorldBrightnessIntensity` and "
        "`mu8EnvironmentMapIntensity`.",
        provenance.OBS,
        evidence="gen3_mdebug.sqlite CB4SliceEnvironmentStruct; the array is "
                 "read in every file whose AI-lane root is version 7",
        reproduce="python -m srcsdk.tools.gameplaydump --lighting <file>",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="engine:lighting/gen23-environment"),
    provenance.Claim(
        "gameplay.v8-trigger-has-no-detour-bytes",
        "Record version 8's `CB4TriggerStruct` lacks `mu8DetourIndex` and "
        "`mu8IsDetourTrigger`: `mu8KillFillerCounts`, "
        "`mu8NumSplitterFlowChanges` and `mu8NumTrafficLightTimingChanges` sit "
        "at +83, +84 and +85. Read there, the trigger's own 16-byte-aligned "
        "sub-array chain closes on 12,370 of 12,370 version-8 triggers; read "
        "at the declared +85/+86/+87 it closes on 1,467, the all-zero ones.",
        provenance.SUP,
        evidence="every held GAMEDATA.BGD with traffic record version 8 "
                 "(Burnout 3 PS2/Xbox, Legends PSP, Dominator PSP); external-"
                 "recompilation harvest 2026-10-12, lane imd-traffic",
        reproduce="python -m srcsdk.tools.gen3query type CB4TriggerStruct",
        tier=provenance.STRUCTURAL, witnesses=(provenance.REVERSED,),
        about="format:bgd/gen23-sections"),
    provenance.Claim(
        "gameplay.flow-slots-are-vehicle-categories",
        "`CB4TrafficValveLaneFlowStruct.marFlowValues[7]` is indexed by "
        "`ETrafficVehicleCategories` (0 Null, 1 Car, 2 Van, 3 Lorry, "
        "4 ArticulatedCab, 5 Bus; 6 = the special vehicle of a generator-0x2 "
        "valve), and a flow is vehicles per 60 units of the traffic clock: "
        "`CB4TrafficValve::CalcNextGenerationTime` schedules "
        "now + 60/flow x (1 + 0.3u). `CB4TrafficSystem::GetRandomVehicleID` "
        "maps category to weighting list Car, Van, Lorry, ArticCab, Bus, "
        "ArticTrailer -> mpCar/Van/Lorry/ArticCab/Bus/ArticTrailerWeightings. "
        "`mx8Flags` bits 0x1/0x2/0x4 become mbIsOnline / mbIsRightSideDriving "
        "/ mbIsCrashMode in `CB4TrafficSystem::Prepare`.",
        provenance.OBS,
        builds=("Burnout Revenge (Prototype) (NTSC-U) (2005-07-14) (PS2)",),
        evidence="SLUS_212.42 disassembly: GetRandomVehicleCategory 0x2cd6e8, "
                 "UpdateGeneration 0x2cc708, CalcNextGenerationTime 0x2cccf0, "
                 "GetRandomVehicleID 0x2c83f0 (jump table 0x4ae020), "
                 "CB4TrafficSystem::Prepare 0x2c615c-0x2c61b4",
        reproduce="python -m srcsdk.tools.gen3query type "
                  "CB4TrafficValveLaneFlowStruct",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="engine:traffic/gen23-generation"),
)
