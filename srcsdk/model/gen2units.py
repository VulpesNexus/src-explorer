"""srcsdk.model.gen2units — what a Generation 2/3 streaming unit owns.

`model.gen2track` reads the geometry out of a `STREAMED.DAT` unit and stops
there. Four subsystems hang off the same two records and nothing read them:

    CB4StreamedTrackLODAndCollisionData      sizeof = 176
      +96   mTrackHull          CB4StreamedTrackHull, 48 (`track_hull`)
      +144  mpKDTree            -> CGtCollisionKDTree
      +148  mpaIrradianceData   -> CGtIrradianceMapCompressed[] (9 x s8;
                                   `irradiance_extent`)
      +152  mInstanceManager    CB4InstanceManager, 8
      +160  mpCoronas           -> CB4CoronaStaticArray[4]

    CB4StreamedTrackHighData        sizeof = 3200 (Revenge) / 4352 (Dominator)
      +3176 / +4328   mpaParticleEmitterData      -> CB4ParticleEmitterData[]
      +3180 / +4332   mpaParticleEmitterMatrices  -> CGtMatrix[]
      +3184 / +4336   mu16NumParticleEmitters
      +4340           mpaAudioEmitterData         -> CB4AudioEmitterData[]
      +4344           mpaAudioEmitterMatrices     -> CGtMatrix[]
      +4348           mu16NumAudioEmitters

**Collision is per streaming unit, and that is the whole answer to Burnout 3.**
`FixUp__35CB4StreamedTrackLODAndCollisionDatai` (Revenge 0x2c1498) rebases
`mpKDTree` against `this` and hands it straight to `CGtCollisionKDTree::FixUp`
at 0x2dc6d8 — the same function `model.gen2collision` already documents for
the whole-track tree in `STATIC.DAT`. So the two are the *same structure in two
places*, and a title is free to use either. Measured on the corpus, every
Generation 2/3 PS2 title populates the per-unit tree on every LOD unit of every
track that ships collision at all, Burnout 3 included; the whole-track tree is
Revenge's and Burnout 3's header does not carry one. Searching Burnout 3's
`STATIC.DAT` header for a tree was therefore looking in the wrong file.

**A corona array states its own length twice.** `mpCoronas` addresses four
`CB4CoronaStaticArray` (`mpDMAData`, `mu16NumCoronas`, pad), and three of the
four point at a prebuilt PS2 DMA packet rather than at the records: a `ret` tag
and a VIF `UNPACK V4-32` whose `num` is **four quadwords per corona**. That
makes the header self-identifying — it is skipped only when the VIF count
agrees with `mu16NumCoronas`, so a wrong reading cannot survive into the
records.

Everything here is record-relative: every fix-up in this subsystem is
`addu $v0, $v0, $a0` against the structure holding the word, and **a stored
zero is a null, never an offset**. The one exception is `mpCoronas` itself,
which the engine rebases without a null check — it is present on every unit of
every file measured, so the engine's assumption and the corpus agree.

Stdlib-only.
"""
import collections
import math
import struct

from ..core import provenance
from . import gen2collision

#: `CB4StreamedTrackLODAndCollisionData` members, by offset.
LOD_KDTREE = 144
LOD_IRRADIANCE = 148
LOD_INSTANCE_MANAGER = 152
#: The offsets it has been measured at (`instance_manager_offset`).
INSTANCE_MANAGERS = (152, 168, 184, 376)
LOD_CORONAS = 160

#: **`mpaIrradianceData` → `CGtIrradianceMapCompressed[]`** (`int8
#: man8Coeff[9]`, 9 bytes; Criterion's debug types, Revenge 2005-07-14 and
#: Dominator 2007-01-31 PS2 prototypes). A collision polygon's four `u16` at +6
#: (`mau16VertexIrradianceIndices`) index the records, one per corner. The
#: member is always the word after `mpKDTree` (+148 PS2, +164 Xbox; 16 later,
#: like the tree), so `irradiance_extent` takes the tree's voted offset.
#:
#: **Extent, decoded and measured 2026-10-24** (every LOD unit whose tree
#: reads, NTSC-U retail; re-run by `tests.test_gen2unithull.Irradiance`): the table
#: holds 9 × (highest index + 1) bytes, then fewer than 16 bytes of padding up
#: to the 16-aligned tree —
#:
#:     Burnout 3 PS2     2,838 of 2,838      Burnout 3 Xbox  2,838 of 2,838
#:     Revenge PS2       1,388 of 1,388      Dominator PS2   1,088 of 1,210
#:
#: (the reply's §4 counts 1,388 of 1,389 Revenge trees; `gen2units` reads
#: 1,388, so the 1,389th is not in this population). **The 122 Dominator
#: exceptions are all on RK/21_V1 (68) and RK/21_V2 (54), and on every one the
#: pointer equals the tree's own pointer and every index is 0**: no table at
#: all, the word aliased to the tree. There the region is not owned
#: (`IrradianceExtent.owned` False, with that reason), so its bytes stay
#: carried by whoever owns the tree. The fourth index of a triangle
#: (`mau8Indices[3] == 255`) never exceeds the other three's maximum here (0 of
#: 8,274 units), so the maximum is taken over all four. Law and population
#: first stated by HeartWorthBreaking's format digest (register S56) and our
#: reply §4, which found it fails on Dominator.
IRRADIANCE_RECORD = 9
IRRADIANCE_ALIGN = 16

#: `CGtCollisionKDTree.mbIs16Bit`, relative to the tree.
KDTREE_IS16 = 44

#: Where `mpKDTree` can sit, and how many units are asked before the vote is
#: called. **The member moves per platform and `LOD_KDTREE` is only PS2's.**
#: Measured by voting the offset from the bytes over every Xbox build of both
#: titles: **+160 on Xbox, unanimously, with no competing offset on any of the
#: 14 builds** — sixteen bytes later than PS2, which is the same direction and
#: the same magnitude as every other Xbox record this project has measured
#: (render object 52 not 48, world mesh 96 not 80).
#:
#: The corroboration is what makes it a solve rather than a fit: Burnout 3
#: retail ships the same tracks on both platforms, and the vote reads **376
#: units and 41 parsing trees on each** — the same content, the same answer,
#: at two different offsets. A wrong offset does not reproduce the other
#: platform's count.
#:
#: **Dominator PSP keeps it at +368** (2026-10-24, *observed*): 224 bytes
#: later than PS2, outside the old search (+96..+316), which is why
#: `gen2units` read **no** tree on any of the six Dominator PSP builds while
#: Legends PSP votes +144. A brute-force search over every word of the first
#: 4 KiB of the first 40 units of three NTSC-U files finds +368 and nothing
#: else that reaches a tree on more than one unit, and the hull 48 bytes
#: before it reads on exactly one unit of every hull (1,230 of 1,230, NTSC-U).
#: The search now ends at +396; measured over every held Gen 2/3
#: `STREAMED.DAT` (old rule against new, per distinct file), the wider search
#: moves the 26 Dominator PSP files (+144 → +368) and nothing else
#: (`tests.test_gen2kdtree.DominatorPspTrees`); the hull vote in
#: `kdtree_offset` moves 10 Revenge Xbox and 10 Revenge Xbox 360 files. *Superseded line, kept:*
#: ``KDTREE_SEARCH = tuple(range(96, 320, 4))``.
KDTREE_SEARCH = tuple(range(96, 400, 4))
KDTREE_VOTE_SAMPLE = 160

#: `mpCoronas` addresses this many `CB4CoronaStaticArray`, each 8 bytes.
CORONA_ARRAYS = 4
CORONA_ARRAY_BYTES = 8
CORONA_BYTES = 64

#: Where `mpCoronas` can sit, and how many units are asked before the vote is
#: called. **The member moves and no constant can be trusted**: Revenge puts it
#: at +160 in both the prototype and retail, and Dominator at +168 because
#: `CB4InstanceManager` grew from 8 bytes to 16. `high_base` cannot separate
#: them — retail Revenge and Dominator share 4352 and disagree here — so the
#: offset is solved from the bytes, once per file, exactly as `pvs_layout` is.
CORONA_SEARCH = tuple(range(LOD_KDTREE, 213, 4))
CORONA_VOTE_SAMPLE = 96

#: The DMA packet a corona array is usually built into: a tag quadword and a
#: VIF quadword, then the records. `UNPACK V4-32` is 0x6c and it uploads four
#: quadwords per `CB4Corona`.
DMA_HEADER_BYTES = 32
DMA_TAG_ID = 6
VIF_UNPACK_V4_32 = 0x6C
QUADWORDS_PER_CORONA = 4

#: `sizeof(CB4StreamedTrackHighData)` → where its emitter tail begins. The
#: triple is (`mpaData`, `mpaMatrices`, `mu16Num`) and its stride is 12.
EMITTER_TAIL = {
    3200: {"particle": 3176},                                  # Revenge
    4352: {"particle": 4328, "audio": 4340},                   # Dominator
}
PARTICLE_BYTES = 12
AUDIO_BYTES = 24
MATRIX_BYTES = 64
MATRIX_TRANSLATION = 48

#: A count this reader will not follow. The largest measured is 18 emitters and
#: 61 coronas on one unit, so this refuses a misread rather than a real file.
MAX_RECORDS = 4096


class UnitDataError(Exception):
    """This unit's subsystem does not read."""


Corona = collections.namedtuple(
    "Corona", "array index position view_distance size_x size_y z_shift "
              "flash_frequency flash_phase flash_type colour")

ParticleEmitter = collections.namedtuple(
    "ParticleEmitter", "index position emitter_radius trigger_radius "
                       "emitter_type particle_type particle_size quantity")

AudioEmitter = collections.namedtuple(
    "AudioEmitter", "index position gt_id volume inner_radius radius")

#: `EB4CoronaFlashType`, which both debug witnesses agree on.
FLASH_TYPES = {0: "None", 1: "OnOff", 2: "Decay", 3: "SawTooth", 4: "Strobe"}


def _pointer(blob, endian, at, base):
    """One record-relative word, resolved. A stored zero is a null."""
    if at + 4 > len(blob):
        return None
    value, = struct.unpack_from(endian + "I", blob, at)
    if not value:
        return None
    out = base + value
    return out if 0 <= out < len(blob) else None


# --------------------------------------------------------------- collision

def _tree_reads(blob, endian, at):
    """Does `at` hold a `CGtCollisionKDTree` this reader can walk?

    The role test. `gen2collision.solve` already checks the header's own
    arithmetic — a finite non-degenerate box, both arrays inside the file,
    and `mu16NumBranches + 1 == mu16NumPolygonSoups` — which is four
    independent conditions and is what a role gate needs. **It is
    deliberately not `_tree_parses`**: that one samples soups and rejects a
    tree on a single out-of-range index, which is right for choosing between
    candidate offsets and wrong for deciding a role. Used as a gate it dropped
    **7,662 Xbox and 8,976 PSP trees that read perfectly well** — the
    instrument tuned for one question, applied to another.
    """
    if not gen2collision._reads(blob, endian, at):
        return False
    try:
        gen2collision.solve(blob, endian, at=at)
    except gen2collision.CollisionError:
        return False
    return True


def _tree_parses(blob, endian, at):
    """Does `at` hold a `CGtCollisionKDTree` whose **soups** also read?

    Stronger than `gen2collision._reads`, which tests the header alone. The
    header test admits a coincidence roughly once per two thousand words; the
    soup test does not, because a soup's polygon indices have to land inside
    its own vertex array. That strictness is what lets the offset vote have a
    single winner, and it is what lets a unit's *role* be read off the bytes
    on a platform where `high_base` is unsolved.
    """
    if not gen2collision._reads(blob, endian, at):
        return False
    try:
        world = gen2collision.solve(blob, endian, at=at)
    except gen2collision.CollisionError:
        return False
    got = world.soups(limit=8)
    if not got:
        return False
    # **An empty leaf is legal and a wrong index is not.** The first version
    # demanded that every sampled soup carry vertices *and* polygons, which is
    # a claim about content rather than about layout — a KD tree may split
    # into a leaf holding nothing. Gating the role on it dropped 7,662 Xbox
    # trees that read perfectly well. What a coincidence cannot survive is an
    # index landing outside its own soup's vertex array, so that is the test,
    # and at least one soup must be non-empty or there is nothing to check.
    #
    # **`mau8Indices[3] == NO_VERTEX` is a triangle, not an index** (see
    # `gen2collision.NO_VERTEX`). Counting it as one rejected every tree whose
    # first eight soups held a triangle -- measured 2026-10-12 (imd-collision
    # lane): on Burnout 3 Xbox `US/C3_V1` no unit voted, the vote fell back to
    # PS2's +144 and the file read **0 of 36** trees at the wrong offset where
    # +160 reads all 36. PS2 hid it because the fallback *is* PS2's offset.
    live = 0
    for soup in got:
        if not soup.polygons:
            continue
        for poly in soup.polygons:
            # Only slot 3 may hold the sentinel; elsewhere 255 stays an
            # out-of-range index and still rejects the candidate.
            real = list(poly.indices[:3])
            if poly.indices[3] != gen2collision.NO_VERTEX:
                real.append(poly.indices[3])
            if max(real) >= len(soup.vertices):
                return False
        live += 1
    return live > 0


def kdtree_offset(streamed):
    """Where `mpKDTree` sits in this file's LOD units.

    Voted from the bytes per file, exactly as `corona_offset` and
    `pvs_layout` are, because the member moves per platform and no constant
    can be trusted.

    **A file with no tree still states where the member is**: `mTrackHull`
    sits 48 bytes before it (`HULL_FROM_KDTREE`) and is present whether or
    not `mpKDTree` is null. So when no tree offset wins, the hull is voted
    instead (`_hull_vote`): the offset at which exactly one unit of a hull
    pair reads a unit-length hull. Measured 2026-10-24: on Revenge Xbox retail
    11 of 37 files (the crash junctions and others whose LOD units declare no
    tree that parses) had no tree winner and fell back to PS2's +144, so
    their hulls were read at +96 — 260 of 1,648 hulls not found. The hull
    vote answers +160 on 10 of them, and their 259 hulls read; the eleventh,
    US/S7_V1, ships one hull, which cannot give two votes, and stays on
    +144. The same ten tracks on Revenge Xbox 360 move from +144 to +176
    (264 hulls read, every join sharing one lane). No PS2, Burnout 3 or
    Legends file's offset changes. Returns `LOD_KDTREE`
    when neither vote wins, which keeps every PS2 caller on the offset that
    was measured for it. *Superseded behavior, kept:* `LOD_KDTREE` whenever
    the tree vote had no winner.
    """
    cached = getattr(streamed, "_kdtree_offset", "?")
    if cached != "?":
        return cached
    endian = ">" if streamed.be else "<"
    votes, looked = {}, 0
    for i in range(len(streamed.offsets)):
        blob = streamed._raw_unit(i).blob
        looked += 1
        for off in KDTREE_SEARCH:
            if off + 4 > len(blob):
                break
            rel, = struct.unpack_from(endian + "I", blob, off)
            if not rel or rel + gen2collision.KDTREE_BYTES > len(blob):
                continue
            if _tree_parses(blob, endian, rel):
                votes[off] = votes.get(off, 0) + 1
        if looked >= KDTREE_VOTE_SAMPLE:
            break
    least = 2 if len(streamed.offsets) > 2 else 1       # one hull, one vote
    best = _winner(votes, least)
    if best is None:
        best = _hull_vote(streamed, endian, least)
    if best is None:
        best = LOD_KDTREE
    streamed._kdtree_offset = best
    return best


def _winner(votes, least=2):
    """The offset with `least` votes and a strict plurality, or None."""
    ranked = sorted(votes.items(), key=lambda kv: -kv[1])
    if ranked and ranked[0][1] >= least and (len(ranked) == 1
                                         or ranked[0][1] > ranked[1][1]):
        return ranked[0][0]
    return None


def _hull_vote(streamed, endian, least=2):
    """`mpKDTree`'s offset from the hull 48 bytes before it, or None.

    Over the first `KDTREE_VOTE_SAMPLE` hull pairs: an offset scores when
    exactly one unit of the pair reads a unit-length `mTrackHull` there
    (`track_hull`). The same plurality rule as the tree vote.
    """
    votes = {}
    for n, idxs in enumerate(streamed.hull_pairs().values()):
        if n >= KDTREE_VOTE_SAMPLE:
            break
        if len(idxs) != 2:
            continue
        units = [streamed._raw_unit(i) for i in idxs]
        for off in KDTREE_SEARCH:
            hits = sum(track_hull(u, endian, off) is not None for u in units)
            if hits == 1:
                votes[off] = votes.get(off, 0) + 1
    return _winner(votes, least)


def lod_units(streamed):
    """`{unit index}` for the units that carry collision — the LOD half.

    **This is the role gate, solved without `high_base`**, and it is what
    T294 was blocked on. That entry's premise was *"solve the role first and
    the collision follows"*; the corpus says the reverse. A unit's role is
    readable straight off its own bytes, because a `CGtCollisionKDTree` whose
    soups' polygon indices land inside their own vertex arrays is not
    something an arbitrary word points at — so *the collision solves the
    role*, on every platform, including the two where `sizeof(CB4Streamed-
    TrackHighData)` is still unknown.

    Self-check the corpus supplies for free: every hull ships exactly twice,
    once at each detail, so this set should be almost exactly half the units.
    Measured — PS2 47.3%, Xbox 48.2%, Xbox 360 43.5%. A gate that landed far
    from half would be matching high-detail units by coincidence, which is
    the failure this is most exposed to and the cheapest thing to check.
    """
    endian = ">" if streamed.be else "<"
    at = kdtree_offset(streamed)
    out = set()
    for i in range(len(streamed.offsets)):
        blob = streamed._raw_unit(i).blob
        got = _pointer(blob, endian, at, 0)
        if got is not None and _tree_reads(blob, endian, got):
            out.add(i)
    return out


def collision(unit, endian="<", at=LOD_KDTREE):
    """This LOD unit's own `CGtCollisionKDTree`, or `None`.

    `None` says the unit declares no tree — which is a real state, and the
    corpus has whole tracks in it: Revenge's crash junctions ship LOD units
    with `mpKDTree` null on every one. A tree that is declared but does not
    read raises through `gen2collision`, because that is a defect rather than
    an absence — with one measured exception, `is_32_bit_soup` below.
    """
    got = _pointer(unit.blob, endian, at, 0)
    if got is None:
        return None
    return gen2collision.solve(unit.blob, endian, at=got)


def is_32_bit_soup(unit, endian="<", at=LOD_KDTREE):
    """Does this unit's tree declare `mbIs16Bit = 0`?

    A revision report, not a refusal. `mbIs16Bit = 0` selects `CGtPolygonSoup`
    -- the base class, whose vertices are three floats — and
    `model.gen2collision` reads both. Measured: every 2004 Burnout 3 demo
    declares it on every LOD unit; every retail Generation 2/3 build declares
    16-bit throughout. So the quantized soup is the later form and this dates
    when Criterion introduced it.
    """
    got = _pointer(unit.blob, endian, at, 0)
    if got is None or got + KDTREE_IS16 + 4 > len(unit.blob):
        return False
    if not gen2collision._reads(unit.blob, endian, got):
        return False
    value, = struct.unpack_from(endian + "i", unit.blob, got + KDTREE_IS16)
    return value == 0


def has_collision(unit, endian="<", at=LOD_KDTREE):
    """Does this unit declare a tree at all? Cheap; does not parse it."""
    return _pointer(unit.blob, endian, at, 0) is not None


# -------------------------------------------------------------- irradiance

IrradianceExtent = collections.namedtuple(
    "IrradianceExtent", "start records size padding tree owned reason")


def max_irradiance_index(world):
    """The highest `mau16VertexIrradianceIndices` entry over every polygon of
    every soup of `world`, or -1 for a tree with no polygons."""
    blob, e = world.blob, world.endian
    top = -1
    for i in range(world.n_soups):
        at = world.at + world.soups_at + i * gen2collision.SOUP_BYTES
        if at + gen2collision.SOUP_BYTES > len(blob):
            break
        pol_at, = struct.unpack_from(e + "i", blob, at)
        size_at = at + (13 if world.is_16bit else 12)
        poly_bytes, n_poly = struct.unpack_from(e + "2B", blob, size_at)
        stride = poly_bytes or gen2collision.POLYGON_BYTES
        base = at + pol_at
        for k in range(n_poly):
            o = base + k * stride
            if o + 14 > len(blob):
                break
            top = max(top, max(struct.unpack_from(e + "4H", blob, o + 6)))
    return top


def irradiance_extent(unit, endian="<", kd_at=LOD_KDTREE):
    """Where this LOD unit's `CGtIrradianceMapCompressed` table is, or None.

    None when the unit declares no tree that reads, or no irradiance pointer.
    `owned` is True exactly when the measured law holds (see
    `IRRADIANCE_RECORD`): the records, 9 × (highest index + 1) bytes, end
    fewer than 16 bytes before a 16-aligned tree, and `size` is records plus
    padding — the whole span up to the tree. Otherwise `owned` is False and
    `reason` says why; nothing is claimed for those bytes.
    """
    blob = unit.blob
    tree = _pointer(blob, endian, kd_at, 0)
    irr = _pointer(blob, endian, kd_at + 4, 0)
    if tree is None or irr is None or not _tree_reads(blob, endian, tree):
        return None
    world = gen2collision.solve(blob, endian, at=tree)
    records = IRRADIANCE_RECORD * (max_irradiance_index(world) + 1)
    end = irr + records
    if (records and tree % IRRADIANCE_ALIGN == 0 and irr <= end <= tree
            and tree - end < IRRADIANCE_ALIGN):
        return IrradianceExtent(irr, records, tree - irr, tree - end, tree,
                                True, "")
    if irr == tree:
        why = ("mpaIrradianceData equals mpKDTree (+%d) and the highest "
               "index is %d: the word is aliased to the tree, so there is no "
               "table to own (Dominator RK/21_V1 and RK/21_V2, 122 of 1,210 "
               "units)" % (tree, max_irradiance_index(world)))
    else:
        why = ("%d records from +%d end at +%d, which is not within 16 bytes "
               "before the 16-aligned tree at +%d" % (
                   records // IRRADIANCE_RECORD, irr, end, tree))
    return IrradianceExtent(irr, records, 0, 0, tree, False, why)


# -------------------------------------------------------------- track hull

#: **`mTrackHull`, a `CB4StreamedTrackHull` (48 bytes)**: `mNormalsX[4]`,
#: `mNormalsZ[4]`, `mDistances[4]` at LOD +96 (PS2) / +112 (Xbox): always 48
#: bytes before `mpKDTree`, so it is read at the tree's voted offset less this.
#: Names: Criterion's debug types; rows, unit tiling and the engine's selection
#: rule: HeartWorthBreaking's format digest (register S56, D 6.2) and our
#: reply §7.4.
#:
#: Lane i of a hull is the half-plane ``nx·x + nz·z − d ≥ 0``; a point is in
#: the unit when all four hold. *Decoded and measured 2026-10-24* (NTSC-U
#: retail; re-run by `tests.test_gen2unithull.Hull`):
#:
#: * **the LOD unit is the one whose four (nx, nz) are unit length** — exactly
#:   one unit of every hull on Burnout 3 PS2 and Xbox (2,838 of 2,838), Revenge
#:   PS2 (1,648 of 1,648), Dominator PS2 (1,210 of 1,210) and Dominator PSP
#:   (1,230 of 1,230, at LOD +320); on Revenge Xbox **1,647 of 1,648**. The
#:   260 that did not read before were on the 11 files whose LOD units declare
#:   no tree that parses: the tree vote had no winner, `kdtree_offset` fell
#:   back to PS2's +144 and the hull was read at +96. The hull vote
#:   (`_hull_vote`) answers +160 on 10 of them; the eleventh, US/S7_V1, ships
#:   **one** hull, which cannot reach the vote's two-pair plurality, so its
#:   hull is still not read. *Superseded text, kept:* "on Revenge Xbox 1,388
#:   of 1,648 (the 260 others, its LOD units without a tree, are not read at
#:   this offset: unmeasured why)";
#: * **consecutive hulls share exactly one lane, negated** (lane i of hull k
#:   = −lane j of hull k+1, 1e-3, distance relative): Burnout 3 PS2 2,802 of
#:   2,802 pairs and Xbox 2,802 of 2,802, Revenge PS2 1,611 of 1,611 (Xbox
#:   1,611 of 1,611 once every hull above reads; 1,362 of 1,362 before),
#:   Dominator PS2 **1,182 of 1,184** — the two exceptions are RK/04_V1 hulls
#:   3→4 and 5→6, which share no lane — and Dominator PSP **1,197 of 1,204**,
#:   whose seven are RK/12_V1 15→16, 16→17, 17→18, 20→21, 21→22 and RK/12_V2
#:   24→25, 26→27 (no shared lane; *unexplained*, and not RK/04_V1's);
#: * the sign: the center of the unit's own collision box satisfies
#:   ``n·p − d ≥ 0`` on all four lanes on 2,777 of 2,838 Burnout 3 PS2 units,
#:   and ``n·p + d ≥ 0`` on none.
HULL_FROM_KDTREE = 48
HULL_LANES = 4
HULL_UNIT_TOLERANCE = 1e-3
#: The engine looks at most this many hulls either side of the current one
#: (the digest's c−4..c+4; *inferred* from its reading, not traced here).
HULL_REACH = 4

TrackHull = collections.namedtuple("TrackHull", "position hull_id unit lanes")


def track_hull(unit, endian="<", kd_at=LOD_KDTREE):
    """`[(nx, nz, d)] * 4` — this LOD unit's `mTrackHull`, or None.

    None when the four normals are not unit length, which is how a
    high-detail unit (whose bytes there are its PVS) answers.
    """
    at = kd_at - HULL_FROM_KDTREE
    blob = unit.blob
    if at < 0 or at + 48 > len(blob):
        return None
    nx = struct.unpack_from(endian + "4f", blob, at)
    nz = struct.unpack_from(endian + "4f", blob, at + 16)
    d = struct.unpack_from(endian + "4f", blob, at + 32)
    lanes = list(zip(nx, nz, d))
    for a, b, c in lanes:
        if not (math.isfinite(a) and math.isfinite(b) and math.isfinite(c)):
            return None
        if abs(a * a + b * b - 1.0) >= HULL_UNIT_TOLERANCE:
            return None
    return lanes


def hull_contains(lanes, x, z, slack=0.0):
    """Is world point (x, z) inside the hull: ``nx·x + nz·z − d ≥ 0`` on all
    four lanes (less `slack`)?"""
    return all(nx * x + nz * z - d >= -slack for nx, nz, d in lanes)


def track_hulls(streamed):
    """`[TrackHull]` in hull-id order: each hull's LOD unit and its lanes.

    A hull with no unit-length unit, or with two, is left out (see
    `HULL_FROM_KDTREE` for where that happens).
    """
    endian = ">" if streamed.be else "<"
    at = kdtree_offset(streamed)
    found = []
    for hull_id, idxs in streamed.hull_pairs().items():
        got = [(i, track_hull(streamed._raw_unit(i), endian, at))
               for i in idxs]
        got = [(i, lanes) for i, lanes in got if lanes is not None]
        if len(got) == 1:
            found.append((hull_id, got[0][0], got[0][1]))
    found.sort()
    return [TrackHull(k, h, i, lanes) for k, (h, i, lanes) in enumerate(found)]


def select_hull(hulls, current, x, z, reach=HULL_REACH, slack=0.0):
    """The engine's selection: the first hull containing (x, z) among
    positions ``current − reach .. current + reach``, in that order, or None.

    `hulls` is `track_hulls`' list and `current` a position in it. Positions
    outside the list are skipped (whether the engine wraps on a lap is not
    established here).
    """
    for k in range(current - reach, current + reach + 1):
        if 0 <= k < len(hulls) and hull_contains(hulls[k].lanes, x, z, slack):
            return k
    return None


def _negated(a, b, tol):
    scale = max(1.0, abs(a[2]), abs(b[2]))
    return (abs(a[0] + b[0]) <= tol and abs(a[1] + b[1]) <= tol
            and abs(a[2] + b[2]) <= tol * scale)


def validate_hull_tiling(hulls, tol=HULL_UNIT_TOLERANCE):
    """`(pairs, [(hull id, next hull id, shared lanes)])` — the joins that do
    not share exactly one negated lane, over consecutive hull ids."""
    pairs, bad = 0, []
    for a, b in zip(hulls, hulls[1:]):
        if b.hull_id != a.hull_id + 1:
            continue
        pairs += 1
        shared = sum(1 for la in a.lanes for lb in b.lanes
                     if _negated(la, lb, tol))
        if shared != 1:
            bad.append((a.hull_id, b.hull_id, shared))
    return pairs, bad


def irradiance_spans(led, unit, offset, endian="<", kd_at=LOD_KDTREE,
                     name="gen2streamed/unit%d.irradiance"):
    """Own this unit's irradiance table in a `core.spans.SpanLedger`.

    `offset` is the unit's offset in the file the ledger covers. Owns
    records and padding as one span when `irradiance_extent` says the law
    holds, and claims nothing otherwise (the bytes stay carried). Returns the
    extent, or None. Called by `codecs.gen2streamed`'s ``_unit_data_spans``
    beside the `kdtree` span, LOD units only (2026-10-24). *Superseded text,
    kept:* "**Not yet called by `codecs.gen2streamed.spans`**: that one line
    belongs to the codec's owner".
    """
    ext = irradiance_extent(unit, endian, kd_at)
    if ext is not None and ext.owned:
        led.own(offset + ext.start, ext.size, name % unit.index,
                claim="CGtIrradianceMapCompressed[] (+%d bytes of padding to "
                      "the 16-aligned CGtCollisionKDTree)" % ext.padding)
    return ext


# ----------------------------------------------------------------- coronas

def _corona_record_offsets(blob, endian, at, count):
    """The offset of each `CB4Corona` of one array, or None past the file.

    **A long array is several packets** (T300, 2026-12-23, *decoded*). VIF's
    `UNPACK` counts quadwords in eight bits, so the exporter sends at most 56
    coronas at a time and writes the 32-byte header again before the next
    batch. Unit 115 of every held Revenge PS2 demo track has 60: a header for
    224 quadwords, 56 records, a header for 16, and 4 records. Read as one
    array behind one header, it gave six positions that are no coordinate.
    """
    out = []
    while len(out) < count:
        if at + DMA_HEADER_BYTES > len(blob):
            return None
        vif, = struct.unpack_from(endian + "I", blob, at + 28)
        batch, over = divmod((vif >> 16) & 0xFF, QUADWORDS_PER_CORONA)
        first = _corona_records_at(blob, endian, at, count)
        if first == at and ((vif >> 24) & 0xFF) == VIF_UNPACK_V4_32 \
                and not over and 0 < batch < count \
                and (out or _is_dma_header(blob, endian, at)):
            first = at + DMA_HEADER_BYTES
        else:
            batch = count
        batch = min(batch, count - len(out))
        out.extend(first + i * CORONA_BYTES for i in range(batch))
        at = first + batch * CORONA_BYTES
    return out if not out or out[-1] + CORONA_BYTES <= len(blob) else None


def _is_dma_header(blob, endian, at):
    tag, = struct.unpack_from(endian + "I", blob, at)
    return ((tag >> 28) & 7) == DMA_TAG_ID


def _corona_records_at(blob, endian, at, count):
    """Where the `CB4Corona` array starts, past a DMA header if there is one.

    The header is only skipped when the VIF `UNPACK` it carries agrees with
    `mu16NumCoronas`, so this cannot silently shift an array that has none.
    """
    if at + DMA_HEADER_BYTES > len(blob):
        return at
    tag, = struct.unpack_from(endian + "I", blob, at)
    vif, = struct.unpack_from(endian + "I", blob, at + 28)
    if ((tag >> 28) & 7) != DMA_TAG_ID or ((vif >> 24) & 0xFF) != VIF_UNPACK_V4_32:
        return at
    if ((vif >> 16) & 0xFF) != count * QUADWORDS_PER_CORONA:
        return at
    return at + DMA_HEADER_BYTES


def _corona_table_reads(blob, endian, table):
    """How many of the four arrays at `table` are live and legal.

    Deliberately **not** a DMA test. One of the four arrays is built without a
    packet, so requiring a packet would refuse a real table; what every array
    must satisfy is its own declaration — the pad `u16` is zero, a pointer is
    present exactly when a count is, the records fit, and each record is a
    corona a renderer could use. Returns 0 for "this is not the table", which
    is what the vote counts.
    """
    live = 0
    for k in range(CORONA_ARRAYS):
        head = table + k * CORONA_ARRAY_BYTES
        if head + CORONA_ARRAY_BYTES > len(blob):
            return 0
        rel, = struct.unpack_from(endian + "I", blob, head)
        count, pad = struct.unpack_from(endian + "2H", blob, head + 4)
        if pad or bool(rel) != bool(count) or count > MAX_RECORDS:
            return 0
        if not rel:
            continue
        records = _corona_record_offsets(blob, endian, head + rel, count)
        if records is None:
            return 0
        for o in records[:4]:
            size_x, = struct.unpack_from(endian + "f", blob, o + 16)
            flash, = struct.unpack_from(endian + "i", blob, o + 44)
            size_y, = struct.unpack_from(endian + "f", blob, o + 48)
            if not (0.0 < size_x < 1e4 and 0.0 < size_y < 1e4
                    and flash in FLASH_TYPES):
                return 0
        live += 1
    return live


def corona_offset(streamed):
    """Where `mpCoronas` sits in this file's LOD units, or `None`.

    `None` is a measured answer and Burnout 3 is what it is for: no offset in
    `CORONA_SEARCH` produces a legal table on any of its units, in any track,
    so **Burnout 3 ships no world coronas** — the subsystem arrives with
    Revenge, exactly as the particle emitters do.
    """
    cached = getattr(streamed, "_corona_offset", "?")
    if cached != "?":
        return cached
    endian = ">" if streamed.be else "<"
    base = streamed.high_base
    # **The role gate, on a platform that has no `high_base`.** Where the
    # declared size is unknown the LOD units are still identifiable from the
    # collision they carry, so the corona vote is gated the same way it always
    # was rather than being run over every unit — which is what put a corona
    # table inside a mesh's DMA chunk the first time this was written.
    lod = lod_units(streamed) if base is None else None
    votes = {}
    looked = 0
    for i in range(len(streamed.offsets)):
        unit = streamed._raw_unit(i)
        if base is not None and unit.array_base == base:
            continue
        if lod is not None and i not in lod:
            continue
        looked += 1
        blob = unit.blob
        for off in CORONA_SEARCH:
            if off + 4 > len(blob):
                break
            rel, = struct.unpack_from(endian + "I", blob, off)
            # A table cannot live inside the record that points at it.
            if not rel or rel < 176 or rel + CORONA_ARRAYS * CORONA_ARRAY_BYTES > len(blob):
                continue
            if _corona_table_reads(blob, endian, rel):
                votes[off] = votes.get(off, 0) + 1
        if looked >= CORONA_VOTE_SAMPLE:
            break
    ranked = sorted(votes.items(), key=lambda kv: -kv[1])
    best = None
    if ranked and ranked[0][1] >= 2 and (len(ranked) == 1
                                         or ranked[0][1] > ranked[1][1]):
        best = ranked[0][0]
    streamed._corona_offset = best
    return best


def coronas(unit, endian="<", at=LOD_CORONAS):
    """Every `CB4Corona` this LOD unit owns, across its four static arrays.

    The array index travels with the record because it is the only thing that
    separates the four — they are rendered by two different paths
    (`CB4CoronaRenderer::RenderStaticArray` and `RenderStaticCoronaArray-
    Enhanced`) and this project has not established which index takes which.
    Naming them would be inventing a fact; numbering them is reporting one.
    """
    blob = unit.blob
    table = _pointer(blob, endian, at, 0)
    if table is None:
        return []
    out = []
    for k in range(CORONA_ARRAYS):
        head = table + k * CORONA_ARRAY_BYTES
        if head + CORONA_ARRAY_BYTES > len(blob):
            break
        count, pad = struct.unpack_from(endian + "2H", blob, head + 4)
        start = _pointer(blob, endian, head, head)
        # **One bad array does not condemn the other three.** The offset this
        # was called with came from `corona_offset`, which has already voted
        # the whole table legal across the file; refusing the unit here as
        # well cost 625 coronas on Revenge that read perfectly well.
        if start is None or pad or not count or count > MAX_RECORDS:
            continue
        records = _corona_record_offsets(blob, endian, start, count)
        if records is None:
            continue
        for i, o in enumerate(records):
            px, py, pz, view = struct.unpack_from(endian + "4f", blob, o)
            sx, zs, freq, phase = struct.unpack_from(endian + "4f", blob, o + 16)
            red, green, blue = struct.unpack_from(endian + "3f", blob, o + 32)
            flash, = struct.unpack_from(endian + "i", blob, o + 44)
            sy, = struct.unpack_from(endian + "f", blob, o + 48)
            out.append(Corona(k, i, (px, py, pz), view, sx, sy, zs,
                              freq, phase, flash, (red, green, blue)))
    return out


#: **The other platforms' coronas** (added 2026-12-23): 48-byte records with no
#: DMA packet around them, four arrays as on PS2. `(mpCoronas after mpKDTree,
#: bytes an array header takes, is an array's address relative to its header)`;
#: PSP's addresses are relative to the unit.
#:
#:     +0 position  +12 view distance  +16 size x  +20 size y (absolute)
#:     Xbox, Xbox 360:  +24 z shift, +28 frequency, +32 phase, +36 RGB bytes,
#:                      +40 flash type
#:     Dominator PSP:   +24, +28 zero, +32 RGB floats, +44 flash type; both
#:                      sizes are half extents
#:
#: *Observed* by finding each PS2 corona's exact position in the same hull's
#: unit: 1,000 of 1,000 on three Revenge Xbox tracks, with view distance, size
#: x, z shift, frequency, and color equal on all, and 360 of 360 on Dominator
#: PSP `RK/01_V1`. The colors are twice the PS2 numbers. `Corona` keeps the PS2
#: vocabulary: size y as a fraction of size x, and the PS2 color scale. The PSP
#: record states no frequency or z shift that PS2's agree with, so those are 0.
NATIVE_CORONA = {"xbox": (16, 8, True), "x360": (16, 8, True),
                 "psp": (28, 12, False)}
NATIVE_CORONA_BYTES = 48


def _native_corona_arrays(unit, endian, kd_at, kind):
    """`[(array, first record, count)]`, or None when this is no table."""
    after, stride, own = NATIVE_CORONA[kind]
    blob = unit.blob
    table = _pointer(blob, endian, kd_at + after, 0)
    if table is None:
        return []
    out = []
    for k in range(CORONA_ARRAYS):
        head = table + k * stride
        if head + stride > len(blob):
            return None
        rel, count = struct.unpack_from(endian + "2I", blob, head)
        if bool(rel) != bool(count) or count > MAX_RECORDS:
            return None
        if not rel:
            continue
        at = rel + (head if own else 0)
        if at + NATIVE_CORONA_BYTES * count > len(blob):
            return None
        for i in range(count):
            o = at + NATIVE_CORONA_BYTES * i
            view, x, y = struct.unpack_from(endian + "3f", blob, o + 12)
            flash, = struct.unpack_from(endian + "I", blob,
                                        o + (40 if kind != "psp" else 44))
            # Dominator PSP `RK/21` and `RK/27` hold coronas of size zero.
            if not (0.0 < view < 1e5 and 0.0 <= x < 1e4 and 0.0 < y < 1e4
                    and flash in FLASH_TYPES):
                return None
        out.append((k, at, count))
    return out


def native_coronas_declared(streamed, kind):
    """Do this file's LOD units hold corona tables where `kind` keeps them?

    Every LOD unit's word has to be null or reach a table whose every record
    is legal, and one table at least has to be live. Burnout 3 and Legends,
    which have no world coronas on any platform, answer False.
    """
    cached = getattr(streamed, "_native_coronas", None)
    if cached is None:
        endian = ">" if streamed.be else "<"
        kd_at = kdtree_offset(streamed)
        live, cached = 0, True
        for i in range(len(streamed.offsets)):
            unit = streamed._raw_unit(i)
            if track_hull(unit, endian, kd_at) is None:
                continue
            got = _native_corona_arrays(unit, endian, kd_at, kind)
            if got is None:
                cached = False
                break
            live += len(got)
        cached = streamed._native_coronas = bool(cached and live)
    return cached


def native_coronas(streamed, unit, kind):
    """Every `Corona` of one LOD unit on Xbox, Xbox 360, or PSP."""
    if not native_coronas_declared(streamed, kind):
        return []
    endian = ">" if streamed.be else "<"
    kd_at = kdtree_offset(streamed)
    if track_hull(unit, endian, kd_at) is None:
        return []
    blob, out = unit.blob, []
    for k, at, count in _native_corona_arrays(unit, endian, kd_at, kind) or ():
        for i in range(count):
            o = at + NATIVE_CORONA_BYTES * i
            f = struct.unpack_from(endian + "9f", blob, o)
            if kind == "psp":
                rgb = struct.unpack_from(endian + "3f", blob, o + 32)
                flash, = struct.unpack_from(endian + "I", blob, o + 44)
                size, shift, freq, phase = 2.0 * f[4], 0.0, 0.0, 0.0
            else:
                rgb = tuple(blob[o + 36:o + 39])
                flash, = struct.unpack_from(endian + "I", blob, o + 40)
                size, shift, freq, phase = f[4], f[6], f[7], f[8]
            out.append(Corona(k, i, f[:3], f[3], size,
                              f[5] / f[4] if f[4] else 0.0, shift,
                              freq, phase, flash,
                              tuple(c / 2.0 for c in rgb)))
    return out


# ---------------------------------------------------------------- emitters

def _matrix_translation(blob, endian, at, index):
    """A `CGtMatrix`'s position — the fourth row, at +48."""
    o = at + index * MATRIX_BYTES + MATRIX_TRANSLATION
    if o + 12 > len(blob):
        return None
    return struct.unpack_from(endian + "3f", blob, o)


#: On Xbox and Xbox 360 the particle triple is the last 12 bytes before the
#: high-detail unit's mesh array (*observed*: Revenge retail NTSC-U reads 2,387
#: emitters on Xbox, PS2's own count; every triple's matrices begin within 16
#: bytes of its records' end). No PS2 emitter position was found anywhere in
#: Dominator PSP's `RK/04`, `RK/07`, or `RK/15`, the tracks with the most.
NATIVE_EMITTER_TAIL = 12


def _emitter_block(unit, endian, high_base, kind, head=None):
    """`(records at, matrices at, count)` for one emitter array, or `None`.

    `head` is where the triple sits when it is not a PS2 `high_base`'s.
    """
    if head is None:
        fields = EMITTER_TAIL.get(high_base)
        if not fields or kind not in fields:
            return None
        head = fields[kind]
    blob = unit.blob
    if head + 10 > len(blob):
        return None
    count, = struct.unpack_from(endian + "H", blob, head + 8)
    if not count or count > MAX_RECORDS:
        return None
    data = _pointer(blob, endian, head, 0)
    mats = _pointer(blob, endian, head + 4, 0)
    if data is None or mats is None:
        return None
    if high_base is None and not 0 <= mats - data - count * PARTICLE_BYTES < 16:
        return None
    return data, mats, count


def particle_emitters(unit, endian="<", high_base=None, head=None):
    """`CB4ParticleEmitterData` and the matrix that places each one.

    Revenge introduced these; Burnout 3's `CB4StreamedTrackHighData` is
    sixteen bytes shorter and has no such tail, which is why this returns
    nothing for it rather than reading a zero.
    """
    got = _emitter_block(unit, endian, high_base, "particle", head)
    if got is None:
        return []
    data, mats, count = got
    blob = unit.blob
    if data + count * PARTICLE_BYTES > len(blob):
        return []
    out = []
    for i in range(count):
        o = data + i * PARTICLE_BYTES
        radius, trigger = struct.unpack_from(endian + "2f", blob, o)
        etype, ptype, psize, qty = struct.unpack_from(endian + "4B", blob, o + 8)
        out.append(ParticleEmitter(i, _matrix_translation(blob, endian, mats, i),
                                   radius, trigger, etype, ptype, psize, qty))
    return out


def audio_emitters(unit, endian="<", high_base=None):
    """`CB4AudioEmitterData` and the matrix that places each one.

    `mcGTID` is a `GtID` — the engine's 8-byte asset name. It travels whole
    because this project has not recovered how one is unpacked into a string,
    and half an identifier is worse than an opaque one.
    """
    got = _emitter_block(unit, endian, high_base, "audio")
    if got is None:
        return []
    data, mats, count = got
    blob = unit.blob
    if data + count * AUDIO_BYTES > len(blob):
        return []
    out = []
    for i in range(count):
        o = data + i * AUDIO_BYTES
        gt_id, = struct.unpack_from(endian + "Q", blob, o)
        volume, inner, radius = struct.unpack_from(endian + "3f", blob, o + 8)
        out.append(AudioEmitter(i, _matrix_translation(blob, endian, mats, i),
                                gt_id, volume, inner, radius))
    return out


#: `sizeof(CB4InstanceData)` — four quadwords: a basis with scale baked in,
#: a translation, and an RGB tint spread across the three `w` lanes.
INSTANCE_DATA_BYTES = 64

#: `CB4InstanceData` member offsets. The names are Criterion's own and they say
#: exactly what the quadwords hold.
INSTANCE_RIGHT_RED = 0
INSTANCE_UP_GREEN = 16
INSTANCE_AT_BLUE = 32
INSTANCE_POS = 48

InstancePlacement = collections.namedtuple(
    "InstancePlacement", "instance basis position colour")


def _manager_reads(unit, endian, n_instances, at=LOD_INSTANCE_MANAGER):
    """Does a `CB4InstanceManager` this reader can walk sit at `at`?

    **The role gate, and it is what keeps `LOD_INSTANCE_MANAGER` from being a
    PS2 habit wearing a law.** The offset is PS2's; every other member of this
    structure moves per platform — `mpKDTree` is +144 on PS2 and +160 on Xbox,
    `mpCoronas` +160 on Revenge and +168 on Dominator — so the same word read
    on Xbox is not the manager, and it is not necessarily *nothing* either. Read
    ungated it produced **80,769 "declared placements" on Burnout 3 Xbox** whose
    transforms were 81.82% orthogonal, i.e. noise that passed a range check.

    Three conditions, all read from the bytes and all structural:

      * both pointers resolve inside the unit, against the manager's own base;
      * the two arrays fit;
      * **a count is zero exactly when its pointer is zero.** This is the
        discriminator. It is an arbitrary correlation between two independently
        stored arrays, and on PS2 it holds with **no exceptions across 125,400
        placements**; noise satisfies it only by accident.

    Returning `[]` rather than a partial answer is the same rule
    `Unit.meshes` follows for a chunk that does not resolve. The offset of the
    other platforms is `instance_manager_offset`'s to answer (*superseded,
    kept:* "Xbox's real offset is not solved and is not guessed").
    """
    blob = unit.blob
    if n_instances <= 0:
        return False
    cv = _pointer(blob, endian, at, at)
    pv = _pointer(blob, endian, at + 4, at)
    if cv is None or pv is None:
        return False
    if cv + n_instances > len(blob) or pv + 4 * n_instances > len(blob):
        return False
    counts = blob[cv:cv + n_instances]
    for k in range(n_instances):
        ptr, = struct.unpack_from(endian + "I", blob, pv + 4 * k)
        if (counts[k] == 0) != (ptr == 0):
            return False
        if not counts[k]:
            continue
        start = _pointer(blob, endian, pv + 4 * k, at)
        if start is None or start + INSTANCE_DATA_BYTES * counts[k] > len(blob):
            return False
    return True


def instance_manager_offset(streamed, n_instances):
    """Where `mInstanceManager` sits in this file's LOD units.

    Eight bytes after `mpKDTree` on every platform, as on PS2 (+152): +168 on
    Xbox, +184 on Xbox 360, +152 on Legends, +376 on Dominator PSP. *Observed*
    2026-12-23 on one track of each title and platform: at that offset
    `_manager_reads` holds on every LOD unit, and the placement counts are the
    PS2 ones on Xbox (2,004 and 1,560). A file with one hull pair gives
    `kdtree_offset` nothing to vote with, so the four offsets are asked too and
    the one that reads on the most units wins, the tree's first.
    """
    endian = ">" if streamed.be else "<"
    first = kdtree_offset(streamed) + LOD_INSTANCE_MANAGER - LOD_KDTREE
    best, most = first, 0
    units = [streamed._raw_unit(i) for i in range(len(streamed.offsets))]
    for at in (first,) + tuple(a for a in INSTANCE_MANAGERS if a != first):
        reads = sum(_manager_reads(u, endian, n_instances, at) for u in units)
        if reads > most:
            best, most = at, reads
        if at == first and most * 2 >= len(units):
            break                          # every LOD half answers here
    return best


def instance_placements(unit, endian="<", n_instances=0,
                        at=LOD_INSTANCE_MANAGER):
    """`[InstancePlacement]` — every instanced prop this unit places.

    **The last major structural omission in the Generation 2/3 renderer, and
    every part of it was declared.** `CB4InstanceManager` sits by value at
    `CB4StreamedTrackLODAndCollisionData +152` and holds two arrays:

        mpan8InstanceCounts  ->  u8  [n]     how many of instance type i
        mpapaInstanceData    ->  ptr [n]     where type i's transforms are

    `n` is **not in this file**. It is the sibling `STATIC.DAT`'s
    `mn16NumInstances`, which is why this takes it as an argument rather than
    solving it: measured over **62 tracks and 3,457 LOD units across three
    titles, the gap between the two stored pointers is `n` rounded up to a
    multiple of four, on 3,457 of 3,457**. That is the same shape as Burnout
    2's one cross-file dependency — a `.psw`'s `PSSInstanceInfo` array length
    is its `.pss`'s instance count — one generation later, and it is why a
    reader that only has `STREAMED.DAT` claims nothing here.

    **Every pointer in this subsystem is relative to the manager, not to the
    unit.** A pointer inside a serialized sub-record is relative to *that
    sub-record*, which is the same rule `CB4TrackMaterial.mpapTextures` and
    `CB4TrackMesh.mpRenderDataFirst` obey. Read against the unit instead, the
    arrays land in geometry payload: 90% of the pointers fail to resolve and
    the survivors decode vertex colors as matrix rows.

    Falsified rather than assumed, on the corrected base:

        count == 0 iff pointer == 0      no exceptions
        array inside the unit            no exceptions
        basis vectors mutually perpendicular   |dot| max 0.00000, 100.00%
        position inside the track's own decoded extent   99.75-100.00%

    The basis is **not** orthonormal — magnitudes cluster at 1.0 and also at
    0.5, 1.5 and 2.0 — so instances carry scale, and orthogonality rather than
    unit length is what proves the decode. `mPosAndSomething`'s fourth lane is
    0.0 on every instance measured, which is Criterion admitting in the name
    that they did not use it.
    """
    blob = unit.blob
    if not _manager_reads(unit, endian, n_instances, at):
        return []
    cv = _pointer(blob, endian, at, at)
    pv = _pointer(blob, endian, at + 4, at)
    counts = blob[cv:cv + n_instances]
    out = []
    for k in range(n_instances):
        count = counts[k]
        start = _pointer(blob, endian, pv + 4 * k, at)
        if not count or start is None:
            continue
        if start + INSTANCE_DATA_BYTES * count > len(blob):
            continue
        for j in range(count):
            o = start + INSTANCE_DATA_BYTES * j
            right = struct.unpack_from(endian + "4f", blob, o + INSTANCE_RIGHT_RED)
            up = struct.unpack_from(endian + "4f", blob, o + INSTANCE_UP_GREEN)
            atv = struct.unpack_from(endian + "4f", blob, o + INSTANCE_AT_BLUE)
            pos = struct.unpack_from(endian + "4f", blob, o + INSTANCE_POS)
            out.append(InstancePlacement(
                instance=k,
                basis=(right[:3], up[:3], atv[:3]),
                position=pos[:3],
                colour=(right[3], up[3], atv[3])))
    return out


def instance_counts(unit, endian="<", n_instances=0, at=LOD_INSTANCE_MANAGER):
    """`[int]` — the raw `mpan8InstanceCounts`, or `[]`.

    Separate from `instance_placements` because a census wants the counts
    without paying for 64 bytes of unpacking per instance, and because a count
    with no readable array is a finding rather than an absence.
    """
    blob = unit.blob
    if not _manager_reads(unit, endian, n_instances, at):
        return []
    cv = _pointer(blob, endian, at, at)
    return list(blob[cv:cv + n_instances])


def census(streamed):
    """`{subsystem: count}` over a whole `StreamedFile` — what it populates.

    Written for diagnostics and for the parity table, so it never raises: a
    unit whose tree is declared but unreadable counts as a tree that did not
    read, and the caller sees the difference.
    """
    endian = ">" if streamed.be else "<"
    base = streamed.high_base
    corona_at = corona_offset(streamed)
    kd_at = kdtree_offset(streamed)
    lod = lod_units(streamed) if base is None else None
    out = {"units": 0, "high": 0, "lod": 0, "trees declared": 0,
           "trees read": 0, "trees 32-bit": 0, "collision soups": 0,
           "collision triangles": 0, "coronas": 0, "particle emitters": 0,
           "audio emitters": 0, "32-bit soups": 0, "32-bit soups agreeing": 0,
           "role unknown": 0}
    for i in range(len(streamed.offsets)):
        unit = streamed._raw_unit(i)
        out["units"] += 1
        if base is not None and unit.array_base == base:
            out["high"] += 1
            out["particle emitters"] += len(
                particle_emitters(unit, endian, base))
            out["audio emitters"] += len(audio_emitters(unit, endian, base))
            continue
        if lod is not None and i not in lod:
            # No `high_base`, and this unit carries no collision — so it is
            # either high detail or a LOD unit with nothing to read, and
            # nothing here can tell those apart. Counted, never read: reading
            # a corona table off a unit whose role is unknown is exactly the
            # mistake the span ledger caught the first time.
            out["role unknown"] += 1
            continue
        out["lod"] += 1
        if corona_at is not None:
            out["coronas"] += len(coronas(unit, endian, corona_at))
        if not has_collision(unit, endian, kd_at):
            continue
        out["trees declared"] += 1
        wide = is_32_bit_soup(unit, endian, kd_at)
        if wide:
            out["trees 32-bit"] += 1
        try:
            world = collision(unit, endian, kd_at)
        except gen2collision.CollisionError:
            continue
        if world is None:
            continue
        out["trees read"] += 1
        out["collision soups"] += world.n_soups
        out["collision triangles"] += len(world.triangles()[1])
        if wide:
            total, agree = gen2collision.wide_soup_arithmetic(world)
            out["32-bit soups"] += total
            out["32-bit soups agreeing"] += agree
    return out


CLAIMS = (
    provenance.Claim(
        "gen2units.collision",
        "Generation 2/3 collision is **per streaming unit**: "
        "`CB4StreamedTrackLODAndCollisionData.mpKDTree` at +144 addresses a "
        "`CGtCollisionKDTree` -- the same structure `STATIC.DAT` holds -- and "
        "`FixUp__35CB4StreamedTrackLODAndCollisionDatai` (0x2c1498) rebases it "
        "against the unit and calls `CGtCollisionKDTree::FixUp` at 0x2dc6d8. "
        "Every PS2 title populates it, Burnout 3 included; the whole-track "
        "tree is an additional place Revenge uses and Burnout 3 does not.",
        provenance.OBS,
        builds=("Burnout Revenge (Prototype) (NTSC-U) (2005-07-14) (PS2)",),
        evidence="gen3_mdebug.sqlite; SLUS_212.42 disassembly; corpus sweep",
        # Corrected 2026-11-12: this read `python -m srcsdk.tools.gameplaydump
        # --units <STREAMED.DAT>`. That tool has no such flag (it would take
        # the flag for a path) and reads GAMEDATA.BGD only.
        reproduce="python -m srcsdk.tests.test_gen2units -v",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:streamed/gen23-unit-collision"),
    provenance.Claim(
        "gen2units.coronas",
        "`mpCoronas` at +160 addresses four `CB4CoronaStaticArray` "
        "(`mpDMAData`, `mu16NumCoronas`), each holding `CB4Corona` at stride "
        "64: position and view distance, size X/Y, Z shift, flash frequency, "
        "phase and `EB4CoronaFlashType`, and an RGB triple. Three of the four "
        "point at a PS2 DMA packet whose VIF `UNPACK V4-32` count is four "
        "quadwords per corona, which is what identifies the 32-byte header. "
        "`CB4EffectsManager::SubmitWorldCoronasForRendering` (0x29a0f0) takes "
        "the LOD unit and is the consumer.",
        provenance.OBS,
        builds=("Burnout Revenge (Prototype) (NTSC-U) (2005-07-14) (PS2)",),
        evidence="gen3_mdebug.sqlite; SLUS_212.42 disassembly",
        # Corrected 2026-11-12: this read `python -m srcsdk.tools.gameplaydump
        # --units <STREAMED.DAT>`. That tool has no such flag (it would take
        # the flag for a path) and reads GAMEDATA.BGD only.
        reproduce="python -m srcsdk.tests.test_gen2units -v",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:streamed/gen23-coronas"),
    provenance.Claim(
        "gen2units.emitters",
        "A high-detail unit's tail holds emitter arrays: "
        "`CB4ParticleEmitterData` (12 bytes: emitter and trigger radius, "
        "emitter/particle type, size, quantity) from Revenge, and "
        "`CB4AudioEmitterData` (24 bytes: `GtID`, volume, inner radius, "
        "radius) from Dominator. Each is placed by a parallel `CGtMatrix` "
        "array whose translation is at +48. `FixUp__24CB4StreamedTrackHighDatas`"
        " (0x2c13b0) rebases both pointers against the unit and walks the "
        "records at stride 12 through `CB4ParticleEmitterData::FixUp` "
        "(0x245be0), which is what fixes the stride.",
        provenance.OBS,
        builds=("Burnout Revenge (Prototype) (NTSC-U) (2005-07-14) (PS2)",
                "Burnout Dominator (Prototype) (PAL) (2007-01-31) (PS2)"),
        evidence="gen3_mdebug.sqlite; SLUS_212.42 disassembly; corpus sweep",
        # Corrected 2026-11-12: this read `python -m srcsdk.tools.gameplaydump
        # --units <STREAMED.DAT>`. That tool has no such flag (it would take
        # the flag for a path) and reads GAMEDATA.BGD only.
        reproduce="python -m srcsdk.tests.test_gen2units -v",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:streamed/gen23-emitters"),
)
