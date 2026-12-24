"""Read-only GameCube GX geometry carried by RenderWare native-data chunks.

The GX command and attribute rules follow Nintendo's Graphics Library,
sections 4.3–4.6 and appendix C. The surrounding native-data header is a
separate, corpus-measured RenderWare layout; it is not a GX register dump.
"""
import struct

from .mesh import Mesh, Triangle


class GXDecodeError(ValueError):
    pass


NONE, DIRECT, INDEX8, INDEX16 = range(4)
PRIMITIVES = {0x80: "quads", 0x88: "quads", 0x90: "triangles",
              0x98: "strips", 0xA0: "fans"}


class Attribute(object):
    """One VCD mode and VAT value format, in GX vertex submission order."""

    def __init__(self, name, mode, scalar, components, shift=0, values=None):
        self.name, self.mode = name, mode
        self.scalar, self.components, self.shift = scalar, components, shift
        self.values = values


def _value(blob, offset, attr):
    scalar = attr.scalar
    if scalar in ("rgb8", "rgba8"):
        size = 3 if scalar == "rgb8" else 4
        if offset + size > len(blob):
            raise GXDecodeError("direct color exceeds the display list")
        c = tuple(blob[offset:offset + size])
        return (c + (255,) if size == 3 else c), offset + size
    code, size = {"u8": ("B", 1), "s8": ("b", 1),
                  "u16": ("H", 2), "s16": ("h", 2),
                  "f32": ("f", 4)}[scalar]
    end = offset + size * attr.components
    if end > len(blob):
        raise GXDecodeError("direct %s exceeds the display list" % attr.name)
    vals = struct.unpack_from(">" + code * attr.components, blob, offset)
    if scalar != "f32" and attr.shift:
        vals = tuple(v / float(1 << attr.shift) for v in vals)
    return vals, end


def read_display_list(blob, vat_formats):
    """Yield (primitive, corners) from GX draws, skipping only GX_NOP bytes.

    ``vat_formats`` maps the low three command bits to attributes ordered as
    GX requires. Each corner is a tuple of decoded attribute values. Indexed
    values use the attribute array; direct values are decoded inline.
    """
    offset = 0
    while offset < len(blob):
        command = blob[offset]
        offset += 1
        if command == 0:
            continue
        primitive = command & 0xF8
        if primitive not in PRIMITIVES:
            raise GXDecodeError("unsupported GX command %#x at %#x"
                                % (command, offset - 1))
        attrs = vat_formats.get(command & 7)
        if attrs is None:
            raise GXDecodeError("GX VAT %d has no vertex descriptor"
                                % (command & 7))
        if offset + 2 > len(blob):
            raise GXDecodeError("GX draw has no vertex count")
        count = struct.unpack_from(">H", blob, offset)[0]
        offset += 2
        corners = []
        for _ in range(count):
            values = []
            for attr in attrs:
                if attr.mode == NONE:
                    continue
                if attr.mode == DIRECT:
                    value, offset = _value(blob, offset, attr)
                else:
                    size = 1 if attr.mode == INDEX8 else 2
                    if offset + size > len(blob):
                        raise GXDecodeError("GX %s index exceeds the list"
                                            % attr.name)
                    index = (blob[offset] if size == 1 else
                             struct.unpack_from(">H", blob, offset)[0])
                    offset += size
                    if attr.values is None or index >= len(attr.values):
                        raise GXDecodeError("GX %s index %d outside %d values"
                                            % (attr.name, index,
                                               len(attr.values or ())))
                    value = attr.values[index]
                values.append(value)
            corners.append(tuple(values))
        yield primitive, corners


def _faces(primitive, corners):
    if primitive in (0x80, 0x88):
        return [(corners[i], corners[i + 1], corners[i + 2])
                for i in range(0, len(corners) - 3, 4)] + [
                    (corners[i], corners[i + 2], corners[i + 3])
                    for i in range(0, len(corners) - 3, 4)]
    if primitive == 0x90:
        return [tuple(corners[i:i + 3])
                for i in range(0, len(corners) - 2, 3)]
    if primitive == 0xA0:
        return [(corners[0], corners[i - 1], corners[i])
                for i in range(2, len(corners))]
    out = []
    for i in range(2, len(corners)):
        a, b, c = corners[i - 2:i + 1]
        if i & 1:
            a, b = b, a
        out.append((a, b, c))
    return out


class NativeGeometry(object):
    __slots__ = ("mesh", "bins", "draws", "submitted", "array_offsets",
                 "array_strides", "header_size", "data_size", "regions",
                 "declared_vertices", "declared_triangles")


def _array(data, offset, count, stride, scalar, components, shift=0):
    if not stride:
        return []
    if not offset or offset + count * stride > len(data):
        raise GXDecodeError("native %s array runs beyond %d data bytes"
                            % (scalar, len(data)))
    fmt = Attribute("array", DIRECT, scalar, components, shift)
    if scalar == "rgb8":
        return [tuple(data[offset + stride * i:offset + stride * i + 3])
                + (255,) for i in range(count)]
    if scalar == "rgba8":
        return [tuple(data[offset + stride * i:offset + stride * i + 4])
                for i in range(count)]
    return [_value(data, offset + stride * i, fmt)[0] for i in range(count)]


#: Position fractions a B1 GameCube geometry uses: a track unit's, then a
#: shared object's, which is four times finer. The header does not say which.
POSITION_SHIFTS = (6, 8)


def position_scale(raw, midpoint, radius):
    """The step between two positions, settled by the geometry's own sphere.

    The largest scale that keeps every vertex inside the declared radius. A
    unit read at the finer one would fill a quarter of its sphere, and a
    shared object read at the coarser one overflows it four times, which is
    how the lamps and trees of every `.si2` were drawn until 2026-12-23. The
    world file states the same objects at 1/256 (`codecs.b1gcworld`).
    """
    if radius is None:
        return 1.0 / (1 << POSITION_SHIFTS[0])
    far = max(sum((p[j] - midpoint[j]) ** 2 for j in range(3)) for p in raw)
    far **= 0.5
    for shift in POSITION_SHIFTS:
        if far / (1 << shift) <= radius * 1.05 + 0.05:
            return 1.0 / (1 << shift)
    return 1.0 / (1 << POSITION_SHIFTS[-1])


def decode_native(payload, binmesh, vertex_count, triangle_count,
                  center, materials=(), name="native geometry", radius=None):
    """Decode the two measured B1 GameCube native layouts into a mesh.

    Native positions are signed 16-bit (`position_scale`). The bounding sphere
    center is also the Xbox twin's AABB center; recentering the quantized
    position range on it is a cross-platform inference, checked per held unit.
    """
    if len(payload) < 24 or len(binmesh) < 12:
        raise GXDecodeError("native geometry or bin-mesh header is short")
    kind, size, _version, platform, hlen, dlen = struct.unpack_from(
        "<6I", payload)
    if kind != 1 or size != len(payload) - 12 or platform != 6 or \
            24 + hlen + dlen != len(payload):
        raise GXDecodeError("native STRUCT header or data length is invalid")
    flags, bins, _indices = struct.unpack_from("<3I", binmesh)
    if len(binmesh) != 12 + 8 * bins or hlen != 68 + 8 * bins:
        raise GXDecodeError("native bins do not fit their two tables")
    head = payload[24:24 + hlen]
    data = payload[24 + hlen:]
    offsets = struct.unpack_from(">4I", head, 0x18)
    strides = tuple(head[6:10])
    index_mode = struct.unpack_from(">H", head, 2)[0]
    if index_mode not in (INDEX8, INDEX16):
        raise GXDecodeError("unmeasured native GX VCD index mode %d"
                            % index_mode)
    if strides not in ((6, 0, 3, 4), (6, 0, 0, 4)) or \
            bool(offsets[2]) != bool(strides[2]) or offsets[1]:
        raise GXDecodeError("unmeasured native VCD/VAT array layout")
    if head[8:12] not in (b"\x03\x04\x00\x00",
                          b"\x00\x04\x00\x00"):
        raise GXDecodeError("unmeasured native color/UV format")
    raw = _array(data, offsets[0], vertex_count, 6, "s16", 3)
    if not raw:
        raise GXDecodeError("native geometry has no positions")
    midpoint = tuple((min(p[j] for p in raw) + max(p[j] for p in raw)) / 2.0
                     for j in range(3))
    scale = position_scale(raw, midpoint, radius)
    positions = [tuple(center[j] + (p[j] - midpoint[j]) * scale
                       for j in range(3)) for p in raw]
    colors = _array(data, offsets[2], vertex_count, strides[2], "rgb8", 3)
    texcoords = _array(data, offsets[3], vertex_count, 4, "s16", 2, 10)
    attrs = [Attribute("position", index_mode, "s16", 3, 6, positions)]
    if colors:
        attrs.append(Attribute("color0", index_mode, "rgb8", 3,
                               values=colors))
    attrs.append(Attribute("texcoord0", index_mode, "s16", 2, 10,
                           texcoords))
    out_pos, out_col, out_uv, faces = [], [], [], []
    by_corner = {}
    draws = submitted = 0
    regions = [(0, 24, "native wrapper"),
               (24 + 0x44, 8 * bins, "GX bin table")]
    end_draw = 0
    for k in range(bins):
        declared, material = struct.unpack_from("<2I", binmesh, 12 + 8 * k)
        length, offset = struct.unpack_from(">2I", head, 0x44 + 8 * k)
        if offset < end_draw or offset + length > len(data):
            raise GXDecodeError("GX bin %d overlaps or exceeds data" % k)
        end_draw = offset + length
        regions.append((24 + hlen + offset, length, "GX display list"))
        commands = list(read_display_list(data[offset:end_draw], {0: attrs}))
        count = sum(len(corners) for _primitive, corners in commands)
        if count != declared:
            raise GXDecodeError("GX bin %d submits %d vertices, bin-mesh "
                                "declares %d" % (k, count, declared))
        for primitive, corners in commands:
            draws += 1
            submitted += len(corners)
            for tri in _faces(primitive, corners):
                if len(set(tri)) < 3:
                    continue
                indices = []
                for corner in tri:
                    index = by_corner.get(corner)
                    if index is None:
                        index = len(out_pos)
                        by_corner[corner] = index
                        out_pos.append(corner[0])
                        ci = 1
                        if colors:
                            out_col.append(corner[ci])
                            ci += 1
                        out_uv.append(corner[ci])
                    indices.append(index)
                faces.append(Triangle(*indices, material))
    if offsets[0] < end_draw:
        raise GXDecodeError("GX position array overlaps display lists")
    arrays = ((offsets[0], 6, "positions"),
              (offsets[2], strides[2], "colors"),
              (offsets[3], 4, "UVs"))
    last = end_draw
    for offset, stride, label in arrays:
        if not stride:
            continue
        if offset < last or offset + stride * vertex_count > len(data):
            raise GXDecodeError("GX %s overlaps another array" % label)
        regions.append((24 + hlen + offset, stride * vertex_count, label))
        last = offset + stride * vertex_count
    mesh = Mesh(name=name, vertices=out_pos, triangles=faces,
                colors=out_col, uvs=[out_uv], materials=list(materials),
                # PS2's prelit values, as in the world file.
                color_unity=128.0 if out_col else None)
    result = NativeGeometry()
    result.mesh, result.bins, result.draws = mesh, bins, draws
    result.submitted = submitted
    result.array_offsets, result.array_strides = offsets, strides
    result.header_size, result.data_size = hlen, dlen
    result.regions = regions
    result.declared_vertices, result.declared_triangles = (vertex_count,
                                                           triangle_count)
    return result
