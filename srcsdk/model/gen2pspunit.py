"""
srcsdk.model.gen2pspunit — the PSP render payload of a Generation 2 streaming
unit (`STREAMED.DAT`, Burnout Legends and Dominator on PSP).

The container is the one `model.gen2track` reads on every platform. On PSP a
mesh record points at a block of GE vertices followed by a short GE command
list — `PRIM` commands, one per strip, then `RET` — instead of the PS2 DMA
chain. This module reads that and **builds `model.mesh.Mesh` objects only**;
scene assembly stays in `codecs.gen2streamed`.

What the unit states, measured 2026-10-23 (labels per claim):

    +80   mpaMeshes       relative to +80 (the PS2 "this + 80" rule)
    +84   mnNumMeshes     u32
    +96   CB4StreamedTrackPVS, at the PS2 offset (visible count at +97,
          man16MaterialIndices at +116) — *observed* on Legends

    CB4TrackMesh, 160 bytes:
    +0    three edge vectors and an origin (float3 + junk word each) — the
          PS2 record's oriented box, same order (`gen2track.TrackMesh.box`)
    +64   GE primitive of the mesh (4 = triangle strip)
    +68   vertex count
    +72   vertex block, relative to this record
    +80   position offset, float3        } the 16-bit positions are
    +96   position scale, float3          } offset + s16 / 32768 * scale
    +140  command list, relative to this record
    +144  command list length in words

    vertex, 12 bytes: u16 U, u16 V, u16 colour, s16 X, Y, Z
    — the GE order (texture, colour, position) with 16-bit fields;
    *inferred* from the stride and the command list, which draws exactly the
    vertex count in strips (every `PRIM` count sums to +68 on every record of
    the population, `tests.test_gen2platforms`).

The position dequantization is **the box oracle's to confirm**, exactly as on
PS2 and Xbox: decoded positions must lie inside the record's own box
(`outside_box`). UVs include the native track draw state: stored/32768 * 16.

**The color word is GE 5551** (2026-12-23): red in the low five bits, then
green, blue, and one alpha bit. *Decoded* from the vertex type the executables
send, 0x12000116 — 16-bit texture coordinates, 5551 color, 16-bit position —
at 8 to 10 sites in every readable BOOT.BIN of both titles. *Superseded line,
kept:* "The colour word is carried and not interpreted (its GE format is not
measured)".

**Its unity differs by title** (`color_unity`). *Observed* over the retail
NTSC-U builds: no channel passes level 16 of 31 in any Dominator file, while
every Legends file reaches 31, the level of about half its vertices. Dominator
stores the PS2 channel shifted right by three (5,087 vertices of `RK/01_V1`
joined to PS2 by position: level 11 where PS2 has 88 to 95) and draws it with
the GE's color doubling on (texture function 0xC9010100, Asian retail BOOT.BIN
0x8ED00). Legends was lit again for the whole range, and its track draw state
writes the function without doubling (0xC9000100, prototype BOOT.BIN 0x5E150,
the function that also sets the texture scale).
Legends prototype BOOT.BIN 0x5E054..0x5E0C0 writes scale U/V=16 and offset
U/V=8 to GE commands 0x48..0x4B, then the ordinary material binder
0x5E370..0x5E38C resets both offsets to zero (animated V is separate).
Dominator ULAS-42095 writes the same initial state
at 0x176860..0x1769DC. Omitting this state sampled narrow atlas stripes.
"""
import collections
import struct

from . import gen2track
from . import mesh as mesh_mod

MESH_ARRAY = 80
MESH_COUNT = 84
MESH_RECORD = 160
MESH_PRIMITIVE = 64
MESH_VERTEX_COUNT = 68
MESH_VERTICES = 72
MESH_POS_OFFSET = 80
MESH_POS_SCALE = 96
MESH_COMMANDS = 140
MESH_COMMAND_WORDS = 144

VERTEX_STRIDE = 12
OFF_UV = 0
OFF_COLOUR = 4
OFF_POSITION = 6
POSITION_ONE = 32768.0
#: Of the color expanded to eight bits: Dominator's, then Legends'. The GE's
#: doubling makes the first exactly 127.5; 128 is the PS2 value it came from.
DOUBLED_UNITY = 128.0
PLAIN_UNITY = 255.0
#: The highest level a doubled channel takes, 128 >> 3.
DOUBLED_LEVELS = 16
TEXCOORD_SCALE = 16.0
TEXCOORD_OFFSET = 0.0

#: GE command bytes this reader follows: PRIM draws, RET ends the list.
GE_PRIM = 0x04
GE_RET = 0x0B
#: GE primitive types.
POINTS, LINES, LINE_STRIP, TRIANGLES, TRIANGLE_STRIP, TRIANGLE_FAN = range(6)

PspMesh = collections.namedtuple(
    "PspMesh", "index record primitive count vertices commands words "
               "offset scale box")


def _u32(blob, off):
    return struct.unpack_from("<I", blob, off)[0]


def meshes(unit):
    """Every PSP `CB4TrackMesh` record of a unit, or [] when it has none."""
    b = unit.blob
    if unit.be or len(b) < 96:
        return []
    n = _u32(b, MESH_COUNT)
    base = MESH_ARRAY + _u32(b, MESH_ARRAY)
    if not 0 < n < 4096 or base + MESH_RECORD * n > len(b):
        return []
    out = []
    for i in range(n):
        rec = base + MESH_RECORD * i
        prim, count, vrel = struct.unpack_from("<3I", b, rec + MESH_PRIMITIVE)
        crel, words = struct.unpack_from("<2I", b, rec + MESH_COMMANDS)
        offset = struct.unpack_from("<3f", b, rec + MESH_POS_OFFSET)
        scale = struct.unpack_from("<3f", b, rec + MESH_POS_SCALE)
        f = struct.unpack_from("<16f", b, rec)
        origin, e0, e1, e2 = ((f[12], f[13], f[14]), (f[0], f[1], f[2]),
                              (f[4], f[5], f[6]), (f[8], f[9], f[10]))
        corners = [tuple(origin[k] + a * e0[k] + bb * e1[k] + c * e2[k]
                         for k in range(3))
                   for a in (0, 1) for bb in (0, 1) for c in (0, 1)]
        box = (tuple(min(p[k] for p in corners) for k in range(3)),
               tuple(max(p[k] for p in corners) for k in range(3)))
        out.append(PspMesh(i, rec, prim, count, rec + vrel, rec + crel, words,
                           offset, scale, box))
    return out


def is_psp_unit(unit):
    """Does every mesh record's command list end in RET, its PRIM counts
    summing to the record's vertex count? A unit with no records answers
    False — it is not evidence either way."""
    ms = meshes(unit)
    return bool(ms) and all(strips(unit, m) is not None for m in ms)


def strips(unit, m):
    """`[(primitive, first vertex, count)]` from the mesh's command list, or
    None when the list is not PRIMs ending in RET or does not draw exactly
    the record's vertex count."""
    b = unit.blob
    if m.count == 0 and m.words == 0:
        # **An empty record is a record, not a fault.** Legends ends some
        # meshes arrays with one whose count, vertex block and command list
        # are all zero (208 on the sampled tracks); it draws nothing.
        return []
    if m.words <= 0 or m.commands < 0 or m.commands + 4 * m.words > len(b):
        return None
    out, at = [], 0
    for k in range(m.words):
        w = _u32(b, m.commands + 4 * k)
        cmd = w >> 24
        if cmd == GE_RET:
            return out if at == m.count and k == m.words - 1 else None
        if cmd != GE_PRIM:
            return None
        prim, count = (w >> 16) & 7, w & 0xFFFF
        out.append((prim, at, count))
        at += count
    return None


def color_5551(word):
    """`(r, g, b, a)` in eight bits, expanded as the GE expands them."""
    r, g, b = word & 31, (word >> 5) & 31, (word >> 10) & 31
    return (r << 3 | r >> 2, g << 3 | g >> 2, b << 3 | b >> 2,
            255 if word >> 15 else 0)


def color_unity(units):
    """`DOUBLED_UNITY` when no channel of these units passes `DOUBLED_LEVELS`,
    else `PLAIN_UNITY`. Asked once per file, over units enough to show it."""
    for unit in units:
        for m in meshes(unit):
            end = m.vertices + VERTEX_STRIDE * m.count
            if not m.count or end > len(unit.blob):
                continue
            words = struct.unpack_from("<%dH" % (6 * m.count), unit.blob,
                                       m.vertices)[2::6]
            if any(max(w & 31, w >> 5 & 31, w >> 10 & 31) > DOUBLED_LEVELS
                   for w in words):
                return PLAIN_UNITY
    return DOUBLED_UNITY


def build(unit, m, name=None, stride=VERTEX_STRIDE, unity=DOUBLED_UNITY):
    """One record as a `mesh.Mesh`. Strips per PRIM, parity per strip.

    `stride` 10 is Dominator's resident element, which has no color word
    (`gen2staticnative`): texture coordinates, then the position. `unity` is
    the file's `color_unity`.
    """
    b = unit.blob
    runs = strips(unit, m) or []
    verts, uvs, cols = [], [], []
    position = OFF_POSITION if stride == VERTEX_STRIDE else OFF_COLOUR
    for i in range(m.count):
        at = m.vertices + stride * i
        if at + stride > len(b):
            break
        u, v = struct.unpack_from("<2H", b, at + OFF_UV)
        x, y, z = struct.unpack_from("<3h", b, at + position)
        if stride == VERTEX_STRIDE:
            cols.append(color_5551(struct.unpack_from("<H", b,
                                                      at + OFF_COLOUR)[0]))
        verts.append(tuple(m.offset[k] + (x, y, z)[k] / POSITION_ONE
                           * m.scale[k] for k in range(3)))
        uvs.append((u / POSITION_ONE*TEXCOORD_SCALE+TEXCOORD_OFFSET,
                    v / POSITION_ONE*TEXCOORD_SCALE+TEXCOORD_OFFSET))
    n = len(verts)
    tris, segs = [], []
    for prim, first, count in runs:
        idx = list(range(first, first + count))
        if prim == TRIANGLE_STRIP:
            for k in range(len(idx) - 2):
                a, bb, c = idx[k], idx[k + 1], idx[k + 2]
                if c >= n:
                    break
                tris.append(mesh_mod.Triangle(*((a, c, bb) if k & 1
                                                 else (a, bb, c)), 0))
        elif prim == TRIANGLES:
            for k in range(0, len(idx) - 2, 3):
                if idx[k + 2] < n:
                    tris.append(mesh_mod.Triangle(idx[k], idx[k + 1],
                                                  idx[k + 2], 0))
        elif prim == TRIANGLE_FAN:
            for k in range(1, len(idx) - 1):
                if idx[k + 1] < n:
                    tris.append(mesh_mod.Triangle(idx[0], idx[k], idx[k + 1],
                                                  0))
        elif prim == LINES:
            segs.extend((idx[k], idx[k + 1]) for k in range(0, len(idx) - 1, 2)
                        if idx[k + 1] < n)
        elif prim == LINE_STRIP:
            segs.extend((idx[k], idx[k + 1]) for k in range(len(idx) - 1)
                        if idx[k + 1] < n)
    return mesh_mod.Mesh(
        name=name or "unit%d/mesh%d" % (unit.index, m.index),
        vertices=verts, triangles=tris, segments=segs,
        uvs=[uvs] if uvs else [], colors=cols, color_unity=unity,
        materials=[])


def is_lines(unit, m):
    runs = strips(unit, m) or []
    return bool(runs) and all(p in (LINES, LINE_STRIP) for p, _f, _c in runs)


#: How many 16-bit position steps (`scale / 32768`) a vertex may sit outside
#: its record's box. **Measured, not chosen**: the worst overshoot over the
#: sampled Legends tracks is 1.44 steps, every one on an axis the box is flat
#: on (span 0.0); Dominator's is 0. A wrong dequantization misses by whole
#: box-lengths — the half-scale and integer readings put 1,447 and 282,190 of
#: Dominator's 282,190 sampled vertices outside.
QUANTUM_STEPS = 2


def outside_box(unit, m, built=None):
    g = built if built is not None else build(unit, m)
    quantum = [QUANTUM_STEPS * abs(s) / POSITION_ONE for s in m.scale]
    return gen2track.count_outside(g.vertices, m.box,
                                   gen2track.TrackMesh.BOX_TOLERANCE,
                                   gen2track.TrackMesh.BOX_FLOAT_STEPS,
                                   quantum)


# ---- the PVS ----------------------------------------------------------------
#: Where each PSP build keeps its `CB4StreamedTrackPVS` head and its unit-major
#: entry list, by geometry rather than by title. Found by asking which list
#: offset makes a high-detail unit's own entry name exactly its non-empty
#: meshes (`covers`), over list offsets 150..259 and the material-major core:
#:
#:     head +96,  list +186   Legends  74 of 130 sampled units (next best 6)
#:     head +320, list +188   Dominator 118 of 118 (next best 0 exact)
#:
#: **Dominator PSP has 84 material slots, not 83** (corrected 2026-12-23): its
#: list begins two bytes later because `man16MaterialIndices` is one longer, and
#: its entries are 171 bytes, not 169. With the PS2 lengths a unit that sees 84
#: materials was refused and drew without any (90 of 7,380 units), and only the
#: first entry of any set was in place. *Observed* at 171: 13 entries on most
#: units, and every mesh index of every entry fits the neighbour it names
#: (3,292 of 3,292 on five tracks; at 169 the walk stops after one entry).
#:
#: Legends' head is the PS2 one; Dominator's unit header is 224 bytes longer
#: and its head moved with it (the visible count, the two pass offsets and
#: `man16MaterialIndices` at head+20 are all there). *Solved*, no witness.
KNOWN_LAYOUTS = {
    "head+96/list+186": (0, (1, None, None, 186, 169, 3)),
    "head+320/list+188": (224, (1, None, None, 188, 171, 3)),
}


class _WiderPVS(gen2track.UnitPVS):
    __slots__ = ()
    slots = 84


class _ShiftedUnit(object):
    """`gen2track`'s PVS readers, pointed `shift` bytes later (see
    `gen2xboxunit._ShiftedUnit`, the same duck type)."""

    __slots__ = ("blob", "be", "index", "n_meshes", "mesh_array")

    def __init__(self, unit, shift):
        self.blob = unit.blob[shift:]
        self.be = False
        self.index = unit.index
        self.n_meshes = _u32(unit.blob, MESH_COUNT)
        self.mesh_array = MESH_ARRAY + _u32(unit.blob, MESH_ARRAY) - shift


def pvs(unit, layout):
    if layout is None:
        return None
    shift, geometry = KNOWN_LAYOUTS[layout]
    kind = _WiderPVS if shift else gen2track.UnitPVS
    return kind(_ShiftedUnit(unit, shift), gen2track.UNIT_MAJOR, geometry,
                declared=False)


def covers(unit, layout):
    """Does the unit's own entry name every non-empty mesh, and no other
    record than its own?

    An entry may name an empty record too: Legends `EU/C1_V1` ends every mesh
    array with one, and its set draws it. Asking for the non-empty ones alone
    left that track, and the like of it, without materials until 2026-12-23.
    """
    p = pvs(unit, layout)
    if p is None or not p.usable:
        return False
    own = [e for e, off in p.entries() if off == 0]
    if len(own) != 1:
        return False
    named = set(p.meshes(own[0]).values())
    records = meshes(unit)
    want = set(m.index for m in records if m.count)
    return bool(named) and want <= named <= set(m.index for m in records)


def vote_pvs_layout(units, sample=gen2track.PVS_VOTE_SAMPLE):
    votes = dict((k, 0) for k in KNOWN_LAYOUTS)
    for u in units[:sample]:
        for k in KNOWN_LAYOUTS:
            if covers(u, k):
                votes[k] += 1
    ranked = sorted(votes.items(), key=lambda kv: -kv[1])
    if ranked[0][1] >= gen2track.votes_needed(units) \
            and ranked[0][1] > ranked[1][1]:
        return ranked[0][0]
    return None


def mesh_slots(unit, layout):
    """`{mesh index: (material index, pass)}` from this unit's own PVS."""
    p = pvs(unit, layout)
    if p is None or not p.usable:
        return {}
    own = [e for e, off in p.entries() if off == 0]
    if not own:
        return {}
    mats = p.materials()
    out = {}
    for slot, mesh_index in p.meshes(own[0]).items():
        if slot < len(mats):
            out[mesh_index] = (mats[slot], p.pass_of(slot))
    return out
