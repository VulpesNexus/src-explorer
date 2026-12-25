"""EXPLORE surface. The role filter — what a scene is made of, and what is
drawn by default.

The incumbent has a **role filter bar**: one switch per role *present in this
file*, each with its object count, its default state, and a sentence saying why
that default. The authority is `semantics/explorer/roles.py`, a transcription
of ``OBJECT_GROUP_TAXONOMY.md`` §2 — fourteen roles, and
``roles.DEFAULTS[role]`` gives both the state and the reason. Hiding is a
*rendering* decision: a filtered object stays in the tree, stays selectable and
stays in the file.

The first proof of concept had one switch, *Shadow proxy*, gated on
``palette.HIDDEN_BY_DEFAULT = {"shadow"}``. An audit of this pass found that
**no SDK producer emitted that string**: ``srcsdk.object_role`` took the values
``body``/``bodypart``/``wheel`` (`codecs.bgvmodel`) and ``lod``/``flying``/
``wheel`` (`codecs.tra`), and ``srcsdk.mesh_role`` is drawn from
``model.carbuild.MESH_ROLES``, which has no ``shadow`` key. That shell's only
visibility rule matched nothing on any real asset, and the single test that
exercised it constructed the value by hand. A filter keyed on a string the data
never carries is worse than no filter: it reports that nothing is hidden and is
right for the wrong reason.

**The audit was right about the tree it measured, and the tree changed**
(register row RC-V2). `codecs.rcx` and `codecs.pss` now attach
``srcsdk.object_role`` in `place()` as the other two producers do, so
``shadow`` is a value a real file carries: measured on retail `CLASSIC.RCX`,
5 of 34 placements, hidden by the taxonomy's own default. Which is the point
the paragraph above was making -- the cure for a rule that matches nothing is
data that answers, not a better-worded rule.

So this module does two things, and the second is what makes the first
trustworthy.

**It maps the codec's own vocabulary onto the taxonomy, using the SDK's own
tables.** ``semantics.explorer.classify`` already states, per container, which
array a role name comes from and which taxonomy role that array *is* —
``TRA_KINDS["flying"].role`` is ``DETACHABLE``, ``RCX_KINDS["shadow"].role`` is
``SHADOW``. Those are read, never restated — including Generation 3's
``BGV_KINDS``, which was this module's own table until register row RC-V3 moved
it where the other seven live. ``classify.CONTAINER_KINDS`` says which table a
file's role names are keys of, because ``wheel`` is a key of three of them and
they name three different structure members.

**It checks its own mapping against the semantic scene.** A file's semantic
projection knows how many objects each role holds, and this can compare: if the
projection says the only mesh-bearing role is ``visible`` and this module
assigned ``visible`` to every drawn part, the assignment is corroborated. Where
the two disagree, or where the drawn meshes carry no role at all, the rows are
published as a **census with no switches** and the sentence says why — because
a switch that cannot reach the geometry is the defect this module was written
to remove, not one to reproduce with better names.

No Qt. Frozen values out.
"""
from __future__ import annotations

import collections
import re
from dataclasses import dataclass, field, replace
from typing import Any

from ..words import counted
from . import bootstrap

bootstrap.import_sdk()

from semantics.explorer import roles as R                 # noqa: E402
from srcsdk.tools.openasset import GRADE_TEXT             # noqa: E402

#: The taxonomy's presentation states, re-exported so no surface imports the
#: semantics package.
SHOWN = R.SHOWN
DIMMED = R.DIMMED
HIDDEN = R.HIDDEN

#: What a switch is called, and what it switches, for a person who plays the
#: game. The role's own word and the reason for its state are the taxonomy's
#: and are read with *Advanced* on (:attr:`LayerRow.basis`).
SAID = {
    R.VISIBLE: ("main parts", "What you see of it in the game."),
    R.DETACHABLE: ("loose parts", "Parts that come off in a crash, such as "
                                  "the doors and the hood."),
    R.BROKEN: ("broken props", "What a prop turns into when it is hit. The "
                               "game shows one or the other."),
    R.SHADOW: ("shadow", "The shape the shadow is made from. It lies over "
                         "the body."),
    R.BACKDROP: ("backdrop", "The far scenery around the track. The game "
                             "shows the pieces that belong to each spot."),
    R.UNUSED: ("unused scenery", "Far scenery that is in the file and that "
                                 "the game shows from nowhere on this track."),
    R.EFFECTS: ("effect points", "Where smoke, sparks, and lights are "
                                 "attached. They are points, not shapes."),
    R.LIGHTING: ("lights", "Where lights are, and what they do."),
    R.COLLISION: ("collision", "What cars hit. The game never draws it."),
    R.PROXY: ("simple shapes", "Rough shapes the game tests with. It never "
                               "draws them."),
    R.LOD: ("far shapes", "Simpler shapes the game draws far away."),
    R.FADE: ("fading parts", "Shapes the game fades out with distance."),
    R.TRIGGER: ("triggers", "Areas where something starts when a car drives "
                            "in. The game never draws them."),
    R.ANIMATION: ("moving parts", "Things that move on their own."),
    R.VISIBILITY: ("visibility", "What the game shows from each spot."),
    R.LOGICAL: ("markers", "Points and lines the game reads, such as starts, "
                           "lanes, and cameras."),
    R.HELPER: ("helpers", "Marks the game works with and never draws."),
    R.UNKNOWN_ROLE: ("unsorted", "SRC does not know yet what these are."),
    R.NO_ROLE: ("empty places", "Places the file keeps for something and "
                                "leaves empty."),
}

# ---- the list of objects of a car -------------------------------------------
#: The headings of the list, by the codec's word for a group or a role. A
#: track has its own words (``tasks_track_scene.named``).
HEADINGS = {
    "geometry": "Shapes", "main": "Body", "body": "Body",
    "body_lod": "Body, seen from afar",
    "unplaced DS geometry": "Shapes", "DS shared world frame": "Shapes",
    "DS vehicle local geometry": "Body", "body_parts": "Loose parts",
    "flying": "Loose parts", "wheel": "Wheels", "wheels": "Wheels",
    "shadow": "Shadow",
}
#: The files name a car's parts in British English.
_AMERICAN = {"tyre": "tire", "boot": "trunk", "bonnet": "hood",
             "windscreen": "windshield", "rearlights": "rear lights",
             "suv": "SUV", "peoplecarrier": "minivan",
             "softdrinks": "soft drinks", "lightaircraft": "light aircraft"}
_ONE = {"wheel": "Wheel", "flying": "Part", "main": "Part",
        "shadow": "Shape", "lod": "Body"}
#: ``main[0] pipeline6640``, ``wheel[0] pipeline12#1``.
_LISTED = re.compile(r"([a-z][\w-]*)\[(\d+)\](?: \w+)?(?:[.#](\d+))?$")
#: ``CAR_TAXI/lod[1]`` and ``07 taxius/lod1[0].2``: the pieces of one tier.
_MEMBER = re.compile(r"[^/]+/([a-z]+)\d?\[(\d+)\](?:\.(\d+))?$")
_MESH = re.compile(r"(?:.*/)?(mesh|atomic)(\d+)(?:/(\d+))?(?:\+.*)?$")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z0-9])")


def _spaced(name: str) -> str:
    """*LeftDoor* is *Left door*, and *CAR_COMPACT* is *Car compact*."""
    words = " ".join(_AMERICAN.get(word, word) for word in _CAMEL.sub(
        " ", name).replace("_", " ").lower().split())
    return words[:1].upper() + words[1:]


def vehicle_name(key: str) -> str:
    """One vehicle of a file of many, as the list of objects heads it."""
    return HEADINGS.get(key) or _spaced(key)


def said_of(key: str, label: str, title: str) -> tuple[str, str]:
    """``(heading, row)`` of one part of a car in the list of objects, in a
    player's words. ``key`` is the heading the codec's own words give,
    ``label`` its address in the file, which stays in the row's tooltip, and
    ``title`` the part's name where the file has one."""
    heading = HEADINGS.get(key) or (
        "Shapes" if key.startswith("atomic") else _spaced(key))
    if title and title != label:
        return heading, _spaced(title)
    listed, member = _LISTED.match(label), _MEMBER.match(label)
    if listed:
        what, number, place = listed.groups()
        return heading, "%s %d%s" % (
            _ONE.get(what, "Piece"), int(number) + 1,
            ", place %d" % (int(place) + 1) if place else "")
    if member:                                  # one of a file of vehicles
        return heading, "%s %d%s" % (
            _ONE.get(member[1], _spaced(member[1])), int(member[2]) + 1,
            ", part %d" % (int(member[3]) + 1) if member[3] else "")
    mesh = _MESH.match(label)
    if mesh:
        return heading, "%s %d%s" % (
            "Shape" if mesh[1] == "atomic" else "Part", int(mesh[2]) + 1,
            ", part %d" % (int(mesh[3]) + 1) if mesh[3] else "")
    if label.startswith("GXFIFO +"):            # a DS car
        return heading, "Shape at byte " + label[8:]
    return heading, label[:1].upper() + label[1:]


#: Every tier of a traffic vehicle carries the codec's word for a tier, and the
#: nearest is the vehicle as one drives past it: *far shapes* switched every car
#: of the street off.
NEAR_TIER = ("mpLODObjects[0], the nearest of the vehicle's tiers, which the "
             "game draws up close")
#: Why a level of detail starts hidden beside the thing it stands in for.
FAR_BODY = ("the distant form of the body that is drawn; the game shows one or "
            "the other")
FLAGGED = R.FLAGGED
VISIBLE_STATES = frozenset(R.VISIBLE_STATES)

#: Display order: what the player sees first, then what supports it, then what
#: nobody has classified. ``semantics.explorer.layers._ROLE_ORDER``'s order,
#: read from that module so the two cannot drift.
def _order() -> tuple[str, ...]:
    from semantics.explorer import layers as layers_mod    # noqa: PLC0415
    return tuple(layers_mod._ROLE_ORDER)                   # noqa: SLF001


ROLE_ORDER = _order()


@dataclass(frozen=True)
class RoleSource:
    """Where a role name's taxonomy meaning came from, and how strong it is."""

    authority: str
    grade: str                      # OBS | SUP | INF
    evidence: str


# **Generation 3's three object-role names are the SDK's, and this module
# reads them** (register row RC-V3).
#
# They were spelled here, as `GEN3_ROLES`, with `bodypart -> detachable`
# graded INF by their own author — a classification decision taken in a GUI
# adapter while `semantics/explorer/roles.py` states the rule: *"if a new
# category is needed the taxonomy is where it is argued for"*, and
# `classify.py`'s own docstring says a role comes *"from the array, and from
# nothing else"*. The three rows now live in `classify.BGV_KINDS` beside the
# other seven containers, with the grades and the inferred row's evidence
# carried across verbatim, and this module looks them up exactly as it looks
# up `TRA_KINDS`.
#
# Nothing was strengthened by the move: `bodypart` is still INF and the filter
# still says so on the row (`LayerRow.mapping`, drawn in the tooltip).
# Promotion needs a Generation 3 witness, which is the doctrine's rule and not
# this layer's to waive.

#: What a drawn surface with no role name at all is.
#:
#: `visible` — *"it is what the player sees"* — and it is **corroborated per
#: file** rather than assumed: :func:`layers_for` compares the assignment
#: against the file's own semantic projection, and a scene whose projection
#: says something else is published as a census instead of as switches.
UNROLED = RoleSource(
    "semantics.explorer.roles", "SUP",
    "the scene carries no role for this surface, and it is geometry the codec "
    "put in the drawable scene; the taxonomy's `visible` is 'it is what the "
    "player sees'")

#: The sentence shown when the roles a file states cannot be attached to the
#: meshes SRC draws. It is a real state, not a failure, and naming it beats an
#: empty filter bar.
NOT_KEYED = ("This file states its roles on its structure rather than on the "
             "meshes SRC draws, so there is nothing here to switch. The counts "
             "below are what it holds.")


@dataclass(frozen=True)
class LayerRow:
    """One role present in this file: what it holds and how it is drawn."""

    role: str
    state: str
    objects: int = 0
    placements: int = 0
    triangles: int = 0
    why: str = ""
    grade: str = ""
    authority: str = ""
    evidence: str = ""
    switchable: bool = True
    #: Extra lines the **producer** wrote about what this row holds, one per
    #: line, shown under the reason in the tooltip. Empty for every row built
    #: from placements; the marker row uses it to carry the SDK's per-kind
    #: reader status, so a kind whose reader nothing has located is not
    #: presented beside the six the corona path certainly draws
    #: (register row RC-V17). Nothing here composes a sentence — the SDK's own
    #: sentences arrive whole and are printed whole, because each one carries
    #: the search space that keeps *"not found"* from reading as *"unread"*.
    detail: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return "%s (%s)" % (SAID.get(self.role, (self.role,))[0],
                            format(self.objects, ","))

    @property
    def visible(self) -> bool:
        return self.state in VISIBLE_STATES

    @property
    def dimmed(self) -> bool:
        return self.state == DIMMED

    @property
    def flagged(self) -> bool:
        return self.state == FLAGGED

    @property
    def mapping(self) -> str:
        """How strong the *mapping* is, in the SDK's own words.

        Not the same question as :attr:`why`, which is the taxonomy's reason
        for the default state. This says how the codec's array name was
        attached to a taxonomy role and how sure that attachment is — and it
        is on the row because one of them is **inferred**: Generation 3's
        ``bodypart`` is `detachable` by argument from two sibling generations,
        not from a Generation 3 witness (register row RC-V3), and a filter
        that dims 17 of 33 parts of every car on that argument has to say so
        where a person can read it. The words are
        ``tools.openasset.GRADE_TEXT``'s, so the shell states no grade of its
        own.
        """
        if not self.grade:
            return ""
        word = GRADE_TEXT.get(self.grade, self.grade)
        if self.authority:
            return "role %s (%s): %s" % (word, self.authority, self.evidence)
        return "role %s: %s" % (word, self.evidence)

    @property
    def tooltip(self) -> str:
        """What the switch is for, and how much it holds."""
        bits = []
        if self.placements > self.objects:
            bits.append("%s, drawn %s times" % (
                counted(self.objects, "object"), format(self.placements, ",")))
        if self.triangles:
            bits.append(counted(self.triangles, "triangle"))
        return "\n".join(filter(None, (
            SAID.get(self.role, ("", self.why))[1], " · ".join(bits))))

    @property
    def basis(self) -> str:
        """The taxonomy's word and reason, and what they rest on."""
        head = " · ".join(filter(None, (
            "%s: %s" % (self.role, self.why) if self.why else self.role,
            self.mapping)))
        if not self.detail:
            return head
        return "\n".join([head] + list(self.detail)) if head \
            else "\n".join(self.detail)


@dataclass(frozen=True)
class LayerModel:
    """The whole filter for one scene: its rows, and what it withholds."""

    rows: tuple[LayerRow, ...] = ()
    #: ``{placement index: role}`` — every part, no exceptions. A part with no
    #: row would be invisible to the filter and drawn unconditionally, which is
    #: the shape of the defect this replaced.
    part_role: dict = field(default_factory=dict)
    switchable: bool = True
    note: str = ""
    corroborated: str = ""
    #: What to tell a person when the file's second reader names roles this
    #: one could not attach to a mesh. Empty when the two agree, which is the
    #: normal case; a sentence when they do not, because a filter that is
    #: quietly narrower than the file is the defect this module replaced.
    warning: str = ""
    #: Which row, if any, is the marker channel's — carried **by role**, so a
    #: surface never has to name a taxonomy category to find its own switch.
    #: A surface that asked for ``"effects"`` by name would be spelling a
    #: category the registry is supposed to decide (register row RC-V3's
    #: lesson, applied one table over).
    marker_role: str = ""
    #: The row that switches the file's volumes, by role, or "" where no table
    #: names them: a volume that stands in for surfaces SRC cannot read is all
    #: there is of them, and it is drawn.
    volume_role: str = ""
    #: Whether all this file holds is of kinds that start hidden elsewhere,
    #: and are its subject here: collision alone, a shadow alone.
    alone: bool = False
    #: Is the corroborating parse worth its cost on this file?
    #:
    #: **Only where a part took the unroled path.** Where every placement
    #: carried a role from the codec — a `.bgv`, a `.tra` — the second reader
    #: can only agree, and it costs a full re-parse to do it: measured 1.203 s
    #: on a 30 MiB `.psw` against 0.034 s on a car. So the check runs where it
    #: can change the answer and nowhere else.
    needs_check: bool = False

    @property
    def roles(self) -> tuple[str, ...]:
        return tuple(r.role for r in self.rows)

    def state_of(self, role: str) -> str:
        for row in self.rows:
            if row.role == role:
                return row.state
        return SHOWN

    def default_states(self) -> dict:
        return {r.role: r.state for r in self.rows}

    def visible_parts(self, states: dict | None = None) -> set:
        """Placement indices to draw. View state; nothing is mutated."""
        states = states if states is not None else self.default_states()
        return {index for index, role in self.part_role.items()
                if states.get(role, SHOWN) in VISIBLE_STATES}

    def opening_parts(self, data) -> set:
        """The placements a view of ``data`` opens with: the layers that start
        on, less the second form of what is there already. The view, and every
        export of a file whose view nobody changed, begin from here."""
        every = {part.index for part in data.parts}
        shown = {part.index for part in data.parts if not part.alternate}
        if self.rows:
            shown &= self.visible_parts()
        return shown or every

    def dimmed_parts(self, states: dict | None = None) -> set:
        states = states if states is not None else self.default_states()
        return {index for index, role in self.part_role.items()
                if states.get(role, SHOWN) == DIMMED}

    def markers_visible(self, states: dict | None = None) -> bool:
        """Are the named points drawn? **View state, like every other row.**

        False where the file publishes none, and false by default where it
        does, because `roles.DEFAULTS[EFFECTS]` is HIDDEN. Nothing here
        restates that default — it arrived on the row.
        """
        if not self.marker_role:
            return False
        states = states if states is not None else self.default_states()
        return states.get(self.marker_role,
                          self.state_of(self.marker_role)) in VISIBLE_STATES

    def volumes_visible(self, states: dict | None = None) -> bool:
        """Are the bounding volumes drawn? A box around a car that is there
        to see is one of the shapes the game never draws, and it had no switch
        until 2026-12-23."""
        if not self.volume_role:
            return True
        states = states if states is not None else self.default_states()
        return states.get(self.volume_role,
                          self.state_of(self.volume_role)) in VISIBLE_STATES

    def flagged_parts(self, states: dict | None = None) -> set:
        states = states if states is not None else self.default_states()
        return {index for index, role in self.part_role.items()
                if states.get(role, SHOWN) == FLAGGED}

    def withheld(self, states: dict | None = None) -> str:
        """What is being held back, in words. The incumbent's own sentence."""
        states = states if states is not None else self.default_states()
        parts = []
        for row in self.rows:
            if states.get(row.role, row.state) == HIDDEN and row.objects:
                parts.append("%d %s (%s)" % (row.objects, row.role, row.why))
        return "withheld: " + "; ".join(parts) if parts else ""

    def switched_off(self, states: dict | None = None) -> list[str]:
        """The same for a player, as the switches say it: *collision (49)*."""
        states = states if states is not None else self.default_states()
        return [row.label for row in self.rows if row.objects
                and states.get(row.role, row.state) == HIDDEN]

    def absent(self) -> str:
        """Roles the taxonomy has and this file does not.

        The presentation model asks for this explicitly, because an empty row
        and an absent one say different things.
        """
        have = set(self.roles)
        missing = [r for r in ROLE_ORDER if r not in have]
        if not missing:
            return ""
        return "not present in this file: " + ", ".join(missing)


# ---------------------------------------------------------------- building --
def _tables_for(container: str):
    """``[(table name, table)]`` to search, container's own first.

    **The container decides, because two of them spell one name.**
    ``wheel`` is a key of `RCX_KINDS`, `TRA_KINDS` and `BGV_KINDS`, and the
    three name three different structure members. All three resolve to
    `visible`, so searching in a fixed order gave the right *role* and the
    wrong *reason* — a `.rcx` wheel described by ``mnNumWheels (+64)``, which
    is `.tra`'s field. `classify.CONTAINER_KINDS` is the SDK's own join from a
    container to the table its codec's role names are keys of; where a scene
    does not say which container it came from (a synthetic fixture) the tables
    are searched in turn, which is what this module did for every file before.

    **A track is two files, so a `.psw` scene reads two tables** (register row
    RC-V25). `classify.scene_kinds_for_container` is that list, the container's
    own first: `knowledge.resolve.track_world_scene` merges the sibling
    `.pss`'s objects into the streamed world carrying the role its codec
    attached, and looking those words up in `PSW_KINDS` alone called nine of
    ``EU2.PSW``'s parts *unknown* — flagged as unclassifiable while the SDK had
    classified them. Which tables a joined scene carries is the taxonomy's
    fact, not this module's, so it is asked for rather than spelled here.
    """
    from semantics.explorer import classify                # noqa: PLC0415
    rows = classify.scene_kinds_for_container(container)
    if rows:
        return [("semantics.explorer.classify." + name, table)
                for name, table in rows]
    return [("semantics.explorer.classify." + n, t)
            for n, t in (("TRA_KINDS", classify.TRA_KINDS),
                         ("RCX_KINDS", classify.RCX_KINDS),
                         ("BGV_KINDS", classify.BGV_KINDS))]


def _role_of(part, tables=None) -> tuple[str, RoleSource]:
    """The taxonomy role for one drawn placement, and where it came from."""
    if getattr(part, "unused", False):
        return R.UNUSED, RoleSource(
            "srcsdk.knowledge.resolve.name_viewpoints", "OBS",
            "every unit of the track names the far scenery it shows, and none "
            "names this piece")
    name = (getattr(part, "role", "") or "").lower()
    if not name:
        return R.VISIBLE, UNROLED
    for authority, table in (tables if tables is not None
                             else _tables_for("")):
        rule = table.get(name)
        if rule is not None:
            return rule.role, RoleSource(authority, rule.grade, rule.reason)
    # A name no table knows. **Flagged, never hidden and never silently
    # renamed**: the taxonomy's own rule is that nothing unclassified is
    # dropped, because the result looks like a complete picture.
    return R.UNKNOWN_ROLE, RoleSource(
        "none", "UNK",
        "the scene calls this %r and no classification table in the SDK "
        "names it, so it is shown and marked rather than guessed at" % name)


def _marker_role(container: str, name: str) -> tuple[str, RoleSource]:
    """The taxonomy role for a **marker channel**, through the SDK's registry.

    The same join `_role_of` makes for a drawn placement, over the table that
    classifies what a container declares *beside* its meshes
    (`classify.CONTAINER_EXTRAS`). The codec names the array — ``tags``, for
    `mpaTagPoints` — and the registry says that array is `effects`. This
    module spells neither: a literal ``effects`` here would be register row
    RC-V3 happening a second time, one table over, and the row's default state
    would then be a GUI opinion rather than the taxonomy's.
    """
    from semantics.explorer import classify                  # noqa: PLC0415
    key = (name or "").lower()
    authority, table = classify.extras_for_container(container or "")
    rule = table.get(key) if table is not None else None
    if rule is not None:
        return rule.role, RoleSource(
            "semantics.explorer.classify." + authority, rule.grade,
            rule.reason)
    return R.UNKNOWN_ROLE, RoleSource(
        "none", "UNK",
        "this file publishes points it calls %r and no classification table "
        "in the SDK names it, so they are shown and marked rather than "
        "guessed at" % key)


def _marker_row(data) -> LayerRow | None:
    """The one row for the marker channel, or None where there are none.

    **Its state is the taxonomy's and this module does not know what it is.**
    `roles.DEFAULTS[EFFECTS]` is HIDDEN — *"points, not meshes -- drawing them
    as geometry would be a lie. Shown as markers when enabled"* — and it is
    read here through `R.default_state` exactly as every placement row's is,
    so a change in the taxonomy moves this switch and no edit here is needed.

    ``objects`` is the number of markers, because a marker **is** the object:
    there is no mesh to count once per and no placement multiplier to fold in.
    """
    batch = getattr(data, "markers", None)
    if batch is None or not len(batch):
        return None
    role, source = _marker_role(getattr(data, "container", "") or "",
                               getattr(batch, "role", "") or "")
    detail = [batch.note] if getattr(batch, "note", "") else []
    counts = dict(batch.counts())
    for kind, status, sentence in batch.consumers:
        detail.append("%s (%d): %s — %s"
                      % (kind, counts.get(kind, 0), status, sentence))
    return LayerRow(
        role=role, state=R.default_state(role), objects=len(batch),
        placements=len(batch), triangles=0, why=R.why_default(role),
        grade=source.grade, authority=source.authority,
        evidence=source.evidence, switchable=True, detail=tuple(detail))


def _volume_role(data) -> tuple[str, RoleSource | None]:
    """The one taxonomy role of every volume of the file, or ``""`` where the
    container's table does not name them all alike."""
    from semantics.explorer import classify                  # noqa: PLC0415
    authority, table = classify.extras_for_container(
        getattr(data, "container", "") or "")
    rules = [(table or {}).get(getattr(volume, "role", ""))
             for volume in getattr(data, "volumes", ()) or ()]
    if not rules or None in rules or len({rule.role for rule in rules}) > 1:
        return "", None
    return rules[0].role, RoleSource("semantics.explorer.classify." + authority,
                                     rules[0].grade, rules[0].reason)


def layers_for(data, semantic_roles: dict | None = None) -> LayerModel:
    """The role filter for one :class:`SceneData`.

    ``semantic_roles`` is the file's own semantic projection as
    ``{role: mesh count}`` — :func:`semantic_census`. It is used only to
    corroborate: it never overrides an assignment, because it is a projection
    of the same file through a different reader and the two do not share mesh
    identity. What it can do is say whether the two agree, and that is written
    into ``corroborated`` for a reader to check.
    """
    if data is None:
        return LayerModel()
    marker_row = _marker_row(data)
    if not getattr(data, "parts", ()):
        # No surfaces is not no content. A file that publishes only markers
        # still gets its one switch, and its default is still the taxonomy's.
        return LayerModel(
            (marker_row,) if marker_row else (),
            marker_role=marker_row.role if marker_row else "")
    part_role: dict = {}
    sources: dict = {}
    unroled = False
    objects: collections.Counter = collections.Counter()
    placements: collections.Counter = collections.Counter()
    triangles: collections.Counter = collections.Counter()
    meshes_seen: dict = {}
    tables = _tables_for(getattr(data, "container", "") or "")
    #: Roles some part of this file itself has; the others came with a file
    #: joined to it, which the semantic projection of this one cannot name.
    own: set = set()
    for part in data.parts:
        role, source = _role_of(part, tables)
        if role == R.LOD and part.vehicle and not part.distant:
            role, source = R.VISIBLE, replace(source, evidence=NEAR_TIER)
        if source is UNROLED or not tables or source.authority == tables[0][0]:
            own.add(role)
        unroled = unroled or source is UNROLED
        part_role[part.index] = role
        sources.setdefault(role, source)
        placements[role] += 1
        triangles[role] += int(getattr(part, "triangles", 0) or 0)
        # Objects are counted once per mesh, never once per placement: the
        # wheel is one mesh drawn four times, and folding the multiplier into
        # the count is the thing the presentation model forbids.
        key = (role, getattr(part, "mesh_index", part.index))
        if key not in meshes_seen:
            meshes_seen[key] = True
            objects[role] += 1

    volume_role, source = _volume_role(data)
    if volume_role:
        sources.setdefault(volume_role, source)
        objects[volume_role] += len(data.volumes)
        placements[volume_role] += len(data.volumes)

    # A Burnout 1 car holds its body and the body's distant form, one atomic
    # each, in the same place. The far one is an alternative, so it waits
    # behind its switch while the near one is there to see. So do the distant
    # models of a Burnout 1 traffic library.
    both_bodies = {"body", "body_lod"} <= {
        str(getattr(p, "role", "") or "") for p in data.parts} or any(
            part.vehicle and part.distant for part in data.parts)
    rows = []
    for role in ROLE_ORDER:
        # The marker channel's row is built from the marker batch, not from
        # the placements: its objects are points and it has no mesh, no
        # placement index and no triangle. It sits in the taxonomy's own
        # display order all the same, which is why this is inside the loop.
        if marker_row is not None and marker_row.role == role:
            rows.append(marker_row)
            continue
        if not objects.get(role):
            continue
        source = sources.get(role, UNROLED)
        state, why = R.default_state(role), R.why_default(role)
        if role == R.LOD and both_bodies:
            state, why = R.HIDDEN, FAR_BODY
        if role == getattr(data, "subject", ""):
            state, why = R.SHOWN, "the opened file is about it"
        rows.append(LayerRow(
            role=role, state=state, objects=objects[role],
            placements=placements[role], triangles=triangles[role],
            why=why, grade=source.grade,
            authority=source.authority, evidence=source.evidence,
            switchable=True))
    if marker_row is not None and marker_row.role not in ROLE_ORDER:
        rows.append(marker_row)
    # A role starts hidden so as not to cover the model. Where nothing else is
    # there it is the model, and the view opened empty (2026-12-13).
    drawn = [row for row in rows if row is not marker_row]
    alone = bool(drawn) and all(
        R.default_state(row.role) == HIDDEN for row in drawn)
    if drawn and not any(row.visible for row in drawn):
        rows = [row if row is marker_row else
                replace(row, state=SHOWN, why="this file holds nothing else")
                for row in rows]

    checked = _corroborate([r for r in rows if r is not marker_row],
                           semantic_roles, own)
    warning = ""
    if semantic_roles and checked.startswith("the two readers disagree"):
        missing = sorted({role for role, count in semantic_roles.items()
                          if count} - {r.role for r in rows})
        if missing:
            # **The corroboration is used, not only reported.** On a Burnout 1
            # or 2 `.rcx` the semantic projection names `shadow` and
            # `detachable` and the drawn meshes carry no role at all, so this
            # filter calls all 34 of them `visible` and draws the shadow shell
            # the incumbent hides. Saying so is the difference between a
            # narrower filter and a filter that is wrong without admitting it.
            warning = ("this file also states %s, and the SDK does not attach "
                       "those to the meshes it draws — so they are not "
                       "switchable here and the %s geometry is being drawn"
                       % (" and ".join(missing), " and ".join(missing)))
    return LayerModel(tuple(rows), part_role, True, corroborated=checked,
                      warning=warning, needs_check=unroled,
                      marker_role=marker_row.role if marker_row else "",
                      volume_role=volume_role, alone=alone)


def _corroborate(rows, semantic_roles, own=None) -> str:
    """Whether the file's own semantic projection agrees about the roles.

    Not a gate. The two readers do not share mesh identity, so a disagreement
    is a fact to report rather than grounds to overrule an assignment made from
    the extras the SDK attached to the meshes actually drawn.

    ``own`` is the roles the file itself brought. A track is drawn with the
    files beside it, and the projection reads this one alone, so a role only a
    joined file has is no disagreement.
    """
    if not semantic_roles:
        return "not checked: this file produced no semantic projection"
    mine = {r.role for r in rows if own is None or r.role in own}
    theirs = {role for role, count in semantic_roles.items() if count}
    if not theirs:
        return ("the semantic projection carries no meshes for this file, so "
                "it has nothing to corroborate; the roles above are the ones "
                "the SDK attached to the meshes SRC draws")
    if mine == theirs:
        return "corroborated: the semantic projection names the same roles"
    only_mine = sorted(mine - theirs)
    only_theirs = sorted(theirs - mine)
    bits = []
    if only_mine:
        bits.append("only here: %s" % ", ".join(only_mine))
    if only_theirs:
        bits.append("only in the semantic projection: %s"
                    % ", ".join(only_theirs))
    return "the two readers disagree — " + "; ".join(bits)


def semantic_census(path: str) -> dict:
    """``{taxonomy role: meshes}`` from the file's own semantic projection.

    Read for corroboration only, and it costs a second parse — so a caller runs
    it on a worker, or not at all. Returns ``{}`` for anything that does not
    project, which is a normal answer rather than a failure.
    """
    if not path:
        return {}
    try:
        from semantics.explorer import build as sbuild      # noqa: PLC0415
        from semantics.explorer import layers as layers_mod  # noqa: PLC0415
        from srcsdk.core import openable                    # noqa: PLC0415
        scene = sbuild.build_scene(path, openable.read_bytes(path))
        if scene is None:
            return {}
        counted = layers_mod.LayerSet(scene)
    except Exception:                                        # noqa: BLE001
        return {}
    return {role: counted.meshes.get(role, 0) for role in counted.roles}
