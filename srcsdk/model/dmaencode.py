r"""
srcsdk.model.dmaencode — write vertex data back into a recorded PS2 DMA chain.

**The narrowest encoder that is completely owned, and it is deliberately not the
general one.** `AUTHORING_MATRIX.md` has carried "PS2 DMA-chain encoder" as the
project's last wall for months, and reading it as one job is what made it a
wall. It is two:

    Tier 0   the chain's STRUCTURE is kept and its PAYLOAD is rewritten.
             Every vertex in a world may move, change color, change normal or
             change texture coordinate. Topology is fixed.

    Tier 1   the chain is REBUILT from a triangle list: stripification, batch
             splitting, seam overlap, ADC bits.

Tier 0 needs nothing nobody has. Tier 1 needs Criterion's stripification
heuristic, which `model.dmastage` classifies as `ORDERING` and which nobody has
recovered. **This module is Tier 0 only**, and it says so here rather than
letting a caller discover the boundary by getting a wrong picture.

Why Tier 0 is worth having on its own
-------------------------------------
It is the difference between reading a track and *authoring* one. With it a
user can reshape a road, move a building, relight a whole world and re-bake
every vertex color — and the file that comes out differs from the disc's only
where they edited.

What makes it safe
------------------
**Nothing moves.** Every replacement payload is the same size as the one it
replaces, so no offset, no pointer, no `munDataSize` and no unit boundary
changes. The `.psw` is a memory image full of unit-relative pointers
(`FixUpStreamUnit` relocates them at load); a re-layout would have to rewrite
all of them, and a same-size edit has to rewrite none.

That is not a convenience. It is what lets this module claim correctness from a
round trip rather than from a boot: an unedited plan reproduces the input file
**byte for byte**, so any difference in the output is exactly the edit.

The evidence it rests on
------------------------
`bin.ps2dma.rebuild` re-emits a walked chain byte-for-byte on **85,907 of
85,907 blocks** across every retail PS2 world and car — after `flg` was added,
which was the one bit the walk had been dropping. Payload substitution goes
through that same function, so the structure this module writes is the
structure the disc holds, unchanged and untested-by-me because it is not
retyped.

What a caller still owns
------------------------
Caches. Moving a vertex invalidates the unit's bounding box, its track hull and
every per-mesh bounding volume, and `model.dmastage` classifies all three as
`CACHE` — *"regenerate, never carry"*. `refresh_bounds()` does the unit box;
the rest is named in `stale_caches()` rather than silently left wrong.

Stdlib-only apart from the SDK.
"""
import collections
import struct

from ..bin import ps2dma
from . import ps2mesh

#: The VU1 address a world or car pipeline unpacks positions to. A hardware
#: fact about every Burnout 2 pipeline measured, not a heuristic — see
#: `model.ps2mesh.batches`.
POSITION_ADDRESS = 0

#: The companion arrays this module writes, in `ps2mesh.Batch`'s own field
#: names. **Not a second vocabulary**: `model.ps2mesh` decides which UNPACK is
#: which, from the batch's own declared shape, and this module asks it. An
#: address table restated here is the defect `LAYOUTS` was written to end --
#: retail relocated the world normal array from VU1 address 3 to 216 and a
#: decoder keyed on the old constant lost every one of them.
ATTRIBUTES = ("uv", "colour", "normal")


class EncodeError(ValueError):
    """An edit cannot be written, and the message says which and why."""


class Replacement(object):
    """New values for one UNPACK. The unit of every edit here."""

    __slots__ = ("unpack", "values", "kind")

    def __init__(self, unpack, values, kind="position"):
        self.unpack = unpack
        self.values = values
        self.kind = kind


def positions(blob, block):
    """`[[(x, y, z), ...], ...]` — one list per position UNPACK, in order.

    Per *UNPACK*, not per mesh, and that is the whole interface decision. A
    `model.mesh.Mesh` has already merged batches and dropped the two-vertex
    seam overlap, so "mesh vertex 400" does not name a place in the file. A
    batch and a slot do, exactly.
    """
    out = []
    for unpack in block.unpacks:
        if unpack.addr != POSITION_ADDRESS:
            continue
        # `bin.ps2dma`'s readers return a **flat** list of components, so the
        # grouping is done here rather than assumed there.
        if unpack.components == 3 and unpack.width == 32:
            flat = ps2dma.read_v3_32(blob, unpack)
            out.append([tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)])
        elif unpack.components == 4 and unpack.width == 32:
            flat = ps2dma.read_v4_32(blob, unpack)
            out.append([tuple(flat[i:i + 3]) for i in range(0, len(flat), 4)])
        else:
            out.append(None)        # a position array in a form we do not read
    return out


def position_unpacks(block):
    """The position UNPACKs of a block, in stream order."""
    return [u for u in block.unpacks if u.addr == POSITION_ADDRESS]


def _pack_v3_32(values, unpack):
    if len(values) != unpack.num:
        raise EncodeError(
            "this UNPACK holds %d vertices and %d were supplied; Tier 0 does "
            "not change topology" % (unpack.num, len(values)))
    out = bytearray()
    for v in values:
        out += struct.pack("<3f", float(v[0]), float(v[1]), float(v[2]))
    if len(out) != unpack.payload_size:
        raise EncodeError("packed %d bytes for a %d-byte payload"
                          % (len(out), unpack.payload_size))
    return bytes(out)


def _pack_v4_32(values, unpack, blob):
    """Repack a V4-32 position array, **preserving each vertex's w**.

    The w of a `XYZ2` write carries the GS ADC bit at 0x8000
    (`model.dmastage.adc-bit-position`), so it is kick-suppression state and
    not a coordinate. Recomputing it would need the strip decomposition, which
    is the Tier 1 problem; carrying it is exact and free.
    """
    if len(values) != unpack.num:
        raise EncodeError(
            "this UNPACK holds %d vertices and %d were supplied; Tier 0 does "
            "not change topology" % (unpack.num, len(values)))
    flat = ps2dma.read_v4_32(blob, unpack)
    out = bytearray()
    for i, v in enumerate(values):
        out += struct.pack("<3f", float(v[0]), float(v[1]), float(v[2]))
        out += struct.pack("<f", flat[4 * i + 3])
    if len(out) != unpack.payload_size:
        raise EncodeError("packed %d bytes for a %d-byte payload"
                          % (len(out), unpack.payload_size))
    return bytes(out)


# ---------------------------------------------------------------------------
# The companion arrays — UV, prelit color, normal
# ---------------------------------------------------------------------------
# **Every packer below is the inverse of a decoder in `model.ps2mesh`, and each
# one is written beside the fact that makes it lossy or lossless.** The rule the
# whole group follows: *a writer may not author a bit the decoder cannot see.*
# Three bits in this format are in that state — the ADC flag in blue, the
# normal array's fourth de-interleaved run, and a V3-8 color's absent alpha --
# and all three are carried from the source bytes rather than derived from the
# value the caller supplied. That is not conservatism; deriving them would mean
# inventing kick suppression, vertex alpha and an alpha channel the array has no
# room for.


def _payload(blob, unpack):
    """The UNPACK's immediate data, **at its declared size, padding included**.

    `ps2dma.payload_size` rounds to a 32-bit word because that is the unit the
    VIF reads immediate data in, so a V3-8 array of 14 elements occupies 42
    bytes of color and **44 bytes of packet**. Every packer here starts from
    this buffer and writes into it, which carries the pad rather than
    regenerating it — a replacement that is short by two bytes desynchronizes
    the chain, and `ps2dma.rebuild` refuses it. Found by the corpus sweep on
    the first run.
    """
    data = blob[unpack.payload_offset:
                unpack.payload_offset + unpack.payload_size]
    if len(data) != unpack.payload_size:
        raise EncodeError("this UNPACK's %d-byte payload runs past the end of "
                          "the file" % unpack.payload_size)
    return bytearray(data)


def _round_half_away(value):
    """Round to nearest, ties away from zero — **not** Python's `round`.

    `round()` is banker's rounding, so `round(0.5)` is 0 and `round(1.5)` is 2.
    A quantizer that sends half the ties one way and half the other is not the
    inverse of anything, and the asymmetry is invisible until a corpus sweep
    fails on a handful of values.
    """
    return int(value + 0.5) if value >= 0 else -int(-value + 0.5)


def attribute_unpacks(block, kind):
    """`[unpack or None]` — one per position batch, for `kind`.

    Aligned with `ps2mesh.batches`, which is the decode this inverts, so a
    batch whose companion array `ps2mesh` declined to claim yields `None` here
    and is refused rather than written at a guessed address.
    """
    if kind not in ATTRIBUTES:
        raise EncodeError("%r is not an attribute this encoder writes; it "
                          "writes %s" % (kind, ", ".join(ATTRIBUTES)))
    return [getattr(batch, kind) for batch in ps2mesh.batches(block)]


def _pack_uv(values, unpack, blob, endian="<"):
    """Texture coordinates. V2-32 is float; V2-16 is 12.4 fixed point.

    The inverse of `ps2mesh._uvs`, including its scale: the fixed form is
    `value * 4096` **rounded** (`_round_half_away`, for the reason stated
    there) into a signed short, so it round-trips exactly for every coordinate
    the format can hold and is **refused** for one it cannot, rather than
    wrapping silently into a neighboring texture page.
    """
    if len(values) != unpack.num:
        raise EncodeError(
            "this UNPACK holds %d texture coordinates and %d were supplied; "
            "Tier 0 does not change topology" % (unpack.num, len(values)))
    if unpack.components != 2:
        raise EncodeError("a V%d-%d texture-coordinate array is not one this "
                          "encoder writes"
                          % (unpack.components, unpack.width))
    if unpack.width not in (16, 32):
        raise EncodeError("a V2-%d texture-coordinate array is not one this "
                          "encoder writes" % unpack.width)
    out = _payload(blob, unpack)
    step = 2 * unpack.width // 8
    for i, uv in enumerate(values):
        if unpack.width == 32:
            row = struct.pack(endian + "2f", float(uv[0]), float(uv[1]))
        else:
            fixed = []
            for c in (0, 1):
                value = _round_half_away(float(uv[c])
                                         * ps2mesh.UV_FIXED_SCALE)
                if not -32768 <= value <= 32767:
                    raise EncodeError(
                        "texture coordinate %r does not fit this array's 12.4 "
                        "fixed-point range (%.4f .. %.4f)"
                        % (tuple(float(x) for x in uv[:2]),
                           -32768 / ps2mesh.UV_FIXED_SCALE,
                           32767 / ps2mesh.UV_FIXED_SCALE))
                fixed.append(value)
            row = struct.pack(endian + "2h", fixed[0], fixed[1])
        out[i * step:i * step + step] = row
    return bytes(out)


def _pack_colour(values, unpack, blob, *, carries_adc):
    """Prelit RGBA, **carrying blue's low bit where it is a flag, and any
    absent channel**.

    Two bits of this array can be invisible to the decoder:

    * **bit 0 of blue, when this array carries ADC** (`carries_adc`). On
      Generation 1 it is the GS kick-suppression flag -- `_PW2InstanceCode`
      masks it off (`and $t1,$t1,-2`) before or-ing the flag in, so world
      lighting there is one blue level coarse. Deriving it would need the strip
      decomposition, which is the Tier 1 problem, so it is carried, and that is
      the only reading that cannot destroy kick suppression.

      **Where the array carries no flag, the bit is lighting and is authored**
      (2026-12-11). Until the uncommitted `ps2mesh` change of 2026-12-08 (its
      guard is `tests/test_native_colour_adc.py`), `ps2mesh._colours` masked it
      off on every array, so carrying it was merely one blue level coarse and
      no decode could tell. Since then the decoder keeps it wherever the batch's flag
      lives elsewhere or nowhere (`ps2mesh.build_mesh`: a Generation 0 world,
      a V4-32 position, an `xyz2adc` companion), and a carry there wrote a
      value the next decode reads back one level off: blue 250 became 251 on
      the Burnout 1 retail world `test_worldattributes` edits.
      `colour_carries_adc` states the per-batch rule; the caller asks it.
      `carries_adc` is a required keyword (2026-12-12): a default of True
      was the old every-array carry, and a caller that forgot to ask would
      have silently re-created the defect.
    * **alpha on a V3-8 array.** Two of the five `_PW2InstanceCode*` nodes emit
      a three-byte color — the Aug 5 DWARF names their destination `pRGB` --
      and the VIF leaves w alone. `ps2mesh._colours` pads the decode to
      RenderWare's full 0x80; there is no slot to write it back to, so the
      supplied alpha is dropped and the array keeps its shape.
    """
    if len(values) != unpack.num:
        raise EncodeError(
            "this UNPACK holds %d colours and %d were supplied; Tier 0 does "
            "not change topology" % (unpack.num, len(values)))
    n = unpack.components
    if unpack.width != 8 or n not in (3, 4):
        raise EncodeError("a V%d-%d colour array is not one this encoder "
                          "writes" % (n, unpack.width))
    out = _payload(blob, unpack)
    for i, colour in enumerate(values):
        for c in range(n):
            if c >= len(colour):
                continue
            # Rounded, not truncated: a color that has been through a float
            # carrier arrives as 127.99999994 and `int()` would make it 127.
            # Same argument as the normal quantizer, one array along.
            byte = _round_half_away(float(colour[c]))
            if not 0 <= byte <= 255:
                raise EncodeError(
                    "colour component %d of vertex %d is %r; a prelit byte is "
                    "0..255 (128 is RenderWare's unity)" % (c, i, colour[c]))
            if c == 2 and carries_adc:
                byte = (byte & ~1) | (out[i * n + 2] & 1)
            out[i * n + c] = byte
    return bytes(out)


def colour_carries_adc(world, batch):
    """Whether `batch`'s color array holds the ADC flag in blue's low bit.

    **The decoder's rule, asked of the same batch**, because the writer must
    carry exactly the bit the decode masks and author every bit it reports.
    The rule itself is `ps2mesh.colour_array_carries_adc`, the function
    `ps2mesh.build_mesh` decodes with (one statement since 2026-12-12; it was
    restated here before). This only supplies the world's half of it,
    `StreamedWorld.colour_carries_adc`, asked the way `worldedit.colour_adc`
    asks it.
    """
    return ps2mesh.colour_array_carries_adc(
        batch, bool(getattr(world, "colour_carries_adc", False)))


def _pack_normals(values, unpack, blob, count):
    """De-interleaved signed-byte normals, **carrying the fourth run**.

    `ps2mesh._normals`'s inverse, and it derives the group stride the same way
    -- from the array's own declared size, never from the address it arrived
    at. Two packings ship: `ceil(n/4) * 3` elements where the group is four
    vertices' X, Y then Z, and `ceil(n/4) * 4` where a fourth run follows
    holding the vertex alpha the world pipeline clamps to 0x7f. Measured on
    `APTL`: 557 batches of the first and 55 of the second.

    The fourth run is **not** authored. It is not a normal, `ps2mesh` does not
    decode it, and a writer that filled it from a normalized vector would be
    writing lighting state it never read.

    Scale is the engine's own 127.0, clamped to the same +-127 bound
    `_RaceCarInstanceCode` materializes — **and the rounding is deliberately
    not the engine's.** `_PW2InstanceCodeNormals` writes `(char)(int)(x *
    127.0)`, which truncates toward zero; this rounds to nearest. The reason is
    that the two quantizers have different jobs. The engine starts from an
    authored float and quantizes once. A writer here starts from a value the
    decoder produced as `byte / 127.0`, and truncation does not return it:
    `3 / 127.0 * 127.0` is `2.9999999999999996`, so `int()` gives **2** and the
    identity round trip fails on most of the array. Rounding returns every byte
    exactly and differs from the engine's own quantizer by at most one quantum
    (1/127) on a genuinely new normal. *An inverse must return what its forward
    produced;* matching the engine's truncation would be matching an arithmetic
    detail at the cost of the property the acceptance test is built on.
    """
    if len(values) != count:
        raise EncodeError(
            "this batch holds %d vertices and %d normals were supplied; Tier 0 "
            "does not change topology" % (count, len(values)))
    if unpack.width != 8:
        raise EncodeError("a V%d-%d normal array is not one this encoder "
                          "writes" % (unpack.components, unpack.width))
    element = unpack.components * unpack.width // 8
    groups = max((count + ps2mesh.NORMAL_GROUP - 1) // ps2mesh.NORMAL_GROUP, 1)
    total = unpack.num * element
    if total % groups:
        raise EncodeError(
            "this normal array is %d bytes for %d group(s) of four vertices, "
            "which is not a whole number of groups" % (total, groups))
    stride = total // groups
    if stride not in (3 * element, 4 * element):
        raise EncodeError(
            "this normal array packs %d bytes per four-vertex group and the "
            "two shipped packings are %d and %d"
            % (stride, 3 * element, 4 * element))
    out = _payload(blob, unpack)
    for i, normal in enumerate(values):
        group, k = divmod(i, ps2mesh.NORMAL_GROUP)
        base = group * stride
        for c in range(3):
            scaled = _round_half_away(float(normal[c]) * ps2mesh.NORMAL_SCALE)
            scaled = max(-127, min(127, scaled))
            out[base + c * element + k] = scaled & 0xFF
    return bytes(out)


class Plan(object):
    """A set of payload replacements against one parsed world.

    Deliberately shaped like `model.textureedit.Plan`: collect edits, then
    `apply` once. A plan that names no edits reproduces its input exactly,
    which is the property every test here leans on.
    """

    def __init__(self, world, blob):
        self.world = world
        self.blob = blob
        #: `{block: {unpack_offset: bytes}}`
        self._payloads = collections.defaultdict(dict)
        self.touched = set()

    # -- collecting ------------------------------------------------------
    def set_positions(self, unit, mesh, batch_index, values):
        """Replace one position UNPACK's vertices. `values` is `[(x, y, z)]`."""
        block = getattr(mesh, "block", None)
        if block is None:
            raise EncodeError("unit %d mesh %d has no decoded DMA block"
                              % (unit.index, mesh.index))
        ups = position_unpacks(block)
        if not (0 <= batch_index < len(ups)):
            raise EncodeError(
                "unit %d mesh %d has %d position batches, not %d"
                % (unit.index, mesh.index, len(ups), batch_index + 1))
        unpack = ups[batch_index]
        if unpack.components == 3 and unpack.width == 32:
            data = _pack_v3_32(values, unpack)
        elif unpack.components == 4 and unpack.width == 32:
            data = _pack_v4_32(values, unpack, self.blob)
        else:
            raise EncodeError(
                "position UNPACK is V%d-%d, which this encoder does not write"
                % (unpack.components, unpack.width))
        self._payloads[id(block)][unpack.offset] = data
        self.touched.add((unit.index, mesh.index))
        return self

    def set_attribute(self, unit, mesh, batch_index, kind, values):
        """Replace one batch's UV, prelit-colour or normal array.

        **The same Tier 0 substitution a position edit is**, in the same chain,
        against the same batch index — these arrays sit in the packet the
        positions do and are the same size problem. What differs is only which
        packer runs and which bits are carried rather than authored.

        `values` is one entry per vertex of *this batch*, in batch order:
        `(u, v)` for `uv`, `(r, g, b[, a])` bytes for `colour`, `(x, y, z)`
        unit-ish floats for `normal`.

        A batch whose array of this kind `ps2mesh` did not claim is a
        **refusal**, never a write at a guessed address: the address decides
        what a byte array is, and an unmodelled one has been read as prelit
        color before.
        """
        block = getattr(mesh, "block", None)
        if block is None:
            raise EncodeError("unit %d mesh %d has no decoded DMA block"
                              % (unit.index, mesh.index))
        ups = attribute_unpacks(block, kind)
        if not (0 <= batch_index < len(ups)):
            raise EncodeError(
                "unit %d mesh %d has %d batches, not %d"
                % (unit.index, mesh.index, len(ups), batch_index + 1))
        unpack = ups[batch_index]
        if unpack is None:
            raise EncodeError(
                "unit %d mesh %d batch %d carries no %s array, so there is "
                "nowhere to write one. Tier 0 substitutes a payload; adding an "
                "array the pipeline does not upload would change the packet."
                % (unit.index, mesh.index, batch_index, kind))
        if kind == "uv":
            data = _pack_uv(values, unpack, self.blob, self.world.endian)
        elif kind == "colour":
            batch = ps2mesh.batches(block)[batch_index]
            data = _pack_colour(values, unpack, self.blob,
                                carries_adc=colour_carries_adc(self.world,
                                                               batch))
        else:
            count = ps2mesh.batches(block)[batch_index].position.num
            data = _pack_normals(values, unpack, self.blob, count)
        self._payloads[id(block)][unpack.offset] = data
        self.touched.add((unit.index, mesh.index))
        return self

    def transform_world(self, fn):
        """Apply `fn(x, y, z) -> (x, y, z)` to every position in every mesh.

        The blunt instrument, and the one that makes a whole-world edit
        testable in one line: an identity `fn` must reproduce the file.
        """
        for unit in self.world.units:
            for mesh in unit.meshes:
                block = getattr(mesh, "block", None)
                if block is None:
                    continue
                for i, batch in enumerate(positions(self.blob, block)):
                    if batch is None:
                        continue
                    self.set_positions(unit, mesh, i,
                                       [fn(*v[:3]) for v in batch])
        return self

    # -- applying --------------------------------------------------------
    def apply(self):
        """Return `(new_blob, report)`. The input blob is never mutated."""
        out = bytearray(self.blob)
        report = {"blocks": 0, "unpacks": 0, "meshes": len(self.touched),
                  "problems": []}
        for unit in self.world.units:
            for mesh in unit.meshes:
                block = getattr(mesh, "block", None)
                if block is None:
                    continue
                payloads = self._payloads.get(id(block))
                if not payloads:
                    continue
                built, problems = ps2dma.rebuild(self.blob, block, payloads)
                report["problems"].extend(problems)
                if len(built) != block.consumed:
                    raise EncodeError(
                        "rebuilt block is %d bytes and the original consumed "
                        "%d -- a Tier 0 edit may not change any size"
                        % (len(built), block.consumed))
                out[block.offset:block.offset + len(built)] = built
                report["blocks"] += 1
                report["unpacks"] += len(payloads)
        return bytes(out), report


# ---------------------------------------------------------------------------
# Caches the edit invalidates
# ---------------------------------------------------------------------------
def stale_caches(touched_units):
    """What a position edit makes wrong, named rather than silently left.

    `model.dmastage` classifies each of these as `CACHE` — recomputable from
    the positions and **regenerate, never carry**. They are listed instead of
    fixed because two of them need a decision this module has no business
    making: a track hull is a *design* object (`CStreamedWorld::TestPosition`
    gates the car on it) and a PVS table is expensive and lossy to rebuild.
    """
    return [
        # **Three of these are answered for an authoring edit, and the answer
        # is stated here rather than in the caller** — a list nobody consumes
        # is how the mesh prism came to be left describing where the road used
        # to be. `model.worldedit` is the consumer.
        ("unit-bbox", "each edited unit's bounding box no longer contains its "
                      "geometry",
         "for an authoring edit this is REFUSED, not repaired: mBBox is the "
         "hull TestPosition selects units by, and widening it changes which "
         "unit owns a position (worldedit.check_hull)"),
        ("bounding-volume", "each mesh's cull sphere or prism is stale",
         "repaired for an authoring edit -- base and height derived, the "
         "plan-view corners widened (repair_prism)"),
        ("track-hull", "the unit's convex hull may no longer contain the road",
         "CStreamedWorld::TestPosition gates the car on it; same refusal as "
         "unit-bbox, which is the same four corners"),
        ("pvs", "precomputed visibility may be wrong for moved geometry",
         "causes pop-in, not a crash -- degraded, not fatal. Tier 0 cannot "
         "invalidate it structurally: PSWStreamPVS addresses meshes by index "
         "and the mesh set is preserved"),
        ("collision", "the collision surface is a separate array and does not "
                      "follow the render mesh",
         "model.collision writes it; they must be edited together"),
    ]


def attribute_caches():
    """What a UV, color or normal edit makes stale. **Nothing, and measured.**

    *The rule this project established for a moved vertex is "repair a cache,
    refuse a value the engine decides with". Neither applies here, and saying
    so explicitly is the deliverable* — an empty list with no reasoning beside
    it is indistinguishable from a list nobody wrote.

    Every derived volume `stale_caches()` names is derived from the **vertex
    positions**, and none of these three arrays is a position:

    * the mesh's bounding prism — `psw.prism` is four corners at the mesh's own
      `min(y)` with `max(y) - min(y)` in corner 0's `w`, all from positions;
    * the unit's `mBBox` hull, and the track hull that is the same four corners
      -- `CStreamedWorld::TestPosition` tests a *position* against it;
    * `PSWStreamPVS`, which addresses meshes by index and is untouched by any
      Tier 0 edit at all, attribute or position (§8);
    * collision, which is a separate array and does not follow the render mesh
      in either direction.

    So the honest answer is that an attribute edit is *narrower* than a vertex
    edit rather than merely as narrow, and the test that pins it measures
    bytes: a one-UV edit changes bytes **inside its own DMA block and nowhere
    else**, where a one-vertex edit also moves six bytes of prism.

    The one thing an attribute edit can change that a caller must know about is
    **not a cache**: blue's low bit is kick suppression on Generation 1, which
    is why `_pack_colour` carries it rather than deriving it. A writer that
    authored that bit would change the triangle list, which is Tier 1.
    """
    return []


def refresh_prisms(blob, world, unit):
    """Rewrite every mesh's bounding prism in `unit` from its own vertices.

    **For a recompile, not for an edit** — `repair_prism` is the authoring
    one. This derives an *axis-aligned* quad, which reproduces the shipped
    corners on 5 of 1,261 measured meshes: the x/z corners are a conservative
    plan-view hull and Criterion's are often rotated. That is right for the
    experiment this was written for, a whole-world transform where every prism
    is being re-derived anyway, and it would replace an authored quad with a
    box for a one-vertex edit.

    **The validator found this missing and that is the point of having one.**
    A Tier 0 edit that moved the whole world in y produced a file with a clean
    DMA chain, a correct unit box and 2,244 of 2,244 meshes *below their own
    prism's base plane* — `PRISM_BASE` and `PRISM_HEIGHT`, both ERROR. The
    geometry was right and the cache describing it was a copy of the geometry
    that used to be there.

    The contract is `codecs.psw`'s `psw.prism` claim, which is measured rather
    than assumed: four base corners at the mesh's **minimum y**, with
    `max(y) - min(y)` in corner 0's `w`, exactly, on all 42,663 PS2 meshes. So
    this writes exactly that and nothing clever.

    Only meshes whose record actually carries a prism are touched; a build
    using the 16- or 32-byte record has no prism to refresh.
    """
    from ..codecs import psw as psw_mod
    if world.record.bound != psw_mod.BOUND_PRISM:
        return blob
    out = bytearray(blob)
    for mesh in unit.meshes:
        block = getattr(mesh, "block", None)
        if block is None or not mesh.prism:
            continue
        xs, ys, zs = [], [], []
        for batch in positions(blob, block):
            for v in batch or ():
                xs.append(v[0])
                ys.append(v[1])
                zs.append(v[2])
        if not xs:
            continue
        base, height = min(ys), max(ys) - min(ys)
        corners = [(min(xs), min(zs)), (max(xs), min(zs)),
                   (max(xs), max(zs)), (min(xs), max(zs))]
        for i, (x, z) in enumerate(corners):
            at = mesh.record_offset + psw_mod.OFF_MESH_PRISM + 16 * i
            # Corner 0 carries the height; the others keep whatever `w` they
            # had, because nothing has established a meaning for it and
            # inventing one would be a fact this module is not entitled to.
            w = height if i == 0 else mesh.prism[i][3]
            struct.pack_into(world.endian + "4f", out, at, x, base, z, w)
    return bytes(out)


def repair_prism(blob, world, mesh):
    """Make one mesh's bounding prism describe where its vertices are now.

    **Two different repairs, because the field is two different kinds of
    claim**, and the file says which:

    * the base plane and the height are **derived exactly** — `psw.prism` is
      measured `OBS`: every corner sits at the mesh's own minimum y and the
      first corner's `w` is `max(y) - min(y)`, on all 42,663 PS2 meshes and on
      1,261 of 1,261 re-measured for this repair. So they are recomputed;
    * the four corners' x and z are a **conservative** plan-view hull, not an
      axis-aligned box: the same claim calls the containment *"separate and
      weaker"*, and an AABB reproduces the shipped corners on 5 of 1,261. So
      they are **widened** and never regenerated.

    `refresh_prisms` beside this writes an AABB, which was right for the
    experiment it was written for — a whole-world transform, where every mesh
    is being re-derived anyway — and would replace an authored quad with a box
    for a one-vertex edit. **An authoring edit repairs; a recompile derives.**

    Returns the blob unchanged when the prism already contains the geometry,
    when this build's record carries no prism, or when the stored quad is not
    convex — 30 of 1,261 are not, and a bowtie has no interior to widen.
    """
    from ..codecs import psw as psw_mod
    from . import bounds as bounds_mod
    if world.record.bound != psw_mod.BOUND_PRISM or not mesh.prism:
        return blob
    block = getattr(mesh, "block", None)
    if block is None:
        return blob
    points = [v for batch in positions(blob, block) for v in (batch or ())]
    if not points:
        return blob
    base = min(p[1] for p in points)
    height = max(p[1] for p in points) - base
    try:
        prism = bounds_mod.Prism(mesh.prism)
    except ValueError:
        return blob
    widened = prism.widened(points)
    corners = list(widened if widened is not None else mesh.prism)
    out = bytearray(blob)
    changed = False
    for i, corner in enumerate(corners):
        w = height if i == 0 else mesh.prism[i][3]
        at = mesh.record_offset + psw_mod.OFF_MESH_PRISM + 16 * i
        want = struct.pack(world.endian + "4f",
                           corner[0], base, corner[2], w)
        if bytes(out[at:at + 16]) != want:
            out[at:at + 16] = want
            changed = True
    return bytes(out) if changed else blob


def refresh_bounds(blob, world, unit):
    """Rewrite one unit's `mBBox` corners from its meshes' positions.

    Returns the new blob. **The bbox is four corners with one carrying the
    height in `w`** (`codecs.psw.StreamUnit.height`), so this rewrites the
    corner positions and leaves every `w` alone — the prism's height is a
    property of the hull, not of the vertex cloud.
    """
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    seen = False
    for mesh in unit.meshes:
        block = getattr(mesh, "block", None)
        if block is None:
            continue
        for batch in positions(blob, block):
            for v in batch or ():
                for i in range(3):
                    lo[i] = min(lo[i], v[i])
                    hi[i] = max(hi[i], v[i])
                seen = True
    if not seen:
        return blob
    out = bytearray(blob)
    corners = [(lo[0], lo[1], lo[2]), (hi[0], lo[1], lo[2]),
               (hi[0], hi[1], hi[2]), (lo[0], hi[1], hi[2])]
    from ..codecs import psw as psw_mod
    for i, corner in enumerate(corners):
        at = unit.offset + psw_mod.OFF_BBOX + 16 * i
        w, = struct.unpack_from(world.endian + "f", blob, at + 12)
        struct.pack_into(world.endian + "4f", out, at,
                         corner[0], corner[1], corner[2], w)
    return bytes(out)
