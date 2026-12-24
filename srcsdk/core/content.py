"""
srcsdk.core.content — what is available, independent of how it arrived.

    content = Content.of(asset=a, executable=x, build=b)
    if content.has("image"): ...

**A view should exist because data exists.** Not because a file was opened, not
because another tab was visited, not because a parser happened to populate one
object. The Explorer was gating tabs on *"is there an asset?"* and
*"did previews come back?"* — application state — which is why Capabilities,
Research and Corpus stayed enabled with nothing behind them, and why opening any
executable lit almost every tab regardless of content.

This module is the answer to one question, asked once:

    what do we actually have?

Facets, and nothing else
------------------------
A `Content` exposes **facets** — named, boolean-answerable, and closed. A facet
is present when there is something to show, and absent otherwise. There is no
`is_xbe`, no `is_iso`, no `path.endswith`; a facet never encodes where the data
came from, because every consumer of this module is forbidden from caring.

    bytes         raw binary exists
    executable    a loaded, platform-neutral executable
    filesystem    a container with entries inside it
    metadata      a structural outline
    image         at least one decodable raster
    audio         at least one decodable track
    scene         renderable geometry, or volumes to draw
    video         a decodable video stream
    validation    a validation report was produced
    evidence      graded evidence rows exist
    capabilities  at least one capability was *measured*
    research      authored research refers to this
    corpus        this object belongs to a known corpus build

**`capabilities` is measured, not assumed.** A capability report that exists but
contains nothing is absence, and the tab must be disabled — otherwise the user
opens it to find out that nothing was checked, which is exactly the state this
model exists to make visible.

Closing
-------
There is no `clear()`. Closing is `content = None`, and every view re-derives
from that. Manually clearing widgets is how stale state survives: one widget is
always forgotten, and it is never the same one twice.

Stdlib-only.
"""
import collections

#: `outline.CONTAINER`, mirrored rather than imported: `core.outline` is a leaf
#: and importing it here would put a cycle in two modules the Explorer loads
#: first. `tests/test_content.py` asserts the two agree — the same arrangement
#: `graph/schema.py` uses to mirror the provenance grades.
CONTAINER_KIND = "container"

#: Every facet, in a fixed order. Closed on purpose — a closed set can be
#: enumerated, counted, and told what it does not contain.
FACETS = (
    "bytes", "executable", "filesystem", "metadata", "image", "audio",
    "scene", "video", "text", "validation", "evidence", "capabilities", "research",
    "corpus", "relations", "explanation",
)


class Content(object):
    """What is available about one opened thing. Immutable once built."""

    __slots__ = ("_facets", "path", "label", "asset", "executable", "build",
                 "_detail", "_relations", "_role", "_members")

    def __init__(self, facets, path="", label="", asset=None, executable=None,
                 build=None, detail=None, relations=None):
        self._facets = frozenset(f for f in facets if f in FACETS)
        self.path = path
        self.label = label
        self.asset = asset
        self.executable = executable
        self.build = build
        #: `{} if detail is None` and **not** `detail or {}`: the old spelling
        #: silently substituted a fresh dict for an EMPTY one, so a builder
        #: that constructed first and added its absence sentences after —
        #: which is what `of` and `enrich` do — kept them only when the dict
        #: had already had something in it. A non-empty dict was aliased and
        #: an empty one was not, which is the shape of a defect that appears
        #: on the one content nothing else had anything to say about.
        self._detail = {} if detail is None else detail
        self._relations = relations
        self._role = None
        self._members = None

    # -- what kind of thing is this? --------------------------------------
    @property
    def role(self):
        """`core.role.Role` — the game, or something that explains the game.

        Computed once and cached. Views that list things use it to keep the
        two apart: a person browsing textures must not be shown link maps, and
        a person opening a model must still get everything DWARF can tell them.
        """
        if self._role is None:
            from . import role as role_mod
            self._role = role_mod.of_content(self.path, self.executable,
                                             self.asset)
        return self._role

    def relations(self):
        """The `knowledge.relations.RelationIndex` for this content.

        Built lazily and cached, because most views never ask and building it
        parses siblings. `Content.enrich(relations=...)` takes a prepared
        index from a caller that already has one.
        """
        if self._relations is None:
            self._relations = _build_relations(self)
        return self._relations

    @property
    def built_relations(self):
        """The index if somebody has built it, else `None`. For a caller that
        can answer without one and must not wait for it: a picture of a car
        needs 0.4 s and the index of its folder took 2.3."""
        return self._relations

    def about(self, ref=None):
        """Every `Link` touching this content, or touching `ref`."""
        idx = self.relations()
        if ref is None:
            ref = self_ref(self)
        return idx.about(ref) if ref is not None else []

    # -- the question every view asks -------------------------------------
    def has(self, facet):
        return facet in self._facets

    # -- membership: P1-P4 kept apart -------------------------------------
    #
    # `CONTAINER_LOCATOR_ARCHITECTURE.md` §1 names four properties that one
    # property used to answer at once, and §3.6 splits them here. The order
    # below is the dependency order: what a codec DECLARES (P3), whether a
    # declared member has bytes (P4), whether the members form a tree (P2),
    # and last — deliberately last, and consulted by nothing that decides
    # anything — how the codec chose to DRAW itself (P1).
    #
    # **`is_container` was deleted 2026-09-03 (stage 3), and its two readings
    # are kept here because both were shipped in one day.** It read
    # `outline.kind == CONTAINER and bool(children)` — generalised from three
    # samples, `STATIC.DAT` (8 children), `GLOBAL.TXD`, and `CAR1.BGV`
    # (container kind, zero children, correctly excluded). A sweep of 26 codec
    # families the same day found **24 draw a container-kind root with
    # children**: `.PNG` (5), `.PCF` (11), `.BCD` (3), `.IVS` (2), `.RWS` (1),
    # and one `.psw` world with 1,201 container-kind nodes — while
    # `rwaudiobank`, a bank of waves and the most member-like content in the
    # table, draws a **leaf** root. The kind is uncorrelated with membership in
    # both directions. The cost was live: opening a loose `.PNG` after a disc
    # replaced the disc as the parent context and blanked the Disc pane.
    #
    # It was then rewritten the same day to `bool(codec.container_members)` —
    # right in shape and wrong in name: it asked for an attribute no codec
    # defines (`Codec` declares `members`), so it was False for `txd` and
    # `gen2static`, which by then DID declare members. A property that answers
    # "no" for every codec is indistinguishable from a correct one until a
    # codec opts in, which is why it survived a green suite.
    #
    # Neither reading survives, and neither name does: the parent-context test
    # is `is_parent_context` below, and the display fact is `has_structure`,
    # which nothing is allowed to gate on.

    @property
    def members(self):
        """P3 — the codec's **declared** addressable children. `()` by default.

        Asks `asset.codec.members(asset.model)`, per §4: membership is a codec
        declaration and is never inferred from an outline. A codec that
        declares nothing has no members, whatever it draws, and `.BGV` is a
        leaf by construction rather than by child count.

        Computed once and cached, and it never raises — a producer that has not
        been converted contributes nothing, which is the rule every probe in
        this module follows.

        **A disc image's members are not here**, and that is not an omission:
        they are declared by a *storage* resolver (`core.discfs.DiscResolver`),
        which is addressed by host path rather than by a parsed model, and
        enumerating them is a walk of every directory record. `is_parent_context`
        below asks the `filesystem` facet for that half instead of paying a
        798-entry walk to answer a boolean.
        """
        if self._members is None:
            self._members = self._declared_members()
        return self._members

    def _declared_members(self):
        codec = getattr(self.asset, "codec", None)
        model = getattr(self.asset, "model", None)
        if codec is None or model is None:
            return ()
        declare = getattr(codec, "members", None)
        if not callable(declare):
            return ()
        try:
            return tuple(declare(model))
        except Exception:                                    # noqa: BLE001
            return ()

    @property
    def is_parent_context(self):
        """P3 ∧ P4 — can something be opened *out of* this content?

        **This is the parent-context test, and it is the only one.** §1: *"a
        thing is a parent context for the Explorer iff P3 ∧ P4 ∧ at least one
        member opens"*.

        The `filesystem` facet is the storage half of that. §1 states the
        dependency order **P2 ⊂ P3**: a content whose entries can be
        enumerated is addressable and openable by construction, and its
        membership is declared by `core.discfs.DiscResolver` rather than by a
        codec — so a codec-only reading would answer *"no members"* for the one
        container this SDK has always been able to walk, and opening a file out
        of a disc would discard the disc. That is the defect the disc fix
        cured; it is not reintroduced here by omission.

        §6 row 7 states this as `is_parent_context ⇔ any(m.opens for m in
        members)`. The equivalence holds over the model's members, which
        include a storage resolver's; it does not hold over `Content.members`,
        which is the codec half only. Noted rather than silently narrowed.
        """
        if self.has("filesystem"):
            return True
        return any(getattr(m, "opens", False) for m in self.members)

    @property
    def member_tree(self):
        """P2 — do the members form a `/`-separated tree a Disc pane can draw?

        The resolver's `tree`, reached through the codec's `member_tree`
        declaration (§4) — and True for a filesystem, whose resolver is the
        disc's and whose `tree` is True. False for both codecs that
        participate today: a `.TXD`'s textures are indexed, not foldered.
        """
        if self.has("filesystem"):
            return True
        return bool(getattr(getattr(self.asset, "codec", None),
                            "member_tree", False))

    @property
    def has_structure(self):
        """P1 — does the outline root have sub-rows? **A DISPLAY FACT ONLY.**

        `outline.kind` is a *grouping* kind: it says how a codec author chose
        to draw a tree, and 24 of 26 families draw a container-kind root with
        children. It says nothing about whether those children are separately
        addressable, and it must never gate a parent context, a Disc pane, or
        anything else that decides where the user is. Use `is_parent_context`.

        It is kept because §3.6 keeps P1 — a surface that wants to say *"this
        file has an inner structure to look at"* is asking a real question —
        and it is named `has_structure` so that nobody can mistake it for
        `is_container` again. `tests/test_content.py` asserts that the
        Explorer does not consult it.
        """
        outline = getattr(self.asset, "outline", None)
        if outline is None:
            return False
        return (getattr(outline, "kind", "") == CONTAINER_KIND
                and bool(getattr(outline, "children", ())))


    def facets(self):
        return tuple(f for f in FACETS if f in self._facets)

    def why_not(self, facet):
        """Why a facet is absent, in words. Never a bare False.

        A disabled tab that cannot say why is indistinguishable from a broken
        one, and this is what the Explorer puts in the status bar when a user
        asks.
        """
        if self.has(facet):
            return ""
        return self._detail.get(facet) or _ABSENT.get(
            facet, "no %s in this content" % facet)

    def detail(self, facet):
        return self._detail.get(facet, "")

    def __repr__(self):
        return "<Content %s [%s]>" % (self.label or self.path or "?",
                                      " ".join(self.facets()))

    # -- construction ------------------------------------------------------
    #
    # **Two halves and one composition** (register RC-C17). `of` used to be
    # one function, and the Qt adapter -- which opens a file on a worker in
    # two phases, because building the relation index parses every sibling
    # and a landing view must not wait for it -- could not call half of it.
    # So it reimplemented the first half out of six private probes and the
    # second half out of three more: fifteen private-symbol dependencies, and
    # a second place where a facet is decided. The halves are named here
    # instead, `of` is their composition, and the probes go back to being
    # private.
    #
    #   Content.phase1(asset=a, path=p)     what one opened thing says
    #   content.enrich()                     what the files beside it say
    #   Content.of(...)                      both, for a caller with no phases
    @classmethod
    def of(cls, asset=None, executable=None, build=None, path="", label=""):
        """Derive the facets from whatever the SDK produced.

        Deliberately tolerant: every probe is a `getattr` with a default, so a
        producer that has not been converted to the neutral model yet
        contributes *nothing* rather than raising. A missing facet is then an
        honest report of missing integration, which is the state the audit in
        `PLATFORM_NEUTRALITY.md` §7 needs to be able to see.

        `phase1` then `enrich`, with nothing between them: a caller that wants
        the whole answer in one call gets exactly what the two halves produce,
        which is what makes them safe to call separately.
        """
        return cls.phase1(asset=asset, executable=executable, build=build,
                          path=path, label=label).enrich()

    @classmethod
    def phase1(cls, asset=None, executable=None, build=None, path="",
               label="", corpus=True, research=True):
        """Everything derivable from the opened thing itself.

        No sibling is read, no relation index is built, no knowledge registry
        is consulted about the format: those are :meth:`enrich`. This is the
        half a surface can afford between a click and a first paint (measured
        by the Qt adapter at ~0.13 s for a car, against seconds for the whole).

        `corpus` and `research` are switches rather than facts about the
        arguments, because *"has nobody looked, or did nobody ask?"* are
        different questions and only the caller knows which one it is in.
        The Qt adapter turns both off: its probes open the checkout's research
        store, which is a developer's data and not the product's, so a facet
        derived from it would say *this content is in no corpus* on a machine
        that simply does not carry the corpus. **Off means the probe did not
        run**, so neither the facet nor an absence sentence is produced, and
        `why_not` falls back to the general one — a facet that was never
        measured must not be reported as measured-absent
        (`absence-is-not-measurement`).
        """
        facets, detail = set(), {}

        if asset is not None:
            if getattr(asset, "blob", b""):
                facets.add("bytes")
            if getattr(asset, "outline", None) is not None:
                facets.add("metadata")
            elif _identified(asset):
                # **An identification is metadata.** A file no codec claims
                # still has facts: what its name says, what its bytes are, how
                # many checks that rests on and which ones. Gating Metadata on
                # a codec's outline meant the disguised files — the ones a
                # user most needs the answer for — were the ones that could
                # not show it, because content dispatch had correctly refused
                # to hand them to the codec their extension named.
                facets.add("metadata")
            else:
                detail["metadata"] = ("no codec produced a structural outline "
                                      "for this content")
            if getattr(asset, "report", None) is not None:
                facets.add("validation")

            previews = getattr(asset, "previews", None) or {}
            for facet, kind in (("image", "IMAGE"), ("audio", "AUDIO"),
                                ("video", "VIDEO"), ("text", "TEXT")):
                items = _preview(previews, kind)
                if facet == "image":
                    items = [t for t in items if getattr(t, "viewable", True)]
                if items:
                    facets.add(facet)
            scene = _preview_one(previews, "SCENE")
            volumes = _preview(previews, "EXTENTS")
            if (scene is not None and getattr(scene, "meshes", None)) or volumes:
                facets.add("scene")
            elif scene is not None:
                detail["scene"] = ("a scene was produced but it holds no "
                                   "renderable geometry")

            if _evidence_rows(asset):
                facets.add("evidence")

        if executable is not None and getattr(executable, "ok", False):
            facets.add("executable")
            facets.add("bytes")
            # **An executable has metadata.** Identity, entry point, sections,
            # toolchain and symbol counts all reach the Metadata tab through
            # `_executable_metadata`. The facet missed it because it only ever
            # looked at a codec's outline — an asset-shaped assumption, and
            # exactly the "producer still consumes one object type" defect this
            # sprint is auditing for.
            facets.add("metadata")
            if getattr(executable, "sections", None):
                facets.add("evidence")
            if _measured_capabilities(executable):
                facets.add("capabilities")
            else:
                detail["capabilities"] = ("no capability was measured against "
                                          "this executable")
        elif executable is not None:
            detail["executable"] = _first_note(executable) or (
                "the SDK could not load this executable")

        entries = _filesystem(asset, executable)
        if entries:
            facets.add("filesystem")
            facets.add("bytes")

        if corpus:
            if build is not None:
                facets.add("corpus")
            else:
                detail["corpus"] = ("this content does not correspond to a "
                                    "build the corpus knows")

        if research:
            if _research_refs(build, executable, asset):
                facets.add("research")
            else:
                detail["research"] = "no investigation, observation or task "\
                                     "refers to this content yet"

        return cls(facets, path=path, label=label, asset=asset,
                   executable=executable, build=build, detail=detail)

    def enrich(self, relations=None, explanation=True):
        """The second half: what the files beside this one say about it.

        Returns a **new** `Content` — this class is immutable once built, and
        an enrichment that mutated in place would change a value a view is
        already drawing from another thread. Everything phase 1 decided is
        carried; the two facets below are added.

        `relations` takes an index a caller has already built (the Qt adapter
        builds it on a worker and then wants the material bindings out of the
        same object); left None, it is built here.
        """
        facets = set(self._facets)
        detail = dict(self._detail)
        index = _build_relations(self) if relations is None else relations
        out = Content(facets, path=self.path, label=self.label,
                      asset=self.asset, executable=self.executable,
                      build=self.build, detail=detail, relations=index)

        # **The relations facet is measured, not assumed** — the same rule
        # `capabilities` follows. An index that exists and says nothing about
        # this content is absence: enabling the tab would make a user open it
        # to discover nothing was connected, which is the state this model
        # exists to make visible.
        try:
            n = len(out.about())
        except Exception:                                    # noqa: BLE001
            n = 0
        if n:
            facets.add("relations")
        else:
            detail["relations"] = ("nothing the SDK knows connects this to "
                                   "anything else")
        # `explanation` — what the SDK knows about this *format* beyond its
        # bytes: its semantic object, the compiler stage that produced it, its
        # generations, and the hypotheses already refuted about it. Keyed on the
        # path rather than the parsed asset, because the knowledge is about the
        # format and holds whether or not a codec claimed the file.
        if explanation:
            try:
                from ..knowledge import explain as _explain
                if self.path and _explain.has_explanation(self.path):
                    facets.add("explanation")
                else:
                    detail["explanation"] = (
                        "no semantic object, compiler stage or registry record "
                        "claims this format")
            except Exception:                                # noqa: BLE001
                detail["explanation"] = "the knowledge layer is unavailable"

        out._facets = frozenset(facets)
        return out

    @classmethod
    def empty(cls):
        """Nothing is open. Every content-bearing facet is absent."""
        return cls((), detail=dict(_ABSENT))


#: Why a facet is absent when nothing said otherwise.
_ABSENT = {
    "bytes": "nothing is open",
    "executable": "nothing is open",
    "filesystem": "this content is not a container",
    "metadata": "nothing is open",
    "image": "no decodable image in this content",
    "audio": "no decodable audio in this content",
    "scene": "no renderable geometry in this content",
    "video": "no decodable video in this content",
    "text": "no decodable text in this content",
    "validation": "nothing was validated",
    "evidence": "no graded evidence for this content",
    "capabilities": "nothing was measured",
    "research": "no research refers to this content",
    "corpus": "nothing is open",
    "relations": "nothing is open",
    "explanation": "nothing is open",
}


# ---------------------------------------------------------- relations -------
def self_ref(content):
    """The `Ref` this content *is*, so a view can ask about itself.

    An executable is addressed as an executable and everything else as an
    asset, which matches how the relation producers state their subjects.
    """
    import os
    try:
        from ..knowledge.model import Ref
    except Exception:                                        # noqa: BLE001
        return None
    name = os.path.basename(content.path or "") or content.label
    if not name:
        return None
    if content.has("executable"):
        return Ref("executable", name)
    return Ref("asset", name)


def _build_relations(content):
    """Assemble a `RelationIndex` for this content. Never raises.

    Siblings come from `core.openable`, which is where directory listing
    belongs: the knowledge layer states that a file is part of the asset its
    folder names and must not be the thing that opens the folder to find out.
    """
    try:
        from ..knowledge import relations as rel
        from . import openable
    except Exception:                                        # noqa: BLE001
        return _EmptyIndex()
    asset = content.asset
    path = content.path or getattr(asset, "path", "") or ""
    try:
        ctx = rel.RelationContext(
            path=path,
            blob=getattr(asset, "blob", b"") or b"",
            model=getattr(asset, "model", None),
            codec=getattr(asset, "codec", None),
            executable=content.executable,
            build=content.build,
            siblings=openable.siblings(path) if path else ())
        return rel.index(ctx)
    except Exception:                                        # noqa: BLE001
        return _EmptyIndex()


class _EmptyIndex(object):
    """What a caller gets when the knowledge layer is unavailable.

    A stand-in rather than None, so every consumer can call `about()` without
    a guard — the same reason `openable.read` returns a stated problem instead
    of raising.
    """

    def __len__(self):
        return 0

    def about(self, ref):
        return []

    def all(self):
        return []

    def by_predicate(self):
        return collections.OrderedDict()

    def by_origin(self):
        return collections.OrderedDict()

    unavailable = ()


# ------------------------------------------------------------- probes -------
def _preview(previews, kind_name):
    from . import preview
    key = getattr(preview, kind_name, None)
    if key is None:
        return []
    return list(previews.get(key) or [])


def _preview_one(previews, kind_name):
    from . import preview
    key = getattr(preview, kind_name, None)
    return previews.get(key) if key is not None else None


def _identified(asset):
    """Did `core.identify` name this content, independently of any codec?

    A `getattr` probe like every other one here, so a producer that has never
    heard of the identification layer contributes nothing rather than raising.
    """
    verdict = getattr(asset, "verdict", None)
    return getattr(verdict, "detected", None) is not None


def _evidence_rows(asset):
    outline = getattr(asset, "outline", None)
    if outline is None:
        return False
    return bool(getattr(outline, "rows", None) or
                getattr(outline, "children", None) or
                getattr(outline, "fields", None))


def _measured_capabilities(executable):
    """True only when a capability was actually probed.

    An empty report is **absence**, not an empty list to display. The
    Capabilities tab stayed enabled on every executable because its own
    existence was taken for content.
    """
    caps = getattr(executable, "capabilities", None)
    if caps is None:
        return False
    try:
        return len(list(caps)) > 0
    except TypeError:
        return bool(caps)


def _filesystem(asset, executable):
    """Entries inside an opened container.

    **Probes the model as well as the wrapper**, which is the whole defect this
    used to have: `Iso9660Codec.parse` returns an `IsoImage` carrying `entries`
    and `files()`, and it hangs off `OpenAsset.model` — so a disc image whose
    entire directory tree had been read reported *"this content is not a
    container"*. The facet was recorded as having no producer. It had one, one
    attribute deeper than anything looked.
    """
    for owner in (asset, getattr(asset, "model", None), executable,
                  getattr(executable, "model", None)):
        if owner is None:
            continue
        entries = getattr(owner, "entries", None)
        if not entries:
            files = getattr(owner, "files", None)
            entries = files() if callable(files) else files
        if entries:
            # Metadata tables also use "entries" (for example PSP SFO).
            # Only storage entries expose both a path and directory status.
            entries = tuple(entries)
            if all(hasattr(entry, "path") and hasattr(entry, "is_dir")
                   for entry in entries):
                return entries
    return ()


def _research_refs(build, executable, asset):
    # **The store may not exist, and outside a checkout it never does.**
    # `research.open_store` resolves the repository root, and
    # `core.title.repo_root` raises when there is no repository — correctly,
    # because that is what it means. What was wrong was that this facet let
    # the exception out: measured 2026-08-27 in a clean room, the **released**
    # Explorer raised `RuntimeError: could not locate repo root` when a user
    # opened their first file, out of `Content.of` → `_research_refs` →
    # `open_store`. The guard covered only the import, so it caught a missing
    # module and not a missing repository.
    #
    # A research note is enrichment. An asset opens without one.
    try:
        from ..knowledge import research
        from ..knowledge.model import Ref
        store = research.open_store()
    except Exception:                                        # noqa: BLE001
        return ()
    refs = []
    for owner in (build, executable, asset):
        name = (getattr(owner, "canonical", None)
                or getattr(getattr(owner, "identity", None), "answer", lambda _f: None)("build")
                if owner is not None else None)
        if isinstance(name, str) and name:
            refs.append(Ref("build", name))
    found = []
    for ref in refs:
        found.extend(store.referencing(ref))
    return found


def _first_note(executable):
    notes = getattr(executable, "notes", None) or ()
    for note in notes:
        text = getattr(note, "detail", "") or getattr(note, "summary", "")
        if text:
            return text
    return ""


# ------------------------------------------------------------ gating --------
#: Which facet each Explorer tab needs. **The one gating table.**
#:
#: A tab absent from this map is always enabled — that is how Workbench and
#: Dashboard stay available with nothing open, because they are about the
#: project rather than about content.
#: **"Objects", not "Scene".** The tab named "Scene" is
#: `semantics.explorer.panel.SemanticPanel` — a *tree* of the asset's objects
#: by role, with an inspector, its evidence and its open questions. It renders
#: no geometry at all. The tab that renders geometry is "3D View". So a user
#: looking for the picture read the two names and picked the wrong one, and a
#: user who found "3D View" had no reason to think "Scene" held anything else.
#: The views do not overlap — one answers *what is this made of and how sure
#: are we*, the other *what does it look like* — so they stay separate, and
#: only the name was wrong.
TAB_FACET = collections.OrderedDict((
    # **The `filesystem` facet had a producer and no tab for as long as it has
    # existed.** `Iso9660Codec.outline()` has built the whole directory tree
    # since the codec was written and `_filesystem` below has lit the facet for
    # an opened image, and nothing rendered it — so the Explorer could
    # identify a 4 GB disc, list its root, and offer the user a hex dump. Tenth
    # instance of a fact the SDK holds with no reporting path, and the one that
    # cost the most: it is why assembling a modded ISO was a CLI-only job.
    ("Disc", "filesystem"),
    ("Objects", "scene"),
    ("3D View", "scene"),
    ("Image", "image"),
    ("Audio", "audio"),
    ("Video", "video"),
    # **The decoded-text tab** (2026-12-11). The `text` facet and its
    # `DEFAULT_ORDER` row arrived on 2026-12-08 with no row here or in
    # `STAGES`, so the default named a tab this table did not know and
    # `supports("Text", ...)` answered yes for every content by the
    # fall-through (`test_frontend_truth`). The Qt asset page draws it.
    ("Text", "text"),
    ("Hex", "bytes"),
    ("Metadata", "metadata"),
    ("JSON", "metadata"),
    ("Validation", "validation"),
    ("Evidence", "evidence"),
    ("Capabilities", "capabilities"),
    ("Research", "research"),
    # **Corpus is not here: it is in `ALWAYS`.** Leaving the facet mapping
    # behind would put the tab in two tables that disagree — `supports()`
    # would answer from `ALWAYS` and `reason()` would explain a gating that no
    # longer happens, which is one fact with two owners.
    ("Open Questions", "research"),
    ("Relationships", "relations"),
    ("Materials", "scene"),
    ("Explain", "explanation"),
))

#: Enabled with nothing open, because they are about the project.
#:
#: **Provenance is here deliberately, and it is not "about the project".** It is
#: about the open file, and it is always enabled because *"this is not an
#: executable"* and *"this executable is not in the provenance database"* are
#: different answers a user is entitled to. Gating it on a facet would collapse
#: both into a grayed-out tab, which says neither.
#:
#: **Corpus was gated and should never have been.** `TAB_FACET` mapped it to a
#: `corpus` facet, so it was grayed out until a file was open — while its own
#: module docstring read *"Works with no file open"* and the Explorer's said
#: *"Always present, and useful with nothing open at all."* Three statements,
#: two of them prose and the one that ran disagreeing with both. Its two verbs
#: are *find a file in any build* and *diff two builds*, and neither takes the
#: open file as an argument: the panel fills its build pickers from the corpus
#: index precisely so comparing works on a fresh launch. A user who wants to
#: find a file has, by definition, not opened it yet.
#: **Modding is here for the same reason Corpus is**: its two verbs — *change
#: a named gameplay value* and *deploy the change* — take a build and a
#: vehicle, not the open file. A modder who wants to retune a car has, by
#: definition, not opened its executable in a hex view first, and gating the
#: page on a facet would gray out the one page the SDK's write path is reachable
#: from.
#: **"Mod Package" is here rather than behind a facet, and that is a
#: layering fact rather than a shortcut.** Whether a file can become a
#: package is `tools.modoffer`'s rule — Layer 5 — and a facet producer
#: lives here at Layer 1 and may not ask it. Restating the rule would
#: give it two owners, which is the defect this module's own comments
#: keep having to correct. So the tab is always reachable and the panel
#: says which of several "no"s a given file is; the BUTTON inside it is
#: what "enabled implies appliable" governs.
ALWAYS = ("Workbench", "Dashboard", "Build", "Provenance", "Corpus",
          "Edit values", "Build & share", "Start", "Tutorials",
          # **A pane in neither `ALWAYS` nor `TAB_FACET` is enabled by
          # the fall-through in `supports`, which is the right answer
          # reached by nobody deciding it.** The flagship authoring tab
          # was in neither table for as long as it has existed, and was
          # in no `STAGES` row either — so it sorted last, under
          # `UNPLACED`, in a navigation whose whole purpose is that a
          # view the user cannot reach is worse than one in an odd
          # place. It is project-scope, like Modding and Corpus.
          "Create vehicle")


# ------------------------------------------------------- pipeline order -----
#: The engine's own workflow, as the user should travel it.
#:
#: The Explorer grew one tab at a time and its order is the order they were
#: written in — Scene, Metadata, Hex, then a decade of additions appended
#: wherever there was room. That order encodes *this project's history*, which
#: is exactly the thing a user does not have.
#:
#: This is the pipeline instead: **what a thing is → what it means → where it
#: came from → what it connects to → whether it is right → where it can go →
#: how to ship it → and then the project-scope views.** It is the same
#: progression `model.pipeline` walks for a migration and `core.worldcompiler`
#: walks for a build, so the navigation now agrees with the two models that
#: already describe the engine's flow.
#:
#: **One table, like `TAB_FACET`.** A tab named here and not there is enabled
#: unconditionally; a tab in neither sorts last rather than vanishing, because a
#: view the user cannot reach is worse than one in an odd place.
STAGES = collections.OrderedDict((
    # **What you want to do comes before what you have open.** Every other
    # stage here answers a question ABOUT AN ASSET, in the order the pipeline
    # touches it, and that ordering is genuinely the engine's. It is not the
    # order a person arrives in. Somebody opening this product wants a car in
    # their game; the asset they will need is a consequence of that, not a
    # precondition for choosing it, and putting "what is this?" first asked
    # them to name a file before they had decided what they were doing.
    #
    # The three tasks are the three answers to *what happens to the roster*:
    # an entry appears that did not exist, an entry keeps its identity and
    # changes, or neither because you are packaging. `tools.startpanel` states
    # them; this row is only their place in the navigation.
    #
    # "Install a mod" is the fourth answer and it was in NO table -- not this
    # one, not `TAB_FACET`, not `workspace.ORDER`, not `MODDING_TABS`, not
    # `ADVANCED_ONLY`. `siblinghunt/tabaudit.py` has been reporting it. It is
    # the receiving end of "Build & share": that pane turns your work into a
    # `.bpatch`, this one takes somebody else's and puts it in a game. A pane
    # named nowhere sorts under `UNPLACED`, which is precisely how the
    # flagship authoring tab spent its whole life at the end of the strip.
    ("Tasks", ("Start", "Create vehicle", "Edit values", "Build & share",
               "Install a mod", "Tutorials")),
    # **The strip order follows the default, not a preference.** An earlier
    # draft of this sprint put "3D View" first while `DEFAULT_ORDER` still
    # selected "Objects", so the Explorer opened with the second tab
    # highlighted and the first one looking skipped. Whichever tab opens
    # should be the one the eye starts on; the renderer sits immediately
    # beside it.
    ("Asset", ("Disc", "Objects", "3D View", "Image", "Audio", "Video", "Text",
               "Hex", "Metadata", "JSON")),
    ("Meaning", ("Materials", "Explain")),
    # Provenance sits at the head of Origin because it is the *first* thing
    # "where did it come from?" means to a person holding a disc: which build
    # is this, and how was it distributed. Evidence and Capabilities answer the
    # research question underneath it.
    ("Origin", ("Provenance", "Evidence", "Capabilities")),
    ("Connections", ("Relationships",)),
    ("Validation", ("Validation",)),
    ("Migration", ("Migration",)),
    # "World" sits with Build because it answers the same question one level
    # up: Build says how *this asset* is produced, World says what a playable
    # world is made of and which of its parts the SDK can read, write and
    # check. Putting it anywhere else would separate the inventory from the
    # pipeline that fills it.
    # "Modding" sits with Build because it is the same question at the end of
    # the pipeline: Build says how an asset is produced, World says what a
    # playable world is made of, and Modding says how a change to either
    # reaches a game somebody can run.
    # "Mod Package" is the last step of the same question: Build says how
    # an asset is produced, Modding how a change reaches a game, and Mod
    # Package how somebody else gets it.
    # "Authoring" sits with Build for the same reason "World" does, one step
    # further out: Build says how this asset is produced, World says what a
    # playable world is made of, and Authoring says how far a track can be
    # authored before the engine or the format stops you. It was in neither
    # this table nor `TAB_FACET`, so it sorted under `UNPLACED` -- the exact
    # state "Create vehicle" was in above, and the same argument applies.
    ("Build", ("Build", "Workbench", "World", "Authoring")),
    ("Research", ("Research", "Open Questions")),
    # "Generation 3" answers this stage's question literally: it reports which
    # Generation 3 witnesses are ingested, which is "which builds hold it?"
    ("Corpus", ("Corpus", "Generation 3")),
    # "Capability" is project-wide, like Dashboard: what this SDK owns per
    # subsystem, not anything about the file that happens to be open.
    ("Overview", ("Dashboard", "Capability")),
))

#: What each stage answers, for the UI to show instead of a bare word. A stage
#: that cannot say what question it answers is a category, not a step.
STAGE_QUESTION = {
    "Tasks": "what do you want to do?",
    "Asset": "what is this?",
    "Meaning": "what does it represent?",
    "Origin": "where did it come from?",
    "Connections": "what does it depend on?",
    "Validation": "is it correct?",
    "Migration": "where else could it go?",
    "Build": "how is it produced?",
    "Research": "what is still unknown?",
    "Corpus": "which builds hold it?",
    "Overview": "how is the project doing?",
}


def stage_of(tab):
    """Which pipeline stage a tab belongs to, or "" when it is unplaced."""
    for stage, tabs in STAGES.items():
        if tab in tabs:
            return stage
    return ""


def tab_order():
    """Every known tab, in pipeline order. The navigation's single source."""
    out = []
    for tabs in STAGES.values():
        out.extend(tabs)
    return tuple(out)


#: Where an unplaced tab goes. Named so the GUI does not have to invent a
#: label, and last in `groups()` so a view this table has never heard of is
#: still reachable instead of vanishing.
UNPLACED = "Other"


def groups(tabs):
    """`[(stage, question, [tab, ...])]` for the tabs a UI actually built.

    The pipeline as *groups* rather than as an order. `tab_order()` answers
    "which tab comes next"; this answers "which step am I on", which is the one
    a person navigating by task asks. Stages with no tab present are omitted
    entirely — an empty step is a claim that something is missing, and the
    stage list is a description of what was built, not a wish.
    """
    present = list(tabs)
    out = []
    for stage, known in STAGES.items():
        here = [t for t in ordered(present) if t in known]
        if here:
            out.append((stage, STAGE_QUESTION.get(stage, ""), here))
    left = [t for t in present if not stage_of(t)]
    if left:
        out.append((UNPLACED, "not yet placed in the pipeline", list(left)))
    return out


def ordered(tabs):
    """`tabs` sorted into pipeline order, with unplaced ones kept at the end.

    Takes what the GUI actually built rather than asserting what it should
    have: a panel whose optional import failed must not leave a hole, and a tab
    this table has never heard of must still be reachable.
    """
    rank = dict((t, i) for i, t in enumerate(tab_order()))
    known = [t for t in tabs if t in rank]
    unplaced = [t for t in tabs if t not in rank]
    return sorted(known, key=lambda t: rank[t]) + list(unplaced)


def supports(tab, content):
    """Should this tab be enabled for this content?"""
    if tab in ALWAYS:
        return True
    facet = TAB_FACET.get(tab)
    if facet is None:
        return True
    if content is None:
        return False
    return content.has(facet)


def reason(tab, content):
    """Why a tab is disabled, for the status bar."""
    if content is None:
        return "nothing is open"
    facet = TAB_FACET.get(tab)
    return content.why_not(facet) if facet else ""


#: Which tab to open first, by facet, most specific first. **Hex is last.**
#:
#: Everything used to open in Hex, which is almost never what a person wanted:
#: opening a texture to be shown its bytes is the tool declining to understand
#: its own content.
#: **Ordered by whether the facet IS the asset or is a PART of one.**
#:
#: `scene`, `video` and `audio` only ever appear when the file's whole content
#: is that thing. `image` is different: it recurs as a *component* of a richer
#: asset — a car embeds its paint skin, a track its texture set — so ranking
#: it first selected the component over the subject.
#:
#: Measured 2026-08-03: `.rcx` emits `image`, `scene` and `extents`, and
#: `default_tab` returned **Image**. Opening a car showed a 512x256 sheet of
#: paint instead of the car, and the Scene tab it was already rendering sat one
#: click away with nothing telling anybody it was there. The rule this encodes
#: is the general one: **never default to a component when the whole thing is
#: available.**
#:
#: `.dic` — a texture dictionary, where images *are* the asset — is
#: unaffected, because it has no scene to outrank them. That is the test of
#: whether this ordering is principled rather than a swap: it changes the
#: answer exactly where a richer facet exists and nowhere else.
DEFAULT_ORDER = (
    # **A container IS the asset, so its filesystem outranks everything.** The
    # same argument that put `scene` above `image` for a car: opening a disc
    # image and being shown a structural outline of its volume descriptors
    # answers a question nobody asked. Measured before it was added — of nine
    # corpus formats probed, exactly one lights `filesystem`, so this row moves
    # the disc image and nothing else.
    ("filesystem", "Disc"),
    # **The rename must not move the default.** This row said `"Scene"`, which
    # is the semantic panel, and it still names that panel under its new name.
    # The argument for it is unchanged and is at the tab's construction: the
    # Explorer's first question is *what is this?*, and the object tree answers
    # that more completely than a picture. Changing which panel opens is a
    # separate decision from correcting what it is called, and doing both in
    # one edit would have made a behavior change look like a rename.
    ("scene", "Objects"),
    ("video", "Video"),
    ("audio", "Audio"),
    ("image", "Image"),
    ("text", "Text"),
    # **The Workbench is the point of opening an executable.** This row said
    # `Metadata` and `tools.explorer_gui.show_executable` disagreed with it in
    # code, selecting the Workbench 26 lines before calling `default_tab` and
    # being silently overruled. Two answers to one question, and the loser was
    # the one with the comment explaining why it was right. The Workbench is
    # where an image's types, procedures and evidence are; Metadata is a
    # structural outline, which is the summary behind it and not the point.
    ("executable", "Workbench"),
    ("metadata", "Metadata"),
    ("bytes", "Hex"),
)


#: Where a workspace lands when nothing is open, best first. **This is the
#: first screen a person meets, and it was chosen by accident.**
#:
#: `default_tab` answered `Workbench` for empty content, which is right in the
#: Advanced workspace and is a pane the Modding workspace *hides*. Tk then
#: showed whichever visible tab came first, and that was **Provenance** --
#: which greets a modder with *"Open an executable."* The landing tab is now
#: chosen rather than inherited, and `available` stops any of these naming a
#: pane the workspace has taken off screen.
EMPTY_LANDING = ("Start", "Create vehicle", "Edit values",
                 "Build & share", "Workbench", "Dashboard", "Disc")


def default_tab(content, preferred=None, available=None):
    """The tab to select for this content.

    `preferred` is a `{facet: tab}` map of the user's remembered choices, and
    wins whenever the tab it names is actually supported — a remembered
    preference must never select a tab with nothing in it.

    `available` is the set of tabs the workspace is currently *showing*.
    Supported and visible are different questions — a pane can be perfectly
    able to render this content and be hidden by the workspace — and naming a
    hidden one hands the choice back to Tk, which is how the Modding workspace
    came to open on Provenance.
    """
    def usable(tab):
        return supports(tab, content) and (available is None
                                           or tab in available)

    # `Content.empty()` is not None but has nothing — both mean "show the
    # workspace". Falling through to `Metadata` named a tab that startup
    # disables, which would have selected a disabled tab on launch.
    if content is None or not content.facets():
        for tab in EMPTY_LANDING:
            if available is None or tab in available:
                return tab
        return "Workbench"
    for facet, tab in DEFAULT_ORDER:
        if not content.has(facet):
            continue
        want = (preferred or {}).get(facet, tab)
        if usable(want):
            return want
        # **Never name a tab this content cannot open.** Falling back to the
        # facet's default tab was not enough: an executable has the
        # `executable` facet and no `metadata` facet, so the default named a
        # disabled Metadata tab. Keep looking instead.
        if usable(tab):
            return tab
    for tab in ALWAYS:
        if available is None or tab in available:
            return tab
    return "Workbench"


def remember_tab(preferred, content, tab):
    """Record `tab` as this content's preference. Mutates `preferred`.

    **The missing half of `default_tab`.** `preferred` has been honored since
    it was written and only *Open With…* ever wrote one, so clicking `3D View`
    taught the Explorer nothing and the next track opened on `Objects` — the
    reported "it forgets which tab I was on". Selecting a tab is the strongest
    statement of preference a user can make and it was the one being discarded.

    Two rules, both of which stop a preference becoming a trap:

    * **Record against the facet the tab is gated on**, not against the asset.
      `3D View` is remembered for `scene`, so it applies to the next track,
      the next car and the next world — and not to a texture dictionary,
      which has no scene and would otherwise inherit a tab it cannot show.
    * **An `ALWAYS` tab records nothing.** `Workbench`, `Provenance`, `Corpus`
      and `Dashboard` are enabled for everything, so remembering one would
      pin every future asset of every kind to it. A user glancing at
      Provenance has not asked to stop seeing geometry.
    """
    facet = TAB_FACET.get(tab)
    if facet is None or tab in ALWAYS:
        return preferred
    if content is not None and not content.has(facet):
        # A tab the current content does not even have cannot be a statement
        # about it. Reached when a panel selects itself programmatically.
        return preferred
    preferred[facet] = tab
    return preferred
