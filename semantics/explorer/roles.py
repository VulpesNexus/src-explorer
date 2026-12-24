"""
semantics.explorer.roles — the vocabulary, taken from the project, not invented.

**This module defines nothing.** `Role` is a transcription of
`OBJECT_GROUP_TAXONOMY.md` §2, which admits categories against a
stated rule and records what it refuses and why. The Explorer may not add a
category, rename one, or quietly widen one — if a new category is needed the
taxonomy is where it is argued for, and this file follows.

Two things the transcription forces, and both are corrections to the obvious
design:

**There is no `wheel` role.** A wheel object is `visible`; what makes it a
wheel is the *group* it lives in (`mpWheelObject`). Role and group are separate
axes — §6 of the taxonomy gives the engine's own name for every group — and
collapsing them would lose the fact that one wheel mesh is drawn four times.

**There is no `damage` role.** Bodywork that comes off is `detachable`, and §2.4
explicitly refused `debris` as a geometry category: there is no Debris type in
33,118 DWARF types, only `eBATCH_DEBRIS1/2` particle batches. A detached part is
not reclassified when it separates — it stays in `mpFlyingOffObjects` and only
its placement changes.

Defaults come from `EXPLORER_PRESENTATION_MODEL.md` §3.1, including the one that
is neither shown nor hidden: `detachable` is **dimmed**, because the parts are
on the car when the car is intact, so hiding them shows a car with holes.

Stdlib-only. No I/O at import time.
"""

# ---- node types ------------------------------------------------------------
# Structural shape, orthogonal to role. A `.rcx` wheel is a render_object whose
# role is visible and whose group is "wheel object".
SCENE = "scene"
COLLECTION = "collection"
RENDER_OBJECT = "render_object"
GEOMETRY = "geometry"
MATERIAL = "material"
TEXTURE = "texture"
FRAME = "frame"
COLLISION_NODE = "collision"
ANIMATION_NODE = "animation"
LIGHT = "light"
CAMERA = "camera"
EFFECT_NODE = "effect"
HELPER_NODE = "helper"
AUDIO = "audio"
VOLUME = "volume"
VACANT = "vacant"
UNKNOWN_TYPE = "unknown"

NODE_TYPES = {
    SCENE: "the whole asset",
    COLLECTION: "a named group -- in Burnout 2, almost always one of the "
                "container's fixed arrays",
    RENDER_OBJECT: "something the engine draws, with its own draw state",
    GEOMETRY: "vertices and triangles",
    MATERIAL: "surface parameters; selects a shader, never a role",
    TEXTURE: "an image, or a reference to one",
    FRAME: "a transform, and the hierarchy it sits in",
    COLLISION_NODE: "a representation physics reads and nothing draws",
    ANIMATION_NODE: "a pose, a morph target or an animated placement",
    LIGHT: "a light or a corona",
    CAMERA: "a camera",
    EFFECT_NODE: "an attachment point for the effects system",
    HELPER_NODE: "a marker, a matrix, or runtime scratch in the loaded image",
    AUDIO: "a sound, or an emitter placed in the world",
    VOLUME: "a convex volume: a hull, a prism, a plane or a sphere",
    VACANT: "a slot the format reserves and this file leaves empty. The "
            "structure is there and nothing is in it -- which is a fact about "
            "the file, not a gap in the SDK",
    UNKNOWN_TYPE: "structure exists; what it is has not been established",
}

# ---- roles: OBJECT_GROUP_TAXONOMY.md §2, verbatim --------------------------
VISIBLE = "visible"
SHADOW = "shadow"
BACKDROP = "backdrop"
#: Two words, for the reason `BROKEN` has two: *unused* alone says of what?
UNUSED = "unused scenery"
DETACHABLE = "detachable"
#: The one role of two words: it is the label of its own switch, and *broken*
#: alone reads as a fault.
BROKEN = "broken props"
COLLISION = "collision"
PROXY = "proxy"
LOD = "lod"
FADE = "fade"
TRIGGER = "trigger"
ANIMATION = "animation"
EFFECTS = "effects"
LIGHTING = "lighting"
VISIBILITY = "visibility"
LOGICAL = "logical"
HELPER = "helper"
UNKNOWN_ROLE = "unknown"

#: **Not a role, and deliberately not in §2.** `NO_ROLE` is the second sentinel
#: on the role axis, beside `UNKNOWN_ROLE`, and the two mean opposite things:
#: `UNKNOWN_ROLE` is *"something is here and no evidence says what it does"*,
#: `NO_ROLE` is *"nothing is here, so there is nothing to have a role"*.
#:
#: It exists because `eB2VEHICLE_NULL` had nowhere honest to go. Slot 0 of every
#: traffic library is empty in **15 of 15** shipped Burnout 2 files and is the
#: **only** empty slot of the 26; the array is indexed by `EB2VehicleType`, so
#: the slot must exist for slot 1 to be `CAR_COMPACT`; `FixUpTRA` registers a
#: model only where `mnNumLODObjects[0] > 0`, so the engine's own test skips it;
#: and `EB2VehicleType` has exactly two consumers in the whole program — two
#: struct members, no function signature — so it is not a "no vehicle" return
#: value either. Criterion's own name for the enumerator is `NULL`.
#:
#: Marking it `UNKNOWN_ROLE` was therefore false *and* alarming: it rendered
#: `FLAGGED`, which the taxonomy justifies as *"never silently hide something we
#: failed to classify"* — and we did not fail to classify this. Inventing a
#: semantic role for it would have been worse, because a vacancy does not draw,
#: collide, trigger or light anything.
NO_ROLE = "vacant"

ROLES = {
    VISIBLE: "drawn in the ordinary opaque or alpha pass because it is part "
             "of the world or a vehicle",
    SHADOW: "exists only to cast or receive a shadow, drawn in a separate "
            "pass by separate code",
    BACKDROP: "distant scenery from the track's decoded opaque or transparent backdrop arrays",
    UNUSED: "a backdrop that no unit of the track it was read with names, so "
            "nothing on that track draws it",
    DETACHABLE: "authored as part of a vehicle and able to come off it during "
                "play, its placement becoming independent when it does",
    BROKEN: "the second shape a breakable prop has, drawn in the first one's "
            "place once the prop has been hit",
    COLLISION: "participates in collision and is never drawn",
    PROXY: "a convex volume standing in for a mesh in a broad-phase test",
    LOD: "an alternative mesh for the same object at a different distance -- "
         "traffic only; this is the whole of LOD in Burnout 2",
    FADE: "a per-object distance range over which an instance fades out; it "
          "changes opacity, not mesh",
    TRIGGER: "a volume that fires game events and is never drawn. No trigger "
             "is a mesh",
    ANIMATION: "geometry whose transform or shape changes over time without "
               "user input",
    EFFECTS: "a named point where the effects system attaches something -- "
             "points, not meshes",
    LIGHTING: "lighting data: weather states, sun properties, coronas",
    VISIBILITY: "precomputed visibility -- which units and meshes each stream "
                "unit can see",
    LOGICAL: "inspection points and lines derived from authored BGD logical "
             "records; not rendered track surfaces or inferred placements",
    HELPER: "frames, runtime matrices and scratch written into the loaded "
            "image",
    UNKNOWN_ROLE: "no evidence assigns a role. A first-class value, not a "
                  "fallback for not having looked",
}

#: Values on the role axis that are **not roles**. Kept out of `ROLES` so
#: `test_the_roles_are_exactly_the_admitted_categories` keeps proving that no
#: semantic category was invented — that guard fired the moment `NO_ROLE` was
#: added to the table, which is exactly what it is for.
SENTINEL_ROLES = {
    NO_ROLE: "the slot is empty, so there is no object to have a role. Not "
             "the same as unknown: this is established, not outstanding",
}


def describe_role(role):
    """What a value on the role axis means, role or sentinel."""
    return ROLES.get(role) or SENTINEL_ROLES.get(role, "")

# ---- default presentation: EXPLORER_PRESENTATION_MODEL.md §3.1 -------------
SHOWN = "shown"
DIMMED = "dimmed"
HIDDEN = "hidden"
FLAGGED = "flagged"

DEFAULTS = {
    VISIBLE: (SHOWN, "it is what the player sees"),
    DETACHABLE: (DIMMED,
                 "it is on the car when the car is intact, so hiding it would "
                 "show a car with holes; dimming says 'this comes off'"),
    UNUSED: (HIDDEN, "the game draws it from nowhere on this track, and it "
                     "often stands in front of what it does draw"),
    BROKEN: (HIDDEN, "it stands where the intact prop is drawn; the game shows "
                     "one or the other"),
    FADE: (SHOWN, "it is visible geometry; the fade range belongs in the "
                  "field list, not in a visibility decision"),
    UNKNOWN_ROLE: (FLAGGED,
                   "never silently hide something we failed to classify"),
    NO_ROLE: (HIDDEN,
              "there is nothing in the slot to draw. Flagging it would spend "
              "the color that means 'we could not classify this' on the one "
              "case where we could"),
    SHADOW: (HIDDEN, "drawn in a separate pass by separate code; overlapping "
                     "the body is exactly what it is for"),
    BACKDROP: (SHOWN, "the horizon is part of the track; inside the track the view shows the pieces the game shows from that spot"),
    EFFECTS: (HIDDEN, "points, not meshes -- drawing them as geometry would "
                      "be a lie. Shown as markers when enabled"),
    LIGHTING: (HIDDEN, "as effects: data and points, not surfaces"),
    COLLISION: (HIDDEN, "never drawn by the game"),
    PROXY: (HIDDEN, "never drawn by the game"),
    LOD: (SHOWN, "LOD 0 only -- showing three overlapping traffic vehicles is "
                 "not what any level shows"),
    TRIGGER: (HIDDEN, "not geometry; a plane or a sphere"),
    ANIMATION: (SHOWN, "it is visible geometry that also moves"),
    VISIBILITY: (HIDDEN, "a precomputed set, not a surface"),
    LOGICAL: (HIDDEN, "authored logical points and paths, not visible track surfaces"),
    HELPER: (HIDDEN, "frames and runtime scratch"),
}

VISIBLE_STATES = (SHOWN, DIMMED, FLAGGED)

# ---- groups: the engine's own array names, OBJECT_GROUP_TAXONOMY.md §6 -----
# Display names only. Nothing here renames anything the developers named.
GROUP_NAMES = {
    "main": "main objects",
    "flying": "flying-off objects",
    "wheel": "wheel object",
    "shadow": "shadow object",
    "prop": "props",
    "instance": "instances",
    "lit_instance": "lit instances",
    "backdrop": "opaque backdrops",
    "backdrop_alpha": "transparent backdrops",
    "sky": "sky",
    "water": "water",
    "chevron": "chevrons",
    "unit": "stream unit",
    "lod": "LOD objects",
    "tags": "corona tags",
}


def group_name(key):
    return GROUP_NAMES.get(key, key)


# ---- editability -----------------------------------------------------------
EDITABLE = "editable"
READ_ONLY = "read-only: round-trip not yet proven"
BLOCKED_ALGORITHM = "blocked: unknown algorithm"
BLOCKED_CODEC = "blocked: no codec"
BLOCKED_CONTENT = "blocked: the codec refused these bytes"
BLOCKED_EVIDENCE = "blocked: missing evidence"
BLOCKED_PLATFORM = "blocked: platform limitation"

#: **Understood completely, and there is simply nothing to change.**
#:
#: Not a blocker, and giving it one of the `BLOCKED_*` words would send a
#: reader to fix something that is not broken. Burnout 1's traffic library is
#: the case: it decodes, projects 135 meshes and re-emits byte for byte, and it
#: holds no authored property at all — a Generation 0 slot is an `RpClump`
#: pointer, and the values Burnout 2 keeps per record live outside the file.
#: Labeling that *"blocked: platform limitation"* was wrong twice over: the
#: platform is fine and nothing is blocked.
NOTHING_TO_EDIT = "read-only: this format has no editable property"

#: States a projector may set that `_apply_editability` must not overwrite.
#:
#: Derived from the vocabulary rather than spelled out at the call site,
#: because the call site tested `== BLOCKED_PLATFORM` and silently relabeled
#: three correctly-refused GameCube files **editable** the day
#: `BLOCKED_CONTENT` was added. A state added here is honored by existing.
#: **`BLOCKED_CODEC` is deliberately absent.** It is `SemanticNode`'s initial
#: value — *"nobody has answered yet"* — rather than an answer, so treating
#: it as settled froze every node at "blocked: no codec" and undid the whole
#: pass. A default and a decision must not share a value; that they do here is
#: worth knowing when reading this set.
#: `EDITABLE` and `READ_ONLY` are in here because a projector that consulted a
#: per-**file** capability must outrank `_apply_editability`'s per-**codec**
#: default. A `.bgv` v0x1F re-emits 413 of 413 files byte for byte and was
#: labeled *"read-only: round-trip not yet proven"* by `Codec.round_trip_proven`
#: -- which is False, correctly, because that codec writes one version of six.
SETTLED_BY_PROJECTOR = frozenset((
    BLOCKED_ALGORITHM, BLOCKED_CONTENT, BLOCKED_EVIDENCE,
    BLOCKED_PLATFORM, NOTHING_TO_EDIT, EDITABLE, READ_ONLY,
))

EDITABILITY = {
    EDITABLE: "the codec round-trips this format byte-exact, so a change can "
              "be written back",
    READ_ONLY: "the format parses and reconstructs, but build() is refused "
               "because the round-trip is not proven on the corpus",
    BLOCKED_ALGORITHM: "the bytes are located and the procedure that reads "
                       "them is not recovered",
    BLOCKED_CODEC: "no codec claims this format at all",
    BLOCKED_CONTENT: "a codec claimed this file by its extension and then "
                     "refused its content -- so the format is known and these "
                     "particular bytes are a different serialization of it. "
                     "Distinct from BLOCKED_CODEC on purpose: 10 Burnout 1 "
                     "`.TRA` files are claimed by the `tra` codec and refused "
                     "by it, and telling that user 'no codec' would send them "
                     "to write one that already exists",
    BLOCKED_EVIDENCE: "no recovered image contains the code that would settle "
                      "the layout",
    BLOCKED_PLATFORM: "known on one platform and not on this one",
    NOTHING_TO_EDIT: "the SDK reads and rewrites this format completely, and "
                     "it holds no property a user could change -- nothing is "
                     "missing and nothing is blocked",
}

# ---- how a wrong-looking asset gets classified -----------------------------
DECODE_PROBLEM = "decode"
PRESENTATION_PROBLEM = "presentation"
PLATFORM_DIFFERENCE = "platform"

PROBLEM_KINDS = {
    DECODE_PROBLEM: "the bytes were read wrongly -- a defect in the SDK",
    PRESENTATION_PROBLEM: "the bytes were read correctly and are being shown "
                          "misleadingly -- a defect in this Explorer",
    PLATFORM_DIFFERENCE: "the bytes genuinely differ between platforms -- not "
                         "a defect at all",
}


def default_state(role):
    return DEFAULTS.get(role, (HIDDEN, "no default recorded"))[0]


def why_default(role):
    return DEFAULTS.get(role, (HIDDEN, "no default recorded"))[1]


def shown_by_default(role):
    return default_state(role) in VISIBLE_STATES


def enabled_state(role):
    """The state a role takes when a user switches it *on*.

    Not simply `default_state`: `shadow` defaults to hidden, so switching it on
    has to mean SHOWN rather than "return to your default", which would have
    made the toggle do nothing. Roles whose default is already a visible state
    keep it — turning `detachable` back on restores DIMMED, not SHOWN, because
    dimming is what that role is *for*.
    """
    state = default_state(role)
    return state if state in VISIBLE_STATES else SHOWN


def validate_role(role):
    """Admit the taxonomy's categories and the two sentinels; refuse the rest.

    The sentinels are `unknown` (in `ROLES`, because §2 admits it) and
    `vacant` (in `SENTINEL_ROLES`, because §2 does not and should not: a
    vacancy is not a kind of object). Everything else must be argued for in
    the taxonomy, which is what stops a projector inventing a category to make
    a percentage look better.
    """
    if role not in ROLES and role not in SENTINEL_ROLES:
        raise ValueError(
            "%r is not one of the categories the object taxonomy admits "
            "(%s), nor one of the sentinels (%s). "
            "A new category is argued for there, not added here."
            % (role, ", ".join(sorted(ROLES)),
               ", ".join(sorted(SENTINEL_ROLES))))
    return role


def validate_type(node_type):
    if node_type not in NODE_TYPES:
        raise ValueError("unknown node type %r (want one of: %s)"
                         % (node_type, ", ".join(sorted(NODE_TYPES))))
    return node_type
