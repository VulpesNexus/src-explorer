"""
srcsdk.model.bounds — the engine's bounding volumes (L2).

Burnout 2 bounds almost nothing with an axis-aligned box. Its recurring volume
is a **convex quad prism**: four coplanar base corners at some minimum y, with
the prism's height stored in the first corner's `w`. Sixteen floats, one shape,
and two engine subsystems that never call each other both use it:

  * **Streaming.** `PSWStreamedUnit.mBBox` has four corner vectors followed by
    four stored plane equations. Retail `CStreamedWorld::TestPosition`
    (`0x00258D00`) evaluates the stored planes; changing only the corners
    leaves runtime unit selection unchanged. Aug 5 also carried an additional
    64-byte `mTrackHull` after `mBBox`, removed in retail. `Prism` models the
    corner half and is not a substitute for the stored-plane check.
  * **Rendering.** The 64 bytes after each `GsPS2RenderObjectPSW` are the same
    shape for one mesh, consumed by `_PSWFrustumTestBBox`
    (`0x00243F20`, `CStreamedWorld.cpp`).

So the prism is not a `.psw` detail; it is how this engine says "volume". It
lives here rather than in `codecs/psw.py` because a bound is a domain object
like `Mesh` is, and because the third consumer — the `.bgd` / `.psw`
cross-check that shows the logical and visual worlds occupy one space — is not
a codec at all.

Winding is **not** assumed. Criterion's exporter is not consistent about it and
nothing in the file records it, so `Prism` derives the sense from the quad's
own signed area. Getting this backward inverts every plane and reports an
empty world, which is exactly the failure mode this class exists to prevent.

Stdlib-only. Coordinates are left exactly as the file stated them, same rule as
`model.mesh`.
"""
import collections
import math

Plane = collections.namedtuple("Plane", "nx nz d")


class Prism(object):
    """A convex quad prism: four coplanar base corners plus a height.

    Construct from the sixteen floats the file holds — four `(x, y, z, w)`
    tuples — and the base plane, the height and the four side planes follow.
    """

    __slots__ = ("corners", "base_y", "height", "_planes")

    def __init__(self, corners):
        if len(corners) != 4:
            raise ValueError("a quad prism has four base corners, got %d"
                             % len(corners))
        self.corners = tuple(tuple(c) for c in corners)
        self.base_y = self.corners[0][1]
        self.height = self.corners[0][3] if len(self.corners[0]) > 3 else 0.0
        self._planes = _side_planes(self.corners)

    # ---- the shape itself --------------------------------------------------
    @property
    def top_y(self):
        return self.base_y + self.height

    @property
    def planes(self):
        """The four inward side planes, as `n . p + d >= 0` over (x, z)."""
        return self._planes

    def is_convex(self):
        """False for a self-intersecting or collinear quad.

        Worth asking rather than assuming: a bowtie quad has no interior, so a
        containment test over it silently answers "no" for every point.
        """
        return all(_cross(self.corners, i) > 0 for i in range(4)) or \
            all(_cross(self.corners, i) < 0 for i in range(4))

    def xz_extent(self):
        xs = [c[0] for c in self.corners]
        zs = [c[2] for c in self.corners]
        return (min(xs), max(xs)), (min(zs), max(zs))

    def bounds(self):
        """The enclosing AABB — for framing a view, never for containment."""
        (x0, x1), (z0, z1) = self.xz_extent()
        return ((x0, self.base_y, z0), (x1, self.top_y, z1))

    # ---- containment -------------------------------------------------------
    def margin(self, point):
        """Signed distance to the nearest bounding plane; >= 0 means inside.

        Returned rather than a bare bool because "how far inside" is the honest
        way to report a near-miss: a check that needs a tolerance should say
        what tolerance it needed.
        """
        m = min(p.nx * point[0] + p.nz * point[2] + p.d for p in self._planes)
        if len(point) > 1 and self.height:
            m = min(m, point[1] - self.base_y, self.top_y - point[1])
        return m

    def contains(self, point, tolerance=0.0):
        return self.margin(point) >= -tolerance

    def widened(self, points, tolerance=0.0):
        """Four base corners that also contain `points`, in **plan view**.

        **Widen; never regenerate.** These corners are a *conservative* bound
        and not a derived one — measured, a unit's corner prism contains
        every one of its own vertices on 60 of 60 Burnout 2 units and 47 of
        47 Burnout 1 places, and a mesh's prism contains its own on 1,231 of
        1,231, with slack in every case. Recomputing an axis-aligned box from
        the vertices
        would change the shape Criterion authored; pushing a side plane out
        keeps the quad's orientation and can only ever make this corner volume
        *larger*. A streaming edit must also widen the stored runtime planes.

        The same argument, and the same evidence shape, as
        `codecs.pswwrite.repair_bounds` for a collision BSP node: a bound that
        is a loose inequality is repairable where it is not derivable.

        Returns the existing corners unchanged when every point is already
        inside, so an edit that stayed put writes no bytes. Returns `None` when
        the quad is not convex — 30 of 1,261 shipped mesh prisms are not, and
        a bowtie has no interior to widen.
        """
        if not self.is_convex():
            return None
        shift = []
        for plane in self._planes:
            worst = min((plane.nx * p[0] + plane.nz * p[2] + plane.d
                         for p in points), default=0.0)
            shift.append(max(0.0, -(worst - tolerance)))
        if not any(shift):
            return tuple(self.corners)
        moved = [Plane(p.nx, p.nz, p.d + s)
                 for p, s in zip(self._planes, shift)]
        # A corner is where two adjacent sides meet, and side `i` runs from
        # corner `i` to corner `i+1` — so corner `i` is the intersection of
        # sides `i-1` and `i`. Shifting the planes moves the corners with them
        # and keeps every edge parallel to the one it replaces.
        out = []
        for i in range(4):
            hit = _intersect(moved[(i - 1) % 4], moved[i])
            if hit is None:
                return None
            out.append((hit[0], self.corners[i][1], hit[1],
                        self.corners[i][3] if len(self.corners[i]) > 3 else 0.0))
        return tuple(out)

    def contains_xz(self, point, tolerance=0.0):
        """Containment ignoring height — the plan-view question."""
        return min(p.nx * point[0] + p.nz * point[2] + p.d
                   for p in self._planes) >= -tolerance

    def __repr__(self):
        (x0, x1), (z0, z1) = self.xz_extent()
        return "Prism(x %.1f..%.1f, z %.1f..%.1f, y %.1f +%.1f)" % (
            x0, x1, z0, z1, self.base_y, self.height)


def contains_any(prisms, point, tolerance=0.0):
    """True if any prism contains the point. The union is not itself convex."""
    return any(p.contains(point, tolerance) for p in prisms)


def best_margin(prisms, point):
    """The most-inside margin over a set of prisms, or -inf if empty."""
    return max((p.margin(point) for p in prisms), default=float("-inf"))


def _cross(c, i):
    ax, az = c[(i + 1) % 4][0] - c[i][0], c[(i + 1) % 4][2] - c[i][2]
    bx, bz = c[(i + 2) % 4][0] - c[(i + 1) % 4][0], \
        c[(i + 2) % 4][2] - c[(i + 1) % 4][2]
    return ax * bz - az * bx


def _intersect(a, b):
    """Where two plan-view lines `n . p + d = 0` meet, or None if parallel."""
    det = a.nx * b.nz - b.nx * a.nz
    if abs(det) < 1e-9:
        return None
    return ((-a.d * b.nz + b.d * a.nz) / det,
            (-a.nx * b.d + b.nx * a.d) / det)


def _side_planes(c):
    """Four inward side planes, with the winding taken from the signed area."""
    area = sum(c[i][0] * c[(i + 1) % 4][2] - c[(i + 1) % 4][0] * c[i][2]
               for i in range(4))
    s = 1.0 if area > 0 else -1.0
    out = []
    for i in range(4):
        x0, z0 = c[i][0], c[i][2]
        x1, z1 = c[(i + 1) % 4][0], c[(i + 1) % 4][2]
        nx, nz = -s * (z1 - z0), s * (x1 - x0)
        # Normalized, so `margin` is a distance in world units and a caller
        # that needs a tolerance can state it in the same units as the file.
        n = math.hypot(nx, nz)
        if n:
            nx, nz = nx / n, nz / n
        out.append(Plane(nx, nz, -(nx * x0 + nz * z0)))
    return out
