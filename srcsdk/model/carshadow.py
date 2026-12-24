"""Position-only B2 Xbox/GameCube shadows; no material/UV/normal synthesis.

Raw record/allocation/list equations verified independently on 440 held objects.
The shared semantic mesh is a silhouette; platform indexing remains explicit.
"""
import math
import struct
from . import mesh, xboxmesh


def interval(blob, offset, count, stride):
    if offset <= 0 or count <= 0 or offset + count * stride > len(blob):
        raise ValueError("shadow payload interval is empty or outside source")


def xbox(blob, voff, ioff, count):
    interval(blob, ioff, count, 2)
    idx = struct.unpack_from('<%dH' % count, blob, ioff)
    n = max(idx) + 1
    interval(blob, voff, n, 12)
    pts = [struct.unpack_from('<3f', blob, voff + i * 12) for i in range(n)]
    if not all(math.isfinite(v) and abs(v) < 1e5 for p in pts for v in p):
        raise ValueError("shadow position is nonfinite or outside finite render range")
    return pts, [idx], count


def gamecube(blob, off, size, poff, pcount, walked):
    interval(blob, off, size, 1)
    interval(blob, poff, pcount, 6)
    end, at, strips = off + size, off, []
    while at < end:
        op = blob[at]
        at += 1
        if op == 0:
            continue
        if op != 0x98 or at + 2 > end:
            raise ValueError("shadow GX command is not a complete triangle strip")
        n = struct.unpack_from('>H', blob, at)[0]
        at += 2
        if n < 3 or at + n * 2 > end:
            raise ValueError("shadow GX strip exceeds its declared list")
        idx = struct.unpack_from('>%dH' % n, blob, at)
        at += n * 2
        if max(idx) >= pcount:
            raise ValueError("shadow GX position index exceeds array")
        strips.append(idx)
    total = sum(len(s) for s in strips)
    if total != walked or not strips:
        raise ValueError("shadow GX walked count disagrees with record")
    pts = [tuple(v / 4096.0 for v in struct.unpack_from('>3h', blob, poff + i * 6))
           for i in range(pcount)]
    return pts, strips, total


def build(decoded, name='shadow'):
    pts, strips, _ = decoded
    triangles = [mesh.Triangle(a, b, c, None) for idx in strips
                 for a, b, c in xboxmesh.strip_triangles(idx, len(pts))]
    return mesh.Mesh(name=name, vertices=pts, triangles=triangles)
