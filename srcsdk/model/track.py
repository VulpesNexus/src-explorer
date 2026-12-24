r"""
srcsdk.model.track — the canonical Criterion Track. No platform owns it.

`core.worldobject` is the **ontology**: what kinds of thing a world is made of,
and how far the SDK can read, write and check each kind. It answers questions
about the engine. It cannot answer a question about *a track*, because it holds
no instances.

This module is the **instance model**. A `Track` is one authored place, and
every runtime file is a projection of it:

    APTL.PSW  APTL.PSS  APTL1_01.BGD  APTL_0.BCD  …
         \        |          |            /
          `-------+----------+-----------'
                  |
            Criterion Track          ← authored meaning, no platform
                  |
          .-------+----------.
         /        |           \\
      PS2       Xbox       GameCube   ← serializations

The direction matters. The SDK does not convert PS2 to Xbox; it **reads a
projection into the canonical track and emits another projection out**. That is
why the same importer serves three platforms and two titles, and why a fourth
costs a reader rather than an architecture.

Fidelity is per element, and saying so is the whole point
--------------------------------------------------------
A model that presents everything as equally editable is lying about most of it.
Measured on `TRACKS/FORWARD/APTL`, the truth is uneven:

  * geometry, materials, textures, replay cameras, stream units and the node
    graph are **modeled** — typed objects the SDK can walk and reason about
  * the `.bgd`'s lanes, triggers, checkpoints and hotspots are **counted** --
    the file declares each block's offset, stride and count, and the SDK reads
    that table byte-exactly, but has not typed the records inside
  * everything else is **carried** — bytes preserved through a round trip and
    not understood

`Fidelity` records which, per element, so a plugin can gray out what it cannot
edit instead of offering a control that silently does nothing. **A round trip
is byte-exact at every fidelity**; what changes is whether a human can mean
something by editing it.

What each element knows
-----------------------
The brief for this module was that every object must know where it came from,
how it compiles, which platforms carry it, which compiler stage owns it, and
whether editing it forces a recompile. `Element` carries exactly those five,
and `recompiles` is the one that makes an incremental build possible: moving a
replay camera recompiles nothing, and moving a *vertex* recompiles visibility,
collision and the streaming partition.

Stdlib-only. No I/O of its own — `load()` is given already-parsed models.
"""
import collections

from ..core import worldobject


class Fidelity(object):
    """How well the SDK understands an element. Not how well it preserves it.

    Byte-exactness is orthogonal and universal: `CARRIED` bytes survive a round
    trip perfectly. This scale is about *meaning*, which is what an editor
    needs and a packer does not.
    """

    MODELLED = "modelled"    # typed objects; a human can edit them meaningfully
    COUNTED = "counted"      # extent, stride and count known; records not typed
    CARRIED = "carried"      # bytes preserved, nothing interpreted
    ABSENT = "absent"        # this projection does not carry the element

    ORDER = (ABSENT, CARRIED, COUNTED, MODELLED)

    @classmethod
    def rank(cls, f):
        return cls.ORDER.index(f) if f in cls.ORDER else -1


#: Where an element was read from. A list, because a single semantic element is
#: routinely spread over several files — a track's replay cameras live in one
#: `.bcd` per game-mode layer, and its logical data in one `.bgd` per layer.
Source = collections.namedtuple("Source", "path offset size reader")


class Element(object):
    """One kind of authored content inside one track."""

    def __init__(self, kind, count=0, fidelity=Fidelity.ABSENT, sources=(),
                 payload=None, note=""):
        #: A `core.worldobject` id. The ontology and the instance model share
        #: one vocabulary on purpose: an element whose kind is not a known
        #: world object is a modeling error, and `Track.validate()` says so.
        self.kind = kind
        self.count = count
        self.fidelity = fidelity
        self.sources = tuple(sources)
        self.payload = payload
        self.note = note

    # -- the five questions every element must answer ----------------------
    @property
    def world_object(self):
        return worldobject.get(self.kind)

    @property
    def stage(self):
        """Which compiler stage produced this. From the ontology, never typed
        twice — if they could disagree, one of them would be wrong."""
        obj = self.world_object
        return obj.stage if obj else ""

    @property
    def platforms(self):
        obj = self.world_object
        return tuple(sorted(obj.serialisations)) if obj else ()

    @property
    def editable(self):
        """Can a human change this and have it mean something?"""
        return self.fidelity == Fidelity.MODELLED

    @property
    def encoder(self):
        """The encoder a *rebuild* of this element needs, or "" for none.

        Empty is the important case and it is not a gap: re-emitting a replay
        camera or a grid slot is a span substitution, so the answer is
        genuinely "no encoder required" rather than "no encoder yet".
        """
        return ENCODER_FOR.get(self.kind, "")

    @property
    def recompiles(self):
        """Element kinds that must be rebuilt if this one changes."""
        return tuple(RECOMPILE_FOR.get(self.kind, ()))

    def __repr__(self):
        return "<Element %s x%d %s>" % (self.kind, self.count, self.fidelity)


#: Which encoder rebuilding an element needs. Absent means none is required --
#: the change is a substitution inside a span the SDK already reproduces
#: byte-exactly. Sourced from `model.encoders`; stated here as the *element's*
#: obligation rather than the format's.
ENCODER_FOR = {
    "world-mesh": "ps2-dma-chain",
    "normal": "ps2-dma-chain",
    "prelit-colour": "ps2-dma-chain",
    "texture": "ps2-raster",
    "collision": "collision-bsp",
    "pvs": "pvs",
}

#: **The dependency that makes an incremental build possible.** Changing an
#: element invalidates the derived data computed *from* it, and nothing else.
#:
#: This is the whole argument for editing cameras before geometry: a camera
#: recompiles nothing, so the smallest useful workflow needs no encoder at all.
#: Geometry recompiles four things, three of which need encoders that do not
#: exist yet.
RECOMPILE_FOR = {
    "world-mesh": ("collision", "pvs", "track-hull", "streamed-unit"),
    "mesh-instance": ("pvs",),
    "collision": (),
    "node-graph": ("racing-line", "ai-lane", "traffic-lane"),
    "texture": (),
    "material": (),
    "replay-camera": (),
    "crash-camera": (),
    "trigger": (),
    "checkpoint": (),
    "start-grid": (),
}


#: **Kinds whose individual records the SDK types**, and therefore the only
#: ones a user can select and move one of.
#:
#: The distinction this encodes is the difference between *reproducing* a file
#: and *editing* it. `.bgd` round-trips byte-exactly on 1,107 files, so the SDK
#: can rewrite one perfectly — and it still cannot move a single trigger,
#: because the trigger records inside the block are not typed. Reading the
#: block table is not reading the records.
#:
#: `core.worldobject.editable_today()` consults this, so "the decoder is
#: complete" can never be mistaken for "a person can edit one of these".
MODELLED_KINDS = frozenset((
    "streamed-unit", "world-mesh", "track-hull", "prelit-colour", "normal",
    "material", "texture", "mesh-instance", "replay-camera", "crash-camera",
    "node-graph", "crash-zone",
    # -- typed 2026-08-03 from the DWARF, no reverse engineering ------------
    # `GameDataHeader` declares a `sizeof` for every block it holds and the
    # Aug 5 prototype's DWARF has a type of that name at that size for **13 of
    # 13**. Proven editable end to end: changing a trigger group's position
    # rebuilds the file byte-exactly with **2 bytes** different, both inside
    # the edited record.
    "trigger", "traffic-light", "ai-lane", "racing-line", "traffic-lane",
    "start-grid",
    # -- typed 2026-08-03 from `AT_element_list`, likewise no RE -------------
    # A checkpoint has no block of its own; it is a **trigger group whose
    # `meType` is 0**, which `ETriggerType` states and nobody had read. It
    # therefore inherits `TriggerGroupData`'s position and radius, which is
    # what "modelled" requires — an object with no placement cannot be shown
    # in a viewport, let alone moved.
    "checkpoint",
))

#: Authored objects whose complete authoring route is still open.
#:
#:   hotspot     the 336-byte records have a measured four-lane layout, but
#:               the 448-byte variant and native field return are still open;
#:               neither variant stores a direct world-space position
#:   collision   authored, but the surface needs `collision-bsp` to rebuild
#:   texture     authored, but needs `ps2-raster` to rebuild
#:   world-mesh  authored, but needs `ps2-dma-chain` to rebuild
UNTYPED_AUTHORED = {
    # Corrected by the 2026-10-20 corpus audit. The 336-byte HotspotData
    # holds four 80-byte HotspotLaneData entries starting at +16. The older
    # +16/16 probe stepped through vehicle data and falsely reported only
    # 58% of lane references in range. With the 80-byte stride, all 25,403
    # populated entries in 13,603 such hotspots across 1,920 Burnout 2 PS2
    # BGD files reference valid traffic lanes and have ordered segment spans.
    # Ninety-nine entries exceed a simple segment-count or vehicle-count
    # interpretation, so those limits are not a writer validation rule.
    # Another 2,493 hotspots use 448-byte records; that layout is open.
    # Neither variant has a bundle field return route yet.
    "hotspot": ("336-byte lane entries resolve at +16/80, but the 448-byte "
                "variant and bundle field writer remain unsolved"),
}

class Track(object):
    """One authored place, independent of how any console stores it."""

    def __init__(self, name, title="", projected_from="", build=""):
        self.name = name
        self.title = title
        #: The platform this instance was **read from**. Provenance, not
        #: ownership: a track projected from a PS2 disc is the same track as
        #: the one projected from a GameCube disc, and `losslessness()` is how
        #: the model states where that stops being true.
        self.projected_from = projected_from
        self.build = build
        self.elements = collections.OrderedDict()

    def add(self, element):
        self.elements[element.kind] = element
        return element

    def get(self, kind):
        return self.elements.get(kind)

    def __iter__(self):
        return iter(self.elements.values())

    # -- queries -----------------------------------------------------------
    def editable(self):
        return [e for e in self if e.editable]

    def by_fidelity(self):
        out = collections.OrderedDict()
        for level in reversed(Fidelity.ORDER):
            rows = [e for e in self if e.fidelity == level]
            if rows:
                out[level] = rows
        return out

    def needs_encoder(self):
        """`{encoder: [element kind]}` for everything a rebuild would block on."""
        out = collections.OrderedDict()
        for element in self:
            if element.encoder and element.fidelity != Fidelity.ABSENT:
                out.setdefault(element.encoder, []).append(element.kind)
        return out

    def recompile_set(self, kind):
        """Transitive closure of what changing `kind` invalidates.

        Derived, so it cannot drift from `RECOMPILE_FOR`, and cycle-safe
        because a cycle here would mean the compiler model is wrong.
        """
        seen, queue = [], list(RECOMPILE_FOR.get(kind, ()))
        while queue:
            nxt = queue.pop(0)
            if nxt in seen or nxt == kind:
                continue
            seen.append(nxt)
            queue.extend(RECOMPILE_FOR.get(nxt, ()))
        return tuple(seen)

    def validate(self):
        """Problems with the model itself, not with the track."""
        out = []
        for element in self:
            if element.world_object is None:
                out.append("%s is not a known world object" % element.kind)
            elif not element.stage:
                out.append("%s names no compiler stage" % element.kind)
            if element.fidelity != Fidelity.ABSENT and not element.sources:
                out.append("%s is present but names no source" % element.kind)
        return out

    def summary(self):
        counts = collections.Counter(e.fidelity for e in self)
        return {
            "track": self.name,
            "title": self.title,
            "projected_from": self.projected_from,
            "elements": len(self.elements),
            "fidelity": dict(counts),
            "editable": len(self.editable()),
            "blocked_on_encoders": sorted(self.needs_encoder()),
            "sources": len({s.path for e in self for s in e.sources}),
        }


# ---------------------------------------------------------------------------
# Losslessness
# ---------------------------------------------------------------------------

#: What a projection cannot carry, per platform, with the stage that destroyed
#: it and whether it can be recovered. **Measured, and the empty entries are
#: the interesting ones**: PS2 loses nothing the SDK can currently name, which
#: is a statement about the SDK's reach as much as the format's.
LOSSES = {
    "ps2": (),
    "xbox": (
        ("prelit-colour",
         "An indexed vertex buffer shares vertices a DMA chain repeats, so the "
         "per-*instance* colour of a shared vertex cannot differ. PS2's 279,067 "
         "vertices become Xbox's 205,845 for the same 164,683 triangles.",
         "optimise-geometry", "no -- the merge is many-to-one"),
    ),
    "gc": (
        ("world-mesh",
         "The GX display list and its three-index vertices are read; the "
         "attribute arrays they address are not yet located.",
         "optimise-geometry", "yes -- this is a decode gap, not a data loss"),
    ),
}

#: Losses that are a property of the **authoring pipeline** rather than of any
#: one platform. Every projection has these, so listing them per platform would
#: imply a platform could avoid them.
UNIVERSAL_LOSSES = (
    ("authoring names",
     "Burnout 2 ships no symbol table. `.bgd` addresses everything by index. "
     "Burnout 1's `.sid` still names 1,228,490 objects, so the loss is a "
     "*title* decision, not a format limit.",
     "export-logical", "for Burnout 1 yes, by joining `.sid` to `.sgd`; for "
                       "Burnout 2 no -- the names were never shipped"),
    ("triangle order",
     "Many strip decompositions produce the same surface.",
     "optimise-geometry", "no"),
    ("one bit of prelit blue",
     "The ADC flag is or-ed into blue's low bit after the instancing code "
     "masks it off.",
     "optimise-geometry", "no -- the bit is overwritten, not moved"),
)


def losslessness(platform):
    """`(losses, universal)` — what this projection cannot round-trip.

    A platform with no entry is not "perfect"; it means nothing the SDK can
    currently *name* is lost, and the universal list still applies.
    """
    return LOSSES.get(platform, ()), UNIVERSAL_LOSSES


# ---------------------------------------------------------------------------
# Projection: platform models → canonical track
# ---------------------------------------------------------------------------

def load(name, world=None, static=None, logical=(), cameras=(),
         projected_from="", title="Burnout 2", build=""):
    """Build the canonical track from whatever projections were opened.

    Deliberately tolerant: a track whose `.pss` is missing is still a track,
    and reporting it with an `ABSENT` material element is more useful than
    refusing to build. Nothing here parses a file — the caller supplies
    already-parsed models, so this stays free of I/O and of codec order.
    """
    track = Track(name, title=title, projected_from=projected_from,
                  build=build)

    if world is not None:
        src = [Source(getattr(world, "source", "") or "", 0,
                      len(getattr(world, "blob", b"")), "psw")]
        units = getattr(world, "units", []) or []
        meshes = world.decoded_meshes() if hasattr(world, "decoded_meshes") \
            else []
        track.add(Element("streamed-unit", len(units), Fidelity.MODELLED, src))
        track.add(Element("world-mesh", len(meshes), Fidelity.MODELLED, src))
        track.add(Element("track-hull", len(units), Fidelity.MODELLED, src))
        track.add(Element("pvs", len(units), Fidelity.COUNTED, src,
                          note="the PVS row is read per unit; the visibility "
                               "bits inside it are not interpreted"))
        colour = sum(1 for m in meshes if getattr(m, "block", None) is not None)
        track.add(Element(
            "prelit-colour", colour,
            Fidelity.MODELLED if colour else Fidelity.ABSENT, src,
            note="carried on the DMA form; an indexed buffer shares vertices "
                 "and cannot hold a per-instance colour"))

    if static is not None:
        src = [Source(getattr(static, "source", "") or "", 0,
                      len(getattr(static, "blob", b"")), "pss")]
        mats = getattr(static, "materials", []) or []
        texs = getattr(static, "rw_textures", []) or []
        track.add(Element("material", len(mats), Fidelity.MODELLED, src))
        track.add(Element("texture", len(texs), Fidelity.MODELLED, src))
        track.add(Element("mesh-instance",
                          int(getattr(static, "counts", {}).get("instances", 0)),
                          Fidelity.MODELLED, src))

    if logical:
        # `logical` is `[(path, size, node count)]`. An early revision summed
        # the *sizes* into the node count and reported 6,326,228 nodes, which
        # is a byte total wearing a count's name — exactly the confusion this
        # model exists to stop.
        src = [Source(p, 0, n, "bgd") for p, n, _k in logical]
        nodes = sum(k for _p, _n, k in logical)
        # **The honest granularity.** `.bgd` declares each block's offset,
        # stride and count and the SDK reads that table byte-exactly — but it
        # has not typed the records inside most blocks. Reporting lanes as
        # MODELLED would promise an editor that cannot be built yet.
        track.add(Element("node-graph", nodes, Fidelity.COUNTED, src,
                          note="nodes and the block table are read; lane, "
                               "trigger and checkpoint records are not typed"))
        for kind in ("racing-line", "ai-lane", "traffic-lane", "trigger",
                     "checkpoint", "hotspot", "traffic-light", "start-grid"):
            track.add(Element(kind, 0, Fidelity.COUNTED, src,
                              note="declared by the .bgd block table; records "
                                   "not typed"))

    if cameras:
        src = [Source(p, 0, n, "bcd") for p, n, _c in cameras]
        total = sum(c for _p, _n, c in cameras)
        track.add(Element("replay-camera", total, Fidelity.MODELLED, src))

    # **An element nobody supplied is ABSENT, not CARRIED.** `CARRIED` claims
    # the bytes are held and preserved, which requires naming where they are;
    # `validate()` catches the difference, and it caught this on the first run.
    for kind in ("collision", "corona", "track-audio", "crash-camera",
                 "crash-zone", "track"):
        if kind not in track.elements:
            track.add(Element(kind, 0, Fidelity.ABSENT, (),
                              note="not projected into the canonical model "
                                   "yet; the source files still hold it and a "
                                   "round trip still reproduces it"))
    return track
