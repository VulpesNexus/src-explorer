"""Fixed-size, in-place edits to GameCube GX indexed attribute arrays, shared by every title.

A GX vertex is a tuple of independent indices into separate attribute arrays,
so editing a drawn vertex in place means rewriting whole array *slots*: three
s16 for a position, two for a texture coordinate. Burnout 1 (`rwgcinstance`,
s16 positions/4096, UVs/1024) and Burnout 2 (`gcmesh`, the same two scales)
share this encoder; what differs between them is only how a title finds its
arrays and which objects it lets move, and that stays in each title's plan
(`codecs.pcfwrite.GcPlan`, `codecs.rcxgcwrite.Plan`).

The rules are the format's, not a title's:

* a value is quantized with `round(value * scale)` and must fit s16; nothing
  clamps, an out-of-range value refuses;
* a value that quantizes to the slot's current integer is not an edit, so
  float32 transport noise never changes a byte;
* a slot has one value: two requests that claim one slot must agree;
* the emitted bytes may differ from the source only inside claimed slots.

Array sizes, index lists and GX commands are never touched. Callers must read
the result back through their own decoder and compare every mesh, edited or
not, because a shared slot moves every mesh that indexes it.

Stdlib-only.
"""
import struct

S16 = (-32768, 32767)
POSITION = ('>3h', 4096.)
UV = ('>2h', 1024.)


class GxSlotError(ValueError):
    """A request the GX arrays cannot hold exactly."""


def quantize(values, scale, what, error=GxSlotError):
    q = tuple(int(round(float(v) * scale)) for v in values)
    if any(not S16[0] <= c <= S16[1] for c in q):
        raise error('%s leaves the GameCube s16/%d range.' % (what, int(scale)))
    return q


def uvs_from_corners(mesh, uvs, error=GxSlotError):
    """Per-vertex UVs from Blender's face-corner UVs, joined through the faces
    exactly as `worldedit.vertices_from_corners` joins positions. A GX UV
    array has one slot per index, so corners of one vertex must agree."""
    from . import worldedit
    triangles = worldedit.emitted_triangles(mesh)
    if len(uvs) != 3 * len(triangles):
        raise error('this mesh has %d triangle(s) and %d UV corner(s) were supplied; '
                    'topology is fixed.' % (len(triangles), len(uvs)))
    if not mesh.uvs:
        raise error('This GameCube mesh has no UV array; texture coordinates cannot be added.')
    out = [tuple(float(c) for c in uv[:2]) for uv in mesh.uvs[0]]
    claimed = {}
    for i, triangle in enumerate(triangles):
        for k, index in enumerate((triangle.a, triangle.b, triangle.c)):
            uv = tuple(float(c) for c in uvs[3 * i + k][:2])
            first = claimed.get(index)
            if first is None:
                claimed[index] = uv
            elif worldedit._apart(first, uv):
                raise error('UV vertex %d is claimed by several faces with different '
                            'coordinates; the GX UV array has one slot for it.' % index)
    for index, uv in claimed.items():
        if worldedit._apart(out[index], uv):
            out[index] = uv
    return out


class SlotWriter(object):
    """Claims whole array slots of one source blob and emits them."""

    def __init__(self, blob, error=GxSlotError):
        self.blob = blob
        self.error = error
        self.claims = {}

    def raw(self, slot, fmt):
        if slot < 0 or slot + struct.calcsize(fmt) > len(self.blob):
            raise self.error('GX array slot 0x%X is outside the file.' % slot)
        return struct.unpack_from(fmt, self.blob, slot)

    def claim(self, slot, value, fmt):
        prior = self.claims.get(slot)
        if prior is not None and prior != (tuple(value), fmt):
            raise self.error('Two meshes share GameCube native slot 0x%X and received different '
                             'values; move every copy together, or move none.' % slot)
        self.claims[slot] = (tuple(value), fmt)

    def set(self, slot, values, kind, what):
        """Quantize `values` for `kind` (POSITION or UV) and claim the slot.

        Returns `(written integers, changed)`; an unchanged slot is still
        claimed, so a second request that moves it conflicts.
        """
        fmt, scale = kind
        raw = self.raw(slot, fmt)
        q = tuple(int(round(float(v) * scale)) for v in values)
        if q != raw:
            q = quantize(values, scale, what, self.error)
        self.claim(slot, q, fmt)
        return q, q != raw

    def emit(self):
        """`(bytes, changed byte count)`; refuses a byte outside a claimed slot."""
        out = bytearray(self.blob)
        spans = []
        for slot, (value, fmt) in sorted(self.claims.items()):
            struct.pack_into(fmt, out, slot, *value)
            spans.append((slot, slot + struct.calcsize(fmt)))
        out = bytes(out)
        if out == self.blob:
            return out, 0
        changed = [i for i, (a, b) in enumerate(zip(out, self.blob)) if a != b]
        # Spans are sorted and disjoint, so one pass checks every changed byte.
        j = 0
        for i in changed:
            while j < len(spans) and spans[j][1] <= i:
                j += 1
            if j == len(spans) or not spans[j][0] <= i < spans[j][1]:
                raise self.error('A GameCube write reached bytes outside its claimed array slots.')
        return out, len(changed)
