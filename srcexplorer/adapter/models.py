"""EXPLORE surface. The entities as the shell sees them — frozen, plain, framework-free.

Every field is a plain Python value (str, int, float, bool, None, tuple, or
another dataclass here), so a Qt item model, a JSON fixture, and a unit test
can all consume the same object without touching ``srcsdk``. The backend
objects these are projected from stay inside ``session``/``tasks_inspect``;
a widget never sees an ``OpenAsset``.

Names follow PRODUCT_MODEL.md §2: GameSource, Container (``ContainerLevel``),
Asset (``AssetView``), plus the state-bearing rows (``Health``,
``ReadinessRow``, ``Obstacle``), the build identity (``BuildRefView``), and
the explained condition (``DiagnosisView``).
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any

from .. import surface


def as_dict(obj: Any) -> Any:
    """A JSON-ready dict for any model here (nested models included)."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: as_dict(getattr(obj, f.name))
                for f in dataclasses.fields(obj)}
    if isinstance(obj, (list, tuple)):
        return [as_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): as_dict(v) for k, v in obj.items()}
    return obj


# ----------------------------------------------------------- identity ------
@dataclass(frozen=True)
class BuildRefView:
    """``core.buildid.BuildRef`` as a value: what is *known*, never filled in."""

    title: str = ""
    platform: str = ""
    region: str = ""
    identifier: str = ""
    build_type: str = ""
    build: str = ""
    canonical: str = ""
    build_label: str = ""
    sha256: str = ""
    release: str = ""
    complete: bool = False
    missing: tuple[str, ...] = ()
    #: ``compose.build_line`` — the one line for a person.
    line: str = "unidentified build"
    #: ``platform`` as a person writes it: *PS2*, *Xbox 360*.
    platform_label: str = ""
    #: ``region`` as a person writes it, or ``""``: *Korea*, *Asia*, *PAL*.
    region_label: str = ""


@dataclass(frozen=True)
class Health:
    """``knowledge.sourcehealth.Health`` plus its user word (PRODUCT_MODEL §5.2)."""

    state: str
    user_word: str | None
    sentence: str
    build: str = ""
    serial: str = ""
    region: str = ""
    label: str = ""
    checked: int = 0
    differing: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    scope: str = ""
    seconds: float = 0.0
    #: What the verdict was measured against: ``"retail"``, ``"held copy"``
    #: (a prototype's or a demo's held copy), or ``""`` (nothing compared).
    reference: str = ""
    classification: str = ""
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class GameSource:
    """A disc image or an extracted folder, identified cheaply (map §4.2).

    ``kind`` is ``"disc"`` or ``"folder"`` (``model.gamesource.describe``);
    ``""`` with a ``reason`` when the path is neither. ``health`` is ``None``
    until ``Session.check_health`` has run on a worker — it is a measurement,
    not a default.
    """

    path: str
    kind: str
    label: str
    build: BuildRefView
    identity_line: str
    reason: str = ""
    serial: str = ""
    volume_id: str = ""
    container: str = ""
    filesystems: tuple[str, ...] = ()
    authored: bool = False
    walkable: bool = True
    #: What this source can be built into, and why not. Both are the author
    #: surface's answer (``authoring.backend.pipeline``) and ``""`` without it.
    pipeline_target: str = ""
    pipeline_reason: str = ""
    health: Health | None = None
    seconds: float = 0.0
    #: ``v1.00`` and ``v2.00`` of one disc, each a game folder of its own.
    versions: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        """What serializes work per source: the host path, normalized."""
        return self.path.replace("\\", "/").lower()


# ---------------------------------------------------------- containers -----
@dataclass(frozen=True)
class ContainerLevel:
    """One level of the chain the user is inside (``Explorer.ContextLevel``).

    ``locator`` is this container's own address; ``key`` the child selected
    inside it (``""`` at the innermost level); ``resolver`` the vocabulary that
    addresses its members; ``walkable`` is P2 — whether that resolver draws a
    ``/`` tree. Outermost first in a chain.
    """

    locator: str
    label: str
    key: str = ""
    resolver: str = ""
    walkable: bool = False


@dataclass(frozen=True)
class ChildRow:
    """One row of a container listing.

    ``opens`` is P4: a member may be listed and still have no bytes
    (``core.locator.Member.opens``). ``display`` is what a person reads
    (the game's own car name where one is known); ``name`` is the file name;
    ``identity`` is the id every refusal and disc path uses (``MSCLCAR1``).
    """

    locator: str
    name: str
    display: str
    kind: str                     # dir | file | member
    size: int | None = None
    opens: bool = True
    identity: str = ""
    detail: str = ""
    internal_path: str = ""
    container: str = ""


# --------------------------------------------------------------- asset -----
@dataclass(frozen=True)
class AssetIdentity:
    sha256: str = ""
    short: str = ""
    size: int = 0
    ext: str = ""
    platform: str = ""
    source: str = ""


@dataclass(frozen=True)
class DiagnosisView:
    """``core.diagnostics.Diagnosis`` as a value, plus its user word."""

    title: str
    what: str
    severity: str
    user_word: str | None = None
    limitation: str = ""
    unlocks: str = ""
    detail: str = ""

    @property
    def text(self) -> str:
        """The prose the Validation pane prints (``Diagnosis.text``)."""
        parts = [self.what]
        if self.limitation:
            parts.append("Current limitation: " + self.limitation)
        if self.unlocks:
            parts.append("Once that is implemented: " + self.unlocks)
        if self.detail:
            parts.append("Technical detail: " + self.detail)
        return "\n\n".join(parts)


@dataclass(frozen=True)
class ValidationSummary:
    """Counts only; the rows come from ``tasks_inspect.validation_rows``."""

    has_report: bool
    ok: bool | None
    errors: int = 0
    warnings: int = 0
    infos: int = 0
    subject: str = ""
    user_word: str | None = None
    stats: tuple[tuple[str, str], ...] = ()
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class PreviewSummary:
    """Which previews the open produced, without any of their bytes."""

    kinds: tuple[str, ...] = ()
    scene_meshes: int = 0
    scene_vertices: int = 0
    scene_triangles: int = 0
    scene_bounds: tuple[tuple[float, float, float], ...] = ()
    image_tracks: int = 0
    images: tuple[tuple[str, int, int], ...] = ()   # (label, width, height)
    audio_tracks: int = 0
    audio_playable: int = 0
    video_tracks: int = 0
    extents: int = 0
    decoded_records: bool = False
    database_editable: bool = False


@dataclass(frozen=True)
class CapabilityRow:
    """One of ``codecs.base.ASSET_CAPABILITIES`` measured on this file."""

    name: str
    state: str                    # present | partial | absent | unknown
    user_word: str | None
    reason: str = ""
    measured: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class VerbRow:
    """``core.verbs.Verdict`` for the codec: can a *user* reach the verb."""

    verb: str
    state: str                    # exposed | sdk-only | blocked | n/a
    user_word: str | None
    why: str = ""
    quality: str = ""
    evidence: str = ""
    scope: str = ""


@dataclass(frozen=True)
class AssetView:
    """One opened thing and everything phase 1 could say about it.

    ``phase`` is 1 after ``OpenAsset`` and 2 once the worker's enrichment has
    been merged (relations, materials, explanation). ``chain`` is the container
    context this asset sits in, outermost first. ``route`` is ``"asset"``,
    ``"image"`` (a disc opened as a browsable container), or ``"executable"``.
    """

    locator: str
    file_name: str
    display_name: str
    route: str
    codec: str | None
    kind_label: str               # OpenAsset.format_label — content first
    declared_label: str
    detected_label: str
    confidence_text: str
    agreement: str
    concerns: tuple[tuple[str, str], ...]
    identity: AssetIdentity
    source_line: str
    build: BuildRefView | None
    chain: tuple[ContainerLevel, ...]
    facets: tuple[str, ...]
    openable: bool
    is_parent_context: bool
    member_tree: bool
    has_structure: bool
    member_count: int
    previews: PreviewSummary
    validation: ValidationSummary
    notes: tuple[DiagnosisView, ...]
    headline: DiagnosisView | None
    capabilities: tuple[CapabilityRow, ...]
    #: ``tools.openasset.capability_line`` verbatim: the verbs and nothing
    #: else. The codec's own name is **not** in it (RC-C23) — it is an
    #: identity, ``codec`` above already carries it, and a surface that
    #: appends it does so because it chose to.
    capability_line: str
    verbs: tuple[VerbRow, ...]
    outline_nodes: int
    phase: int = 1
    seconds: float = 0.0
    enrichment: Enrichment | None = None
    content_family: str = ""       # authoritative content subsystem, when measured
    #: The car or the track this file belongs to, by the name the game gives it
    #: (``tasks_entities.subject_of``), or ``""``.
    subject: str = ""
    #: What the file is for there (``tasks_entities.purpose``), as the list of
    #: the car's or the track's files says it, or ``""`` without a subject.
    purpose: str = ""

    @property
    def tab(self) -> str:
        """What a tab or a list calls this file. Both names: a car's page has
        the car's, and six tracks have a ``STREAMED.DAT``."""
        return "%s · %s" % (self.subject, self.file_name) \
            if self.subject else ""


@dataclass(frozen=True)
class MaterialBinding:
    """``knowledge.resolve.Binding`` — is this material textured, and by what."""

    material: str
    #: ``bound``, ``listed``, ``missing``, ``unnamed``, or one of the three the
    #: game draws with no texture: ``untextured``, ``collision``, ``shadow``.
    state: str
    source: str = ""
    width: int = 0
    height: int = 0
    why: str = ""


@dataclass(frozen=True)
class Enrichment:
    """Phase 2 of an open: what the knowledge joins added (map §4.1)."""

    locator: str
    facets_added: tuple[str, ...]
    #: The other files of its car or its track (``tasks_entities.companions``).
    relations: int
    materials: tuple[MaterialBinding, ...]
    explanation: bool
    seconds: float


# ----------------------------------------------------------- readiness -----
@dataclass(frozen=True)
class Obstacle:
    """``knowledge.workflow.Obstacle`` as a value."""

    code: str
    tier: str
    summary: str
    remedy: str = ""
    stage: str = ""
    action: str = ""
    user_word: str | None = None


@dataclass(frozen=True)
class ReadinessRow:
    """READY / NOT READY — reason — next action, per stage (BRIEF 23).

    ``state`` is one of the twelve user words; ``backend_state`` the word it
    was mapped from; ``sentence`` the backend's own sentence.
    """

    step: str
    label: str
    state: str | None
    backend_state: str
    sentence: str
    next_action: str = ""
    obstacles: tuple[Obstacle, ...] = ()
    #: Part 2 (map §4.4). ``next_action`` is the backend's own route key
    #: (``Obstacle.action``, a readiness step, a control's label);
    #: ``action_target`` is what that action fills — a spec key, a path, or
    #: the control it turns on. ``origin`` names which of the five sources
    #: produced the row; ``blocks`` is False for a row that gates one
    #: control rather than the build; ``primary`` marks the first gap.
    action_target: str = ""
    origin: str = ""
    control: str = ""
    blocks: bool = True
    primary: bool = False


# --------------------------------------------------------------- rows ------
@dataclass(frozen=True)
class StructureRow:
    """One outline node, flattened for a tree model (parent ids, depth)."""

    id: int
    parent: int
    depth: int
    label: str
    kind: str
    grade: str
    grade_text: str
    offset: int | None = None
    size: int | None = None
    detail: str = ""
    claim: str = ""
    children: int = 0


@dataclass(frozen=True)
class MetadataRow:
    field: str
    value: str


@dataclass(frozen=True)
class ValidationRow:
    severity: str
    code: str
    message: str
    where: str = ""
    claim: str = ""
    user_word: str | None = None


@dataclass(frozen=True)
class EvidenceRow:
    id: str
    statement: str
    grade: str
    grade_text: str
    builds: tuple[str, ...] = ()
    evidence: str = ""
    reproduce: str = ""
    tier_name: str = ""
    witnesses: tuple[str, ...] = ()


@dataclass(frozen=True)
class FormatRow:
    """``core.formats.Format`` — the Supported formats table."""

    ext: str
    label: str
    subsystem: str
    grade: str
    codec: str | None
    note: str


@dataclass(frozen=True)
class CodecRow:
    name: str
    ext: tuple[str, ...]
    title: str
    concept: str
    platform: str
    round_trip_proven: bool
    member_tree: bool
    capabilities: str

    writer_scope: str = ""


@dataclass(frozen=True)
class ReleaseCapabilityRow:
    """A capability this build's SDK has that no control in this release reaches.

    Register rows **RC-C15 / D-3 / RC-C24**, decision question 1, default HIDDEN.
    The one such capability today is *Edit values* — Burnout 2 handling — and
    the register's decision is that the alpha surface does not draw the pane
    and the product **says so** instead of being silent about it: "the release
    unit outranks the code state; the stale reason is reported, not silently
    overruled".

    ``name`` is the register's own label, ``what`` is the SDK's line for the
    capability, ``sentence`` is ``vocab``'s, and ``measured`` is what the SDK
    answered here and now — so a build that really does withhold the provider
    draws a different row rather than the same one.
    """

    name: str
    what: str
    user_word: str | None
    sentence: str
    measured: str = ""


@dataclass(frozen=True)
class HelpDoc:
    """One guide and where it is (map §2.29)."""

    kind: str                     # guide, or a kind another surface adds
    title: str
    filename: str
    path: str
    exists: bool
    number: str = ""
    promise: str = ""
    #: The reading path it is on (``tasks_learning.collections``).
    path_key: str = ""
    surface: str = surface.EXPLORE


@dataclass(frozen=True)
class RecentItem:
    """``core.settings.RecentEntry`` plus what would explain its absence."""

    locator: str
    label: str
    detail: str
    exists: bool
    reachable_root: str
    #: When this file was last opened — ``"YYYY-MM-DDTHH:MM:SS"`` local, the
    #: spelling ``core.settings`` writes and ``model/vehicleproject`` writes,
    #: so two dates in one product read alike (RC-C19).
    #:
    #: **Empty means never recorded, not "a long time ago".** A row written
    #: before the column existed keeps its place in the list and has no time;
    #: a *when* column draws that difference rather than inventing a date.
    when: str = ""


@dataclass(frozen=True)
class Identity:
    """``Session.identity_of`` — what a path is, decided without hashing it whole."""

    path: str
    kind: str                     # image | executable | folder | asset | missing
    line: str
    build: BuildRefView | None
    build_root: str = ""
    health_available: bool = False
    digests_available: bool = False
    seconds: float = 0.0


@dataclass(frozen=True)
class LogRecord:
    when: float
    category: str
    message: str
    detail: str = ""


@dataclass(frozen=True)
class DiagnosticBundle:
    path: str
    bytes: int
    over_target: bool
    files: tuple[str, ...] = field(default_factory=tuple)
