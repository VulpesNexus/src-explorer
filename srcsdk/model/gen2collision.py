"""srcsdk.model.gen2collision — the Generation 2/3 collision world.

`CB4StaticTrackData.mpKDTree` (+80) → `CGtCollisionKDTree` → a flat array of
`CGtPolygonSoup16`, each a small bag of quantized vertices and indexed
polygons. This is what `model.collision`'s `RpCollBSPTree` is to Burnout 2.

    CGtCollisionKDTree                                sizeof = 48
      +0   mBBox               CGtAxisAlignedBox (max xyzw, then min xyzw)
      +32  mpNodeBranchArray   -> CNodeBranch[mu16NumBranches], 16 or 24
      +36  mpPolygonSoups      -> CGtPolygonSoup16[mu16NumPolygonSoups], 16
      +40  mu16NumPolygonSoups +42 mu16NumBranches +44 mbIs16Bit

    CNodeBranch = CNodeDetail[2]   (low child, then high child)
    CNodeDetail, 12 bytes (Revenge, Dominator) / 8 (Burnout 3, Legends)
      +0   f32 mrValue          split plane on mu8Type's axis
      +4   f32 mrBoundingValue  the child's outer bound (12-byte only)
      +8/+4  u16 mu16Index      child pair (branch) or soup (leaf)
      +10/+6 u8 mu8Type         axis 0..2
      +11/+7 u8 mu8Contents     0xFF branch, 0x01 leaf

The entry size follows the tree's tag word (`ENTRY_BYTES_BY_TAG`), and
`CollisionWorld.walk`, `query` and `validate` read the tree (2026-10-24;
entries from HeartWorthBreaking's format digest, register S56, measured over
84,197 held trees). *Superseded header line, kept:* ``+32 mpNodeBranchArray
-> CNodeBranch[mu16NumBranches], 24 bytes``.

    CGtPolygonSoup16                                  sizeof = 16
      +0   mpPolygons   +4 mpVertices   +8 mu16DataSize
      +10  mn8OffsetX   +11 mn8OffsetY  +12 mn8OffsetZ
      +13  mu8PolygonSize  +14 mu8PolygonCount  +15 mu8VertexCount

    CGtPolygonSoup                                    sizeof = 16
      +0   mpPolygons   +4 mpVertices   +8 muDataSize (u32)
      +12  mu8PolygonSize  +13 mu8PolygonCount  +14 mu8VertexCount

    CB4CollisionPolygon                               sizeof = 14
      +0   mau8Indices[4]   (CGtPolygonSoupPolygonBase)
      +4   mCollisionTag    CB4CollisionTag, a packed u16
      +6   mau16VertexIrradianceIndices[4]

**The four indices are a strip, not a fan** — the boundary cycle is
``a -> b -> d -> c``. See `STRIP_CYCLE`, which carries the two independent
proofs and what reading it as a fan cost. **`d == 255` is a sentinel meaning
the polygon is a triangle**; see `NO_VERTEX`.

**`mbIs16Bit = 0` selects `CGtPolygonSoup`, the base class — there is no
`CGtPolygonSoup32`.** The register carried that invented name for a sprint
because the 16-bit type is spelled with its width and the other one is not.
`gen3_mdebug` declares both, both 16 bytes, and both have a `FixUp`
(`FixUp__14CGtPolygonSoup` 0x2db5c0 beside `FixUp__16CGtPolygonSoup16`
0x2db5f0). The base holds a **32-bit** `muDataSize` where the 16-bit sibling
holds a `u16` plus its three `int8` origin offsets, which is exactly why the
counts appear one byte early and `mu8VertexCount` read 0: byte +15 is padding
in the base record. Its vertices are `CGtPolygonSoupVertex` — **three floats,
unquantised** — so the base record is the *older* and larger form and the
quantized one is the optimization that replaced it.

Two independent laws close it, both exact on the corpus and neither used to
find it:

    mpVertices - mpPolygons == align(mu8PolygonCount * mu8PolygonSize, 4)
    muDataSize              == align(that + mu8VertexCount * 12, 16)

`CGtCollisionKDTree::FixUp` (0x2dc6d8) adds **`this`** to both pointers and
walks the soups at stride 16 through `CGtPolygonSoup16::FixUp` (0x2db5f0),
which adds **`a0`** to the soup's own two pointers. Every offset in this
subsystem is therefore relative to the record holding it.

**The quantization, and how it was actually settled.** A vertex is three
`u16` and the soup carries three `int8` offsets:

    world = u16 * 1000 / 65536  +  int8_offset * 500

so **a `u16` spans exactly 1000 world units** and the offset step is **half a
tile**, which is how adjacent soups overlap instead of seaming.

**The oracle is the tree's own `mBBox`, and it is exact.** A
`CGtCollisionKDTree` stores the bounding box of its own contents, in world
space, so a correct dequantization must *reproduce* that box rather than
merely land inside it. Measured over **5,524 trees on all four platforms:
100.00% reproduce their own box, worst error 0.0003 of the box's span.**

> **Superseded, and the superseded values were badly wrong.** This module
> shipped `VERTEX_SCALE = 128.0` with `OFFSET_STEP = 32.0` and a docstring
> claiming they were chosen because that surface "coincides with the rendered
> road". They do not: at step 32 the offsets contribute at most +/-4096 where
> they need to contribute the unit's whole world position, so **every track's
> collision collapsed into a single ~512-unit cube near the origin** while the
> world sprawled thousands of units away. On `L2_V1` the render geometry spans
> x -2855..-263 and the collision landed at x -160..344. It was visible the
> moment collision reached the exported scene, as a compact pile of flat
> plates hovering beside the track.
>
> The earlier reading was defended by *"99.6% of decoded vertices land inside
> the tree's bounding box"* — which was true and is the wrong test. **Landing
> inside a box is not reproducing it**: a cloud collapsed to a tenth of its
> size sits inside the box trivially. Asking the stronger question — does the
> decode put the box's own corners back where the file says they are — moved
> the answer from 99.6% under a weak test to 100.00% under a strong one, and
> separated 1/65.536 from 1/64 (which scores 0.05 mean error and looks fine
> until you ask for four decimal places).

Stdlib-only.
"""
import collections
import struct

from ..core import provenance

KDTREE_AT = 80               # CB4StaticTrackData.mpKDTree
KDTREE_BYTES = 48
SOUP_BYTES = 16

#: `sizeof(CNodeBranch)` **as the debug database declares it**, and it is not
#: a constant of the format: a `CNodeBranch` is a pair of `CNodeDetail`, 12
#: bytes each in Revenge and Dominator (`mrValue`, `mrBoundingValue`,
#: `mu16Index`, `mu8Type`, `mu8Contents`) and 8 bytes on Burnout 3 and
#: Legends, which drop `mrBoundingValue`. **The tree's tag word predicts which**
#: (`ENTRY_BYTES_BY_TAG`, measured below); `branch_bytes` asks the tag first and
#: falls back to the array's own arithmetic, then to this declared value.
#:
#: *Superseded text, kept (2026-10-24):* "Measured over 51,928 trees the branch
#: array's own arithmetic — `(mpPolygonSoups - mpNodeBranchArray) /
#: mu16NumBranches` -- reads **16 on 30,495 and 24 on 21,433**, with
#: `mbIs16Bit = 1` on both sides of the split, so the tree revision does not
#: predict it either. This is the declared value and `branch_bytes()` is the
#: measurement; nothing but the fallback uses this." The tree *revision* indeed
#: does not predict it; the tag word does, on every tree whose tag is a
#: per-build constant (see `ENTRY_BYTES_BY_TAG`).
#:
#: It was found by the span ledger, on the day the 32-bit soup landed: the
#: 24-byte assumption made `kdbranches` overrun into `soups` on 37 units of
#: one Burnout 3 demo track. *A stride is a measurement, not a constant* --
#: `HEURISTIC_REGISTER.md` H13, and the fourth subsystem here to prove it.
BRANCH_BYTES = 24
BRANCH_STRIDES = (16, 24)

#: Where the tag word sits: the w lane of both `mBBox` corners (+0x0C and
#: +0x1C). It equals itself at both places on every tree measured.
TAG_AT = (12, 28)

#: **The tag word predicts the `CNodeDetail` size** (`decoded`, measured
#: 2026-10-24 over **84,197 trees** — every per-unit tree `gen2units` reads in
#: every held Burnout 3, Revenge, Dominator and Legends `STREAMED.DAT`, and every
#: whole-track tree in Revenge's `STATIC.DAT`, PS2, Xbox, Xbox 360 and PSP,
#: retail, prototype and demo; a read-only census outside the repository,
#: re-run here per NTSC-U retail build by `tests.test_gen2kdtree.RetailTrees`).
#: Each tree was walked at both sizes; **every tree walks at exactly one**, and the array
#: arithmetic gives the same stride on 84,197 of 84,197. Per tag (trees,
#: builds):
#:
#:     0x0041D001   8   22,784  B3 PS2, six retail + both 2004-07-20 prototypes
#:     0x0041CB01   8      456  B3 PS2 2004-06-08 prototype
#:     0x0041C691   8       24  B3 PS2 2004-06-08 prototype
#:     0x0041985B   8      222  B3 PS2, five demos
#:     0x00417831   8   11,426  B3 Xbox, three retail, 2004-07-28 prototype,
#:                              both demos
#:     0x00416EE1   8      456  B3 Xbox 2004-06-22 prototype
#:     0x00420271   8   12,581  Legends PSP, six retail + 2005-06-06 prototype
#:     0x0041FF41   8       68  Legends PSP demo + 2005-06-06 prototype
#:     0x00422917  12   11,184  Revenge PS2, six retail + both PAL prototypes
#:     0x00422597  12    1,450  Revenge PS2 2005-07-14 prototype
#:     0x0041CB14  12    4,194  Revenge Xbox, three retail
#:     0x44134200  12    9,842  Revenge Xbox 360 (read big-endian), six retail
#:                              + 2006-02-07 prototype
#:     0x00426E97  12    8,470  Dominator PS2, six retail + 2007-01-31 prototype
#:
#: **Unknown tags fall back, and the corpus has some:** the Revenge PS2 and
#: Xbox demos (12 builds, 1,040 trees) carry a different word on almost every
#: tree (240 distinct values, address-like: 0x001D294C, 0x043F302C), so it is
#: not a constant there; all 1,040 walk at 12 and the arithmetic says 24. What
#: the word *is* is not established (it is not a float or a count; that it is
#: exporter residue is a hypothesis). **Dominator PSP is the second such
#: population** (measured 2026-10-24, once `gen2units` located its trees at
#: LOD +368; `tests.test_gen2kdtree.DominatorPspTrees`): on each of the six
#: retail builds (byte-identical tracks) 1,228 trees carry **1,199 distinct**
#: words, 0x001477E8 to 0x0019CCC8, none in the table; every one walks and
#: validates at **8-byte** entries, from the array's own arithmetic — the
#: Legends PSP size, not Dominator PS2's 12. Two more trees solve (RK/08_V1
#: unit 23, RK/08_V2 unit 29: a lone leaf, no branch array) that the header
#: test behind `gen2units.lod_units` refuses; the codec's ledger and scene
#: read them (1,230). *Superseded text, kept:* "**Not
#: measured:** Dominator PSP, whose per-unit trees `gen2units` does not locate
#: (0 read on 6 builds)."
#:
#: The 8/12-byte entries and the B3 PS2, B3 Xbox, Revenge PS2 and Dominator tags
#: are from HeartWorthBreaking's format digest (register S56, A 5.8 / C 2 / D
#: 2.3) and our reply §3.1-§3.2, which refuted the digest's "Dominator uses
#: Revenge's tag"; the rest of the table is this census.
ENTRY_BYTES_BY_TAG = {
    0x0041D001: 8, 0x0041CB01: 8, 0x0041C691: 8, 0x0041985B: 8,
    0x00417831: 8, 0x00416EE1: 8, 0x00420271: 8, 0x0041FF41: 8,
    0x00422917: 12, 0x00422597: 12, 0x0041CB14: 12, 0x44134200: 12,
    0x00426E97: 12,
}

#: `CNodeDetail.mu8Contents`. **0xFF is a branch (its index is a child pair)
#: and 0x01 a leaf (its index is a soup)** — on all 84,197 trees above; the
#: digest's Part C 2 has it this way, its Part D 6.1 reversed.
NODE_BRANCH = 0xFF
NODE_LEAF = 0x01

#: How far a soup's decoded vertex may sit past its side of a split plane: one
#: quantization step (1000 / 65536). *Observed* over every leaf of the first
#: three trees per streamed file and every whole-track tree (6,669,302 low-side
#: and 6,415,539 high-side path constraints, 10,198,899 bounding-value ones):
#: the low entry's soups never pass `mrValue` upward, the high entry's never
#: pass it downward, and on 12-byte entries `mrBoundingValue` is each side's
#: outer bound — worst excess 0.01525 in every case, under the step.
SPLIT_SLACK = 1000.0 / 65536.0

NodeDetail = collections.namedtuple(
    "NodeDetail", "pair side value bound index axis contents")
POLYGON_BYTES = 14           # CB4CollisionPolygon
VERTEX_BYTES = 6             # three u16 in the 16-bit soup
WIDE_VERTEX_BYTES = 12       # CGtPolygonSoupVertex — three floats

#: What `muDataSize` is rounded to, and what the polygon array is padded to
#: before the vertices start. Both measured from the file's own arithmetic on
#: every 32-bit soup in the corpus, never chosen.
WIDE_POLYGON_ALIGN = 4
WIDE_DATA_ALIGN = 16

#: World units per quantized step, and the world units one `mn8Offset` step
#: moves. `65536 / VERTEX_SCALE` is the span one soup can address — **exactly
#: 1000** — and `OFFSET_STEP` is how far apart two soups' origins sit, which
#: is **half that span**, so tiles overlap rather than seam.
#:
#: Settled against the tree's own `mBBox` on 5,524 trees, four platforms,
#: 100.00% reproduced, worst error 3e-4 of span. See the module docstring for
#: what these were before and why the old test could not tell them apart.
VERTEX_SCALE = 65.536
OFFSET_STEP = 500.0

#: What one `u16` addresses, in world units. Stated because it is the fact --
#: `VERTEX_SCALE` is `65536 / VERTEX_SPAN` and derives from it.
VERTEX_SPAN = 1000.0

#: A soup addresses at most this many of each, because both counts are bytes.
MAX_PER_SOUP = 256


class CollisionError(Exception):
    """This static track database has no readable collision tree."""

    def __init__(self, message, offset=None):
        Exception.__init__(self, message)
        self.message = message
        self.offset = offset


Polygon = collections.namedtuple("Polygon", "indices tag")

#: `CB4CollisionTag.mu16PackedData` — one packed word. The project has not
#: recovered its fields, so it travels whole and is never split.
Soup = collections.namedtuple(
    "Soup", "index offset origin vertices polygons")


class CollisionWorld(object):
    """A parsed `CGtCollisionKDTree` and the soups it owns."""

    __slots__ = ("blob", "endian", "at", "bbox", "branches_at", "soups_at",
                 "n_soups", "n_branches", "is_16bit")

    def __init__(self):
        self.blob = b""
        self.endian = "<"
        self.at = 0
        self.bbox = ()
        self.branches_at = self.soups_at = 0
        self.n_soups = self.n_branches = 0
        self.is_16bit = True

    @property
    def maximum(self):
        return self.bbox[:3]

    @property
    def minimum(self):
        return self.bbox[4:7]

    @property
    def tag(self):
        """The tree's tag word (the w lane of `mBBox`'s first corner)."""
        return struct.unpack_from(self.endian + "I", self.blob,
                                  self.at + TAG_AT[0])[0]

    def entry_size(self):
        """`(CNodeDetail size, how it was chosen)` for this tree.

        The tag first (`ENTRY_BYTES_BY_TAG`, 84,197 of 84,197 trees); for a
        tag not in the table, the branch array's own arithmetic, with the
        reason stated; the declared 24-byte pair last.
        """
        size = ENTRY_BYTES_BY_TAG.get(self.tag)
        if size is not None:
            return size, "tag 0x%08X" % self.tag
        gap = self.soups_at - self.branches_at
        if self.n_branches > 0 and gap > 0 and gap % self.n_branches == 0:
            stride = gap // self.n_branches
            if stride in BRANCH_STRIDES:
                return stride // 2, (
                    "tag 0x%08X is not in the measured table (the Revenge "
                    "demos carry a different word per tree); the branch "
                    "array's own arithmetic gives a %d-byte pair" % (
                        self.tag, stride))
        return BRANCH_BYTES // 2, (
            "tag 0x%08X is not in the measured table and the branch array's "
            "arithmetic gives no known stride; the declared 24-byte "
            "CNodeBranch is assumed" % self.tag)

    @property
    def branch_bytes(self):
        """`sizeof(CNodeBranch)` for **this** tree: twice `entry_size`.

        *Superseded docstring, kept (2026-10-24):* "from its own arithmetic.
        The two arrays are laid out consecutively — branches then soups -- so
        the gap divided by the branch count *is* the stride, stated by the
        file rather than by a table. Falls back to the declared 24 only when
        the gap does not divide". The arithmetic is now the fallback for an
        unknown tag; it agrees with the tag on all 84,197 trees measured.
        """
        return 2 * self.entry_size()[0]

    # ------------------------------------------------------------ the tree

    def node(self, pair, side, size=None):
        """One `CNodeDetail`: side 0 is the low child, side 1 the high one."""
        size = size or self.entry_size()[0]
        at = self.at + self.branches_at + pair * 2 * size + side * size
        e = self.endian
        if size == 8:
            value, index, axis, contents = struct.unpack_from(
                e + "fHBB", self.blob, at)
            bound = None
        else:
            value, bound, index, axis, contents = struct.unpack_from(
                e + "ffHBB", self.blob, at)
        return NodeDetail(pair, side, value, bound, index, axis, contents)

    def _walk(self, size=None):
        """`({leaf: path}, [problem])` — a walk from root pair 0 that never
        loops: a pair reached twice is reported, not re-entered."""
        size = size or self.entry_size()[0]
        problems = []
        if self.n_branches == 0:
            if self.n_soups != 1:
                problems.append("no branches and %d soups; a lone leaf is "
                                "soup 0" % self.n_soups)
            return {0: ()}, problems
        end = self.at + self.branches_at + self.n_branches * 2 * size
        if self.branches_at <= 0 or end > len(self.blob):
            return {}, ["%d branch pairs of %d bytes run past the blob"
                        % (self.n_branches, 2 * size)]
        leaves, seen = {}, set()
        stack = [(0, ())]
        steps = 0
        while stack:
            pair, path = stack.pop()
            steps += 1
            if steps > 2 * self.n_branches + 2:
                # A belt to the braces below: no well-formed tree visits more
                # pairs than it has, so a longer walk is a loop.
                problems.append("the walk visited more than %d pairs"
                                % (2 * self.n_branches + 2))
                break
            if pair in seen:
                problems.append("pair %d is reached twice (a cycle or a "
                                "shared subtree)" % pair)
                continue
            seen.add(pair)
            for side in (0, 1):
                n = self.node(pair, side, size)
                if n.axis > 2:
                    problems.append("pair %d side %d: axis %d is not 0..2"
                                    % (pair, side, n.axis))
                    continue
                step = path + (n,)
                if n.contents == NODE_BRANCH:
                    if n.index >= self.n_branches:
                        problems.append(
                            "pair %d side %d: branch index %d >= %d pairs"
                            % (pair, side, n.index, self.n_branches))
                        continue
                    stack.append((n.index, step))
                elif n.contents == NODE_LEAF:
                    if n.index >= self.n_soups:
                        problems.append(
                            "pair %d side %d: leaf index %d >= %d soups"
                            % (pair, side, n.index, self.n_soups))
                    elif n.index in leaves:
                        problems.append("leaf %d is reached twice" % n.index)
                    else:
                        leaves[n.index] = step
                else:
                    problems.append("pair %d side %d: contents 0x%02X is "
                                    "neither branch (0xFF) nor leaf (0x01)"
                                    % (pair, side, n.contents))
        if len(seen) != self.n_branches:
            problems.append("%d of %d branch pairs reached"
                            % (len(seen), self.n_branches))
        if len(leaves) != self.n_soups:
            problems.append("%d of %d leaves reached" % (len(leaves),
                                                        self.n_soups))
        return leaves, problems

    def validate(self):
        """`[problem]`, empty when the tree is well formed.

        Every index in range for its kind, every axis 0..2, every contents
        byte a branch or a leaf, no pair reached twice (so no cycle), every
        pair and every leaf reached exactly once.
        """
        return self._walk()[1]

    def walk(self):
        """`{soup index: (NodeDetail, ...)}` — each leaf once, with its path.

        Raises `CollisionError` naming the first problem when the tree does
        not validate.
        """
        leaves, problems = self._walk()
        if problems:
            raise CollisionError("KD tree does not walk: %s" % problems[0],
                                 self.at + self.branches_at)
        return leaves

    def query(self, point, slack=SPLIT_SLACK):
        """The soups whose region can hold `point`, descending by the splits.

        The low entry (side 0) bounds its child from above (`mrValue`) and,
        on 12-byte entries, from below (`mrBoundingValue`); the high entry the
        other way round. The children overlap, so a point can reach more than
        one leaf, and every soup whose vertices surround it is among them.

        A point outside the tree's own `mBBox` reaches nothing: an 8-byte entry
        has no outer bound, so without this test the extreme leaf on each
        side would answer for the whole half-space.
        """
        lo, hi = self.minimum, self.maximum
        if not all(lo[k] - slack <= point[k] <= hi[k] + slack
                   for k in range(3)):
            return []
        if self.n_branches == 0:
            return [0] if self.n_soups == 1 else []
        size = self.entry_size()[0]
        out, seen = [], set()
        stack = [0]
        while stack:
            pair = stack.pop()
            if pair in seen or pair >= self.n_branches:
                continue
            seen.add(pair)
            for side in (0, 1):
                n = self.node(pair, side, size)
                if n.axis > 2:
                    continue
                c = point[n.axis]
                if side == 0:
                    inside = c <= n.value + slack and (
                        n.bound is None or c >= n.bound - slack)
                else:
                    inside = c >= n.value - slack and (
                        n.bound is None or c <= n.bound + slack)
                if not inside:
                    continue
                if n.contents == NODE_BRANCH:
                    stack.append(n.index)
                elif n.contents == NODE_LEAF and n.index < self.n_soups:
                    out.append(n.index)
        return sorted(out)

    def soup(self, index):
        """One soup, dequantized into world space.

        Both records are 16 bytes and both name their arrays record-relative,
        so only the tail and the vertex element differ. `is_16bit` decides,
        and it is the tree's own declared field rather than a shape test.
        """
        at = self.at + self.soups_at + index * SOUP_BYTES
        blob, e = self.blob, self.endian
        if at + SOUP_BYTES > len(blob):
            return None
        pol_at, ver_at = struct.unpack_from(e + "2i", blob, at)
        if self.is_16bit:
            (_size, ox, oy, oz, poly_bytes, n_poly,
             n_vert) = struct.unpack_from(e + "Hbbb3B", blob, at + 8)
            origin = (ox * OFFSET_STEP, oy * OFFSET_STEP, oz * OFFSET_STEP)
            vertex_bytes = VERTEX_BYTES
        else:
            _size, = struct.unpack_from(e + "I", blob, at + 8)
            poly_bytes, n_poly, n_vert = struct.unpack_from(
                e + "3B", blob, at + 12)
            # The base record carries no origin: its vertices are already
            # world-space floats, so there is nothing to place them against.
            origin = (0.0, 0.0, 0.0)
            vertex_bytes = WIDE_VERTEX_BYTES
        verts = []
        base = at + ver_at
        for i in range(n_vert):
            o = base + i * vertex_bytes
            if not 0 <= o <= len(blob) - vertex_bytes:
                break                   # a damaged offset costs this soup
            if self.is_16bit:
                x, y, z = struct.unpack_from(e + "3H", blob, o)
                verts.append((x / VERTEX_SCALE + origin[0],
                              y / VERTEX_SCALE + origin[1],
                              z / VERTEX_SCALE + origin[2]))
            else:
                verts.append(struct.unpack_from(e + "3f", blob, o))
        polys = []
        base = at + pol_at
        stride = poly_bytes or POLYGON_BYTES
        for i in range(n_poly):
            o = base + i * stride
            if not 0 <= o <= len(blob) - stride:
                break
            a, b, c, d = struct.unpack_from(e + "4B", blob, o)
            tag, = struct.unpack_from(e + "H", blob, o + 4)
            polys.append(Polygon((a, b, c, d), tag))
        return Soup(index, at, origin, verts, polys)

    def soups(self, limit=0):
        total = self.n_soups if not limit else min(limit, self.n_soups)
        out = []
        for i in range(total):
            s = self.soup(i)
            if s is not None:
                out.append(s)
        return out

    def triangles(self, limit=0):
        """`(vertices, [(a, b, c)], [tag])` over every soup, welded.

        A polygon names four indices **in strip order** — see `boundary_cycle`
        -- so its boundary is ``a -> b -> d -> c`` and it emits two triangles
        across one interior diagonal, or **one triangle where `d` is
        `NO_VERTEX`**.
        Emission order is the soup order then the polygon order, so two runs
        agree without an index; the surface tag travels with every triangle the
        polygon produces, because the join downstream is by position.
        """
        verts, tris, tags = [], [], []
        for soup in self.soups(limit=limit):
            base = len(verts)
            verts.extend(soup.vertices)
            n = len(soup.vertices)
            for p in soup.polygons:
                if max((i for i in p.indices if i != NO_VERTEX),
                       default=n) >= n:
                    continue
                for tri in polygon_triangles(p.indices, soup.vertices):
                    tris.append((base + tri[0], base + tri[1], base + tri[2]))
                    tags.append(p.tag)
        return verts, tris, tags

    def quad_census(self, limit=0):
        """`{class: count}` over every polygon, by how its diagonal was chosen.

        The report `triangles()` deliberately does not return. Keys are
        `CONVEX`, `ONLY_AD`, `ONLY_BC`, `DEGENERATE`, `TRIANGLE` and
        `DROPPED` — the last two being a `NO_VERTEX` sentinel (or an index
        repeat) and an index genuinely past the vertex array. `TRIANGLE` is
        9.62% of `AS/C2_V1` and `DROPPED` is 0.
        """
        out = {CONVEX: 0, ONLY_AD: 0, ONLY_BC: 0, DEGENERATE: 0,
               TRIANGLE: 0, DROPPED: 0}
        for soup in self.soups(limit=limit):
            n = len(soup.vertices)
            for p in soup.polygons:
                if max(i for i in p.indices if i != NO_VERTEX) >= n:
                    out[DROPPED] += 1
                    continue
                cycle = boundary_cycle(p.indices)
                if len(cycle) < 4:
                    out[TRIANGLE] += 1
                    continue
                out[quad_shape(*[soup.vertices[i] for i in cycle])[1]] += 1
        return out

    def _asdict(self):
        return {"soups": self.n_soups, "branches": self.n_branches,
                "16-bit": bool(self.is_16bit),
                "min": tuple(round(v, 1) for v in self.minimum),
                "max": tuple(round(v, 1) for v in self.maximum)}


#: How far into the header a `mpKDTree` word can sit. `CB4StaticTrackData` is
#: 96, 100 or 104 bytes depending on the version, and the member's offset moves
#: with it — 80 is Revenge **v50**'s (the 2005-07-14 prototype the symbols
#: declare). Retail Revenge is v52 (100 bytes) and, like Dominator, carries
#: `mpaIrradianceData` at +80 and the tree at **+84**: measured 2026-10-12
#: (imd-collision lane) on every held v52 `STATIC.DAT`, PS2 and Xbox, and read
#: in SLUS-21242's `IntersectLineWithUnit` (0x2DBB68: `lw $a0, 84($v1)`).
HEADER_SEARCH = 128


def _reads(blob, endian, at):
    """True when `at` addresses something shaped like a `CGtCollisionKDTree`."""
    if not 0 < at or at + KDTREE_BYTES > len(blob):
        return False
    branches_at, soups_at = struct.unpack_from(endian + "2i", blob, at + 32)
    n_soups, n_branches = struct.unpack_from(endian + "2H", blob, at + 40)
    is16, = struct.unpack_from(endian + "i", blob, at + 44)
    if is16 not in (0, 1) or not n_soups or not 0 < soups_at:
        return False
    if at + soups_at + n_soups * SOUP_BYTES > len(blob):
        return False
    # The narrowest stride, because this is only a bounds test: a tree
    # whose branches fit at 16 and not at 24 is legal, and `branch_bytes`
    # solves the real one once the record is built.
    if not 0 < branches_at or at + branches_at + n_branches * min(BRANCH_STRIDES) > len(blob):
        return False
    # A KD tree has one fewer branch than it has leaves, and its box must be
    # finite and non-degenerate. Both are cheap and neither is satisfiable by
    # an unrelated pointer.
    if n_branches + 1 != n_soups:
        return False
    box = struct.unpack_from(endian + "8f", blob, at)
    return all(box[i] > box[i + 4] for i in range(3))


def find_tree(blob, endian, hull_count=None):
    """Where `mpKDTree` is, from the rule the declarations share.

    **`mpKDTree` is the word immediately before `mn16HullCount`**, and both
    debug witnesses agree: Revenge v50 puts the tree at +80 and the hull count
    at +84 (retail v52 follows Dominator: +84 and +88); Dominator inserts `mpaIrradianceData` at +80 and puts them at +84 and
    +88. So the member *moves* and its relationship to the hull count does
    not — and the hull count is a value the codec has already parsed, which
    makes this a join rather than a search.

    Falling back to a scan when the caller supplies no hull count is
    deliberate: it keeps the function usable from a raw blob, and the scan's
    test is the KD tree's own defining arithmetic
    (`mu16NumBranches + 1 == mu16NumPolygonSoups`).
    """
    if hull_count:
        for off in range(4, min(HEADER_SEARCH, len(blob) - 6), 2):
            got, = struct.unpack_from(endian + "H", blob, off)
            if got != hull_count:
                continue
            at, = struct.unpack_from(endian + "I", blob, off - 4)
            if at == 0:
                # **A null tree is an answer.** Dominator's `01_V1` states
                # zero here, which says this track ships no whole-track
                # collision — not that the member was not found.
                return 0, off - 4
            if _reads(blob, endian, at):
                return at, off - 4
    for off in range(0, min(HEADER_SEARCH, len(blob) - 4), 4):
        at, = struct.unpack_from(endian + "I", blob, off)
        if _reads(blob, endian, at):
            return at, off
    return None, None


def solve(blob, endian="<", at=None, hull_count=None):
    """Read the collision tree out of a `STATIC.DAT`, or raise."""
    if at is None:
        if len(blob) < KDTREE_AT + 4:
            raise CollisionError("shorter than CB4StaticTrackData", 0)
        at, member = find_tree(blob, endian, hull_count)
        if at == 0:
            raise CollisionError(
                "mpKDTree at +%d is null: this track ships no whole-track "
                "collision tree" % member, member)
        if at is None:
            raise CollisionError(
                "no word in the first %d bytes addresses a CGtCollisionKDTree "
                "whose branch and soup counts satisfy n+1 == soups and whose "
                "arrays fit the file" % HEADER_SEARCH, KDTREE_AT)
    if not 0 < at or at + KDTREE_BYTES > len(blob):
        raise CollisionError("mpKDTree is %d, outside a %d-byte file"
                             % (at, len(blob)), KDTREE_AT)
    w = CollisionWorld()
    w.blob = blob
    w.endian = endian
    w.at = at
    w.bbox = struct.unpack_from(endian + "8f", blob, at)
    w.branches_at, w.soups_at = struct.unpack_from(endian + "2i", blob, at + 32)
    w.n_soups, w.n_branches = struct.unpack_from(endian + "2H", blob, at + 40)
    w.is_16bit = bool(struct.unpack_from(endian + "i", blob, at + 44)[0])
    if not w.n_soups:
        raise CollisionError("mu16NumPolygonSoups is 0", at + 40)
    end = at + w.soups_at + w.n_soups * SOUP_BYTES
    if not (0 < w.soups_at and end <= len(blob)):
        raise CollisionError(
            "%d soups at +%d run past the file" % (w.n_soups, w.soups_at),
            at + 36)
    return w


#: **A `CB4CollisionPolygon` names its four indices in STRIP order.** The
#: boundary cycle is therefore ``a -> b -> d -> c`` and the two diagonals are
#: `a-d` and `b-c` — not the fan cycle `a -> b -> c -> d` this module read
#: until 2026-08-20.
#:
#: Settled twice, on the Burnout 3 source, by two oracles that share no
#: machinery:
#:
#: * **geometric** — four points admit three cyclic orderings and the simple
#:   (non-self-intersecting) one has the largest |Newell| area, which is a
#:   property of the points. Strip is the simple cycle on **99.09%** of
#:   `AS/C2_V1`'s 38,107 quads, and on 95.86-99.09% of three other tracks;
#: * **topological, and it uses no coordinates at all** — a soup is a surface,
#:   so an interior edge is named by exactly two polygons and a diagonal is
#:   named by none. Counting edges shared exactly twice within a soup:
#:   `AS/C2_V1` **20.35% under strip against 6.03% under fan**, over *fewer*
#:   distinct edges (125,499 against 143,567), and the same 3.4x margin on
#:   `AS/C1_V1` and `AS/C2_V2`.
#:
#: What the fan reading cost, area-weighted over 37,482 quads: it took one half
#: across **each** diagonal, so it covered **74.71%** of the quad, left
#: **25.29%** uncovered and double-covered **24.75%**, with the second triangle
#: wound against the first.
STRIP_CYCLE = (0, 1, 3, 2)

#: **`mau8Indices[k] == 255` names no vertex.** It is how a soup stores a
#: triangle beside a quad without a per-polygon kind, and until 2026-08-20 this
#: module read it as an index, failed its own range test and **dropped the
#: polygon**: 4,054 of `AS/C2_V1`'s 42,161 collision polygons — 9.62% — never
#: reached a caller, and the module docstring's claim that a triangle "repeats
#: the third" index described a mechanism the format does not use.
#:
#: It is a sentinel by arithmetic before it is one by observation:
#: `mu8VertexCount` is a **byte**, so a soup addresses at most 255 vertices and
#: its indices run 0..254. **255 is unaddressable in every soup that can
#: exist.** The largest soup measured on three Burnout 3 tracks holds 32.
#:
#: And the observation agrees on all three, with no exception:
#:
#: * it appears **only in slot 3** — `d` — 4,054 / 2,671 / 4,052 times;
#: * **never twice** in one polygon, so the survivor is always a triangle;
#: * the surviving triple has **no zero-area case** (min 0.0028, p50 5.11);
#: * its edges are shared inside the soup **45.66%** of the time against the
#:   quads' 38.26%, so these are interior surface rather than debris.
NO_VERTEX = 255

#: How `quad_shape` classified a polygon. `CONVEX` means both diagonals lie
#: inside it and the choice is free; `ONLY_AD` / `ONLY_BC` mean the quad is
#: reflex and exactly one diagonal is interior, so the choice is forced.
#: `DEGENERATE` means neither is — a projected bowtie or a zero-area quad --
#: and those are **still emitted**, across the shorter diagonal, because
#: dropping a collision polygon cuts a hole in a road.
CONVEX = "convex"
ONLY_AD = "only-ad"
ONLY_BC = "only-bc"
DEGENERATE = "degenerate"
TRIANGLE = "triangle"
DROPPED = "index out of range"


def boundary_cycle(indices):
    """The polygon's boundary, as distinct indices in order.

    `indices` is the stored `mau8Indices[4]`; the cycle is `STRIP_CYCLE` of it,
    with `NO_VERTEX` dropped and repeats collapsed. **A triangle is stored as
    `d == 255`** — see `NO_VERTEX` — and that is the case the corpus actually
    uses. Repeats are collapsed as well, in every pattern rather than only
    `d == c`: `(a, b, c, c)`, `(a, b, d, a)` and `(a, a, d, c)` all reduce to
    their three distinct corners *in boundary order*, where the fan reading
    emitted a degenerate triangle for two of the three and lost the real one
    for `c == a`.
    """
    out = []
    for k in STRIP_CYCLE:
        v = indices[k]
        if v != NO_VERTEX and v not in out:
            out.append(v)
    return out


def _drop_axis(points):
    """Which axis to project away to flatten a nearly-planar polygon.

    The largest component of Newell's normal, so the projection never
    degenerates on a polygon that happens to be vertical.
    """
    nx = ny = nz = 0.0
    for i in range(len(points)):
        p, q = points[i], points[(i + 1) % len(points)]
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    magnitude = (abs(nx), abs(ny), abs(nz))
    return magnitude.index(max(magnitude))


def _cross2(p, q, r, drop):
    """Twice the signed area of `p q r` with axis `drop` projected away."""
    i, j = (1, 2) if drop == 0 else ((0, 2) if drop == 1 else (0, 1))
    return ((q[i] - p[i]) * (r[j] - p[j]) - (r[i] - p[i]) * (q[j] - p[j]))


def _square_distance(p, q):
    return sum((p[k] - q[k]) ** 2 for k in range(3))


def quad_shape(pa, pb, pd, pc):
    """`(diagonal, class)` for the boundary cycle `pa -> pb -> pd -> pc`.

    `diagonal` is `"ad"` or `"bc"`. A diagonal is interior when **both** halves
    it cuts wind the same way as the whole quad, which is the standard simple
    polygon test done in the quad's own plane. Where both qualify the quad is
    convex, both triangulations cover the same region, and the **shorter**
    diagonal is taken — it minimizes the fold on a quad that is not quite
    planar, and an exact tie goes to `a-d` so that two runs agree.

    **The diagonal is never hardcoded.** Measured on the Burnout 3 source
    itself — `AS/C2_V1`, 38,107 quads — **96.44% convex, 0.65% only `a-d`,
    1.92% only `b-c`, 0.99% degenerate**, so a fixed `a-d` would reproduce the
    fan defect's hole-and-overlap on about one quad in fifty. (An earlier
    figure of 97.89 / 0.40 / 1.00 / 0.71 was taken by re-pairing the *shipped*
    Burnout 2 triangles, which recovers 62% of the polygons; these are the
    source's own.)
    """
    drop = _drop_axis((pa, pb, pd, pc))
    abd = _cross2(pa, pb, pd, drop)
    adc = _cross2(pa, pd, pc, drop)
    abc = _cross2(pa, pb, pc, drop)
    bdc = _cross2(pb, pd, pc, drop)
    sign = 1.0 if (abd + adc) >= 0.0 else -1.0
    ok_ad = abd * sign > 0.0 and adc * sign > 0.0
    ok_bc = abc * sign > 0.0 and bdc * sign > 0.0
    if ok_ad and not ok_bc:
        return "ad", ONLY_AD
    if ok_bc and not ok_ad:
        return "bc", ONLY_BC
    shorter = ("ad" if _square_distance(pa, pd) <= _square_distance(pb, pc)
               else "bc")
    return shorter, (CONVEX if ok_ad else DEGENERATE)


def polygon_triangles(indices, vertices):
    """The triangles one `CB4CollisionPolygon` becomes, in emission order.

    Two across one interior diagonal for a quad, one for a polygon whose
    indices repeat, none for a polygon with fewer than three distinct corners.
    Every triangle inherits the boundary cycle's orientation, so the pair is
    mutually consistent — **and the result is not forced up-facing**. Retail
    Burnout 2 carries 16.71% downward-wound drivable triangles and drives on
    none of them, so normalizing winding here would be inventing a convention
    the destination does not have.
    """
    cycle = boundary_cycle(indices)
    if len(cycle) < 3:
        return ()
    if len(cycle) == 3:
        return (tuple(cycle),)
    ia, ib, id_, ic = cycle
    diagonal, _shape = quad_shape(vertices[ia], vertices[ib],
                                  vertices[id_], vertices[ic])
    if diagonal == "ad":
        return ((ia, ib, id_), (ia, id_, ic))
    return ((ia, ib, ic), (ib, id_, ic))


def _align(value, to):
    return (value + to - 1) // to * to


def wide_soup_arithmetic(world, limit=0):
    """`(soups, agreeing)` for the two laws a 32-bit soup states about itself.

    The record declares its own extent twice — the gap between its two
    pointers must be the polygon array padded to 4, and `muDataSize` must be
    that plus the vertex array padded to 16. Neither was used to find the
    layout, so both are oracles rather than restatements, and a wrong reading
    cannot satisfy either by accident. Returns `(0, 0)` for a 16-bit tree,
    which declares neither.
    """
    if world.is_16bit:
        return 0, 0
    blob, e = world.blob, world.endian
    total = world.n_soups if not limit else min(limit, world.n_soups)
    agree = 0
    for i in range(total):
        at = world.at + world.soups_at + i * SOUP_BYTES
        if at + SOUP_BYTES > len(blob):
            break
        pol_at, ver_at = struct.unpack_from(e + "2i", blob, at)
        size, = struct.unpack_from(e + "I", blob, at + 8)
        poly_bytes, n_poly, n_vert = struct.unpack_from(e + "3B", blob, at + 12)
        packed = _align(n_poly * poly_bytes, WIDE_POLYGON_ALIGN)
        if ver_at - pol_at != packed:
            continue
        if size != _align(packed + n_vert * WIDE_VERTEX_BYTES, WIDE_DATA_ALIGN):
            continue
        agree += 1
    return total, agree


CLAIMS = (
    provenance.Claim(
        "gen2collision.tree",
        "Generation 2/3 collision is `CB4StaticTrackData.mpKDTree` -> "
        "`CGtCollisionKDTree` -> a flat array of `CGtPolygonSoup16`, each "
        "holding up to 255 quantized vertices and up to 255 "
        "`CB4CollisionPolygon`. `CGtCollisionKDTree::FixUp` at 0x2dc6d8 adds "
        "`this` to both arrays and walks the soups at stride 16; "
        "`CGtPolygonSoup16::FixUp` at 0x2db5f0 adds the soup's own address to "
        "its two pointers.",
        provenance.OBS,
        builds=("Burnout Revenge (Prototype) (NTSC-U) (2005-07-14) (PS2)",),
        evidence="gen3_mdebug.sqlite; SLUS_212.42 disassembly",
        # Corrected 2026-11-12: this and one claim below read `python -m
        # srcsdk.tools.gameplaydump --collision <file>`. That tool has no such
        # flag (it would take the flag for a path) and reads GAMEDATA.BGD only.
        reproduce="python -m srcsdk.tests.test_gen2collision -v",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:static/gen23-collision"),
    provenance.Claim(
        "gen2collision.triangle-sentinel",
        "`CB4CollisionPolygon.mau8Indices[3] == 255` is a sentinel meaning the "
        "polygon is a triangle, not an index. `mu8VertexCount` is a byte, so a "
        "soup addresses 0..254 and 255 is unaddressable in every soup that can "
        "exist; the largest measured holds 32. Observed on three Burnout 3 "
        "tracks with no exception: it appears only in slot 3, never twice in "
        "one polygon, the surviving triple has no zero-area case, and its "
        "edges are shared inside the soup 45.66% against the quads' 38.26%. "
        "It is 9.62% of AS/C2_V1's 42,161 collision polygons, all of which "
        "this module previously failed its own range test and dropped.",
        provenance.SUP,
        builds=("Burnout 3 (Retail) (NTSC-U) (SLUS-21050) (PS2)",),
        evidence="TRACKS/AS/{C2_V1,C1_V1,C2_V2}/STREAMED.DAT",
        reproduce="python -m srcsdk.tests.test_gen2collision -v",
        tier=provenance.STRUCTURAL,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:static/gen23-collision"),
    provenance.Claim(
        "gen2collision.stripped-polygon-order",
        "A `CB4CollisionPolygon`'s four indices are stored in **strip** order, "
        "so the boundary cycle is `a -> b -> d -> c` and the diagonals are "
        "`a-d` and `b-c`. Two independent oracles on the Burnout 3 source "
        "agree: the strip is the simple (largest |Newell|) cycle on 99.09% of "
        "`AS/C2_V1`'s 38,107 quads and 95.86-99.09% of three other tracks; "
        "and, using no coordinates at all, edges shared by exactly two "
        "polygons within a soup are 20.35% under strip against 6.03% under "
        "fan, over fewer distinct edges. Reading it as a fan covers 74.71% of "
        "the quad, loses 25.29% and double-covers 24.75%.",
        provenance.SUP,
        builds=("Burnout 3 (Retail) (NTSC-U) (SLUS-21050) (PS2)",),
        evidence="TRACKS/AS/{C2_V1,C1_V1,C1_V2,C2_V2}/STREAMED.DAT",
        reproduce="python -m srcsdk.tests.test_gen2collision -v",
        tier=provenance.STRUCTURAL,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:static/gen23-collision"),
    provenance.Claim(
        "gen2collision.quantisation",
        "A collision vertex is three `u16` placed by the soup's three `int8` "
        "offsets: world = u16 * 1000 / 65536 + int8 * 500, so one `u16` spans "
        "exactly 1000 world units and adjacent soups overlap by half. Settled "
        "against the tree's own `mBBox` on 5,524 trees, four platforms: "
        "100.00% reproduce their box, worst error 3e-4 of span. (Supersedes "
        "this claim's earlier text, 1/128 with 32-unit steps, which collapsed "
        "every track into one cube near the origin; see the module "
        "docstring.)",
        provenance.SUP,
        evidence="CGtCollisionKDTree.mBBox reproduced from the decoded soups",
        reproduce="python -m srcsdk.tests.test_gen2collision -v",
        tier=provenance.STRUCTURAL, witnesses=(provenance.REVERSED,),
        about="format:static/gen23-collision"),
)
