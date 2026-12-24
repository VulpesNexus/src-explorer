"""srcsdk.model.gen2b3props — Burnout 3's resident props, inside `STATIC.DAT`.

`model.gen2track.Track.prop_geometry` refuses every static version below
`PROP_MIN_VERSION` (50), because Revenge moved the placements out into
`PROPINST.DAT` and changed the field set above +56. Burnout 3 (static versions
33 to 39) keeps types *and* placements in the resident file, and that layout is
read here. No debug witness declares it (Burnout 3 carries no type records);
every field below is decoded from the bytes and held to laws that could have
failed.

    +0x36  i16   type count
    +0x3C  u32   -> type records (file offset)
    +0x40  u32   placement count
    +0x44  u32   -> u8[type count]: one class byte per type
    +0x48  u32   -> 64-byte placement matrices, one per placement
    +0x4C  u32   -> u32[hull count]: per unit, -> u8[type count] placement counts
    +0x50  u32   -> u32[hull count]: per unit, -> u32[type count]: per type,
                    -> u32[count] words  (class << 16) | matrix index

Burnout Legends (PSP, static version 39, a 208-byte header) keeps the same words
in the same order at +0xA6, +0xAC, +0xB0, +0xB4, +0xB8, +0xBC, and +0xC0, with
the hull count at +0xC4 (added 2026-12-23, *observed*; every law below holds).

**Laws, measured 2026-10-12 over every held Burnout 3 `STATIC.DAT`** (PS2
retail, prototypes and demos; Xbox retail, prototype and demos; 128 distinct
contents that carry props, 420 files; lane azz-track of the external-recompilation sprint):

* every placement appears in the per-unit lists exactly once — 128 of 128;
* the high half of every list word equals the class byte of its type —
  46,809 of 46,809 words (an independent note had read it as "always 1",
  which is true only for class-1 types);
* the type record is 80 bytes on PS2 (83 of 83) and 112 bytes on Xbox (45 of
  45), and 304 bytes on PSP (bounds max >= min
  and the first mesh pointer resolving, on every record of every file); the
  stride is solved per file rather than keyed on a platform;
* matrix element 15 is 0.0 on every placement (128 of 128 contents;
  Revenge's `CB4InstanceData` stores 1.0 there); the fourth float of rows 0..2 is the per-instance tint,
  as in Revenge's `mRightAndRed` / `mUpAndGreen` / `mAtAndBlue`.

What the class byte *means* is not established (values 0..7; 0 occurs on two
types). **The PS2 type record has the layout of a `CB4StaticTrackInstance`**
(added 2026-12-11, *observed*): bounds, three mesh pairs relative to their own
member, three material slots, flags whose bits 0 and 1 say whether the second
and third pairs exist, and three distances. Measured on SLUS-21050: 436 of 436
prop types satisfy the laws `gen2track.StaticInstance.binds` uses, 436 of 436
first meshes land on a DMA `ret` tag, and 436 of 436 flag bits agree with the
presence of the second and third pairs. `type_record` returns it. The Xbox
112-byte record is not read.

Credit: the table layout was first written down by HeartWorthBreaking
(independent Burnout 3 to Revenge PS2 port, notes of 2026-10-11), and by SRC
on Xbox in
`GENERATION2_RESOURCE_LOADER.md`; both re-measured here on held bytes.

Stdlib-only.
"""
import collections
import struct

#: Static versions this reader accepts: Burnout 3's (Revenge starts at 50).
MAX_VERSION = 49
#: The type-record strides the corpus shows: PS2 then Xbox.
TYPE_STRIDES = (80, 112)
PSP_TYPE_STRIDE = 304

#: Header size -> where the words of the docstring's table sit: type count,
#: types, placement count, classes, matrices, counts, lists, hull count.
WORDS = {96: (0x36, 0x3C, 0x40, 0x44, 0x48, 0x4C, 0x50, 0x54),
         208: (0xA6, 0xAC, 0xB0, 0xB4, 0xB8, 0xBC, 0xC0, 0xC4)}
MATRIX_BYTES = 64

Placement = collections.namedtuple(
    "Placement", "index type_index type_class unit position tint matrix")


class B3PropError(Exception):
    """These bytes are not a Burnout 3 resident prop table this reader knows."""

    def __init__(self, message, offset=None):
        Exception.__init__(self, message)
        self.message = message
        self.offset = offset


class B3Props(object):
    __slots__ = ("blob", "endian", "version", "n_types", "types_at",
                 "type_stride", "n_placements", "classes", "matrices_at",
                 "hull_count", "counts_at", "lists_at", "_placements")

    def matrix(self, index):
        at = self.matrices_at + MATRIX_BYTES * index
        if index < 0 or at + MATRIX_BYTES > len(self.blob):
            return None
        return struct.unpack_from(self.endian + "16f", self.blob, at)

    def lists(self):
        """`[(unit, type, word)]` in file order."""
        u32 = lambda o: struct.unpack_from(self.endian + "I", self.blob, o)[0]
        n = len(self.blob)
        out = []
        for unit in range(max(self.hull_count, 0)):
            cp = u32(self.counts_at + 4 * unit)
            lp = u32(self.lists_at + 4 * unit)
            if not cp or not lp or cp + self.n_types > n:
                continue
            for t in range(self.n_types):
                c = self.blob[cp + t]
                if not c:
                    continue
                q = u32(lp + 4 * t)
                for j in range(c):
                    if q + 4 * j + 4 > n:
                        raise B3PropError("unit %d type %d list runs past the "
                                          "file" % (unit, t), q)
                    out.append((unit, t, u32(q + 4 * j)))
        return out

    def placements(self):
        """Every placement with its type, class, unit and transform."""
        if self._placements is not None:
            return self._placements
        out = [None] * self.n_placements
        for unit, t, word in self.lists():
            idx = word & 0xFFFF
            if not 0 <= idx < self.n_placements or out[idx] is not None:
                raise B3PropError("matrix index %d listed twice or out of "
                                  "range" % idx)
            m = self.matrix(idx)
            out[idx] = Placement(idx, t, word >> 16, unit, tuple(m[12:15]),
                                 (m[3], m[7], m[11]), m)
        if any(p is None for p in out):
            raise B3PropError("%d placements are in no unit's list"
                              % sum(1 for p in out if p is None))
        self._placements = out
        return out

    def type_record(self, index):
        """PS2 type record `index` as a `gen2track.StaticInstance`, or None.

        None for the Xbox 112-byte stride, which is unmeasured, and for an
        index outside the table.
        """
        from . import gen2track
        if self.type_stride != 80 or not 0 <= index < self.n_types:
            return None
        return gen2track.StaticInstance(index, self.types_at + 80 * index,
                                        self.blob, be=(self.endian == ">"))

    def type_records(self):
        """Every PS2 type record, in file order. Empty on Xbox."""
        return [r for r in (self.type_record(i)
                            for i in range(max(self.n_types, 0)))
                if r is not None]

    def class_law_holds(self):
        """The high half of every list word is its type's class byte."""
        return all((w >> 16) == self.classes[t] for _u, t, w in self.lists())


def _layout(header):
    return header in WORDS


def solve(static):
    """Parse Burnout 3's resident prop tables out of a `STATIC.DAT` image."""
    if len(static) < 96:
        raise B3PropError("shorter than CB4StaticTrackData", 0)
    for e in ("<", ">"):
        version, = struct.unpack_from(e + "I", static, 0)
        header, = struct.unpack_from(e + "I", static, 24)
        if 1 <= version < 4096 and header < 4096:
            break
    if version > MAX_VERSION:
        raise B3PropError("static version %d keeps its placements in "
                          "PROPINST.DAT (model.props)" % version, 0)
    if not _layout(header):
        raise B3PropError("header is %d bytes; Burnout 3's is 96 and "
                          "Legends' is 208" % header, 24)
    if len(static) < header:
        raise B3PropError("shorter than its own %d-byte header" % header, 0)
    at = WORDS[header]
    u32 = lambda o: struct.unpack_from(e + "I", static, o)[0]
    p = B3Props()
    p.blob, p.endian, p.version = static, e, version
    p.n_types = struct.unpack_from(e + "h", static, at[0])[0]
    p.types_at = u32(at[1])
    p.n_placements = u32(at[2])
    classes_at = u32(at[3])
    p.matrices_at = u32(at[4])
    p.counts_at = u32(at[5])
    p.lists_at = u32(at[6])
    p.hull_count = struct.unpack_from(e + "h", static, at[7])[0]
    p._placements = None
    n = len(static)
    if p.n_types <= 0:
        p.classes = b""
        p.type_stride = None
        return p
    if not (0 < classes_at < n and 0 < p.matrices_at < n and
            p.matrices_at + MATRIX_BYTES * p.n_placements <= n):
        raise B3PropError("a prop table pointer lands outside the file",
                          at[3])
    p.classes = static[classes_at:classes_at + p.n_types]
    p.type_stride = None
    for stride in TYPE_STRIDES if header == 96 else (PSP_TYPE_STRIDE,):
        ok = 0
        for k in range(p.n_types):
            o = p.types_at + stride * k
            if o + stride > n:
                break
            mx = struct.unpack_from(e + "3f", static, o)
            mn = struct.unpack_from(e + "3f", static, o + 16)
            ptr = struct.unpack_from(e + "i", static, o + 0x20)[0]
            if all(a >= b for a, b in zip(mx, mn)) and 0 < o + 0x20 + ptr < n:
                ok += 1
        if ok == p.n_types:
            p.type_stride = stride
            break
    if p.type_stride is None:
        raise B3PropError("no type-record stride of %s fits every record"
                          % (TYPE_STRIDES,), p.types_at)
    return p
