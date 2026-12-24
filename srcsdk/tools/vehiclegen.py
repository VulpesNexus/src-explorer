"""
srcsdk.tools.vehiclegen — the complete generating vehicle pipeline.

    decoded vehicle
        -> logical float geometry
        -> a caller's transform
        -> quantisation      (model.vertexpack)
        -> VIF/DMA encoding  (model.vifencode)
        -> container writing (codecs.rcxwrite / rcfwrite)
        -> a generated .rcx / .rcf

The four stages stay separate and independently testable; this module only
joins them and owns nothing of its own except the join.

**Arrays are matched to the layout by VU address, in emission order.**
`ps2mesh`'s role classifier does not name the `.rcf` normal or the wheel
normal — it classifies by what an address *means* on the pipelines it knows --
so keying on it silently skips a fifth of the corpus. The address is the
array's identity and the layout states it.

**A transform receives world-space floats and returns them.** It never sees a
packed byte, a batch boundary or a strip seam, which is what keeps a geometry
edit from having to know the format. The seam is real, though: a continuation
batch repeats the previous batch's last two vertices, so a vertex can appear in
two batches and a transform must be a pure function of position if the two
copies are to stay equal. `scale_axis` and `translate` are.
"""
import math
import os
import struct

from ..bin import ps2dma
from ..codecs import base as codec_base
from ..codecs import rcfwrite, rcxlayout, rcxwrite
from ..model import ps2mesh, vifencode
from ..model import vertexpack as vp


class GenerateError(ValueError):
    """The vehicle cannot be generated, with the reason stated."""


def scale_axis(axis, factor):
    """A transform that scales one axis — deliberately visible, structurally
    trivial, and a pure function of position."""
    def apply(p):
        out = list(p)
        out[axis] *= factor
        return tuple(out)
    return apply


def translate(delta):
    def apply(p):
        return tuple(p[i] + delta[i] for i in range(3))
    return apply


def _splice_w(packed, source, endian):
    """Keep each 16-byte element's fourth word from the source array."""
    out = bytearray(packed)
    n = min(len(out), len(source)) // 16
    for i in range(n):
        out[i * 16 + 12:i * 16 + 16] = source[i * 16 + 12:i * 16 + 16]
    return bytes(out)


def _arrays(obj, layout):
    """The object's UNPACKs grouped per batch, matched to the layout."""
    order = sorted(obj.block.unpacks, key=lambda u: u.offset)
    if not order or len(order) % len(layout):
        return None
    out = []
    for i in range(0, len(order), len(layout)):
        group = order[i:i + len(layout)]
        if [u.addr for u in group] != [a.addr for a in layout]:
            return None
        out.append(dict(zip((a.role for a in layout), group)))
    return out


def source_cycles(obj, layout):
    """`{role: STCYCL immediate}` read off the object's own chain.

    **The one value `vifencode` cannot derive** (its module docstring): a
    shadow array is written with `STCYCL` 0x0101 or 0x0404, both CL == WL and
    so the same contiguous write, and which one an object uses is an exporter
    choice. Until RC21 this generator passed no override, got the majority
    value, and moved exactly two bytes in every Burnout 2 PS2 `.rcx` and `.rcf`
    it regenerated (220 of 220, RC21 Lane B). Carrying the source's own value
    makes the unedited generation byte-identical on the same 220.

    Each UNPACK is paired with the last `STCYCL` before it. A role whose
    arrays disagree is left out, so it gets the layout's value rather than one
    of two the source used; none does in the corpus.
    """
    stcycl = sorted((c.offset, c.imm) for c in obj.block.codes
                    if c.cmd == ps2dma.VIF_STCYCL)
    by_addr = dict((a.addr, a.role) for a in layout)
    seen, mixed = {}, set()
    for u in sorted(obj.block.unpacks, key=lambda u: u.offset):
        role = by_addr.get(u.addr)
        prior = [imm for off, imm in stcycl if off < u.offset]
        if role is None or not prior:
            continue
        if seen.setdefault(role, prior[-1]) != prior[-1]:
            mixed.add(role)
    return dict((r, v) for r, v in seen.items() if r not in mixed)


def _geometric_normals(points, triangles):
    """Area-weighted vertex normals, welded by position within the batch
    (a strip repeats a vertex to restart)."""
    acc = {}
    for a, b, c in triangles:
        pa, pb, pc = points[a], points[b], points[c]
        u = [pb[k] - pa[k] for k in range(3)]
        v = [pc[k] - pa[k] for k in range(3)]
        f = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
             u[0] * v[1] - u[1] * v[0])
        for i in (a, b, c):
            s = acc.setdefault(tuple(points[i]), [0.0, 0.0, 0.0])
            for k in range(3):
                s[k] += f[k]
    return [acc.get(tuple(p)) for p in points]


def _rotate(v, a, b):
    """`v` turned by the smallest rotation taking direction `a` to `b`
    (Rodrigues); `None` when either direction is degenerate."""
    la = math.sqrt(sum(x * x for x in a))
    lb = math.sqrt(sum(x * x for x in b))
    if la < 1e-12 or lb < 1e-12:
        return None
    a = [x / la for x in a]
    b = [x / lb for x in b]
    axis = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])
    s = math.sqrt(sum(x * x for x in axis))
    c = sum(a[k] * b[k] for k in range(3))
    if s < 1e-12:
        return None if c < 0 else list(v)
    k_ = [x / s for x in axis]
    kv = (k_[1] * v[2] - k_[2] * v[1], k_[2] * v[0] - k_[0] * v[2],
          k_[0] * v[1] - k_[1] * v[0])
    kd = sum(k_[i] * v[i] for i in range(3))
    return [v[i] * c + kv[i] * s + k_[i] * kd * (1.0 - c) for i in range(3)]


#: A vertex whose surface turned by less than this (cosine) keeps its
#: stored normal byte for byte.
NORMAL_TURN_EPSILON = 1e-9
#: A vertex whose surface estimate turned by more than this (cosine 0: a
#: right angle) keeps its stored normal: the estimate flipped, the surface
#: did not.
NORMAL_FLIP_COS = 0.0


def _surface_field(blob, obj, groups, endian, transform):
    """`{source position: (normal before, normal after)}` over the whole
    object: area-weighted face normals summed across every batch and welded
    by the vertex's source position.

    **Per object, not per batch** (RC23 independent verifier
    V-B2-RESHAPE-FOLLOW-A4): estimated per batch, a vertex at a batch seam
    saw only part of its fan, and the copy a continuation batch repeats got
    a different normal from the vertex it repeats (15 slots per file)."""
    from ..model import rcxauthor
    acc = {}
    for batch, group in zip(ps2mesh.batches(obj.block), groups):
        n = batch.position.num
        adc = ps2mesh.adc_flags(blob, batch, endian)
        before = ps2mesh._positions(blob, endian, group["position"])
        after = [transform(p) for p in before]
        for a, b, c in rcxauthor.b2_run_triangles(list(range(n)), adc):
            fa = _face(before[a], before[b], before[c])
            fb = _face(after[a], after[b], after[c])
            for i in (a, b, c):
                s = acc.setdefault(tuple(before[i]), [[0.0] * 3, [0.0] * 3])
                for k in range(3):
                    s[0][k] += fa[k]
                    s[1][k] += fb[k]
    return acc


def _face(pa, pb, pc):
    u = [pb[k] - pa[k] for k in range(3)]
    v = [pc[k] - pa[k] for k in range(3)]
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
            u[0] * v[1] - u[1] * v[0])


def _turn_normals(raw, array, n, before, field, endian):
    """The stored normals of one batch, each turned with its surface (audit
    F5, RC23).

    **A reshape used to carry every normal**, and the audit measured them
    real: retail's stored normals agree with the surface at mean cosine
    +0.85, and a 0.4 shear left them at 0.79. Retail's normals are not the
    geometric ones (that +0.85), so they are not recomputed: each one is
    turned by the smallest rotation that takes the vertex's geometric normal
    before the move to the one after it. A vertex whose neighbourhood did not
    turn keeps its bytes, which is what keeps an unedited generation
    byte-identical. Packed in place in the array's own layout: four
    vertices' X, then Y, then Z, as signed bytes (`* 127`, the engine's
    `(char)(int)`) or as floats keeping their magnitude (`.rcf` main and the
    wheel)."""
    groups = max((n + 3) // 4, 1)
    if not raw or len(raw) % groups:
        return raw
    stride = len(raw) // groups
    size = 1 if array.width == 8 else 4
    if stride < 3 * 4 * size:
        return raw
    out = bytearray(raw)
    for i in range(n):
        a, b = field.get(tuple(before[i]), (None, None))
        if a is None or b is None:
            continue
        la = math.sqrt(sum(x * x for x in a))
        lb = math.sqrt(sum(x * x for x in b))
        if la < 1e-12 or lb < 1e-12:
            continue
        cos = sum(a[k] * b[k] for k in range(3)) / (la * lb)
        if cos > 1.0 - NORMAL_TURN_EPSILON:
            continue
        if cos < NORMAL_FLIP_COS:
            # **A surface estimate that flips is not a turn** (verifier
            # V-B2-RESHAPE-FOLLOW-A4: eight front-end normals rotated to
            # point into the body). A fan whose summed normal reverses is
            # dominated by a face folding over; the stored normal is kept.
            continue
        g, k = divmod(i, 4)
        at = [g * stride + c * 4 * size + k * size for c in range(3)]
        if size == 1:
            stored = [struct.unpack_from("b", raw, o)[0] / 127.0 for o in at]
        else:
            stored = [struct.unpack_from(endian + "f", raw, o)[0]
                      for o in at]
        new = _rotate(stored, a, b)
        if new is None:
            continue
        for o, x in zip(at, new):
            if size == 1:
                struct.pack_into("b", out, o,
                                 max(-127, min(127, int(x * 127.0))))
            else:
                struct.pack_into(endian + "f", out, o, x)
    return bytes(out)


def _batch_payloads(blob, car, obj, layout, groups, transform):
    """One dict of packed arrays per batch, with `transform` applied."""
    endian = car.endian
    out = []
    field = None
    for bi, (batch, group) in enumerate(zip(ps2mesh.batches(obj.block),
                                            groups)):
        n = batch.position.num
        adc = ps2mesh.adc_flags(blob, batch, endian)
        packed = {}
        moved = None
        if transform is not None:
            before = ps2mesh._positions(blob, endian, group["position"])
            moved = (before, [transform(p) for p in before])
            if field is None:
                field = _surface_field(blob, obj, groups, endian, transform)
        for array in layout:
            u = group[array.role]
            raw = blob[u.payload_offset:u.payload_offset + u.payload_size]
            if array.role == "position":
                pts = ps2mesh._positions(blob, endian, u)
                if transform is not None:
                    pts = [transform(p) for p in pts]
                data = vp.pack_positions(pts, array.components, endian)
                if array.components == 4:
                    # **The fourth word is carried, not rebuilt.** It holds the
                    # ADC bit on the pipelines that have no companion array,
                    # and the SDK does not model whatever else it holds — so
                    # reconstructing it from `adc` alone zeroed real content
                    # and moved 632 bytes on an identity generation. A position
                    # transform changes xyz and has no opinion about w.
                    data = _splice_w(data, raw, endian)
                packed[array.role] = data
            elif array.role == "uv" and array.width == 16:
                packed[array.role] = vp.pack_uvs(
                    ps2mesh._uvs(blob, endian, u), endian)
            elif array.role == "normal" and moved is not None:
                packed[array.role] = _turn_normals(
                    vp.pack_normals(ps2mesh._normals(blob, u, n, endian), n)
                    if array.width == 8 else raw, array, n, moved[0],
                    field, endian)
            elif array.role == "normal" and array.width == 8:
                packed[array.role] = vp.pack_normals(
                    ps2mesh._normals(blob, u, n, endian), n)
            elif array.role == "normal2":
                packed[array.role] = vp.pack_morph_normals(
                    ps2mesh.morph_normal_deltas(blob, batch, u, endian), n)
            elif array.role == "xyz2adc":
                packed[array.role] = vp.pack_morph_adc(
                    ps2mesh.morph_deltas(blob, batch, endian), adc, n)
            elif array.role == "adc":
                packed[array.role] = vp.pack_adc(adc, n)
            else:
                # An array whose float form this pipeline does not model yet
                # is carried. Carrying is honest; inventing one is not.
                packed[array.role] = raw
        out.append(packed)
    return out


def generate(blob, path, transform=None, kinds=("main", "flying"),
             compact=False, transforms=None):
    """A generated vehicle file, as bytes.

    `transform` is applied to the positions of objects whose kind is in
    `kinds`; everything else is regenerated unchanged, which is what makes a
    difference in the output attributable to the transform.

    `transforms` is the per-object form: a mapping `{(kind, index): fn}`, and
    when given it replaces `transform`/`kinds` entirely. A single transform
    cannot express "scale these two objects by different factors", which a car's
    two shadow objects need — the body shadow spans the vehicle and the wheel
    shadow spans one wheel, so mapping both onto one box would inflate the wheel
    shadow to the size of the car. An object not named in the mapping is
    regenerated unchanged, exactly as a kind outside `kinds` is.

    **A generated chain no longer has to be the length of the one it
    replaces.** Until T341 this function refused any size change, because it
    wrote each chain back over its own extent and nothing re-derived the
    pointers after it. `rcxlayout` re-derives them, so a chain may now grow or
    shrink and the objects around it are re-placed — which is what a modder
    editing geometry needs and what the Hotshot bus needs. `compact` re-places
    everything rather than only what changed; see `rcxlayout.plan`.
    """
    ext = os.path.splitext(path)[1].lower()
    codec = codec_base.get_codec("rcx")
    car = codec.parse(blob, codec_base.Context(source=path))
    revision = car.version & 0xFFFF
    if revision != vifencode.SUPPORTED_REVISION:
        raise GenerateError(
            "layout revision 0x%04X is not one this generator writes"
            % revision)

    groups = rcxlayout.read_objects(car, blob)
    by_record = {}
    for key, objs in groups.items():
        for i, o in enumerate(objs):
            if o.origin_record is not None:
                by_record[o.origin_record] = o

    touched = resized = 0
    for obj in car.objects:
        if obj.block is None or not hasattr(obj.block, "unpacks"):
            continue
        layout = vifencode.layout_for(ext, obj.kind, revision)
        arrays = _arrays(obj, layout)
        if arrays is None:
            raise GenerateError(
                "%s: arrays are not in the layout order for a %s %s"
                % (obj.label(), ext, obj.kind))
        if transforms is not None:
            fn = transforms.get((obj.kind, obj.index))
        else:
            fn = transform if obj.kind in kinds else None
        payloads = _batch_payloads(blob, car, obj, layout, arrays, fn)
        chain = vifencode.encode_object(payloads, ext, obj.kind,
                                        cycles=source_cycles(obj, layout),
                                        revision=revision)
        slot = by_record.get(obj.record_offset)
        if slot is None:
            raise GenerateError(
                "%s: the relayout model has no slot for the record at +%d"
                % (obj.label(), obj.record_offset))
        if len(chain) != obj.block.size:
            resized += 1
        slot.payload = chain
        if fn is not None:
            touched += 1
    if transforms is not None:
        if not touched:
            raise GenerateError("no object matched the transform table %r"
                                % (sorted(transforms),))
        if touched != len(transforms):
            raise GenerateError(
                "the transform table names %d objects and %d were reached — "
                "a key that matches nothing is a silent no-op"
                % (len(transforms), touched))
    elif transform is not None and not touched:
        raise GenerateError("the transform reached no object of kinds %r"
                            % (kinds,))

    try:
        relaid, _plan = rcxlayout.relayout(car, blob, groups=groups,
                                           name=path, compact=compact)
    except rcxlayout.NoRoom as exc:
        raise GenerateError(
            "%s: %s. %d chain(s) changed length; retry with compact=True, "
            "which re-places every object instead of only what moved"
            % (os.path.basename(path), exc, resized))

    # Re-parse so the container writer packs a model of the NEW geometry, and
    # so every derived field is recomputed from what was actually emitted.
    regenerated = codec.parse(relaid, codec_base.Context(source=path))
    writer = rcfwrite if ext == ".rcf" else rcxwrite
    kwargs = {"name": path}
    if writer is rcfwrite:
        kwargs["require_front_end"] = False
    return writer.emit(regenerated, **kwargs)


def verify(original_blob, generated, path):
    """Decode the generated file and report what moved.

    Returns `(report, stats)`. The report is the container writer's own; the
    stats say how the geometry differs, which is the question a transform
    raises and byte comparison cannot answer.
    """
    ext = os.path.splitext(path)[1].lower()
    codec = codec_base.get_codec("rcx")
    ctx = codec_base.Context(source=path)
    before = codec.parse(original_blob, ctx)
    after = codec.parse(generated, ctx)
    writer = rcfwrite if ext == ".rcf" else rcxwrite
    report = writer.verify(after, generated, name=path)

    stats = {"objects": 0, "vertices": 0, "moved": 0, "max_shift": 0.0,
             "size_before": len(original_blob), "size_after": len(generated),
             "budget": rcxwrite.budget_for(path)}
    for a, b in zip(before.objects, after.objects):
        # Positional pairing is the fixed-topology case; once objects are
        # rebuilt or removed (RC23) a pair may hold no chain on one side,
        # and the statistics skip it -- `report` above is the verdict.
        if a.block is None or not hasattr(a.block, "unpacks") or \
                b.block is None or not hasattr(b.block, "unpacks") or \
                (a.kind, a.index) != (b.kind, b.index):
            continue
        stats["objects"] += 1
        for ba, bb in zip(ps2mesh.batches(a.block), ps2mesh.batches(b.block)):
            pa = ps2mesh._positions(original_blob, before.endian, ba.position)
            pb = ps2mesh._positions(generated, after.endian, bb.position)
            for va, vb in zip(pa, pb):
                stats["vertices"] += 1
                d = max(abs(va[i] - vb[i]) for i in range(3))
                if d:
                    stats["moved"] += 1
                    stats["max_shift"] = max(stats["max_shift"], d)
    return report, stats
