r"""
srcsdk.model.collision — world collision as a semantic object.

**This module exists because a first-party source file answered in an afternoon
what two sprints of static analysis could not.** `COLLISION_STATUS.md` closed
2026-08-04 with the verdict *"collision cannot join the canonical package …
the tree as stored in a `.psw` is not walkable"*, resting on one measurement:

> `tree->leafNodes` is 0 in 382 of 382 trees, and nothing in the load path
> fills it in.

That measurement was correct. The conclusion drawn from it was not, and
`rwsdk/plugin/collis/` refutes it: the collision plugin of **RenderWare 3.1,
the exact version Burnout 2 links**.

What the vendor source says
---------------------------
`_rpCollBSPTreeInit` (`ctbsp.c:47`) lays a tree out as **one contiguous block**
and **derives both pointers** rather than storing them::

    numBranchNodes = numLeafNodes - 1;
    tree->branchNodes = (RpCollBSPBranchNode *) (tree + 1);
    tree->leafNodes   = (RpCollBSPLeafNode *) (branchNodes + numBranchNodes);

and `_rpCollBSPTreeStreamRead` is documented *"tree must be initialized"* — it
reads node **payloads** and never a pointer. So a null `leafNodes` is not a
defect, not a half-migration and not a vestige. **It is what the format
specifies**, for the same reason `mpRenderData` is null until `FixUpStreamUnit`
runs: a pointer in a streamed image is scratch space.

Two revisions, and the file declares which
------------------------------------------
Measured across 22,618 trees in 8 builds on 4 platforms, Burnout 2 ships two
layouts of the same concept:

**Revision A — stock RenderWare 3.1.** Every PS2 prototype and the Aug 6 demo.
`numLeafNodes` at +0, a separate 4-byte leaf array at the derived address, and
`leftType`/`rightType` carrying `rpCOLLBSP_LEAF_NODE` (1) / `rpCOLLBSP_BRANCH_NODE`
(2).

**Revision B — Criterion's inlined leaf.** Every retail build, all platforms.
There is **no leaf array at all**: a child byte of `0xFF` means *"this child is a
branch, its index is in the adjacent u16"*, and **any other value is the leaf
itself** — the byte is `numPolygons`, the u16 is `firstPolygon`. The +0 field
counts **branch** nodes. This halves the per-leaf cost (4 bytes to 0) and is
exactly the kind of change a console team makes to a vendor structure.

`revision_of` tells them apart by **the arithmetic that produced them** --
`leafNodes == branchNodes + (numLeafNodes - 1) * 16` — and not by a `!= 0`
test, because two NTSC-J trees carry a stale `leafNodes` pointing past the end
of their own unit. A non-zero pointer is not evidence of an array; a pointer
equal to what `_rpCollBSPTreeInit` computes is.

**Never branch on the build name or `ctx.platform`.** The Xbox and GameCube
ports carry revision B with byte counts identical to PS2 retail (3,190 trees
each), so a platform test would have been wrong in both directions.

The falsifier
-------------
RW's own builder asserts (`ctbuild.c:1014`)::

    RWASSERT(numTotalPolygons == data->numPolygons);

so the leaves must **partition `[0, num_polys)` exactly**. `walk()` enforces it
and `verify()` reports it. This is a real falsifier rather than a plausibility
check: under the *wrong* reading the retail trees produce leaf sums around
4,180,000 against sector counts around 550. Under the right one, **22,618 of
22,618 trees tile exactly, covering 4,078,678 polygons in retail PS2 alone.**

The records
-----------
Both are 16 bytes, matching the Aug 5 DWARF's `SRCCollisionVertex` (16 B, 4
members) and `SRCCollisionPoly` (16 B, 4 members)::

    SRCCollisionVertex   x, y, z, w          four floats
    SRCCollisionPoly     a, b, c   u32       three vertex indices
                         tag       u16       ECollisionTag; 19 distinct, all < 39
                         flags     u16       bit field; 0, 1, 2, 8, 32 observed

`w` is carried verbatim and **not interpreted**. It is not padding — it varies
per vertex within [0, 1] — but nothing read so far says what it means, and
`UNKNOWN_FIELD_REGISTER.md` is where that belongs rather than a guessed name.

Stdlib-only apart from the SDK.
"""
import struct

from . import mesh as mesh_mod

#: `RpCollBSPBranchNode.leftType`/`rightType` in stock RenderWare 3.1.
RW_LEAF, RW_BRANCH = 1, 2
#: Criterion's sentinel: this child is a branch, not an inlined leaf.
INLINE_BRANCH = 0xFF

#: Revision ids. Stored in the bundle so a return path never re-derives them.
REV_RW31 = "rw31"
REV_INLINE = "inline"

#: Every record in this file is 16 bytes. Named rather than repeated.
VERTEX_SIZE = POLY_SIZE = BRANCH_SIZE = TREE_HEADER = 16
LEAF_SIZE = 4

#: `GETCOORD(v3d, type)` uses the plane type as a **byte** offset into an
#: `RwV3d`, which is why the engine does `sra 2; sll 2` on it at 0x00246124.
PLANE_AXES = (0, 4, 8)


class CollisionError(ValueError):
    """A collision sector does not read as one, and the message says how."""


class CollisionPoly(object):
    """One collision triangle: three vertex indices, a surface tag and flags."""

    __slots__ = ("a", "b", "c", "tag", "flags")

    def __init__(self, a, b, c, tag=0, flags=0):
        self.a, self.b, self.c = a, b, c
        self.tag = tag
        self.flags = flags

    def indices(self):
        return (self.a, self.b, self.c)

    def __repr__(self):
        return "CollisionPoly(%d, %d, %d, tag=%d, flags=%#x)" % (
            self.a, self.b, self.c, self.tag, self.flags)


class CollisionTree(object):
    """The BSP over one sector's polygons, in whichever revision it was stored.

    Held as **branches plus leaves**, which is the shape both revisions agree
    on — revision A spells the leaves in their own array and revision B spells
    them inside the branch record, but a tree is the same object either way.
    Keeping the parsed form revision-neutral is what lets `emit` write either.
    """

    __slots__ = ("revision", "branches", "leaves", "pad", "stale_leaf_ptr")

    def __init__(self, revision=REV_INLINE, branches=None, leaves=None,
                 pad=0, stale_leaf_ptr=0):
        self.revision = revision
        #: What a revision-B tree happens to hold in `leafNodes`, which the
        #: format does not use. 20 of 22,618 trees carry a leftover value there
        #: rather than 0 — the NTSC-J pair point past the end of their own
        #: unit — so it is scratch on the same footing as `pad`. Carried for
        #: the same reason: a byte-exact round trip is the evidence, and
        #: "close enough apart from the bytes we decided not to keep" is not.
        self.stale_leaf_ptr = stale_leaf_ptr
        #: `RpCollBSPTree.pad[4]`, carried verbatim and never interpreted.
        #: The prototypes leave it as whatever the exporter's heap held --
        #: `0x00010003`, `0x037724d4`, `0x00000000` on three consecutive units
        #: -- so it is uninitialized scratch, not a field. Zeroing it on write
        #: would still be *wrong*: it costs nothing to carry and a byte-exact
        #: round trip is the evidence that nothing else was missed.
        self.pad = pad
        #: [(plane_axis, left_is_leaf, right_is_leaf, left, right,
        #:   left_value, right_value)] — `left`/`right` index `branches` when
        #: that side is a branch and `leaves` when it is a leaf.
        self.branches = branches or []
        #: [(first_polygon, num_polygons)]
        self.leaves = leaves or []

    def __repr__(self):
        return "CollisionTree(%s, %d branches, %d leaves)" % (
            self.revision, len(self.branches), len(self.leaves))


class CollisionSector(object):
    """One stream unit's collision: vertices, polygons and the tree over them."""

    __slots__ = ("unit", "vertices", "polys", "tree")

    def __init__(self, unit=0, vertices=None, polys=None, tree=None):
        self.unit = unit
        #: [(x, y, z, w)] — `w` carried verbatim, see the module docstring.
        self.vertices = vertices or []
        self.polys = polys or []
        self.tree = tree

    def bounds(self):
        if not self.vertices:
            return ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        xs = [v[0] for v in self.vertices]
        ys = [v[1] for v in self.vertices]
        zs = [v[2] for v in self.vertices]
        return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))

    def tags(self):
        """`{tag: count}` — which surface kinds this sector's polygons carry."""
        out = {}
        for p in self.polys:
            out[p.tag] = out.get(p.tag, 0) + 1
        return out

    def summary(self):
        return "%d verts, %d polys, %s" % (
            len(self.vertices), len(self.polys),
            self.tree.revision if self.tree else "no tree")

    def __repr__(self):
        return "CollisionSector(unit %d, %s)" % (self.unit, self.summary())


# ---------------------------------------------------------------------------
# Which revision is this?
# ---------------------------------------------------------------------------
def revision_of(count, branch_ptr, leaf_ptr, unit_size):
    """`REV_RW31` or `REV_INLINE`, decided by `_rpCollBSPTreeInit`'s arithmetic.

    **Not a `leaf_ptr != 0` test.** Two of NTSC-J's 2,914 trees carry a
    `leafNodes` of `0x20600` inside a unit that is `0x1c800` long — a stale
    value from whatever occupied the field before, pointing past the end of its
    own unit. Read as revision A they decode garbage; read by the equality
    below they are correctly identified as revision B, which is what their
    `0xFF` child bytes say they are.

    A pointer is evidence of an array only when it is **the pointer the
    layout function would have computed**.
    """
    if not leaf_ptr:
        return REV_INLINE
    derived = branch_ptr + max(count - 1, 0) * BRANCH_SIZE
    if leaf_ptr != derived:
        return REV_INLINE
    if leaf_ptr + LEAF_SIZE * count > unit_size:
        return REV_INLINE
    return REV_RW31


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def read_tree(blob, endian, unit_offset, unit_size, tree_ptr, pointer_base=0):
    """Parse the BSP at `tree_ptr`. Returns a `CollisionTree`.

    Walks from the root rather than reading the branch array linearly, because
    the walk is what proves the array *is* a tree: every branch reachable
    exactly once, every child a leaf or a branch in range. A linear read cannot
    tell a tree from sixteen bytes of anything.

    **`pointer_base` is what makes this reader generation-neutral, and it is
    the whole of the difference.** Burnout 2 stores unit-relative offsets and
    `FixUpStreamUnit` adds the slot base at load time, so the default of 0 is
    correct there and this function is unchanged for it. Burnout 1 stores the
    **absolute EE address** each pointer will have once its chunk has been read
    to its fixed destination — `CSpoolBuffer` never fixes anything up, because
    the unit always lands at the same address. Subtracting the chunk's
    destination turns one into the other, and every collision structure then
    reads identically. See `bin.spoolchain`.
    """
    at = unit_offset + tree_ptr - pointer_base
    count, branch_ptr, leaf_ptr, pad = struct.unpack_from(
        endian + "4I", blob, at)
    branch_ptr = (branch_ptr - pointer_base) if branch_ptr else 0
    leaf_ptr = (leaf_ptr - pointer_base) if leaf_ptr else 0
    revision = revision_of(count, branch_ptr, leaf_ptr, unit_size)
    inline = revision == REV_INLINE
    nbranch = count if inline else count - 1
    body = unit_offset + branch_ptr

    branches = [None] * max(nbranch, 0)
    # **Revision A's leaf array is read whole, in file order.** Collecting
    # leaves in *walk* order instead renumbers them: the walk reaches children
    # right-first while `BuildTreeConvertNodes` assigned `iLeaf` left-first, so
    # a re-emitted tree would carry correct data under different indices and
    # stop being byte-exact for a reason that is purely our own bookkeeping.
    # The array is the file's; keep it.
    leaves = []
    if not inline and count:
        raw = struct.unpack_from(endian + "%dH" % (2 * count), blob,
                                 unit_offset + leaf_ptr)
        leaves = [(raw[2 * i + 1], raw[2 * i]) for i in range(count)]
    seen = set()
    stack = [0]
    if nbranch <= 0:
        return CollisionTree(revision, [], leaves, pad,
                             leaf_ptr if inline else 0)
    while stack:
        i = stack.pop()
        if not (0 <= i < nbranch):
            raise CollisionError("branch %d is outside the %d-branch array"
                                 % (i, nbranch))
        if i in seen:
            raise CollisionError("branch %d is reachable twice -- not a tree"
                                 % i)
        seen.add(i)
        axis, lt, rt, ln, rn = struct.unpack_from(
            endian + "HBBHH", blob, body + BRANCH_SIZE * i)
        if axis not in PLANE_AXES:
            raise CollisionError(
                "branch %d has plane axis %d; GETCOORD takes a byte offset "
                "into an RwV3d, so only %s are possible"
                % (i, axis, ", ".join(str(a) for a in PLANE_AXES)))
        lv, rv = struct.unpack_from(endian + "2f", blob,
                                    body + BRANCH_SIZE * i + 8)
        sides = []
        for kind, idx in ((lt, ln), (rt, rn)):
            if inline:
                if kind == INLINE_BRANCH:
                    stack.append(idx)
                    sides.append((False, idx))
                else:
                    leaves.append((idx, kind))
                    sides.append((True, len(leaves) - 1))
            else:
                if kind == RW_BRANCH:
                    stack.append(idx)
                    sides.append((False, idx))
                elif kind == RW_LEAF:
                    if idx >= count:
                        raise CollisionError(
                            "leaf index %d is outside the %d-leaf array"
                            % (idx, count))
                    sides.append((True, idx))
                else:
                    raise CollisionError(
                        "branch %d child kind %d is neither leaf (%d) nor "
                        "branch (%d)" % (i, kind, RW_LEAF, RW_BRANCH))
        (l_leaf, l_idx), (r_leaf, r_idx) = sides
        branches[i] = (axis, l_leaf, r_leaf, l_idx, r_idx, lv, rv)
    if len(seen) != nbranch:
        raise CollisionError(
            "only %d of %d branch nodes are reachable from the root"
            % (len(seen), nbranch))
    return CollisionTree(revision, branches, leaves, pad,
                         leaf_ptr if inline else 0)


def read_sector(blob, endian, unit_offset, unit_size, fields, tree_ptr,
                unit_index=0, pointer_base=0):
    """Read one unit's collision. `fields` is `psw`'s parsed sector dict.

    `pointer_base` relocates the sector's pointers the same way it relocates
    the tree's — see `read_tree`. It is 0 for Burnout 2 and the unit chunk's
    destination address for Burnout 1, and nothing else in this module knows
    which generation it is reading.
    """
    nverts = fields.get("num_vertices", 0) or 0
    vptr = (fields.get("vertices", 0) or 0)
    npolys = fields.get("num_polys", 0) or 0
    pptr = (fields.get("polys", 0) or 0)
    if vptr:
        vptr -= pointer_base
    if pptr:
        pptr -= pointer_base
    if not (nverts and npolys and vptr > 0 and pptr > 0):
        raise CollisionError("unit %d declares no collision sector"
                             % unit_index)
    end_v = vptr + nverts * VERTEX_SIZE
    end_p = pptr + npolys * POLY_SIZE
    if end_v > unit_size or end_p > unit_size:
        raise CollisionError(
            "unit %d: %d vertices and %d polygons do not fit a %d-byte unit"
            % (unit_index, nverts, npolys, unit_size))
    verts = list(struct.unpack_from(endian + "%df" % (4 * nverts), blob,
                                    unit_offset + vptr))
    vertices = [tuple(verts[4 * i:4 * i + 4]) for i in range(nverts)]
    polys = []
    raw = struct.unpack_from(endian + "%dI" % (4 * npolys), blob,
                             unit_offset + pptr)
    for i in range(npolys):
        a, b, c, word = raw[4 * i:4 * i + 4]
        if max(a, b, c) >= nverts:
            raise CollisionError(
                "unit %d polygon %d references vertex %d of %d"
                % (unit_index, i, max(a, b, c), nverts))
        # The tag is the low half on little-endian and the high half on big;
        # `struct` has already applied the byte order to the word, so the
        # halves come out the same way round on both.
        polys.append(CollisionPoly(a, b, c, word & 0xFFFF,
                                   (word >> 16) & 0xFFFF))
    tree = None
    if tree_ptr:
        tree = read_tree(blob, endian, unit_offset, unit_size, tree_ptr,
                         pointer_base)
    return CollisionSector(unit_index, vertices, polys, tree)


# ---------------------------------------------------------------------------
# The falsifier
# ---------------------------------------------------------------------------
def verify(sector):
    """`[]` when the sector satisfies RW's own build invariants, else reasons.

    From `BuildTreeConvertNodes` (`ctbuild.c:940`), three assertions the
    builder itself makes:

        iLeaf   == numLeafNodes
        iBranch == numLeafNodes - 1
        numTotalPolygons == data->numPolygons

    The third is the one that matters: **the leaves partition the polygon
    array**. It is what distinguishes a correct reading from a plausible one,
    and it is why this module claims a result rather than a hypothesis.
    """
    problems = []
    tree = sector.tree
    if tree is None:
        return ["this sector has no tree"]
    if len(tree.leaves) != len(tree.branches) + 1:
        problems.append(
            "%d leaves for %d branches; a binary tree has one more leaf than "
            "branches" % (len(tree.leaves), len(tree.branches)))
    cursor = 0
    for first, count in sorted(tree.leaves):
        if first != cursor:
            problems.append(
                "a leaf starts at polygon %d where the previous one ended at "
                "%d -- the leaves do not tile" % (first, cursor))
            break
        cursor += count
    if cursor != len(sector.polys):
        problems.append(
            "the leaves cover %d polygons and the sector declares %d"
            % (cursor, len(sector.polys)))
    return problems


def subtree_extent(sector, node, is_leaf, axis):
    """`(min, max)` of one axis over every vertex of every polygon under a node.

    **The one owner of "what is under this branch?"**, because three callers
    need it and each would have written it differently: `codecs.pswwrite.
    repair_bounds` widens a bound to whatever the moved geometry requires,
    `model.collisionbuild.bounds_hold` checks that a generated bound already
    contains its subtree, and a future consumer asking either question would
    make it four. It lives here because a subtree is a property of the tree,
    and the tree is this module's object.

    Iterative on purpose: a Burnout 1 sector's tree runs to a few hundred
    branches and recursion here would be a stack depth nobody has measured.
    """
    tree = sector.tree
    component = axis // 4
    lo, hi = float("inf"), float("-inf")
    stack = [(node, is_leaf)]
    while stack:
        index, leaf = stack.pop()
        if leaf:
            first, count = tree.leaves[index]
            for poly in sector.polys[first:first + count]:
                for vertex in poly.indices():
                    value = sector.vertices[vertex][component]
                    if value < lo:
                        lo = value
                    if value > hi:
                        hi = value
        else:
            branch = tree.branches[index]
            stack.append((branch[3], branch[1]))
            stack.append((branch[4], branch[2]))
    return lo, hi


# ---------------------------------------------------------------------------
# Projection
# ---------------------------------------------------------------------------
def to_mesh(sector, name=""):
    """A `model.mesh.Mesh` of the collision surface, for glTF and Blender.

    **The tag travels as the material name.** A collision polygon's surface
    kind is the one property an author actually edits — it decides whether a
    surface is road, grass, wall or a wreck trigger — and a material slot is
    how every 3D tool in existence expresses "this face is that kind". Putting
    it anywhere else would make it invisible in the tool the bundle exists to
    reach.

    `w` and `flags` are not representable in a mesh and travel in the manifest
    beside it, so nothing is lost and nothing is invented.

    **Every polygon gets a face, including a duplicate of another** *(2026-08-11
    -- this used to lose them, and the loss was blamed on the wrong component).*
    A collision surface stored twice with opposite winding — one polygon solid
    from each side — shares a *vertex set* with its twin, and glTF's importer
    gives such a pair one face: measured at 1,771 polygons in and **1,759 faces
    out** on `APTL` unit 3, exactly the 12 duplicates.

    The limitation is the **transport**, not the host. Blender 5.2's own mesh
    holds both happily — `from_pydata` with `[(0,1,2),(2,1,0)]` yields two
    polygons with their windings intact — so the fix is to stop handing the
    importer a pair it will fold. Each polygon after the first with a given
    vertex set gets **private copies of its own three corners**: same positions,
    new indices, so no two faces share a set and the importer keeps every one.
    Re-measured: **1,771 of 1,771**.

    Nothing is invented by this — a copy is the position it copies — and the
    reader needs no change, because vertex identity travels **through the
    faces**: Blender face *i* corner *k* is record polygon `permutation[i]`
    index *k*, whichever vertex slot holds it. A user who moves one copy and not
    the other is caught by the existing split-vertex conflict check, which is
    the correct outcome rather than a silent average.
    """
    tags = sorted({p.tag for p in sector.polys})
    slot = {t: i for i, t in enumerate(tags)}
    vertices = [(v[0], v[1], v[2]) for v in sector.vertices]
    triangles = []
    seen = set()
    for p in sector.polys:
        key = frozenset((p.a, p.b, p.c))
        if key in seen:
            first = len(vertices)
            for corner in (p.a, p.b, p.c):
                vertices.append(vertices[corner]
                                if corner < len(sector.vertices)
                                else (0.0, 0.0, 0.0))
            triangles.append(mesh_mod.Triangle(first, first + 1, first + 2,
                                               slot[p.tag]))
        else:
            seen.add(key)
            triangles.append(mesh_mod.Triangle(p.a, p.b, p.c, slot[p.tag]))
    return mesh_mod.Mesh(
        name=name or "collision_%d" % sector.unit,
        vertices=vertices,
        triangles=triangles,
        materials=["collision_tag_%d" % t for t in tags])


def to_document(sector):
    """The sector as JSON-safe data, for the bundle manifest.

    Carries **everything a mesh cannot**: the fourth vertex float, the polygon
    flags, and the tree itself. A bundle that dropped the tree would force a
    return path to rebuild one, and a rebuilt tree is not the tree Criterion
    shipped — so the round trip would stop being byte-exact for a reason that
    has nothing to do with the user's edit.

    **Nothing here is rounded, and that is a deliberate exception.** The rest of
    the bundle quantizes positions to four decimals, because
    `model.trackedit._bundle_quantum` measures its tolerance from that and
    because *"a reader that re-rounds fabricates 15,700 edits"*. This document
    is not a position a user edits — it is the fidelity record the edit is
    diffed *against*, and rounding it cost byte-exactness on 78 of 78 sectors
    the first time it was written. Python's float repr round-trips a double
    exactly, and these values came from float32, so the text is lossless.
    """
    tree = sector.tree
    return {
        "unit": sector.unit,
        "vertices": [[float(c) for c in v] for v in sector.vertices],
        "polygons": [[p.a, p.b, p.c, p.tag, p.flags] for p in sector.polys],
        "tree": {
            "revision": tree.revision if tree else None,
            "branches": [[b[0], int(b[1]), int(b[2]), b[3], b[4],
                          float(b[5]), float(b[6])]
                         for b in (tree.branches if tree else ())],
            "leaves": [[f, c] for f, c in (tree.leaves if tree else ())],
            # Scratch, carried so a return path can reproduce the unit exactly.
            "pad": tree.pad if tree else 0,
            "stale_leaf_ptr": tree.stale_leaf_ptr if tree else 0,
        },
    }


def from_document(doc):
    """Rebuild a `CollisionSector` from `to_document`'s output."""
    tree_doc = doc.get("tree") or {}
    tree = CollisionTree(
        tree_doc.get("revision") or REV_INLINE,
        [(b[0], bool(b[1]), bool(b[2]), b[3], b[4], b[5], b[6])
         for b in tree_doc.get("branches") or ()],
        [(l[0], l[1]) for l in tree_doc.get("leaves") or ()],
        tree_doc.get("pad", 0) or 0,
        tree_doc.get("stale_leaf_ptr", 0) or 0)
    return CollisionSector(
        doc.get("unit", 0),
        [tuple(v) for v in doc.get("vertices") or ()],
        [CollisionPoly(p[0], p[1], p[2], p[3], p[4])
         for p in doc.get("polygons") or ()],
        tree)


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def vertex_bytes(sector, endian="<"):
    out = bytearray()
    for v in sector.vertices:
        out += struct.pack(endian + "4f", *(list(v) + [0.0, 0.0, 0.0, 0.0])[:4])
    return bytes(out)


def poly_bytes(sector, endian="<"):
    out = bytearray()
    for p in sector.polys:
        out += struct.pack(endian + "4I", p.a, p.b, p.c,
                           ((p.flags & 0xFFFF) << 16) | (p.tag & 0xFFFF))
    return bytes(out)


def tree_bytes(sector, tree_ptr, endian="<"):
    """Re-emit the tree block exactly as the unit stored it.

    `tree_ptr` is needed because both revisions store `branchNodes` as a
    **unit-relative** pointer, and revision A stores `leafNodes` as another --
    so the block cannot be written without knowing where it will live. That is
    the same property `FixUpStreamUnit` relies on and the reason a tree cannot
    simply be appended somewhere else in the unit.
    """
    tree = sector.tree
    if tree is None:
        raise CollisionError("this sector has no tree to write")
    inline = tree.revision == REV_INLINE
    nbranch = len(tree.branches)
    count = nbranch if inline else len(tree.leaves)
    branch_ptr = tree_ptr + TREE_HEADER
    leaf_ptr = (tree.stale_leaf_ptr if inline
                else branch_ptr + nbranch * BRANCH_SIZE)
    out = bytearray(struct.pack(endian + "4I", count, branch_ptr, leaf_ptr,
                                tree.pad))
    for axis, l_leaf, r_leaf, l_idx, r_idx, lv, rv in tree.branches:
        if inline:
            lt = tree.leaves[l_idx][1] if l_leaf else INLINE_BRANCH
            rt = tree.leaves[r_idx][1] if r_leaf else INLINE_BRANCH
            ln = tree.leaves[l_idx][0] if l_leaf else l_idx
            rn = tree.leaves[r_idx][0] if r_leaf else r_idx
        else:
            lt = RW_LEAF if l_leaf else RW_BRANCH
            rt = RW_LEAF if r_leaf else RW_BRANCH
            ln, rn = l_idx, r_idx
        out += struct.pack(endian + "HBBHH", axis, lt, rt, ln, rn)
        out += struct.pack(endian + "2f", lv, rv)
    if not inline:
        for first, num in tree.leaves:
            out += struct.pack(endian + "2H", num, first)
    return bytes(out)
