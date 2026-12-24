r"""
srcsdk.codecs.pswrelayout — rebuild a Generation 1 streamed unit's layout.

**`codecs.pswwrite` substitutes; this one places.** `pswwrite.build` is
`PswCodec.spans()` run backward, and `SpanLedger.reconstruct` refuses a gap or
an overlap — so every span keeps its original offset *and its original length*
and a size change there is a refusal rather than a relayout. That is the single
component `TIER1_ACCEPTANCE.md` §13c named as standing between a proven Tier 1
generator (`model.tier1`, 7,600 of 7,600 shipped meshes regenerated exactly)
and a *placed* Tier 1 mesh. This module is that component.

    decode .psw -> replace or insert a render chain -> relayout the unit
                -> re-derive its pointers -> re-tile the file -> decode again

What the engine actually requires, read out of the engine
---------------------------------------------------------
`CStreamedWorld::FixUpStreamUnit` (Aug 5 `0x002473F0`) is the whole
specification of what a unit-relative pointer *is*, and it was disassembled
rather than inferred. It loads the unit's slot base into `$v1` and then adds it
to exactly these fields, each guarded by a null test:

    mpCoronas[0..3]                       +2312 .. +2324   (retail offsets)
    mpInstanced                           +2288   -> each PSSInstanceInfo.mpLTM
    mpLitInstanced                        +2292   -> each PSSInstanceInfo.mpLTM
    mpObjects[i], i < mnNumMeshes         +196
      -> record +4   mpRenderData
      -> record +8   mpNiceUsefulPointer
    mpCollisionTree                       +176
      -> tree +4     branchNodes
      -> tree +8     leafNodes
    SRCCollisionSector.vertices           +132
                     .vertex_custom       +140
                     .polys               +148
                     .poly_custom         +156
                     .sector_custom       +164

**That list is closed.** Nothing else in a `PSWStreamedUnit` is relocated, so
nothing else in a unit is a pointer — which is what makes a relayout
arithmetic rather than archaeology, and what says **nothing points at the bytes
between payloads**, whatever they hold.

The unit index is in the OTHER file
-----------------------------------
**And that closed list is a statement about one file, which is not the same as
a statement about the world.** This module shipped believing a `.psw`'s units
"tile the file by `munDataSize` with no external index"; the console refuted it
on 2026-08-13. The sibling `.pss` carries
`PSSStreamLocation[mnNumOriginalHulls]` — `(seek, size)` per stream unit --
agreeing with the `.psw`'s own tiling on **36 of 36** units of `APTS`, and
**that** is what the streamer sizes a unit's read from. `munDataSize` is only
visible to the engine *after* a read the table already decided the length of.

A `.psw` whose unit 8 grew one 2,048-byte granule, shipped with the companion
carried, loaded that unit at its *old* length — so the inserted mesh's 1,200
bytes were never read, while `mnNumMeshes` (31), `munDataSize` (137,216) and
the relocated `mpObjects[30]` all read back exactly right — and then sought
every later unit 2,048 bytes early. The track loaded for ever.

So `Relayout` takes the parsed `.pss` and **refuses any edit that changes a
unit's extent without it**. The second lesson is the general one: *the fact
that nothing inside a file points at a block does not mean nothing does.*
Ask what the companion declares — this engine has now put an array's length
(`PSSInstanceInfo`, 522 of 522) and a file's whole layout in the sibling.

*Do not read that as "the gaps are padding".* On `APTL.PSW` **unit 0** 42 of 43
unaccounted runs are all-zero, which is where that reading comes from; over the
whole file it is **4,239 runs / 491,728 bytes, only 1,087 zero** — 78 are the
instance region, whose length is in the sibling `.pss`, and **3,074 runs /
211,552 bytes are real data** that neither the span ledger nor `unit_resources`
explains. The safety argument is the relocation list; the design consequence is
that a writer must never move them, which is exactly what an allocator does and
a compactor does not.

The layout laws, measured over 556 Generation 1 PS2 worlds / 30,142 units
------------------------------------------------------------------------
| law | result |
|---|---|
| `munDataSize` is a multiple of **2048** | 30,142 / 30,142 |
| every unit therefore begins 2048-aligned | 30,142 / 30,142 |
| a mesh record is 16-aligned inside its unit | 782,002 / 782,002 |
| a render payload is 16-aligned inside its unit | 782,002 / 782,002 |
| the collision arrays and the BSP tree are 16-aligned | 30,142 / 30,142 |
| `vertex_custom == poly_custom == sector_custom == mpCollisionTree` | 30,142 / 30,142 |
| `mnNumMeshes` equals the number of live `mpObjects` entries | 30,142 / 30,142 |
| no unit exceeds the 237,568-byte stream slot | 30,142 / 30,142, biggest 231,424 |

`SLOT_BYTES` is `psw.SLOT_STRIDE` — `29 * 8192`, solved twice by routes that
share nothing: a 1 KB sweep over `mpNiceUsefulPointer` (342 distinct targets
against 1,200 for the runner-up), and, re-measured for this module, the
difference between two units' stored pointers for one material, which is
**237,568 on 1,902 of 2,034 pairs** with the remainder at exactly `-17 x` it,
the ring wrap.

Why existing payloads do not move
---------------------------------
This is an **allocator over the unit's own free space**, not a compactor. A
block that is not being replaced keeps its offset, so its pointer needs no
re-derivation and cannot be got wrong. Growth goes to the tail; the extent a
replaced chain vacates goes on a free list and is reused first.

A compacting repack would be smaller and is **refused**, with its reason: the
instance arrays' length is not in this file — it is the sibling `.pss`'s
`mnNumInstances` — so a unit carrying instances holds bytes this module cannot
enumerate, and moving a block whose extent is unknown is exactly the guess the
project's standing rules forbid. It is also not needed: a unit has a **median
88,064 bytes** of headroom to its slot, so the space an append leaks is
affordable and the free list recovers most of it anyway.

What this module will not do, and why
-------------------------------------
* **Generation 0.** `SRCWorldUnitTag` is a different layout with a file header
  and a fixed 307,200-byte chunk stride, `CSpoolBuffer` fixes nothing up, and
  **the Generation 0 slot size has never been read**. Applying Burnout 2's
  constants there reports 34 units "already over", which is a statement about
  the wrong constant. Refused by name.
* **Xbox and GameCube.** Their render payload is not a DMA chain, so there is
  no chain to place; `mpObjects` there spaces its records 64 bytes apart and
  the record layout is undocumented.
* **Authoring a material.** A new mesh takes a material the unit already
  declares, through a PVS slot that is free. Inventing a material is an edit
  to the sibling `.pss`'s material and texture *counts*, which `codecs.psswrite`
  refuses by construction: it is a substituting writer, so those counts are
  structural. This module now holds the companion (`static=`, required before
  any size change — see `build`), so the obstacle is the writer's, not a
  missing input. **This is the ceiling a cross-title overlay hits**: a source
  surface whose every compatible host raster is already claimed is a capacity
  loss, not an incompatibility — `B3_B2_TEXTURE_MAPPING.md`.
* **Authoring a unit.** Every mesh goes into a unit that already exists. A new
  streamed unit needs a `PSSStreamLocation` row, a PVS row, an entry in the
  unit array and a hull, and none of that is here. It is the measured boundary
  of cross-title authoring: 659 of 794 eligible Burnout 3 meshes fall outside
  every host unit's extent, which no translation fixes.

**Runtime-verified 2026-08-13/14, and the scope of that is exact.** Retail
Burnout 2 on PCSX2 loaded, streamed and rendered meshes this module placed --
first a single generated cube (T362, `PSW_UNIT_RELAYOUT.md` §9b), then 85
Burnout 3 meshes across 13 units (`B3_B2_GEOMETRY_OVERLAY.md` §5). Flight 1
hung and the defect was real: the `.psw` was edited alone while the sibling
`.pss`'s `PSSStreamLocation[]` still described the old layout, which is why
`static=` is required rather than optional. **Every other claim here is
static**, and one run of two builds is not a proof over the corpus.
"""
import collections
import struct

from ..bin.binio import BinaryError
from ..model import collision as _collision_mod
from . import psw as psw_mod

#: A unit's length is a multiple of this. **Measured, 30,142 of 30,142** — and
#: it is a DVD sector, which is what a streamer reading whole sectors would
#: require. `_tiling` only demands 16, so this is stricter than the reader; the
#: writer keeps the law the corpus states rather than the weakest one that
#: parses.
UNIT_GRANULE = 2048

#: Everything inside a unit that a pointer names begins on one of these.
PAYLOAD_ALIGN = 16

#: The per-unit stream slot. Exceeding it overruns the next unit's slot in EE
#: memory, so it is the one hard bound and a refusal rather than a warning.
SLOT_BYTES = psw_mod.SLOT_STRIDE

#: `sizeof(PSWStreamPVSMesh)` and where its `macMeshIndex` starts, re-exported
#: so this module's PVS arithmetic and the reader's cannot drift.
#: `(mnNumMaterials - maPVSlist) / sizeof(PSWStreamPVSMesh)` — the compiled
#: ceiling on rows, and the same 17 the +-8 window implies.
MAX_PVS_ROWS = ((psw_mod.OFF_PVS_NUM_MATERIALS - psw_mod.OFF_PVS_LIST)
                // psw_mod.PVSMESH_SIZE)
PVSMESH_SIZE = psw_mod.PVSMESH_SIZE
OFF_PVSMESH_INDEX = psw_mod.OFF_PVSMESH_INDEX


class RelayoutError(BinaryError):
    """A relayout this module will not perform. Nothing has been written.

    Its own class for the reason `CollisionNotWritable` has one: a caller shows
    *"this will not fit"* and *"the SDK cannot do this yet"* very differently,
    and `obstacle` says which.
    """

    def __init__(self, message, obstacle="sdk", **kw):
        BinaryError.__init__(self, message, **kw)
        #: `engine` — the format forbids it. `sdk` — unimplemented.
        #: `capacity` — it would not fit. Only `engine` means never.
        self.obstacle = obstacle


def _align(value, to):
    return (value + to - 1) // to * to


# ---------------------------------------------------------------------------
# What a unit is made of
# ---------------------------------------------------------------------------
class Resource(object):
    """One extent inside a unit's payload region, and who names it.

    `field` is what a relayout would have to rewrite if this moved — read from
    `FixUpStreamUnit`'s own list — so a resource with no field is one nothing
    points at and a resource this module cannot name is a refusal.
    """

    __slots__ = ("kind", "offset", "length", "field")

    def __init__(self, kind, offset, length, field):
        self.kind = kind
        self.offset = offset            # unit-relative
        self.length = length
        self.field = field

    def __repr__(self):                                       # pragma: no cover
        return "<%s +%d %d B>" % (self.kind, self.offset, self.length)


def unit_resources(world, unit):
    """Every payload extent this module can name, in offset order.

    **Not the same question as `PswCodec.spans`.** The ledger accounts for
    bytes; this names the *pointer* that would have to follow each block. They
    agree on what is present and differ on what is reported: a corona array
    with a zero count and a live pointer owns no bytes and is still a field.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'unit_resources')
    e = world.endian
    blob = world.blob
    lay = world.layout
    base = unit.offset
    shift = world.pvs_offset - lay.pvs
    out = []

    f = unit.collision or {}
    nv, vp = f.get("num_vertices") or 0, unit.rel(f.get("vertices") or 0)
    npoly, pp = f.get("num_polys") or 0, unit.rel(f.get("polys") or 0)
    if nv and vp:
        out.append(Resource("collision/vertices", vp, nv * 16,
                            lay.collision + 4))
    if npoly and pp:
        out.append(Resource("collision/polygons", pp, npoly * 16,
                            lay.collision + 20))
    if unit.collision_tree:
        out.append(Resource("collision/tree", unit.rel(unit.collision_tree),
                            f.get("sector_custom_size") or 0,
                            lay.collision_tree))

    for k in range(4):
        try:
            n, = struct.unpack_from(e + "i", blob,
                                    base + lay.num_coronas + shift + 4 * k)
            ptr, = struct.unpack_from(e + "I", blob,
                                      base + lay.coronas + shift + 4 * k)
        except struct.error:
            continue
        if n > 0 and ptr:
            out.append(Resource("coronas[%d]" % k, ptr,
                                n * psw_mod.CORONA_TAG_SIZE,
                                lay.coronas + shift + 4 * k))

    # **The instance arrays, when the caller has supplied their length.**
    # `unaccounted`'s own docstring names these as the one thing it cannot
    # name, and the length is not missing — it is the sibling `.pss`'s
    # `mnNumInstances`, verified on 522 of 522 unit arrays. Without it a
    # compaction audit reports the arrays as bytes nothing addresses and
    # refuses a repack that is in fact sound; with it, the audit is about
    # padding only. A caller that has not supplied `world.instance_counts`
    # still gets the old answer, which is the honest one for that caller.
    counts = getattr(world, "instance_counts", None)
    if counts:
        for label, rel, n in (
                ("instanced", lay.instanced + shift,
                 counts.get("instances", 0)),
                ("lit_instanced", lay.lit_instanced + shift,
                 counts.get("lit_instances", 0))):
            if n <= 0:
                continue
            try:
                ptr, = struct.unpack_from(e + "I", blob, base + rel)
            except struct.error:
                continue
            if not ptr or ptr + n * psw_mod.INSTANCE_INFO_SIZE > unit.size:
                continue
            out.append(Resource("%s/info" % label, ptr,
                                n * psw_mod.INSTANCE_INFO_SIZE, rel))
            for k in range(n):
                num, ltm = struct.unpack_from(
                    e + "iI", blob, base + ptr + k * psw_mod.INSTANCE_INFO_SIZE)
                # a zero count with a live pointer is a stale marker, not a
                # placement — it owns no bytes
                if num > 0 and ltm and ltm + num * psw_mod.MATRIX_SIZE <= unit.size:
                    out.append(Resource("%s/matrices[%d]" % (label, k), ltm,
                                        num * psw_mod.MATRIX_SIZE, None))

    for m in unit.meshes:
        out.append(Resource("mesh[%d]/record" % m.index,
                            m.record_offset - base, world.record.size,
                            lay.objects + 4 * m.index))
        if m.data_offset and m.data_size:
            out.append(Resource("mesh[%d]/render" % m.index,
                                m.data_offset - base, m.data_size,
                                None))     # the record's own +4, not a unit field
    out.sort(key=lambda r: r.offset)
    return out


def unaccounted(world, unit):
    """`[(offset, length)]` inside the unit that `unit_resources` cannot name.

    The audit that decides whether a *compacting* repack would be sound. It is
    reported rather than acted on: every run of these measured on the retail
    corpus is either zero padding or the instance arrays, whose length lives in
    the sibling `.pss`.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'unaccounted')
    lay = world.layout
    covered = bytearray(unit.size)
    for r in unit_resources(world, unit):
        lo = max(0, min(r.offset, unit.size))
        hi = max(0, min(r.offset + r.length, unit.size))
        for i in range(lo, hi):
            covered[i] = 1
    out, i = [], min(lay.header_size, unit.size)
    while i < unit.size:
        if covered[i]:
            i += 1
            continue
        j = i
        while j < unit.size and not covered[j]:
            j += 1
        out.append((i, j - i))
        i = j
    return out


# ---------------------------------------------------------------------------
# What a unit's slack is made of
# ---------------------------------------------------------------------------
#: One verdict per unnamed run inside a unit. `PADDING` and `RECLAIMABLE` are
#: both free — the split is reporting, because the two have different causes
#: and only one of them is anybody's fault. `CARRIED` and `UNKNOWN` are the
#: gate: a repack moves the first and refuses on the second.
PADDING = "padding"
RECLAIMABLE = "reclaimable"
CARRIED = "carried"
UNKNOWN = "unknown"

SlackRun = collections.namedtuple("SlackRun", "offset length verdict fields")


def relocated_fields(world, unit, blob=None, base=None, size=None):
    """`[(name, field_offset, value)]` — every pointer `FixUpStreamUnit` adds
    the slot base to, read out of the unit as it stands.

    **Every offset is read from the image, never from the parsed model**, so
    the same walk answers for a unit as it sits in the file and for a unit a
    repack has just rebuilt — pass `blob`/`base`/`size` for the second. A
    version that took the mesh record offsets from `unit.meshes` looked right
    and read the *old* addresses out of the *new* bytes.

    The module docstring's list, executable. It is the *closed* one — that is
    the property the whole slack audit rests on, because a byte inside no
    extent one of these names is a byte the engine can never reach.

    `PSSInstanceInfo.mpLTM` is included **whatever its count says**. The
    routine guards each field on null and not on the count, so a zero-count
    entry with a live pointer is still relocated: the bytes carry no matrix
    and the address is real. That is the one field measured to point at
    otherwise-unnamed bytes — 426 of them in CTYL, and 100% of every such
    pointer across seven Generation 1 worlds.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'relocated_fields')
    e, lay = world.endian, world.layout
    if blob is None:
        blob = world.blob
    if base is None:
        base = unit.offset
    if size is None:
        size = unit.size
    shift = world.pvs_offset - lay.pvs
    counts = getattr(world, "instance_counts", None) or {}

    def u32(at):
        try:
            return struct.unpack_from(e + "I", blob, base + at)[0]
        except struct.error:
            return None

    out = []
    for k in range(4):
        at = lay.coronas + shift + 4 * k
        out.append(("mpCoronas[%d]" % k, at, u32(at)))
    for name, at, key in (("mpInstanced", lay.instanced + shift, "instances"),
                          ("mpLitInstanced", lay.lit_instanced + shift,
                           "lit_instances")):
        ptr = u32(at)
        out.append((name, at, ptr))
        n = counts.get(key, 0) or 0
        if not ptr or n <= 0 \
                or ptr + n * psw_mod.INSTANCE_INFO_SIZE > size:
            continue
        for i in range(n):
            num, ltm = struct.unpack_from(
                e + "iI", blob, base + ptr + i * psw_mod.INSTANCE_INFO_SIZE)
            if ltm:
                out.append(("%s[%d].mpLTM%s"
                            % (name, i, "" if num > 0 else " (count 0)"),
                            ptr + i * psw_mod.INSTANCE_INFO_SIZE + 4, ltm))
    n_meshes = struct.unpack_from(e + "i", blob, base + lay.num_meshes)[0]
    for i in range(max(0, min(n_meshes, psw_mod.MAX_MESHES))):
        at = lay.objects + 4 * i
        rec = u32(at)
        out.append(("mpObjects[%d]" % i, at, rec))
        if rec and rec + psw_mod.MESH_RECORD_SIZE <= size:
            out.append(("mesh[%d].mpRenderData" % i,
                        rec + psw_mod.OFF_MESH_DATA,
                        u32(rec + psw_mod.OFF_MESH_DATA)))
    tree = u32(lay.collision_tree)
    out.append(("mpCollisionTree", lay.collision_tree, tree))
    if tree:
        for label, off in (("branchNodes", 4), ("leafNodes", 8)):
            out.append(("tree.%s" % label, tree + off, u32(tree + off)))
    for label, off in (("vertices", 4), ("vertex_custom", 12),
                       ("polys", 20), ("poly_custom", 28),
                       ("sector_custom", 36)):
        out.append(("SRCCollisionSector.%s" % label, lay.collision + off,
                    u32(lay.collision + off)))
    return [(n, at, v) for n, at, v in out if v is not None]


def unit_slack(world, unit):
    """`[SlackRun]` — `unaccounted`, with a verdict on each run.

    **`unaccounted` says which bytes nothing names; this says which of them
    are safe to stop carrying**, and the difference is the relocation list.
    A run is `PADDING` when the format's own alignment accounts for every byte
    of it — 16 before a payload, `RENDER_ALIGN` before a DMA chain, or the
    unit's own 2,048-byte granule tail. Anything larger that no relocated
    field addresses is `RECLAIMABLE`. A run some field *does* address is
    `CARRIED` when that field is a zero-count `mpLTM` and `UNKNOWN` otherwise
    -- and `UNKNOWN` is what stops a repack, because a pointer this module
    cannot account for is exactly the thing a compaction must not guess at.

    **Refuses without the sibling `.pss`'s instance counts.** Without them
    `unit_resources` cannot name the instance arrays, and 3 KB of live
    `PSSInstanceInfo` and `RwMatrixTag` would be reported as free space. That
    is not a conservative failure, so it is a refusal instead of a default.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'unit_slack')
    if not (getattr(world, "instance_counts", None) or {}).get("instances"):
        raise RelayoutError(
            "a slack audit needs the sibling .pss's mnNumInstances: without "
            "it `unit_resources` cannot name the instance arrays and they "
            "would be counted as free space. Set world.instance_counts",
            obstacle="sdk", path="psw/relayout/slack")
    res = unit_resources(world, unit)
    if not res:
        return []
    last = max(r.offset + r.length for r in res)
    starts = set(r.offset for r in res)
    chains = set(m.data_offset - unit.offset for m in unit.meshes
                 if m.data_offset)
    fields = relocated_fields(world, unit)

    out = []
    for off, length in unaccounted(world, unit):
        end = off + length
        hits = [(n, at, v) for n, at, v in fields if off <= v < end]
        if hits:
            verdict = (CARRIED if all("(count 0)" in n for n, _a, _v in hits)
                       else UNKNOWN)
        elif off >= last:
            verdict = (PADDING if _align(last, UNIT_GRANULE) == unit.size
                       else RECLAIMABLE)
        else:
            need = psw_mod.RENDER_ALIGN if end in chains else PAYLOAD_ALIGN
            verdict = (PADDING if end in starts and length < need
                       and _align(off, need) == end else RECLAIMABLE)
        out.append(SlackRun(off, length, verdict, hits))
    return out


# ---------------------------------------------------------------------------
# mpNiceUsefulPointer — derived from the file, never invented
# ---------------------------------------------------------------------------
def nice_pointer_for(world, unit_index, material_index):
    """What unit `unit_index` would store for `material_index`, or None.

    `FixUpStreamUnit` relocates `mpNiceUsefulPointer` by the unit's slot base,
    so the file stores `material_address - (index % ring) * SLOT_STRIDE`. Two
    units naming one material therefore differ by a whole number of slot
    strides, and translating a donor's value across that difference is
    arithmetic on a constant the file itself demonstrates.

    **It carries its own falsifier**: every mesh in the world wearing this
    material is translated, and unless they all land on the same value this
    returns None rather than picking one. A nonempty world with only null
    pointers retains the fresh unitbuild convention: PVS slots select the
    material and the inserted pointer stays null. Measured on `APTL.PSW` the
    translation agrees on 1,902 of 2,034 same-material pairs, the remainder
    differing by exactly `-17` strides — the ring wrap, which
    `(index % ring)` already accounts for.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'nice_pointer_for')
    # Fresh unitbuild worlds deliberately serialize null material pointers.
    # RenderWorld selects materials through the PVS (retail 0x2579F4);
    # FixUpStreamUnit leaves null pointers alone. Preserve that convention
    # only when the entire nonempty mesh population demonstrates it. Mixed
    # or contradictory pointer worlds still require the donor proof below.
    meshes = [mesh for unit in world.units for mesh in unit.meshes]
    if meshes and all(mesh.nice_pointer == 0 for mesh in meshes):
        # The declared PVS vocabulary is still required; null does not
        # authorize an arbitrary index outside this world's materials.
        return 0 if material_index in world.material_indices() else None
    ring = psw_mod.SLOT_COUNT[bool(world.two_player)]
    want = (unit_index % ring) * psw_mod.SLOT_STRIDE
    seen = set()
    for unit in world.units:
        donor = (unit.index % ring) * psw_mod.SLOT_STRIDE
        for mesh in unit.meshes:
            if mesh.material_index != material_index or not mesh.nice_pointer:
                continue
            seen.add(psw_mod._signed32(mesh.nice_pointer) + donor - want)
            if len(seen) > 1:
                return None
    if len(seen) != 1:
        return None
    return seen.pop() & 0xFFFFFFFF


# ---------------------------------------------------------------------------
# the plan
# ---------------------------------------------------------------------------
class _Insertion(object):
    __slots__ = ("chain", "prism", "material_index", "slot", "index",
                 "record_offset", "data_offset", "placements", "refusals",
                 "append_slot")

    def __init__(self, chain, prism, material_index, slot):
        self.chain = chain
        self.prism = prism
        self.material_index = material_index
        self.slot = slot
        self.index = None
        self.record_offset = None
        self.data_offset = None
        #: `[(unit index, row, slot, appended)]` — every PVS cell that
        #: will name it, and whether the slot had to be appended.
        self.placements = []
        #: `[(unit index, row, reason)]` — a viewer that could see this
        #: mesh and cannot name it. **Never silent**: a dropped viewer is a
        #: mesh that vanishes from one stretch of road and not another.
        self.refusals = []
        #: True when the owner has no free slot naming the material and
        #: one must be appended at `mnNumMaterials` while the unit is
        #: built. The slot number is not knowable at plan time.
        self.append_slot = False


class UnitPlan(object):
    """Pending render-payload edits to one unit. Nothing is written until build.

    Held by `Relayout`, never constructed directly: an insertion has to edit
    the PVS of *other* units, so the file is the unit of work even when one
    unit is the subject.
    """

    def __init__(self, relayout, unit):
        from srcsdk.codecs.psw import require_authorable
        require_authorable(relayout.world, 'UnitPlan.__init__')
        self._relayout = relayout
        self.unit = unit
        self.replacements = {}          # mesh index → chain bytes
        self.replacement_prisms = {}    # mesh index → prism, when refreshed
        self.insertions = []
        #: a whole rebuilt `model.collision.CollisionSector`, or None. Set by
        #: `replace_collision`; consumed by `_build_unit`.
        self.collision = None

    # -- the three operations ----------------------------------------------
    def replace_collision(self, sector):
        """Replace this unit's whole collision sector with a rebuilt one.

        **The operation `codecs.pswwrite` cannot express, and the reason is
        capacity rather than knowledge.** `pswwrite.apply_sector` is a
        *substituting* writer: it edits values in place through the span
        ledger, so it refuses a vertex count, a polygon count, a polygon order
        and a tree, because each of those changes an extent and `reconstruct`
        keeps every span at its original offset **and its original length**.
        Every one of those refusals is still correct there. What changes is
        that a rebuilt sector now exists: `model.collisionbuild` produces the
        polygon order and the tree together, from the geometry, by Criterion's
        own `_rpCollBSPTreeBuild` — so the partition and the array it
        partitions can no longer disagree, which is the thing the refusal was
        protecting.

        Placement is the relayout's ordinary business: the three arrays are
        named resources with `FixUpStreamUnit` fields, so they are released and
        placed through the same allocator a replaced render chain uses.

        **Six pointers move, not one.** `SRCCollisionSector` carries the tree
        address in `sector_custom`, `vertex_custom` **and** `poly_custom` as
        well as in the unit's own `collision_tree` — measured equal on 55 of
        55 CTYL units — so writing only the last would leave three live
        pointers into freed space. `unit_resources` and `_verify` already knew
        all five collision fields; this is the writer that uses them.

        The sector is validated **here**, before anything is vacated, so a
        refusal leaves the file byte-identical.
        """
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self._relayout.world, 'UnitPlan.replace_collision')
        from ..model import collisionbuild as build_mod

        if not (self.unit.collision_tree and self.unit.collision):
            raise RelayoutError(
                "unit %d declares no collision sector, so there is nothing to "
                "replace and no pointer field to write" % self.unit.index,
                path="psw/relayout/collision")
        if sector.tree is None:
            raise RelayoutError(
                "a collision sector with no BSP tree cannot be placed: the "
                "unit's collision_tree pointer has to name one",
                path="psw/relayout/collision")
        source = self.unit.collision_sector(self._relayout.world)
        if source is not None and source.tree is not None \
                and sector.tree.revision != source.tree.revision:
            raise RelayoutError(
                "unit %d stores a %s tree and the replacement is %s; the "
                "revision is how the file spells its leaves, not a preference"
                % (self.unit.index, source.tree.revision,
                   sector.tree.revision),
                path="psw/relayout/collision")
        problems = build_mod.validate(sector) or build_mod.bounds_hold(sector)
        if problems:
            raise RelayoutError(
                "the replacement sector for unit %d is not a valid BSP: %s"
                % (self.unit.index, "; ".join(problems[:3])),
                path="psw/relayout/collision")
        if len(sector.polys) > build_mod.U16_MAX:
            raise RelayoutError(
                "%d polygons: a leaf stores firstPolygon as a RwUInt16"
                % len(sector.polys), obstacle="capacity",
                path="psw/relayout/collision")
        self.collision = sector

    # -- the two render operations -----------------------------------------
    def replace_mesh(self, mesh_index, chain, prism=None):
        """Point mesh `mesh_index` at a new chain of any length.

        The mesh keeps its index, its record, its PVS cells and its material,
        so **nothing outside this unit changes** — which is why replacement is
        the cheaper of the two operations and worth keeping distinct from
        insertion rather than expressing it as a remove plus an add.

        **The prism is the caller's decision, and leaving it alone is only
        right when the new chain occupies the old one's space.** The record's
        four corners at `OFF_MESH_BOUND` are what `0x00257978`'s `lqc2` feeds
        to the COP2 cull, so a chain whose extent differs from the one it
        replaces leaves a bound describing geometry that is no longer there:
        too small and the mesh vanishes at angles it should be visible from,
        too large and it is submitted from everywhere. Pass `prism=True` to
        derive an axis-aligned hull from the new chain's own positions, or an
        explicit prism to state one. The default stays `None` — unchanged --
        because a Tier 0 payload rewrite genuinely does keep the old extent and
        the widened authored quad is better than a hull for it.
        """
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self._relayout.world, 'UnitPlan.replace_mesh')
        _check_chain(chain)
        for mesh in self.unit.meshes:
            if mesh.index == mesh_index:
                if mesh.data_offset and mesh.data_size:
                    break
                raise RelayoutError(
                    "unit %d mesh %d has no render payload to replace (%s)"
                    % (self.unit.index, mesh_index,
                       mesh.undecoded_reason or "no mpRenderData"),
                    path="psw/relayout")
        else:
            raise RelayoutError("unit %d has no mesh %d"
                                % (self.unit.index, mesh_index),
                                path="psw/relayout")
        self.replacements[mesh_index] = bytes(chain)
        if prism is True:
            prism = prism_for(self._relayout.world, chain)
            if prism is None:
                raise RelayoutError(
                    "unit %d mesh %d: the replacement chain yields no "
                    "positions, so no bounding prism can be derived"
                    % (self.unit.index, mesh_index), path="psw/relayout")
        if prism is not None:
            self.replacement_prisms[mesh_index] = prism
        return self

    def insert_mesh(self, chain, prism=None, material_slot=None,
                    material_index=None, allow_append=False):
        """Add a genuinely new mesh, wearing a material the unit already has.

        **A unit draws at most one mesh per material slot**, measured: across
        30 PS2 retail worlds every one of 519,736 `macMeshIndex` entries is a
        valid index into the referenced unit's `mpObjects`, and a slot holds
        one mesh. So a new mesh is not placed *and then* given a material — it
        is placed **into a free (slot, unit) cell**, and the slot decides what
        it draws with. `free_slots()` and `free_materials()` are what a
        caller picks from.

        **The default is the lowest free slot, and that is arbitrary
        rather than sensible.** Whatever material that slot names is
        what the mesh wears — it may be a road, a wall or a sky. A
        caller who cares must name `material_slot` or
        `material_index`; the writer will not guess which of a unit's
        materials suits a piece of geometry, because nothing in the
        file says what a material looks like.

        The prism is derived from the chain's own positions when the caller
        supplies none: four base corners at the mesh's minimum y with
        `max(y) - min(y)` in corner 0's `w`, which is `psw.prism` measured
        exactly on 42,663 PS2 meshes. For a **new** mesh the plan-view quad is
        an axis-aligned hull rather than a widened one, because there is no
        authored quad to widen — `dmaencode.refresh_prisms`' rule, and the
        distinction between the two is why that module has both.
        """
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self._relayout.world, 'UnitPlan.insert_mesh')
        _check_chain(chain)
        unit = self.unit
        count = len(unit.meshes) + len(self.insertions)
        if count >= psw_mod.MAX_MESHES:
            raise RelayoutError(
                "unit %d already declares %d meshes and mpObjects holds %d"
                % (unit.index, count, psw_mod.MAX_MESHES),
                obstacle="engine", path="psw/relayout")
        free = self.free_slots()
        if material_slot is None and material_index is not None:
            # **Naming the material rather than the slot is what lets one edit
            # reach both builds of a world.** `.PSW` and `.P2W` order their
            # slot tables independently, so the slot that is free in one is a
            # different number in the other and picking by number would paint
            # the two builds differently.
            wet = unit.material_indices and _wet_of(self._relayout.world,
                                                      unit)
            wanted = [s for s in free
                      if unit.material_indices[s] == material_index
                      and s >= wet]
            if wanted:
                material_slot = wanted[0]
            elif allow_append:
                # **This is what the appended-material writer is for.** A unit
                # with no free slot naming the material is not out of capacity
                # -- `manMatIndices` is int32[80] and APTS declares 63–76 — it
                # simply never needed that material here. Appending one at
                # `mnNumMaterials` is two words plus the bloom block's new
                # home, and it is the difference between refusing a mesh and
                # placing it. The slot number is decided in `_build_unit`,
                # because it depends on bytes that do not exist yet.
                ins = _Insertion(bytes(chain),
                                 prism if prism is not None
                                 else prism_for(self._relayout.world, chain),
                                 int(material_index), None)
                ins.append_slot = True
                self.insertions.append(ins)
                return ins
            else:
                raise RelayoutError(
                    "unit %d declares no free slot for material %d, so a new "
                    "mesh wearing it could never be drawn here"
                    % (unit.index, material_index),
                    obstacle="engine", path="psw/relayout")
        if material_slot is None:
            if not free:
                raise RelayoutError(
                    "unit %d has no free material slot in its own PVS row, so "
                    "a new mesh here could never be drawn" % unit.index,
                    obstacle="engine", path="psw/relayout")
            material_slot = free[0]
        elif material_slot not in free:
            raise RelayoutError(
                "slot %d of unit %d is not free -- it already names mesh %s"
                % (material_slot, unit.index,
                   _self_row(unit)[1].get(material_slot)),
                obstacle="engine", path="psw/relayout")
        material_index = unit.material_indices[material_slot]
        if prism is None:
            prism = prism_for(self._relayout.world, chain)
        ins = _Insertion(bytes(chain), prism, material_index, material_slot)
        self.insertions.append(ins)
        return ins

    # -- what a caller needs in order to choose ---------------------------
    def free_slots(self):
        """Material slots free in this unit's own PVS row, lowest first.

        The unit's *self* row (`mnUnitOffset == 0`) is the minimum requirement:
        a mesh named nowhere is a mesh the renderer never reaches. Measured on
        `APTL.PSW`, the median unit has **40** of them and none has zero, so
        this is rarely the binding constraint — unlike agreement across every
        referencing unit, where the median is 2 and 21 of 78 units have none.
        """
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self._relayout.world, 'UnitPlan.free_slots')
        row = _self_row(self.unit)
        if row is None:
            return []
        _index, used = row
        taken = set(used)
        for ins in self.insertions:
            taken.add(ins.slot)
        return [s for s in range(len(self.unit.material_indices))
                if s not in taken]

    def free_materials(self):
        """`{material index: slot}` for every material this unit could still
        draw a new mesh with, lowest slot wins.

        The vocabulary a caller choosing across two builds of a world needs:
        the *material* is the shared fact and the slot is per file.
        """
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self._relayout.world, 'UnitPlan.free_materials')
        out = {}
        for slot in self.free_slots():
            out.setdefault(self.unit.material_indices[slot], slot)
        return out

    def already_holds(self, chain):
        """Does this unit already carry a byte-identical chain? Which mesh.

        **The idempotence guard.** A position edit re-applied is a no-op; an
        insertion re-applied is a second mesh, and a bundle is a file a user
        keeps and may apply twice. So the writer can say *"this is already
        here"* instead of quietly doubling the geometry.
        """
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self._relayout.world, 'UnitPlan.already_holds')
        blob = self._relayout.world.blob
        for mesh in self.unit.meshes:
            if mesh.data_size == len(chain) and mesh.data_offset and \
                    bytes(blob[mesh.data_offset:
                               mesh.data_offset + mesh.data_size]) == chain:
                return mesh.index
        return None


def _wet_of(world, unit):
    """`mcWetRoadOffset` for a parsed unit, read from the source blob.

    Slots below it are the pre-pass retail draws before the ordinary
    material loop — on `APTS` the wet-road set in all 36 units. Foreign
    geometry does not belong there.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, '_wet_of')
    return struct.unpack_from(
        world.endian + "b", world.blob,
        unit.offset + world.layout.pvs + psw_mod.OFF_PVS_WETROAD)[0]


def _self_row(unit):
    """`(row index, {slot: mesh})` for the row describing the unit itself."""
    for i, (delta, idx) in enumerate(unit.pvs_rows or ()):
        if delta == 0:
            return i, idx
    return None


def _check_chain(chain):
    if not chain or len(chain) % 16:
        raise RelayoutError(
            "a render chain is a whole number of quadwords; this is %d bytes"
            % len(chain or b""), path="psw/relayout")
    qwc = struct.unpack_from("<I", chain, 0)[0] & 0xFFFF
    if 16 + qwc * 16 != len(chain):
        raise RelayoutError(
            "the leading DMA tag declares %d qwords (%d bytes) and the chain "
            "is %d -- `munDataSize` and the tag must agree, which is the "
            "equation `_read_mesh` decodes with"
            % (qwc, 16 + qwc * 16, len(chain)), path="psw/relayout")


def prism_for(world, chain, endian=None):
    """A bounding prism for a generated chain, from its own positions.

    Returns None where the chain yields no positions, which the caller turns
    into a refusal rather than a zero prism — a prism at the origin culls the
    mesh everywhere except the origin, so an empty bound is worse than none.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'prism_for')
    from ..bin import ps2dma
    from ..model import dmaencode
    e = endian or world.endian
    try:
        block = ps2dma.walk(chain, 0, len(chain), path="psw/relayout/new")
    except BinaryError:
        return None
    points = [v for batch in dmaencode.positions(chain, block)
              for v in (batch or ())]
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    zs = [p[2] for p in points]
    base, height = min(ys), max(ys) - min(ys)
    corners = [(min(xs), min(zs)), (max(xs), min(zs)),
               (max(xs), max(zs)), (min(xs), max(zs))]
    return [(x, base, z, height if i == 0 else 0.0)
            for i, (x, z) in enumerate(corners)]


# ---------------------------------------------------------------------------
# the file
# ---------------------------------------------------------------------------
class Relayout(object):
    """Plan render-payload edits across a world, then emit the whole file.

    **The file is the transaction.** Every unit is rebuilt, every cross-unit
    PVS cell is written and every invariant is checked before a single byte is
    returned, so a refusal leaves the caller holding the original blob and
    there is nothing to roll back. That is the same contract
    `pswwrite.apply_sector` keeps, for the same reason.
    """

    def __init__(self, world, static=None):
        from srcsdk.codecs.psw import require_authorable
        require_authorable(world, 'Relayout.__init__')
        if world.layout.generation != psw_mod.BURNOUT2_GEN:
            raise RelayoutError(
                "this is a Generation 0 streamed world (%s). Its unit is a "
                "different structure, `CSpoolBuffer` reads each chunk to a "
                "fixed address and fixes nothing up, and the Generation 0 "
                "slot size has never been read -- so there is no measured "
                "bound to refuse against" % world.layout.name,
                path="psw/relayout")
        if world.record.bound != psw_mod.BOUND_PRISM:
            raise RelayoutError(
                "this build writes the %d-byte render record with bound %r; "
                "the relayout is written against retail's 80-byte record"
                % (world.record.size, world.record.bound),
                path="psw/relayout")
        self.world = world
        #: The sibling `.pss`'s parsed model, or None. **Required before any
        #: edit that changes a unit's size** — see `build`.
        self.static = static
        self._plans = {}
        #: `[(offset, size)]` after the last successful `build()`.
        self.table = None
        #: Author the inserted mesh into every *neighbor* unit that can see it,
        #: not only into the owner's own PVS row. True is the authoring default
        #: -- a mesh visible from one unit only pops in at the unit boundary.
        #: Set False to reduce an experiment to a single viewer relationship,
        #: which is the minimum the engine will draw anything at all.
        self.cross_unit = True

    def unit(self, index):
        """The `UnitPlan` for one unit, created on first use."""
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self.world, 'Relayout.unit')
        if index not in self._plans:
            for u in self.world.units:
                if u.index == index:
                    self._plans[index] = UnitPlan(self, u)
                    break
            else:
                raise RelayoutError("this world has no unit %d" % index,
                                    path="psw/relayout")
        return self._plans[index]

    @property
    def empty(self):
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self.world, 'Relayout.empty')
        return not any(p.replacements or p.insertions
                       or p.collision is not None
                       for p in self._plans.values())

    # -- emit ---------------------------------------------------------------
    def build(self):
        """The whole file. Raises rather than returning a partial result."""
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self.world, 'Relayout.build')
        world = self.world
        blob = bytes(world.blob)
        # **A unit's index is asserted to be its position, never assumed.** The
        # PVS resolves a neighbor as `(this + delta) % len(units)`, which is
        # position arithmetic, while `mpObjects` and every message here are
        # keyed by `unit.index`. They agree on every Generation 1 file measured
        # -- and if a build ever disagreed, silently indexing one by the other
        # would write a neighbor's PVS cell into the wrong unit.
        for i, unit in enumerate(world.units):
            if unit.index != i:
                raise RelayoutError(
                    "unit %d sits at position %d; this writer's PVS "
                    "arithmetic requires the two to agree" % (unit.index, i),
                    path="psw/relayout")
        pieces = []
        for unit in world.units:
            plan = self._plans.get(unit.index)
            if plan is None or not (plan.replacements or plan.insertions
                                    or plan.collision is not None):
                pieces.append(bytearray(blob[unit.offset:
                                             unit.offset + unit.size]))
            else:
                pieces.append(build_unit(world, plan))
        # Cross-unit PVS: an inserted mesh is drawn from every unit that both
        # sees this one and has a free slot naming the same material. Done
        # after every unit is built, because a rebuilt unit's PVS bytes are in
        # the new image and a carried unit's are in the copy.
        if self.cross_unit:
            for plan in self._plans.values():
                for ins in plan.insertions:
                    _place_in_neighbours(world, pieces, plan.unit, ins,
                                         static=self.static)
        out = bytearray()
        table, at = [], 0
        for piece in pieces:
            out += piece
            table.append((at, len(piece)))
            at += len(piece)
        _verify(world, pieces, out)
        self._retile(table)
        self.table = table
        return bytes(out)

    # -- the companion index -------------------------------------------------
    def _retile(self, table):
        """Carry the new unit layout into the sibling `.pss`, or refuse.

        **This is the defect the console found on 2026-08-13, made
        unrepeatable.** This module's own header used to say a `.psw`'s units
        "tile the file by `munDataSize` with no external index". That is true
        of the `.psw` *alone* and false of the pair: the sibling `.pss` carries
        `PSSStreamLocation[mnNumOriginalHulls]`, `(seek, size)` per unit, and
        it is what the streamer reads a unit's extent with — **not**
        `munDataSize`, which the engine only sees *after* the read it sized
        from the table.

        Shipped without it, a one-granule growth in unit 8 of `APTS` produced
        exactly what that predicts: `mnNumMeshes` and `munDataSize` read back
        correct in EE RAM and `FixUpStreamUnit` relocated `mpObjects[30]` to
        the right address, while the 1,200 bytes it pointed at were never read
        -- and every unit after 8 was sought 2,048 bytes early, so the track
        loaded for ever.

        So a size change is refused unless the caller supplied the companion.
        *Enabled implies appliable*: a `.psw` this writer emits alone is one
        the engine can load, and one it emits after a resize is a hang.
        """
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self.world, 'Relayout._retile')
        source = [(u.offset, u.size) for u in self.world.units]
        if table == source:
            return
        if self.static is None:
            grew = [i for i, (a, b) in enumerate(zip(source, table)) if a != b]
            raise RelayoutError(
                "this edit changes the size or the offset of %d unit(s), "
                "starting at unit %d -- and a Generation 1 world's unit "
                "extents are indexed by the sibling .pss's "
                "PSSStreamLocation[] table, which the streamer reads instead "
                "of munDataSize. Emitting the .psw alone would ship a world "
                "whose companion still describes the old layout, and the "
                "engine loads that unit short and then seeks every later one "
                "early. Pass the parsed .pss as `static=`"
                % (len(grew), grew[0] if grew else -1),
                obstacle="sdk", path="psw/relayout")
        # `stream_table` returns the model's own list, so this updates the
        # object `psswrite` will pack from — 1P for a `.psw`, 2P for a `.p2w`,
        # which is the join `pss.StaticWorld` already owns.
        held = self.static.stream_table(bool(self.world.two_player))
        if len(held) != len(table):
            raise RelayoutError(
                "the sibling .pss indexes %d unit(s) and this world has %d, "
                "so they are not a pair" % (len(held), len(table)),
                path="psw/relayout")
        held[:] = [(int(o), int(n)) for o, n in table]

    def static_bytes(self):
        """The companion `.pss`, re-emitted with the new unit index.

        `psswrite` is a *substituting* writer and the table's record count does
        not change, so this is the same length as the source and every other
        byte is carried.
        """
        from srcsdk.codecs.psw import require_authorable
        require_authorable(self.world, 'Relayout.static_bytes')
        if self.static is None:
            raise RelayoutError("no sibling .pss was supplied",
                                path="psw/relayout")
        if self.table is None:
            raise RelayoutError(
                "build() has not run, so there is no unit layout to write",
                path="psw/relayout")
        from . import psswrite
        return psswrite.emit(self.static)


def _build_unit(world, plan):
    """One unit's new bytes: allocate, write, re-derive. No file arithmetic."""
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, '_build_unit')
    unit = plan.unit
    e = world.endian
    lay = world.layout
    src = world.blob
    buf = bytearray(src[unit.offset:unit.offset + unit.size])
    free = []                       # [(offset, length)] vacated, unit-relative
    tail = len(buf)

    def release(off, length):
        """Vacate `length` bytes at `off`, **coalescing with its neighbors**.

        Without this the list is a set of separate holes in file order, and a
        unit whose every mesh is replaced — which is what a foreign-track
        occupation does — frees its whole payload region as thirty-odd
        fragments of two to four KB. A 38 KB replacement then fits in none of
        them, goes to the tail, and the unit overruns its 237,568-byte stream
        slot while the arithmetic says it should fit. Merging adjacent holes
        makes the freed region usable at the size it actually has.
        """
        lo, hi = off, off + length
        keep = []
        for o, n in free:
            if o + n == lo:
                lo = o
            elif o == hi:
                hi = o + n
            else:
                keep.append((o, n))
        keep.append((lo, hi - lo))
        keep.sort()
        free[:] = keep

    def place(length):
        """Vacated space first, then the tail. Returns `(offset, reused)`.

        First fit rather than best fit, deliberately: a unit has a median
        88,064 bytes of headroom to its slot, so the cost of a poor fit is
        bytes nobody is short of, and first fit is the variant whose behavior
        a test can state in one sentence.
        """
        nonlocal tail
        need = _align(length, PAYLOAD_ALIGN)
        for i, (off, avail) in enumerate(free):
            if avail >= need:
                if avail == need:
                    free.pop(i)
                else:
                    free[i] = (off + need, avail - need)
                return off, True
        tail = _align(tail, PAYLOAD_ALIGN)
        off = tail
        tail += need
        if len(buf) < tail:
            buf.extend(bytes(tail - len(buf)))
        return off, False

    # --- collision: vacate first, so its bytes join the coalesced region ----
    # **Before the render replacements**, for the reason `release`'s docstring
    # gives: a collision sector is 6–84 KB and a unit whose whole population is
    # being replaced needs every hole merged before anything is spent.
    if plan.collision is not None:
        collision_mod = _collision_mod
        sector = plan.collision
        old = unit.collision or {}
        for key, count, size in (
                ("vertices", "num_vertices", collision_mod.VERTEX_SIZE),
                ("polys", "num_polys", collision_mod.POLY_SIZE)):
            ptr = unit.rel(old.get(key) or 0)
            length = (old.get(count) or 0) * size
            if ptr and length:
                release(ptr, _align(length, PAYLOAD_ALIGN))
        tree_ptr = unit.rel(unit.collision_tree or 0)
        tree_len = old.get("sector_custom_size") or 0
        if tree_ptr and tree_len:
            release(tree_ptr, _align(tree_len, PAYLOAD_ALIGN))

        verts = collision_mod.vertex_bytes(sector, e)
        polys = collision_mod.poly_bytes(sector, e)
        # The tree's length does not depend on where it lands — the pointer
        # only fills two header words — so it can be allocated before it is
        # encoded, which is what lets the encoder be handed its own address.
        tree_len = len(collision_mod.tree_bytes(sector, 0, e))
        v_off, _r = place(len(verts))
        p_off, _r = place(len(polys))
        t_off, _r = place(tree_len)
        buf[v_off:v_off + len(verts)] = verts
        buf[p_off:p_off + len(polys)] = polys
        tree = collision_mod.tree_bytes(sector, t_off, e)
        buf[t_off:t_off + len(tree)] = tree
        # `SRCCollisionSector`, ten words. The two `*_custom_size` slots are
        # 0 on every corpus unit and are carried; the three `*_custom`
        # pointers all hold the tree's address and are rewritten with it.
        struct.pack_into(e + "10I", buf, lay.collision,
                         len(sector.vertices), v_off,
                         old.get("vertex_custom_size") or 0, t_off,
                         len(sector.polys), p_off,
                         old.get("poly_custom_size") or 0, t_off,
                         len(tree), t_off)
        struct.pack_into(e + "I", buf, lay.collision_tree, t_off)

    # --- replacements: the record keeps its offset, the chain may not -------
    # **Every growing replacement vacates before any of them places.** Doing it
    # one mesh at a time means the first large chain sees only the holes freed
    # so far, which for a unit whose whole population is being replaced is one
    # small hole — so it goes to the tail and the unit overruns its slot even
    # though the freed total was ample. Vacating first lets `release` coalesce
    # the payload region before anything is spent out of it.
    placed, grow = {}, []
    for mesh in unit.meshes:
        chain = plan.replacements.get(mesh.index)
        if chain is None:
            continue
        old_off = mesh.data_offset - unit.offset
        old_len = _align(mesh.data_size, PAYLOAD_ALIGN)
        if len(chain) <= old_len:
            # A chain that still fits keeps its offset, which is what makes a
            # Tier 0 payload rewrite byte-exact.
            buf[old_off:old_off + old_len] = chain + bytes(old_len - len(chain))
            placed[mesh.index] = old_off
            spare = old_len - _align(len(chain), PAYLOAD_ALIGN)
            if spare:
                release(old_off + _align(len(chain), PAYLOAD_ALIGN), spare)
        else:
            release(old_off, old_len)
            grow.append((mesh, chain))
    for mesh, chain in grow:
        off, _reused = place(len(chain))
        buf[off:off + len(chain)] = chain
        placed[mesh.index] = off

    for mesh in unit.meshes:
        chain = plan.replacements.get(mesh.index)
        if chain is None:
            continue
        off = placed[mesh.index]
        rec = mesh.record_offset - unit.offset
        struct.pack_into(e + "I", buf, rec + psw_mod.OFF_MESH_DATA, off)
        struct.pack_into(e + "I", buf, rec + psw_mod.OFF_MESH_SIZE, len(chain))
        prism = plan.replacement_prisms.get(mesh.index)
        if prism is not None:
            for i, corner in enumerate(prism):
                struct.pack_into(e + "4f", buf,
                                 rec + psw_mod.OFF_MESH_BOUND + 16 * i,
                                 *[float(c) for c in corner])

    # --- insertions: a new record and a new chain ---------------------------
    next_index = len(unit.meshes)
    for ins in plan.insertions:
        if ins.prism is None:
            raise RelayoutError(
                "the new mesh for unit %d yields no positions, so no bounding "
                "prism can be derived -- a mesh with a zero prism is culled "
                "everywhere except the origin" % unit.index,
                path="psw/relayout")
        data_off, _r = place(len(ins.chain))
        buf[data_off:data_off + len(ins.chain)] = ins.chain
        rec_off, _r = place(world.record.size)
        ins.index = next_index
        ins.record_offset = rec_off
        ins.data_offset = data_off
        next_index += 1
        nice = nice_pointer_for(world, unit.index, ins.material_index)
        if nice is None:
            raise RelayoutError(
                "cannot derive mpNiceUsefulPointer for material %d in unit "
                "%d: no mesh in this world wears it, or the translated values "
                "disagree. `FixUpStreamUnit` relocates that field, so writing "
                "a number nothing measured would hand the engine a pointer"
                % (ins.material_index, unit.index), path="psw/relayout")
        struct.pack_into(e + "4I", buf, rec_off,
                         0,               # mePipelineID — not serialized here
                         data_off, nice, len(ins.chain))
        for i, corner in enumerate(ins.prism):
            struct.pack_into(e + "4f", buf,
                             rec_off + psw_mod.OFF_MESH_BOUND + 16 * i,
                             *[float(c) for c in corner])
        struct.pack_into(e + "I", buf,
                         lay.objects + 4 * ins.index, rec_off)
        if ins.slot is None:
            ins.slot = append_material_slot_in_piece(
                world, buf, unit.index, ins.material_index)
        # The self row is the minimum: a mesh no PVS cell names is never drawn.
        row = _self_row(unit)
        if row is None:
            raise RelayoutError(
                "unit %d has no PVS row for itself, so an inserted mesh could "
                "not be named" % unit.index, obstacle="engine",
                path="psw/relayout")
        cell = (world.pvs_offset + psw_mod.OFF_PVS_LIST
                + row[0] * PVSMESH_SIZE + OFF_PVSMESH_INDEX + ins.slot)
        buf[cell] = ins.index & 0xFF
        ins.placements.append((unit.index, row[0], ins.slot, False))

    if plan.insertions:
        struct.pack_into(e + "i", buf, lay.num_meshes, next_index)

    # --- the unit's own length ---------------------------------------------
    size = _align(len(buf), UNIT_GRANULE)
    if len(buf) < size:
        buf.extend(bytes(size - len(buf)))
    if size > SLOT_BYTES:
        raise RelayoutError(
            "unit %d would be %d bytes and the stream slot is %d. The unit is "
            "DMA'd whole into a fixed slot, so this would overrun the next "
            "one" % (unit.index, size, SLOT_BYTES),
            obstacle="capacity", path="psw/relayout")
    struct.pack_into(e + "I", buf, lay.data_size, size)
    return buf


def build_unit(world, plan):
    """`_build_unit`, with one fallback, and only for one obstacle.

    A capacity refusal is retried once by `_repack_unit`. **Everything else is
    re-raised untouched, and so is the capacity refusal itself if the repack
    cannot prove what it reclaimed or still will not fit.** A unit that fits
    never reaches the fallback, so its bytes are the bytes `_build_unit`
    always produced — the new path recovers a refusal, it does not choose a
    layout.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'build_unit')
    try:
        return _build_unit(world, plan)
    except RelayoutError as refusal:
        if refusal.obstacle != "capacity":
            raise
        try:
            return _repack_unit(world, plan)
        except RelayoutError:
            # The original refusal is the honest one: the repack is an offer,
            # and a failed offer leaves the answer exactly where it was.
            raise refusal


def _repack_unit(world, plan):
    """The same unit, with the bytes nothing names left out.

    **A capacity-recovery fallback, not a second allocator.** `_build_unit`
    keeps every surviving payload where it is and spends the holes it vacated;
    when the holes do not add up it refuses. This rebuilds the payload region
    instead — every extent something names, in the order it already has, with
    the alignment the format states — so the unit weighs what its contents
    weigh. On CTYL unit 26 that is 233,472 bytes down to 225,280 against a
    237,568-byte slot the ordinary placement missed by 18,432.

    Nothing is reordered and nothing is searched. The order is the file's own
    offset order and the alignment is fixed, which is what makes the output a
    function of the input and lets a test state it in one sentence.

    It refuses, and hands the original capacity refusal back, when:

      * the plan inserts a mesh — an insertion writes a PVS cell in other
        units and a record this pass has no index for;
      * `unit_slack` cannot audit the unit, or reports a run some pointer
        addresses that is not a zero-count `mpLTM`;
      * a replaced mesh has no named payload to substitute for;
      * the repacked unit still exceeds the slot, or fails its own
        post-conditions.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, '_repack_unit')
    unit = plan.unit
    e, lay, src, base = world.endian, world.layout, world.blob, unit.offset
    shift = world.pvs_offset - lay.pvs

    if plan.insertions:
        raise RelayoutError(
            "unit %d's plan inserts %d mesh(es); the capacity repack moves "
            "what a unit already holds and does not author"
            % (unit.index, len(plan.insertions)),
            obstacle="sdk", path="psw/relayout/repack")

    runs = unit_slack(world, unit)          # refuses without the .pss counts
    unknown = [r for r in runs if r.verdict == UNKNOWN]
    if unknown:
        raise RelayoutError(
            "unit %d holds %d unnamed run(s) that a relocated pointer "
            "addresses and this module cannot account for -- the first is "
            "+%d for %d bytes, read by %s. A repack that moved it would be "
            "guessing" % (unit.index, len(unknown), unknown[0].offset,
                          unknown[0].length, unknown[0].fields[0][0]),
            obstacle="sdk", path="psw/relayout/repack")

    sector = plan.collision if plan.collision is not None \
        else unit.collision_sector(world)

    movable = [r for r in unit_resources(world, unit)
               if not r.kind.startswith("collision/")]
    payload = dict(((r.kind, r.offset),
                    bytes(src[base + r.offset:base + r.offset + r.length]))
                   for r in movable)
    for mesh in unit.meshes:
        chain = plan.replacements.get(mesh.index)
        if chain is None:
            continue
        key = ("mesh[%d]/render" % mesh.index, mesh.data_offset - base)
        if key not in payload:
            raise RelayoutError(
                "unit %d mesh %d is being replaced and names no render "
                "payload to replace" % (unit.index, mesh.index),
                obstacle="sdk", path="psw/relayout/repack")
        payload[key] = bytes(chain)

    out = bytearray(src[base:base + lay.header_size])
    placed, carried_at, gaps = {}, {}, []

    def emit(bytes_, to, what):
        at = _align(len(out), to)
        if at > len(out):
            gaps.append((len(out), at - len(out), to, what))
            out.extend(bytes(at - len(out)))
        out.extend(bytes_)
        return at

    # The file's own order, with the runs a pointer still addresses in their
    # own places among it.
    order = [(r.offset, "res", r) for r in movable]
    order += [(r.offset, "run", r) for r in runs if r.verdict == CARRIED]
    order.sort(key=lambda row: row[0])
    for _off, what, r in order:
        if what == "run":
            carried_at[r.offset] = emit(
                bytes(src[base + r.offset:base + r.offset + r.length]),
                PAYLOAD_ALIGN, "carried run")
            continue
        # A DMA chain keeps the cache line the exporter gave it. `_build_unit`
        # settles for 16 and the engine accepts it; this pass is rebuilding
        # the whole region anyway, so it costs alignment bytes and no risk.
        to = psw_mod.RENDER_ALIGN if r.kind.endswith("/render") \
            else PAYLOAD_ALIGN
        placed[(r.kind, r.offset)] = emit(payload[(r.kind, r.offset)], to,
                                          r.kind)

    v_off = p_off = t_off = 0
    tree = b""
    if sector is not None:
        verts = _collision_mod.vertex_bytes(sector, e)
        polys = _collision_mod.poly_bytes(sector, e)
        v_off = emit(verts, PAYLOAD_ALIGN, "collision/vertices")
        p_off = emit(polys, PAYLOAD_ALIGN, "collision/polygons")
        t_off = _align(len(out), PAYLOAD_ALIGN)
        tree = _collision_mod.tree_bytes(sector, t_off, e)
        emit(tree, PAYLOAD_ALIGN, "collision/tree")

    # --- re-derive every relocated pointer ---------------------------------
    for r in movable:
        at = placed[(r.kind, r.offset)]
        if r.field is not None:
            struct.pack_into(e + "I", out, r.field, at)
    for label in ("instanced", "lit_instanced"):
        info = [key for key in placed if key[0] == "%s/info" % label]
        if not info:
            continue
        info_at, old_info = placed[info[0]], info[0][1]
        count = (getattr(world, "instance_counts", None) or {}).get(
            "instances" if label == "instanced" else "lit_instances", 0)
        for i in range(count):
            num, ltm = struct.unpack_from(
                e + "iI", src,
                base + old_info + i * psw_mod.INSTANCE_INFO_SIZE)
            field = info_at + i * psw_mod.INSTANCE_INFO_SIZE + 4
            if num > 0:
                key = ("%s/matrices[%d]" % (label, i), ltm)
                if key not in placed:
                    raise RelayoutError(
                        "unit %d %s[%d] names %d matrices at +%d and the "
                        "audit did not name them" % (unit.index, label, i,
                                                     num, ltm),
                        obstacle="sdk", path="psw/relayout/repack")
                struct.pack_into(e + "I", out, field, placed[key])
            elif ltm:
                # A zero count still points somewhere. It points at the same
                # bytes it always did, moved — never at a byte chosen for it.
                for off, at in carried_at.items():
                    length = [x.length for x in runs if x.offset == off][0]
                    if off <= ltm < off + length:
                        struct.pack_into(e + "I", out, field,
                                         at + (ltm - off))
                        break
                else:
                    raise RelayoutError(
                        "unit %d %s[%d] has a zero count and a live mpLTM at "
                        "+%d that no carried run holds"
                        % (unit.index, label, i, ltm),
                        obstacle="sdk", path="psw/relayout/repack")
    # **A zero-count array is still addressed, and coronas do it too.**
    # `unit_resources` names a corona array only when its count is positive, so
    # a stale `mpCoronas[k]` — 3 of unit 28's 4 slots, aliasing the live
    # array — is relocated by `FixUpStreamUnit` and moved by nothing here. It
    # follows the bytes it used to address, by the same delta as everything
    # else, and is left alone when nothing this pass moved holds them.
    moved = [(r.offset, r.length, placed[(r.kind, r.offset)]) for r in movable]
    moved += [(off, [x.length for x in runs if x.offset == off][0], at)
              for off, at in carried_at.items()]
    for k in range(4):
        count, = struct.unpack_from(e + "i", src,
                                    base + lay.num_coronas + shift + 4 * k)
        field = lay.coronas + shift + 4 * k
        ptr, = struct.unpack_from(e + "I", src, base + field)
        if count > 0 or not ptr:
            continue
        for off, length, at in moved:
            if off <= ptr < off + length:
                struct.pack_into(e + "I", out, field, at + (ptr - off))
                break

    for mesh in unit.meshes:
        rec_at = placed[("mesh[%d]/record" % mesh.index,
                         mesh.record_offset - base)]
        if not (mesh.data_offset and mesh.data_size):
            continue
        key = ("mesh[%d]/render" % mesh.index, mesh.data_offset - base)
        struct.pack_into(e + "I", out, rec_at + psw_mod.OFF_MESH_DATA,
                         placed[key])
        struct.pack_into(e + "I", out, rec_at + psw_mod.OFF_MESH_SIZE,
                         len(payload[key]))
        prism = plan.replacement_prisms.get(mesh.index)
        if prism is not None:
            for i, corner in enumerate(prism):
                struct.pack_into(e + "4f", out,
                                 rec_at + psw_mod.OFF_MESH_BOUND + 16 * i,
                                 *[float(c) for c in corner])
    if sector is not None:
        old = unit.collision or {}
        struct.pack_into(e + "10I", out, lay.collision,
                         len(sector.vertices), v_off,
                         old.get("vertex_custom_size") or 0, t_off,
                         len(sector.polys), p_off,
                         old.get("poly_custom_size") or 0, t_off,
                         len(tree), t_off)
        struct.pack_into(e + "I", out, lay.collision_tree, t_off)

    size = _align(len(out), UNIT_GRANULE)
    if len(out) < size:
        out.extend(bytes(size - len(out)))
    struct.pack_into(e + "I", out, lay.data_size, size)
    if size > SLOT_BYTES:
        raise RelayoutError(
            "unit %d is %d bytes with every unnamed byte reclaimed and the "
            "stream slot is %d" % (unit.index, size, SLOT_BYTES),
            obstacle="capacity", path="psw/relayout/repack")
    _verify_repack(world, plan, out, placed, payload, gaps, sector,
                   sum(r.length for r in runs if r.verdict == CARRIED))
    return out


def _verify_repack(world, plan, out, placed, payload, gaps, sector,
                   carried):
    """What the repacked unit must be able to say about itself.

    Scoped to the unit this pass built, deliberately: these are assertions
    about a *new* layout, and firing them on a carried unit would turn a file
    the engine already loads into a refusal.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, '_verify_repack')
    unit = plan.unit
    e, lay = world.endian, world.layout
    size = len(out)

    for _at, length, to, what in gaps:
        if length >= to:
            raise RelayoutError(
                "unit %d left %d bytes before %s, which aligns to %d -- the "
                "repack may only spend alignment" % (unit.index, length,
                                                     what, to),
                path="psw/relayout/repack")
    # **The carried runs are bytes this pass wrote and no payload names.**
    # Leaving them out of the sum made the check pass on units 26 and 28 by
    # luck — 728 and 456 bytes, both under the granule it compares against --
    # and it would have fired on a unit carrying more.
    accounted = (lay.header_size + sum(len(b) for b in payload.values())
                 + sum(l for _a, l, _t, _w in gaps) + carried)
    if sector is not None:
        accounted += (len(_collision_mod.vertex_bytes(sector, e))
                      + len(_collision_mod.poly_bytes(sector, e))
                      + len(_collision_mod.tree_bytes(sector, 0, e)))
    slack = size - accounted
    if not 0 <= slack < UNIT_GRANULE:
        raise RelayoutError(
            "unit %d has %d bytes this pass cannot account for; a repack ends "
            "with alignment and the granule tail and nothing else"
            % (unit.index, slack), path="psw/relayout/repack")

    # Every render payload is the payload, byte for byte, at its new address.
    for mesh in unit.meshes:
        if not (mesh.data_offset and mesh.data_size):
            continue
        key = ("mesh[%d]/render" % mesh.index, mesh.data_offset - unit.offset)
        at, want = placed[key], payload[key]
        if bytes(out[at:at + len(want)]) != want:
            raise RelayoutError(
                "unit %d mesh %d's render payload did not survive the move"
                % (unit.index, mesh.index), path="psw/relayout/repack")

    # Every relocated pointer is inside the unit — **including a zero-count
    # `mpLTM`**, which is the one this pass could dangle and the ordinary
    # `_verify` does not look at.
    for name, _at, got in relocated_fields(world, unit, blob=bytes(out),
                                          base=0, size=size):
        if got and got >= size:
            raise RelayoutError(
                "unit %d's %s reads +%d, outside its own %d bytes"
                % (unit.index, name, got, size), path="psw/relayout/repack")

    if sector is None:
        return
    coll = struct.unpack_from(e + "10I", out, lay.collision)
    tree_ptr, = struct.unpack_from(e + "I", out, lay.collision_tree)
    got = _collision_mod.read_sector(
        bytes(out), e, 0, size,
        {"num_vertices": coll[0], "vertices": coll[1],
         "num_polys": coll[4], "polys": coll[5]}, tree_ptr,
        unit_index=unit.index)
    if len(got.vertices) != len(sector.vertices) \
            or len(got.polys) != len(sector.polys) \
            or len(got.tree.branches) != len(sector.tree.branches) \
            or len(got.tree.leaves) != len(sector.tree.leaves):
        raise RelayoutError(
            "unit %d's collision sector does not read back as the one placed"
            % unit.index, path="psw/relayout/repack")
    problems = _collision_mod.verify(got)
    if problems:
        raise RelayoutError(
            "unit %d's repacked collision leaves do not partition its "
            "polygons: %s" % (unit.index, "; ".join(problems[:2])),
            path="psw/relayout/repack")


def e_of(world):
    """The struct prefix for a world's byte order, as one owner."""
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'e_of')
    return world.endian + "b"


def append_material_slot_in_piece(world, piece, unit_index, material_index):
    """Append one material slot to a unit's PVS, in its already-built bytes.

    `plan_material_slot` states the rule — **the slot is computed, never
    searched**: it is `mnNumMaterials`, because that is pass B's upper bound and
    the only index an append may occupy. This is the same operation against a
    unit's bytes rather than the whole file, which is what a cross-unit
    insertion needs: the viewer that must name a new mesh is not the unit being
    rebuilt.

    **And it moves the bloom block, which the two-word version could not see.**
    `RenderWorldPostSpecular` draws `[mnNumMaterials, +mnNumBloom2Materials)`,
    so the bloom pass is *based* on the count rather than bounded by it.
    Incrementing the count alone therefore does not append a slot — it slides
    the bloom window one slot forward, off the entry the world compiler
    authored and onto an unauthored one. That is exactly what made the v1
    appended-material probe a no-op by construction
    (`B3_B2_TRACK_PORT_CLOSURE.md` §7h): it moved slot 73 out of pass C into
    pass B and drew nothing new.

    So the bloom entries are carried up with the window, `manMatIndices` and
    every row's `macMeshIndex` alike, and pass C ends up reading byte-identical
    content at its new base. Measured on `APTS`: 29 of 36 units carry
    `mnNumBloom2Materials == 1` and 7 carry 0, so this is the ordinary case and
    not an edge one.

    Returns the slot. Raises rather than writing a partial edit.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'append_material_slot_in_piece')
    e = world.endian
    lay = world.layout
    pvs = world.pvs_offset
    n_off = pvs + psw_mod.OFF_PVS_NUM_MATERIALS
    n, = struct.unpack_from(e + "i", piece, n_off)
    bloom, = struct.unpack_from(e + "h", piece, pvs + psw_mod.OFF_PVS_NUM_BLOOM)
    if bloom < 0:
        raise RelayoutError(
            "unit %d declares mnNumBloom2Materials %d" % (unit_index, bloom),
            path="psw/matslot")
    if not 0 <= n:
        raise RelayoutError(
            "unit %d declares mnNumMaterials %d" % (unit_index, n),
            path="psw/matslot")
    #: One slot for the appended material **plus** the bloom block's new home.
    if n + 1 + bloom > psw_mod.MAX_UNIT_MATERIALS:
        raise RelayoutError(
            "unit %d declares %d materials and %d bloom slot(s); appending "
            "would need %d of manMatIndices[%d]"
            % (unit_index, n, bloom, n + 1 + bloom,
               psw_mod.MAX_UNIT_MATERIALS),
            obstacle="engine", path="psw/matslot")
    mat_at = pvs + psw_mod.OFF_PVS_MAT_INDICES
    # Move the bloom block up one, highest first so it cannot overwrite itself.
    for i in range(bloom - 1, -1, -1):
        v, = struct.unpack_from(e + "i", piece, mat_at + 4 * (n + i))
        struct.pack_into(e + "i", piece, mat_at + 4 * (n + i + 1), v)
    nvis, = struct.unpack_from(e + "i", piece, pvs + psw_mod.OFF_PVS_NUM_VISIBLE)
    for row in range(max(0, min(nvis, MAX_PVS_ROWS))):
        base = (pvs + psw_mod.OFF_PVS_LIST + row * PVSMESH_SIZE
                + OFF_PVSMESH_INDEX)
        for i in range(bloom - 1, -1, -1):
            piece[base + n + i + 1] = piece[base + n + i]
        #: **Clear the slot being appended into, in every row.** Entries above
        #: `mnNumMaterials` hold no canonical padding — measured over `APTS`
        #: they are `0` (x305), `65` (x33), `86` and `39` — and the mesh cells
        #: beside them are equally stale. Raising the bound brings whatever
        #: byte sits there *inside pass B*, where a value that is not `-1` names
        #: a real mesh of the row's unit and draws it with the appended
        #: material. Slot 73 of unit 20 was exactly such a byte (§7e).
        piece[base + n] = psw_mod.NO_MESH & 0xFF
    struct.pack_into(e + "i", piece, mat_at + 4 * n, int(material_index))
    struct.pack_into(e + "i", piece, n_off, n + 1)
    return n


def _place_in_neighbours(world, pieces, unit, ins, static=None):
    """Name an inserted mesh in every other unit that can see this one.

    **Visibility is authored in the viewer, not the owner.** A PVS row belongs
    to the unit whose camera is active and names, per material *slot of that
    unit*, which mesh of the referenced unit wears it. So a mesh added to unit
    U is drawn only while some unit V is current *and* V's own arrays name it --
    the contract is per `(V, U, mesh, slot)`, and authoring the owner alone
    reaches exactly one viewer out of up to seventeen.

    Slot numbering is per unit, so the same material sits at a different slot in
    each viewer and the join is on the **material index**, never on the slot
    number — reading it the other way would paint the new mesh with whatever
    material happened to share its slot elsewhere.

    A viewer with a free slot **already naming** that material uses it, which
    changes nothing else in the file. A viewer with none **appends** one, which
    is `append_material_slot_in_piece` and is refusable. Nothing is displaced
    either way: taking an occupied slot would delete geometry to add geometry.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, '_place_in_neighbours')
    n = len(world.units)
    for other in world.units:
        for row, (delta, used) in enumerate(other.pvs_rows or ()):
            if (other.index + delta) % n != unit.index:
                continue
            if other.index == unit.index and delta == 0:
                continue            # already written by `_build_unit`
            #: **Prefer the ordinary material loop to the pre-pass.** Retail
            #: draws `[0, mcWetRoadOffset)` as a separate first range, and on
            #: `APTS` those three slots are the wet-road set in all 36 units --
            #: material 72 (the one material whose texture pointer resolves to
            #: nothing) plus `APT_RoadBlankWET` and `APT_RoadStrpdWET`. Placing
            #: foreign scenery there would submit it in a pass authored for a
            #: road surface under weather. Ordinary slots first; a pre-pass slot
            #: only if the viewer offers nothing else.
            wet, = struct.unpack_from(
                e_of(world), pieces[other.index],
                world.pvs_offset + psw_mod.OFF_PVS_WETROAD)
            slot = None
            ordinary = [c for c, m in enumerate(other.material_indices or ())
                        if m == ins.material_index and c not in used
                        and c >= wet]
            fallback = [c for c, m in enumerate(other.material_indices or ())
                        if m == ins.material_index and c not in used
                        and c < wet]
            if ordinary:
                slot = ordinary[0]
            elif fallback:
                slot = fallback[0]
            if slot is not None:
                cell = (world.pvs_offset + psw_mod.OFF_PVS_LIST
                        + row * PVSMESH_SIZE + OFF_PVSMESH_INDEX + slot)
                pieces[other.index][cell] = ins.index & 0xFF
                ins.placements.append((other.index, row, slot, False))
                break
            # No slot of this viewer names the material — append one.
            if static is not None and \
                    ins.material_index >= len(static.materials):
                ins.refusals.append(
                    (other.index, row,
                     "material %d does not exist in the host .pss (%d declared)"
                     % (ins.material_index, len(static.materials))))
                break
            try:
                slot = append_material_slot_in_piece(
                    world, pieces[other.index], other.index,
                    ins.material_index)
            except RelayoutError as exc:
                ins.refusals.append((other.index, row, str(exc)))
                break
            cell = (world.pvs_offset + psw_mod.OFF_PVS_LIST
                    + row * PVSMESH_SIZE + OFF_PVSMESH_INDEX + slot)
            pieces[other.index][cell] = ins.index & 0xFF
            ins.placements.append((other.index, row, slot, True))
            break


# ---------------------------------------------------------------------------
# validation — everything, before anything is returned
# ---------------------------------------------------------------------------
def _verify(world, pieces, out):
    """Every structural law the reader decodes with, re-checked on the output.

    **Checked against the emitted bytes, not against the plan.** The writer's
    intent is exactly what a defect would be consistent with, so the invariants
    are re-read out of the buffer the caller is about to receive — the same
    argument `psswrite.verify` makes for running `_solve_base` on its own
    output.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, '_verify')
    e = world.endian
    lay = world.layout
    total = 0
    counts = []
    for i, buf in enumerate(pieces):
        size = len(buf)
        if size % UNIT_GRANULE:
            raise RelayoutError(
                "unit %d is %d bytes, not a multiple of %d -- every one of "
                "30,142 corpus units is" % (i, size, UNIT_GRANULE),
                path="psw/relayout")
        if size > SLOT_BYTES:
            raise RelayoutError("unit %d is %d bytes, past the %d-byte slot"
                                % (i, size, SLOT_BYTES),
                                obstacle="capacity", path="psw/relayout")
        if size < lay.header_size:
            raise RelayoutError("unit %d is shorter than its own header" % i,
                                path="psw/relayout")
        declared, = struct.unpack_from(e + "I", buf, lay.data_size)
        if declared != size:
            raise RelayoutError(
                "unit %d declares munDataSize %d and is %d bytes long"
                % (i, declared, size), path="psw/relayout")
        num, = struct.unpack_from(e + "i", buf, lay.num_meshes)
        if not 0 <= num <= psw_mod.MAX_MESHES:
            raise RelayoutError("unit %d declares %d meshes; mpObjects holds %d"
                                % (i, num, psw_mod.MAX_MESHES),
                                path="psw/relayout")
        counts.append(num)
        offsets = struct.unpack_from(e + "%dI" % num, buf,
                                     lay.objects) if num else ()
        for k, rel in enumerate(offsets):
            if not rel or rel % PAYLOAD_ALIGN \
                    or rel + world.record.size > size:
                raise RelayoutError(
                    "unit %d mpObjects[%d] is +%d, which is not a 16-aligned "
                    "record inside a %d-byte unit" % (i, k, rel, size),
                    path="psw/relayout")
            data, nice, dsize = struct.unpack_from(
                e + "3I", buf, rel + psw_mod.OFF_MESH_DATA)
            if not data or data % PAYLOAD_ALIGN or data + dsize > size:
                raise RelayoutError(
                    "unit %d mesh %d names render data [+%d, +%d) in a "
                    "%d-byte unit" % (i, k, data, data + dsize, size),
                    path="psw/relayout")
            raw, = struct.unpack_from(e + "I", buf, data)
            if 16 + (raw & 0xFFFF) * 16 != dsize:
                raise RelayoutError(
                    "unit %d mesh %d: the DMA tag declares %d bytes and "
                    "munDataSize says %d" % (i, k, 16 + (raw & 0xFFFF) * 16,
                                             dsize), path="psw/relayout")
        # pointers `FixUpStreamUnit` relocates, each in range or null
        shift = world.pvs_offset - lay.pvs
        fields = [lay.collision_tree, lay.instanced + shift,
                  lay.lit_instanced + shift]
        fields += [lay.collision + o for o in (4, 12, 20, 28, 36)]
        fields += [lay.coronas + shift + 4 * k for k in range(4)]
        for at in fields:
            ptr, = struct.unpack_from(e + "I", buf, at)
            if ptr and ptr >= size:
                raise RelayoutError(
                    "unit %d holds a relocated pointer at +%d reading +%d, "
                    "outside its own %d bytes" % (i, at, ptr, size),
                    path="psw/relayout")
        # **The collision sector is verified by reading it, not by measuring
        # it.** Every other check here tests one field; a sector is six fields
        # and a tree, and the only thing that establishes they agree is walking
        # the tree the way the engine will. `model.collision` is that walk, and
        # using it here means a relayout cannot emit a sector the SDK's own
        # ordinary reader would refuse.
        coll = struct.unpack_from(e + "10I", buf, lay.collision)
        tree_ptr, = struct.unpack_from(e + "I", buf, lay.collision_tree)
        if tree_ptr and coll[0] and coll[4]:
            fields = {"num_vertices": coll[0], "vertices": coll[1],
                      "num_polys": coll[4], "polys": coll[5]}
            try:
                sector = _collision_mod.read_sector(
                    bytes(buf), e, 0, size, fields, tree_ptr, unit_index=i)
            except _collision_mod.CollisionError as exc:
                raise RelayoutError(
                    "unit %d's collision sector does not read back: %s"
                    % (i, exc), path="psw/relayout/collision")
            problems = _collision_mod.verify(sector)
            if problems:
                raise RelayoutError(
                    "unit %d's collision leaves do not partition its polygons: "
                    "%s" % (i, "; ".join(problems[:2])),
                    path="psw/relayout/collision")
        total += size
    if total != len(out):
        raise RelayoutError("the units do not tile the file (%d vs %d)"
                            % (total, len(out)), path="psw/relayout")
    _verify_pvs(world, pieces, counts)


def _verify_pvs(world, pieces, counts):
    """Every `macMeshIndex` entry still indexes a mesh that exists.

    **Checked for the whole file, not for the edited unit.** A row in unit C
    names meshes of unit U, so changing U's mesh count is a claim about C's
    rows — the same unit-relative trap that reported 12.7% of entries out of
    range when they were checked against the unit that owns the PVS instead of
    the one the row refers to.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, '_verify_pvs')
    e = world.endian
    lay = world.layout
    n = len(pieces)
    for i, buf in enumerate(pieces):
        base = world.pvs_offset
        nvis, = struct.unpack_from(e + "i", buf,
                                   base + psw_mod.OFF_PVS_NUM_VISIBLE)
        nmat, = struct.unpack_from(e + "i", buf,
                                   base + psw_mod.OFF_PVS_NUM_MATERIALS)
        if not 0 <= nmat <= psw_mod.MAX_UNIT_MATERIALS:
            raise RelayoutError("unit %d declares %d materials" % (i, nmat),
                                path="psw/relayout")
        room = ((psw_mod.OFF_PVS_NUM_MATERIALS - psw_mod.OFF_PVS_LIST)
                // PVSMESH_SIZE)
        for row in range(min(max(nvis, 0), room)):
            rec = base + psw_mod.OFF_PVS_LIST + row * PVSMESH_SIZE
            delta, = struct.unpack_from(e + "i", buf,
                                        rec + psw_mod.OFF_PVSMESH_UNIT)
            target = (i + delta) % n
            entries = struct.unpack_from(e + "%db" % nmat, buf,
                                         rec + OFF_PVSMESH_INDEX) if nmat else ()
            for slot, mesh in enumerate(entries):
                if mesh == psw_mod.NO_MESH:
                    continue
                if not 0 <= mesh < counts[target]:
                    raise RelayoutError(
                        "unit %d row %d slot %d names mesh %d of unit %d, "
                        "which declares %d"
                        % (i, row, slot, mesh, target, counts[target]),
                        path="psw/relayout")


# ---------------------------------------------------------------------------
# appending a material to a unit's PVS
# ---------------------------------------------------------------------------
#: `PSWStreamPVS.manMatIndices` is `int32[80]` and the render loop is, from
#: `CStreamedWorld::RenderWorld` @`0x00244AE0` in the Aug 5 prototype:
#:
#:     for (slot = mcWetRoadOffset; slot < mnNumMaterials; slot++)
#:         SetCurrentMaterial(..., manMatIndices[slot], ...)
#:
#: read out of the disassembly rather than inferred --
#: `0x245120 lb $s1, 596($v0)` initializes the index from `mcWetRoadOffset`,
#: `0x245124 lw $s5, 2028($v0)` loads the bound from `mnNumMaterials`,
#: `0x245000 lw $a1, 2032($v1)` is `manMatIndices[slot]`, and
#: `0x2450dc/e0/e4` are `slot++`, `slot < bound`, `branch`. (Those are the
#: *prototype* offsets: its PVS sits at unit+580 because `mTrackHull` is still
#: present, where retail's is at +516. Reading the retail numbers against a
#: prototype image is what made an earlier pass conclude this loop was not in
#: `RenderWorld` at all.)
#:
#: Three consequences, and they are why this operation is four lines:
#:
#: * the loop's **upper** bound is `mnNumMaterials`, so appending at that index
#:   and incrementing it adds exactly one iteration;
#: * the partition is at the **head** — `mcWetRoadOffset` is the loop's
#:   *starting* index, not an end boundary — so an append cannot disturb it;
#: * **`mnNumBloom2Materials` is never read by `RenderWorld`** (0 of its 1,021
#:   instructions), so it does not partition this array and nothing about it
#:   needs adjusting.
#:
#: Hence: no shift, no re-indexing of `macMeshIndex`, no bloom arithmetic.


class SlotAssignment(object):
    """One appended material slot, and every byte it will change."""

    __slots__ = ("unit_index", "slot", "material_index", "patches")

    def __init__(self, unit_index, slot, material_index, patches):
        self.unit_index = unit_index
        self.slot = slot
        self.material_index = material_index
        #: `[(absolute offset, bytes)]` — exactly two entries, always.
        self.patches = patches

    def __repr__(self):                                      # pragma: no cover
        return ("<SlotAssignment unit %d slot %d -> material %d>"
                % (self.unit_index, self.slot, self.material_index))


def plan_material_slot(world, unit, material_index, static=None):
    """Plan an append of `material_index` to `unit`'s PVS. Raises on refusal.

    **The slot is not searched for, it is computed.** `slot` is exactly
    `mnNumMaterials`, because that is the loop's upper bound and the only index
    an append may occupy. Two neighboring ideas are deliberately *not*
    implemented:

    * **Do not reuse a `macMeshIndex == -1` slot.** That is a slot whose
      material the unit already names and simply draws nothing for — a
      different concept, and taking it would silently rebind an existing
      material.
    * **Do not look for an "unused" value above the bound.** Measured over
      APTS: entries above `mnNumMaterials` hold `0` (x305), `65` (x33), `86`
      and `39`. There is no canonical padding value, so "looks unused" is not
      a property this writer may test.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'plan_material_slot')
    lay = world.layout
    e = world.endian
    blob = world.blob
    pvs = unit.offset + lay.pvs
    n_off = pvs + psw_mod.OFF_PVS_NUM_MATERIALS
    n, = struct.unpack_from(e + "i", blob, n_off)

    if n < 0:
        raise RelayoutError(
            "unit %d declares mnNumMaterials %d" % (unit.index, n),
            path="psw/matslot")
    if n >= psw_mod.MAX_UNIT_MATERIALS:
        raise RelayoutError(
            "unit %d already declares %d materials and manMatIndices is "
            "int32[%d]; there is no slot to append to"
            % (unit.index, n, psw_mod.MAX_UNIT_MATERIALS),
            obstacle="engine", path="psw/matslot")

    if not isinstance(material_index, int) or material_index < 0:
        raise RelayoutError(
            "material index %r is not a non-negative integer"
            % (material_index,), path="psw/matslot")
    if static is None:
        raise RelayoutError(
            "the sibling .pss is required: manMatIndices holds an index into "
            "its material table, and a writer that cannot check the index "
            "would author a material that does not exist",
            path="psw/matslot")
    have = len(static.materials)
    if material_index >= have:
        raise RelayoutError(
            "material %d does not exist; the host .pss declares %d materials "
            "(0..%d)" % (material_index, have, have - 1),
            path="psw/matslot")

    slot_off = (pvs + psw_mod.OFF_PVS_MAT_INDICES
                + n * 4)
    patches = [(slot_off, struct.pack(e + "i", int(material_index))),
               (n_off, struct.pack(e + "i", n + 1))]
    return SlotAssignment(unit.index, n, material_index, patches)


def assign_free_material_slot(blob, world, unit, material_index, static=None):
    """`(bytes, SlotAssignment)` — append one material to `unit`'s PVS.

    Refusal-first: the plan is fully checked before a byte is produced, so a
    refused call leaves the caller holding the original image.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'assign_free_material_slot')
    plan_ = plan_material_slot(world, unit, material_index, static=static)
    out = bytearray(blob)
    for off, data in plan_.patches:
        out[off:off + len(data)] = data
    return bytes(out), plan_


def material_slots(world, unit):
    """`(wet_road_offset, n_materials, indices)` as the file states them.

    `indices` is the whole `int32[80]`, so a caller can see the unvisited tail
    rather than being handed only the rendered range.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'material_slots')
    lay, e, blob = world.layout, world.endian, world.blob
    pvs = unit.offset + lay.pvs
    wet, = struct.unpack_from(e + "b", blob, pvs + psw_mod.OFF_PVS_WETROAD)
    n, = struct.unpack_from(e + "i", blob,
                            pvs + psw_mod.OFF_PVS_NUM_MATERIALS)
    idx = list(struct.unpack_from(e + "%di" % psw_mod.MAX_UNIT_MATERIALS,
                                  blob, pvs + psw_mod.OFF_PVS_MAT_INDICES))
    return wet, n, idx
