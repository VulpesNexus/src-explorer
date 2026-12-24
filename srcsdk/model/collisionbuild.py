r"""
srcsdk.model.collisionbuild — Criterion's own collision BSP builder, transcribed.

**This is `_rpCollBSPTreeBuild`, not a BSP builder.** The source is
`Technical Documentation/RW310/rwsdk/plugin/collis/ctbuild.c` — RenderWare 3.1,
the version Burnout 2 links — and every function below names the one it
transcribes. A generic k-d or median split would produce a valid tree and a
*different* polygon order, and the polygon order is not free: a leaf addresses
its polygons as a contiguous index range, so the order **is** the tree.

The seven functions
-------------------
============================  ==========================================
`ctbuild.c`                   here
============================  ==========================================
`SetClipCodes` (macro)        folded into `_clip_statistics` — see below
`GetClipStatistics`           `_clip_statistics` / `_clip_statistics_literal`
`SetSortVertices`             `_sort_vertices`
`FuzzyExtentScore`            `_fuzzy_extent_score`
`AverageTreeDepth`            `_average_tree_depth`
`DivisionScore`               `_division_score`
`FindDividingPlane`           `_find_dividing_plane`
`SortPolygons`                `_sort_polygons`
`BuildTreeGenerate`           `_build_tree_generate`
`BuildTreeCountLeafNodes`     implicit — the flatten counts as it walks
`BuildTreeConvertNodes`       `_convert_nodes`
`_rpCollBSPTreeBuild`         `build`
============================  ==========================================

`triangleSortMap` is an output, and this module produces it
-----------------------------------------------------------
`SortPolygons` swaps `polygons[].poly`, which are **pointers into the caller's
triangle array**; the triangle contents are never written. `_rpCollBSPTreeBuild`
then converts that pointer permutation into indices::

    triangleSortMap[iTri] = data->polygons[iTri].poly - triangles;

So `BuildResult.polygon_order[i]` is the **source index of the polygon that ends
up at position i**, which is exactly the `polygon_order` `codecs.pswwrite`
refuses to accept from anywhere else. The input arrays are not mutated:
`BuildDataCreate` stores `vertices[i].pos = &vertices[i]`, so **vertex order is
preserved and triangle indices stay valid** — only polygon order changes.

Why `SetClipCodes` does not appear as a function, and why that is not a
substitution
----------------------------------------------------------------------
`SetClipCodes` writes two bits per vertex and its **only** consumer is
`GetClipStatistics`, which reads them back as ``clip &= vertices[iVert].flags``
over a triangle's three corners. Written out, with ``d_i = coord_i - value``:

* ``CLIPVERTEXLEFT`` survives the AND  <=>  every corner has ``d_i <= 0``
  <=>  ``max(coord) <= value``
* ``CLIPVERTEXRIGHT`` survives         <=>  every corner has ``d_i >= 0``
  <=>  ``min(coord) >= value``

and the distance accumulator, whose ``else if`` looks order-dependent, is not.
``distLeft`` starts at 0 and only a negative ``d_i`` can ever exceed it, so the
first branch is taken exactly for the negative distances; a positive ``d_i``
always falls through to the second. Therefore

    distLeft  = max(0, value - min(coord))
    distRight = max(0, max(coord) - value)

Both reduce to the triangle's **per-axis minimum and maximum**, which this
module precomputes once per polygon per axis. That is the same predicate
evaluated a cheaper way — not a different rule — and `_clip_statistics_literal`
is the direct transcription (per-vertex flag words, the `else if` intact) kept
in the module so the reduction can be **tested against it on real sectors**
rather than argued for in a comment. `tests/test_collisionbuild.py` runs both
over every sector of a retail track and requires identical statistics.

Determinism, and the one place it is not Criterion's
-----------------------------------------------------
There is no RNG, no pointer comparison in the scoring path, and no dependence on
allocation addresses: every input to `_find_dividing_plane` is the geometry plus
a fixed quantization. **The tie-breaking is ours.** `ctbuild.c` sorts with
`qsort`, which is not stable, so where two vertices share a coordinate — or
share a distance from the median while sitting on opposite sides of it — the
candidate order the console saw is implementation-defined. This module sorts
stably from an index-ascending starting order (`SetSortVertices` collects
vertices in ascending index order, so that starting order is the file's own),
which makes **our** output reproducible and means a byte-identical match with
Criterion's own tree is not guaranteed and is not claimed. See
`B2_COLLISION_REBUILD_RESULT.md` for what was measured.

Arithmetic
----------
`RwReal` is `float` on PS2, and the file stores singles. `leftValue` and
`rightValue` are rounded to float32 **where `GetClipStatistics` computes them**,
not on the way out, because the same values are pushed into the child sector's
bounding box by `SETCOORD` — rounding one and not the other would make the tree
disagree with itself. Intermediate scoring arithmetic is double precision;
where a score tie would have been broken differently under float32 the plane
choice can differ, and that is stated rather than hidden.

Stdlib-only apart from the SDK.
"""
import struct

from . import collision as collision_mod

#: `rpCOLLBSP_MAX_DEPTH`, `ctbsp.h`.
MAX_DEPTH = 32
#: `rpCOLLBSP_MIN_POLYGONS_FOR_SPLIT`, `ctbsp.h`.
MIN_POLYGONS_FOR_SPLIT = 4
#: `MAXCLOSESTCHECK`, `ctbuild.c:417`.
MAX_CLOSEST_CHECK = 50
#: `RANGEEPS`, `ctbuild.c:418`.
RANGE_EPS = 1e-4
#: `RwRealMAXVAL` — the "no plane found" sentinel `bestScore` starts at.
REAL_MAX = 3.402823466e38

#: The three plane ids, which are **byte offsets into an `RwV3d`** because
#: `GETCOORD` indexes one. `model.collision.PLANE_AXES` is the same tuple read
#: from the other end; they are asserted equal by the test suite.
PLANE_AXES = (0, 4, 8)

#: A revision-B child byte of `0xFF` means *this child is a branch*, so a leaf
#: whose polygon count reached 255 could not be told from one. Retail's largest
#: is 15 (798 sectors), and a build that produced one anyway must refuse rather
#: than emit a tree the reader will walk into.
LEAF_COUNT_LIMIT = collision_mod.INLINE_BRANCH - 1

#: `firstPolygon` and the branch child indices are `RwUInt16`.
U16_MAX = 0xFFFF

_CLIP_LEFT = 1        # CLIPVERTEXLEFT / CLIPPOLYGONLEFT
_CLIP_RIGHT = 2       # CLIPVERTEXRIGHT / CLIPPOLYGONRIGHT

_PACK32 = struct.Struct("<f").pack
_UNPACK32 = struct.Struct("<f").unpack


def f32(value):
    """`value` as the file would store it. Named because it is load-bearing."""
    return _UNPACK32(_PACK32(value))[0]


class BuildError(ValueError):
    """Input the builder refuses. **Nothing is guessed and nothing is emitted.**

    Its own class so a caller can tell *"this geometry cannot become a collision
    sector"* from a bug in the SDK, and so a malformed input can never take the
    quiet path of becoming a plausible tree over fewer polygons.
    """


# ---------------------------------------------------------------------------
# Statistics — `GetClipStatistics`, and its literal twin
# ---------------------------------------------------------------------------
class ClipStatistics(object):
    """`clipStatistics` — `ctbuild.c:104`."""

    __slots__ = ("n_left", "n_right", "left_value", "right_value")

    def __init__(self, n_left=0, n_right=0, left_value=0.0, right_value=0.0):
        self.n_left = n_left
        self.n_right = n_right
        self.left_value = left_value
        self.right_value = right_value

    def __repr__(self):                                       # pragma: no cover
        return "ClipStatistics(%d|%d, %r..%r)" % (
            self.n_left, self.n_right, self.left_value, self.right_value)


def _clip_statistics(data, axis, value, flags=None):
    """`GetClipStatistics`, evaluated through each triangle's per-axis extent.

    Equivalent to `_clip_statistics_literal` by the derivation in the module
    docstring, and tested against it. `flags` is the caller's per-polygon flag
    list, written only when the caller is about to sort — the scoring loop
    throws them away, and writing 2,000 list entries per candidate is most of
    the cost of a search that runs 150 times per node.

    **`flags` is keyed by polygon id and the C keys it by array position.**
    They agree, and the reason is worth stating because it is what licenses the
    difference: `SortPolygons` swaps only `polygons[].poly` and never
    `polygons[].flags`, and at iteration `i` position `i` still holds the
    polygon it held when the flags were set — every write a swap performs lands
    on `leftCount` or on `i`, both of which are `<= i` and therefore already
    scanned. So flag-by-position and flag-by-polygon are the same lookup.
    """
    mn = data.tri_min[axis]
    mx = data.tri_max[axis]
    order = data.order
    n_left = n_right = 0
    overlap_left = overlap_right = 0.0
    for slot in range(data.polygon_offset,
                      data.polygon_offset + data.num_polygons):
        p = order[slot]
        lo = mn[p]
        hi = mx[p]
        if lo >= value:
            # CLIPVERTEXRIGHT survived, with or without LEFT: entirely right.
            n_right += 1
            if flags is not None:
                flags[p] = _CLIP_RIGHT
        elif hi <= value:
            # only CLIPVERTEXLEFT survived: entirely left.
            n_left += 1
            if flags is not None:
                flags[p] = _CLIP_LEFT
        else:
            dist_left = value - lo
            dist_right = hi - value
            if dist_right > dist_left:
                n_right += 1
                if flags is not None:
                    flags[p] = _CLIP_RIGHT
                if dist_left > overlap_right:
                    overlap_right = dist_left
            else:
                n_left += 1
                if flags is not None:
                    flags[p] = _CLIP_LEFT
                if dist_right > overlap_left:
                    overlap_left = dist_right
    return ClipStatistics(n_left, n_right,
                          f32(value + overlap_left),
                          f32(value - overlap_right))


def _clip_statistics_literal(data, axis, value, flags=None):
    """`GetClipStatistics` transcribed instruction for instruction.

    Per-vertex clip flags set by `SetClipCodes` over the sort set, the `clip &=`
    mask over three corners, and the `else if` distance accumulator exactly as
    written. **Kept as the oracle for `_clip_statistics`**, and slow enough that
    nothing but a test should call it.
    """
    coords = data.vertex_axis[axis]
    # SetClipCodes(numSortVerts, sortVerts, plane, value)
    vflags = {}
    for v in data.sort_verts:
        test = coords[v] - value
        f = 0
        if test <= 0.0:
            f |= _CLIP_LEFT
        if test >= 0.0:
            f |= _CLIP_RIGHT
        vflags[v] = f

    n_left = n_right = 0
    overlap_left = overlap_right = 0.0
    for slot in range(data.polygon_offset,
                      data.polygon_offset + data.num_polygons):
        p = data.order[slot]
        clip = _CLIP_LEFT | _CLIP_RIGHT
        dist_left = dist_right = 0.0
        for v in data.tri_index[p]:
            dist = coords[v] - value
            mdist = -dist
            clip &= vflags[v]
            if mdist > dist_left:
                dist_left = mdist
            elif dist > dist_right:
                dist_right = dist
        masked = clip & (_CLIP_LEFT | _CLIP_RIGHT)
        if masked == _CLIP_LEFT:
            n_left += 1
            if flags is not None:
                flags[p] = _CLIP_LEFT
        elif masked:
            n_right += 1
            if flags is not None:
                flags[p] = _CLIP_RIGHT
        else:
            if dist_right > dist_left:
                n_right += 1
                if flags is not None:
                    flags[p] = _CLIP_RIGHT
                if dist_left > overlap_right:
                    overlap_right = dist_left
            else:
                n_left += 1
                if flags is not None:
                    flags[p] = _CLIP_LEFT
                if dist_right > overlap_left:
                    overlap_left = dist_right
    return ClipStatistics(n_left, n_right,
                          f32(value + overlap_left),
                          f32(value - overlap_right))


# ---------------------------------------------------------------------------
# Scoring — `AverageTreeDepth`, `FuzzyExtentScore`, `DivisionScore`
# ---------------------------------------------------------------------------
def _average_tree_depth(num_leaves):
    """`AverageTreeDepth`, `ctbuild.c:275`. `depth` is the MSB of `numLeaves`."""
    depth = -1
    temp = num_leaves
    while temp:
        depth += 1
        temp >>= 1
    return (depth + 2) - float(1 << (depth + 1)) / num_leaves


def _fuzzy_extent_score(extent, max_extent):
    """`FuzzyExtentScore`, `ctbuild.c:390`. Biases against cutting a slab.

    `max_extent == 0` means every axis of the sector is degenerate, which C
    turns into a division by zero and then into a NaN score that can never win.
    `REAL_MAX` reproduces the outcome — no plane chosen — without importing
    C's undefined behavior.
    """
    if max_extent == 0.0:
        return REAL_MAX
    value = extent / max_extent
    if value > 0.5:
        value = 1.0
    else:
        value = 0.5 + value
    return 1.0 / value


def _division_score(data, stats, plane):
    """`DivisionScore`, `ctbuild.c:306`. Weighted by sub-sector volume."""
    axis = plane // 4
    sector_extent = data.bbox_sup[axis] - data.bbox_inf[axis]
    if sector_extent == 0.0:
        return REAL_MAX
    left_extent = stats.left_value - data.bbox_inf[axis]
    right_extent = data.bbox_sup[axis] - stats.right_value
    return ((left_extent * _average_tree_depth(stats.n_left) +
             right_extent * _average_tree_depth(stats.n_right)) /
            sector_extent)


# ---------------------------------------------------------------------------
# `SetSortVertices`
# ---------------------------------------------------------------------------
def _sort_vertices(data):
    """`SetSortVertices`, `ctbuild.c:337` — the vertices this sector uses.

    The C walks all `numVertices`, resets a flag, counts references and then
    collects the flagged ones **in ascending vertex index order**. A sorted set
    of the referenced indices is the same list; the ascending order is the part
    that matters, because it is the starting order every subsequent sort
    inherits.
    """
    used = set()
    tri_index = data.tri_index
    order = data.order
    for slot in range(data.polygon_offset,
                      data.polygon_offset + data.num_polygons):
        used.update(tri_index[order[slot]])
    data.sort_verts = sorted(used)


# ---------------------------------------------------------------------------
# `FindDividingPlane`
# ---------------------------------------------------------------------------
def _find_dividing_plane(data):
    """`FindDividingPlane`, `ctbuild.c:438`. `(plane, value)` or None.

    The search: for each of the three axes, sort this sector's vertices along
    it, take the median and the inter-quartile range, then score up to
    `MAXCLOSESTCHECK` **distinct quantized** candidate values drawn from the
    middle half of the population, ordered by distance from the median. A plane
    is a candidate only if it actually divides the geometry (`nLeft && nRight`),
    and the winner is the lowest score, strictly.
    """
    v_size = [data.bbox_sup[i] - data.bbox_inf[i] for i in range(3)]
    max_extent_axis = 0
    for axis in (1, 2):
        if v_size[axis] > v_size[max_extent_axis]:
            max_extent_axis = axis
    max_extent = v_size[max_extent_axis]

    best_score = REAL_MAX
    best_plane = None
    best_value = 0.0

    sort_verts = data.sort_verts
    n = len(sort_verts)
    if not n:
        return None

    for axis in range(3):
        plane = PLANE_AXES[axis]
        extent_score = _fuzzy_extent_score(v_size[axis], max_extent)
        coords = data.vertex_axis[axis]

        # `qsort(sortVerts, numSortVerts, buildVertexCmp)` — ascending `dist`,
        # which at this point is the vertex's coordinate on `tryPlane`.
        ordered = sorted((coords[v] for v in sort_verts))

        median = ordered[n >> 1]
        lower = n >> 2
        upper = (n >> 1) + (n >> 2)
        iqr = ordered[upper] - ordered[lower]

        if iqr < RANGE_EPS * max_extent:
            # Just test the median value for a split.
            candidates = [ordered[n >> 1]]
            quant_thresh = 0.0
        else:
            quant_thresh = MAX_CLOSEST_CHECK / iqr
            # `qsort(&sortVerts[lower], upper-lower+1, ...)` on |median - dist|.
            candidates = sorted(ordered[lower:upper + 1],
                                key=lambda c: abs(median - c))

        last_quant = -1
        num_uniq = MAX_CLOSEST_CHECK
        for try_value in candidates:
            if num_uniq <= 0:
                break
            quant_value = int(try_value * quant_thresh)
            if quant_value == last_quant:
                continue
            stats = _clip_statistics(data, axis, try_value)
            if stats.n_left and stats.n_right:
                score = _division_score(data, stats, plane) * extent_score
                if score < best_score:
                    best_score = score
                    best_plane = plane
                    best_value = try_value
            last_quant = quant_value
            num_uniq -= 1

    if best_score < REAL_MAX and best_plane is not None:
        return best_plane, best_value
    return None


# ---------------------------------------------------------------------------
# `SortPolygons`
# ---------------------------------------------------------------------------
def _sort_polygons(data, flags):
    """`SortPolygons`, `ctbuild.c:596`. The in-place swap partition.

    **Not a stable partition, and the difference is the polygon order.** Each
    left polygon is swapped into the next left slot and the right polygon that
    was sitting there takes its place, so the lefts keep their relative order
    and the rights are permuted. Transcribed rather than replaced with
    `[l for ...] + [r for ...]`, which would produce a valid tree over a
    different array.
    """
    order = data.order
    base = data.polygon_offset
    left_count = 0
    for i in range(data.num_polygons):
        if flags[order[base + i]] == _CLIP_LEFT:
            if i > left_count:
                order[base + left_count], order[base + i] = \
                    order[base + i], order[base + left_count]
            left_count += 1
    return left_count


# ---------------------------------------------------------------------------
# The build tree
# ---------------------------------------------------------------------------
class _Leaf(object):
    """`collBSPPolygonSector` — `type < 0`."""

    __slots__ = ("num_polygons", "first_polygon")

    def __init__(self, num_polygons, first_polygon):
        self.num_polygons = num_polygons
        self.first_polygon = first_polygon


class _Branch(object):
    """`collBSPPlaneSector` — `type` is the plane, a byte offset."""

    __slots__ = ("plane", "left", "right", "left_value", "right_value")

    def __init__(self, plane, left_value, right_value):
        self.plane = plane
        self.left = None
        self.right = None
        self.left_value = left_value
        self.right_value = right_value


class _BuildData(object):
    """`buildData` — `ctbuild.c:84`, plus the per-axis triangle extents.

    `order` is `data->polygons[].poly` with the pointers written as indices,
    which is what makes `triangleSortMap` fall out of the array rather than
    being derived from it.
    """

    __slots__ = ("num_vertices", "vertex_axis", "tri_index", "tri_min",
                 "tri_max", "order", "bspDepth", "bbox_inf", "bbox_sup",
                 "num_polygons", "polygon_offset", "sort_verts")

    def copy_for(self, num_polygons, polygon_offset, bbox_inf, bbox_sup):
        """`subdata = *data` with the three fields the recursion overrides."""
        sub = _BuildData()
        sub.num_vertices = self.num_vertices
        sub.vertex_axis = self.vertex_axis
        sub.tri_index = self.tri_index
        sub.tri_min = self.tri_min
        sub.tri_max = self.tri_max
        sub.order = self.order
        sub.bspDepth = self.bspDepth
        sub.bbox_inf = bbox_inf
        sub.bbox_sup = bbox_sup
        sub.num_polygons = num_polygons
        sub.polygon_offset = polygon_offset
        sub.sort_verts = ()
        return sub


def _build_tree_generate(data, flags, stats_out):
    """`BuildTreeGenerate`, `ctbuild.c:718`. Recursive split, returns a node."""
    _sort_vertices(data)

    plane = None
    if data.bspDepth >= MAX_DEPTH:
        stats_out["leaf_at_max_depth"] += 1
    elif data.num_polygons < MIN_POLYGONS_FOR_SPLIT:
        stats_out["leaf_below_min_polygons"] += 1
    else:
        plane = _find_dividing_plane(data)
        if plane is None:
            stats_out["leaf_no_dividing_plane"] += 1

    if plane is None:
        stats_out["depth_reached"] = max(stats_out["depth_reached"],
                                         data.bspDepth)
        return _Leaf(data.num_polygons, data.polygon_offset)

    plane, value = plane
    axis = plane // 4
    data.bspDepth += 1

    # SetClipCodes + GetClipStatistics again, this time keeping the flags:
    # `FindDividingPlane`'s `bestStats` is written and never read.
    stats = _clip_statistics(data, axis, value, flags)
    n_left = _sort_polygons(data, flags)
    if n_left != stats.n_left:                                # pragma: no cover
        raise BuildError(
            "the partition disagrees with its own statistics: %d polygons "
            "flagged left, %d counted" % (n_left, stats.n_left))

    node = _Branch(plane, stats.left_value, stats.right_value)

    left_sup = list(data.bbox_sup)
    left_sup[axis] = stats.left_value
    node.left = _build_tree_generate(
        data.copy_for(stats.n_left, data.polygon_offset,
                      data.bbox_inf, left_sup), flags, stats_out)

    right_inf = list(data.bbox_inf)
    right_inf[axis] = stats.right_value
    node.right = _build_tree_generate(
        data.copy_for(stats.n_right, data.polygon_offset + stats.n_left,
                      right_inf, data.bbox_sup), flags, stats_out)
    return node


def _convert_nodes(root):
    """`BuildTreeConvertNodes`, `ctbuild.c:942`. Flatten to two arrays.

    Left-first depth-first with the right child on a stack, which is what
    decides both orders: **branches in pre-order, leaves in the order the walk
    reaches them.** Written iteratively for the same reason the C is — the
    reference count `iBranch`/`iLeaf` is the array index, and a recursive
    rewrite has to thread it back out.
    """
    branches = []
    leaves = []
    # Each stack entry is (node, patch) where `patch` is `reference` — the
    # (branch index, side) whose child slot this node fills.
    stack = [(root, None)]
    while stack:
        node, patch = stack.pop()
        if isinstance(node, _Leaf):
            index = len(leaves)
            leaves.append((node.first_polygon, node.num_polygons))
            if patch is not None:
                branches[patch[0]][patch[1]] = (True, index)
        else:
            index = len(branches)
            # [plane, left slot, right slot, leftValue, rightValue]
            branches.append([node.plane, None, None,
                             node.left_value, node.right_value])
            if patch is not None:
                branches[patch[0]][patch[1]] = (False, index)
            # Push right first so left is popped first — `sectorStack` holds
            # the right subtree and the walk descends left.
            stack.append((node.right, (index, 2)))
            stack.append((node.left, (index, 1)))
    return branches, leaves


# ---------------------------------------------------------------------------
# The public entry point
# ---------------------------------------------------------------------------
class BuildResult(object):
    """What `_rpCollBSPTreeBuild` produces, in the SDK's own vocabulary.

    `polygon_order` is `triangleSortMap`; `branches` and `leaves` are exactly
    what `model.collision.CollisionTree` holds, so `sector()` needs no
    conversion pass that could disagree with the reader.
    """

    __slots__ = ("polygon_order", "branches", "leaves", "depth",
                 "leaf_at_max_depth", "leaf_below_min_polygons",
                 "leaf_no_dividing_plane")

    def __init__(self, polygon_order, branches, leaves, depth, counters):
        self.polygon_order = polygon_order
        self.branches = branches
        self.leaves = leaves
        self.depth = depth
        self.leaf_at_max_depth = counters["leaf_at_max_depth"]
        self.leaf_below_min_polygons = counters["leaf_below_min_polygons"]
        self.leaf_no_dividing_plane = counters["leaf_no_dividing_plane"]

    def tree(self, revision=collision_mod.REV_INLINE):
        """A `model.collision.CollisionTree` over this result.

        `pad` and `stale_leaf_ptr` are **0**, and that is not a carried value
        being dropped: they are exporter scratch belonging to a sector that no
        longer exists. A freshly built tree has no heap to inherit.
        """
        return collision_mod.CollisionTree(revision, list(self.branches),
                                           list(self.leaves), 0, 0)

    def __repr__(self):                                       # pragma: no cover
        return "BuildResult(%d polygons, %d branches, %d leaves, depth %d)" % (
            len(self.polygon_order), len(self.branches), len(self.leaves),
            self.depth)


def _indices_of(triangle):
    """`(a, b, c)` from a tuple or a `model.collision.CollisionPoly`.

    Two callers, two shapes, and neither should have to convert: a rebuild from
    a decoded sector already holds `CollisionPoly` and a foreign import holds
    tuples. Anything else is a refusal rather than a `getattr` that silently
    returns something.
    """
    if hasattr(triangle, "indices"):
        return triangle.indices()
    try:
        return (triangle[0], triangle[1], triangle[2])
    except (TypeError, IndexError, KeyError):
        raise BuildError(
            "a triangle is three vertex indices; got %r" % (triangle,))


def _check_input(vertices, triangles):
    """Every refusal, before a single node is created. §5 of the brief."""
    if not vertices:
        raise BuildError("a collision sector needs vertices; got none")
    if not triangles:
        raise BuildError("a collision sector needs triangles; got none")
    if len(triangles) > U16_MAX:
        raise BuildError(
            "%d polygons: a leaf stores firstPolygon as a RwUInt16, so a "
            "sector cannot hold more than %d" % (len(triangles), U16_MAX))
    n = len(vertices)
    for i, v in enumerate(vertices):
        if len(v) < 3:
            raise BuildError("vertex %d has %d components; a position has 3"
                             % (i, len(v)))
        for k in range(3):
            c = v[k]
            # NaN is the only value not equal to itself; the comparison is the
            # test rather than `math.isnan` so an infinity is caught by the
            # second clause and both report the coordinate that did it.
            if c != c or c in (float("inf"), float("-inf")):
                raise BuildError(
                    "vertex %d component %d is %r; a BSP built over a "
                    "non-finite coordinate has no meaning" % (i, k, c))
    for i, t in enumerate(triangles):
        a, b, c = _indices_of(t)
        for slot, index in enumerate((a, b, c)):
            if not isinstance(index, int) or isinstance(index, bool):
                raise BuildError("polygon %d index %d is %r, not an integer"
                                 % (i, slot, index))
            if index < 0 or index >= n:
                raise BuildError(
                    "polygon %d references vertex %d of %d"
                    % (i, index, n))
        if a == b or b == c or a == c:
            raise BuildError(
                "polygon %d is degenerate (%d, %d, %d): it has no plane, so "
                "no dividing plane can be scored against it" % (i, a, b, c))


def build(vertices, triangles, revision=collision_mod.REV_INLINE):
    """`_rpCollBSPTreeBuild(numVertices, vertices, numTriangles, triangles, map)`.

    `vertices` is `[(x, y, z[, w])]` and `triangles` is `[(a, b, c, ...)]` --
    anything indexable, so a `model.collision.CollisionPoly` and a plain tuple
    are both accepted and only the first three fields are read. Returns a
    `BuildResult`; **raises `BuildError` rather than emitting a partial tree.**

    `revision` decides one thing only: whether the revision-B leaf-count ceiling
    applies. It does not change the tree.
    """
    _check_input(vertices, triangles)

    data = _BuildData()
    data.num_vertices = len(vertices)
    data.vertex_axis = [[float(v[0]) for v in vertices],
                        [float(v[1]) for v in vertices],
                        [float(v[2]) for v in vertices]]
    data.tri_index = [_indices_of(t) for t in triangles]

    # Per-axis extent of every triangle — the reduction `_clip_statistics`
    # evaluates, computed once instead of once per candidate plane.
    data.tri_min = []
    data.tri_max = []
    for axis in range(3):
        coords = data.vertex_axis[axis]
        lo = []
        hi = []
        for a, b, c in data.tri_index:
            x, y, z = coords[a], coords[b], coords[c]
            lo.append(x if x < y and x < z else (y if y < z else z))
            hi.append(x if x > y and x > z else (y if y > z else z))
        data.tri_min.append(lo)
        data.tri_max.append(hi)

    data.order = list(range(len(triangles)))
    data.num_polygons = len(triangles)
    data.polygon_offset = 0
    data.bspDepth = 0
    data.sort_verts = ()

    # `RwBBoxInitialize(&bbox, &vertices[0])` then every vertex — **all** of
    # them, including any no polygon references. Transcribed rather than
    # tightened: the root box is an input to `FindDividingPlane`'s scoring.
    inf = [data.vertex_axis[k][0] for k in range(3)]
    sup = list(inf)
    for k in range(3):
        coords = data.vertex_axis[k]
        inf[k] = min(coords)
        sup[k] = max(coords)
    data.bbox_inf = inf
    data.bbox_sup = sup

    flags = [0] * len(triangles)
    counters = {"leaf_at_max_depth": 0, "leaf_below_min_polygons": 0,
                "leaf_no_dividing_plane": 0, "depth_reached": 0}
    root = _build_tree_generate(data, flags, counters)
    branch_rows, leaves = _convert_nodes(root)

    if len(branch_rows) > U16_MAX:
        raise BuildError(
            "%d branch nodes: a child index is a RwUInt16 and cannot address "
            "them" % len(branch_rows))
    if revision == collision_mod.REV_INLINE:
        if not branch_rows:
            # **A revision-B tree has no leaf array**: a leaf lives inside its
            # parent's child byte, so a tree with no parent has nowhere to put
            # its one leaf. `_rpCollBSPTreeInit` supports the shape (it sets
            # `branchNodes = NULL` and points `leafNodes` at the header) and
            # Criterion's storage does not, and no retail sector is one --
            # 798 of 798 have at least 4 leaves. Refused rather than written
            # as a tree the reader would decode as empty.
            raise BuildError(
                "this sector produced a single leaf and no branch; a "
                "revision-B tree stores its leaves inside branch records, so "
                "it cannot represent one")
        for i, (_first, count) in enumerate(leaves):
            if count > LEAF_COUNT_LIMIT:
                raise BuildError(
                    "leaf %d holds %d polygons; a revision-B tree stores the "
                    "count in the child byte and %d is the branch sentinel, "
                    "so %d is the ceiling"
                    % (i, count, collision_mod.INLINE_BRANCH,
                       LEAF_COUNT_LIMIT))

    branches = []
    for plane, left, right, lv, rv in branch_rows:
        l_leaf, l_idx = left
        r_leaf, r_idx = right
        branches.append((plane, l_leaf, r_leaf, l_idx, r_idx, lv, rv))

    return BuildResult(list(data.order), branches, leaves,
                       counters["depth_reached"], counters)


def sector(vertices, polys, unit=0, revision=collision_mod.REV_INLINE):
    """A rebuilt `model.collision.CollisionSector`, polygons in builder order.

    `polys` is a list of `CollisionPoly`; the returned sector holds **the same
    objects reordered**, so `tag` and `flags` travel with their triangle by
    construction rather than by a parallel lookup that could slip.

    The fourth vertex float (`prelit`, unread) is carried where the caller
    supplied one and is 0.0 otherwise — the builder never authors it.
    """
    result = build(vertices, polys, revision=revision)
    ordered = [polys[i] for i in result.polygon_order]
    verts = [tuple(list(v[:3]) + [v[3] if len(v) > 3 else 0.0])
             for v in vertices]
    out = collision_mod.CollisionSector(unit, verts, ordered,
                                        result.tree(revision))
    return out, result


# ---------------------------------------------------------------------------
# Validation — §6 of the brief, and the negative controls of §5
# ---------------------------------------------------------------------------
def validate(sector, max_depth=MAX_DEPTH):
    """`[]` when the sector satisfies every BSP invariant, else the reasons.

    **Stronger than `model.collision.verify`, deliberately and not
    redundantly.** `verify` implements RW's own three build assertions — the
    leaves tile and the counts agree — and it is the falsifier that proved the
    *reading* of 22,618 shipped trees. A generated tree has to satisfy more than
    a shipped one: nothing outside this module has checked that its child
    indices are in range, that its planes are plane ids, that its leaves do not
    overlap, or that its depth is inside the engine's stack.

    Every check names what a failure would mean, because a validator whose
    output is a boolean cannot say which stage produced the fault.
    """
    problems = []
    tree = sector.tree
    n_polys = len(sector.polys)
    n_verts = len(sector.vertices)

    for i, poly in enumerate(sector.polys):
        a, b, c = poly.indices()
        if max(a, b, c) >= n_verts or min(a, b, c) < 0:
            problems.append(
                "polygon %d references vertex %d of %d"
                % (i, max(a, b, c), n_verts))
            break
        if a == b or b == c or a == c:
            problems.append("polygon %d is degenerate (%d, %d, %d)"
                            % (i, a, b, c))
            break

    if tree is None:
        problems.append("this sector has no tree")
        return problems

    n_branches = len(tree.branches)
    n_leaves = len(tree.leaves)
    if n_leaves != n_branches + 1:
        problems.append(
            "%d leaves for %d branches; a binary tree in which every branch "
            "has two children has exactly one more leaf than branches"
            % (n_leaves, n_branches))

    for i, branch in enumerate(tree.branches):
        axis, l_leaf, r_leaf, l_idx, r_idx, lv, rv = branch
        if axis not in PLANE_AXES:
            problems.append(
                "branch %d has plane id %r; GETCOORD takes a byte offset into "
                "an RwV3d, so only %s exist"
                % (i, axis, ", ".join(str(a) for a in PLANE_AXES)))
        for side, is_leaf, index in (("left", l_leaf, l_idx),
                                     ("right", r_leaf, r_idx)):
            limit = n_leaves if is_leaf else n_branches
            if not (0 <= index < limit):
                problems.append(
                    "branch %d's %s child is %s %d of %d"
                    % (i, side, "leaf" if is_leaf else "branch", index, limit))
        for name, value in (("leftValue", lv), ("rightValue", rv)):
            if value != value or value in (float("inf"), float("-inf")):
                problems.append("branch %d has a non-finite %s (%r)"
                                % (i, name, value))

    # Reachability and depth, from the root, with every branch reached once.
    if n_branches:
        seen = set()
        depth_reached = 0
        stack = [(0, False, 0)]
        while stack:
            index, is_leaf, depth = stack.pop()
            depth_reached = max(depth_reached, depth)
            if is_leaf:
                continue
            if not (0 <= index < n_branches):
                break
            if index in seen:
                problems.append(
                    "branch %d is reachable twice, so this is a graph and not "
                    "a tree" % index)
                break
            seen.add(index)
            if depth > max_depth:
                problems.append(
                    "the tree is %d deep and rpCOLLBSP_MAX_DEPTH is %d; the "
                    "traversal's own sector stack is that size"
                    % (depth, max_depth))
                break
            axis, l_leaf, r_leaf, l_idx, r_idx, _lv, _rv = tree.branches[index]
            stack.append((l_idx, l_leaf, depth + 1))
            stack.append((r_idx, r_leaf, depth + 1))
        if not problems and len(seen) != n_branches:
            problems.append(
                "only %d of %d branch nodes are reachable from the root"
                % (len(seen), n_branches))

    # The leaves must tile [0, n_polys) with no gap and no overlap. Sorting is
    # what turns "they cover the right number" into "they partition".
    covered = 0
    cursor = 0
    for first, count in sorted(tree.leaves):
        if count < 0 or first < 0:
            problems.append("a leaf reads (first=%d, count=%d)"
                            % (first, count))
            break
        if first < cursor:
            problems.append(
                "a leaf starts at polygon %d inside a leaf that already ends "
                "at %d -- the leaves overlap" % (first, cursor))
            break
        if first > cursor:
            problems.append(
                "polygons [%d, %d) are in no leaf -- the leaves do not tile"
                % (cursor, first))
            break
        cursor = first + count
        covered += count
    if not problems and cursor != n_polys:
        problems.append(
            "the leaves cover %d polygons and the sector declares %d"
            % (cursor, n_polys))
    return problems


def check_polygon_order(order, count):
    """`[]` when `order` is a permutation of `range(count)`, else the reasons.

    The three failures §5 names are three different facts about the map and are
    reported as three, because *"index 7 appears twice"* and *"index 12 appears
    never"* send a reader to different places even though one implies the other
    in a fixed-length list.
    """
    problems = []
    if len(order) != count:
        problems.append("the polygon order has %d entries for %d polygons"
                        % (len(order), count))
    seen = {}
    for i, value in enumerate(order):
        if not isinstance(value, int) or isinstance(value, bool):
            problems.append("polygon order entry %d is %r, not an integer"
                            % (i, value))
            return problems
        if value < 0 or value >= count:
            problems.append(
                "polygon order entry %d is %d, outside [0, %d)"
                % (i, value, count))
            return problems
        if value in seen:
            problems.append(
                "polygon order entries %d and %d both name source polygon %d"
                % (seen[value], i, value))
            return problems
        seen[value] = i
    missing = [i for i in range(count) if i not in seen]
    if missing:
        problems.append(
            "%d source polygon(s) appear in no order entry, first %d"
            % (len(missing), missing[0]))
    return problems


def bounds_hold(sector):
    """`[]` when every branch bound contains its own subtree, else the reasons.

    `leftValue >= max(axis) over the left subtree` and
    `rightValue <= min(axis) over the right`, which is `ctbsp.c`'s traversal
    invariant read as a postcondition of the build. Measured 28,457 of 28,457
    on shipped trees; a generated tree that fails it would let the engine
    descend past geometry it should have tested.
    """
    tree = sector.tree
    if tree is None:
        return ["this sector has no tree"]
    # **A bound cannot be measured on a tree that is not one.** The extent walk
    # follows child indices, so an out-of-range one raises out of the middle of
    # it — a fact about the SDK dressed as a fact about the sector. `validate`
    # is what answers "is this a tree?", and asking it first means this
    # function only ever reports what it is named for.
    structural = validate(sector)
    if structural:
        return ["the tree does not validate, so its bounds cannot be "
                "measured: " + structural[0]]
    problems = []
    for i, (axis, l_leaf, r_leaf, l_idx, r_idx, lv, rv) in \
            enumerate(tree.branches):
        _lo, l_hi = collision_mod.subtree_extent(sector, l_idx, l_leaf, axis)
        r_lo, _hi = collision_mod.subtree_extent(sector, r_idx, r_leaf, axis)
        if l_hi != float("-inf") and lv < l_hi:
            problems.append(
                "branch %d: leftValue %r is below the left subtree's own "
                "maximum %r on axis %d" % (i, lv, l_hi, axis // 4))
        if r_lo != float("inf") and rv > r_lo:
            problems.append(
                "branch %d: rightValue %r is above the right subtree's own "
                "minimum %r on axis %d" % (i, rv, r_lo, axis // 4))
    return problems
