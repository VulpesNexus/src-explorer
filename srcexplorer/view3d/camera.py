"""EXPLORE surface. A turntable camera, as plain arithmetic.

No Qt and no renderer here on purpose. The camera is the part of a viewport a
person actually operates, so it is the part that most needs to be testable
without opening a window: an interaction test can drag, wheel and reframe this
object and assert on the matrix that comes out, which is the difference
between "the button exists" and "the camera moved".

The gesture vocabulary is taken from the Explorer that already exists rather
than invented, because a person who knows the current viewport must not have
to learn a new one:

    Controls: drag rotates, wheel zooms, right-drag pans, `F` reframes.
    -- srcsdk/tools/viewport.py, module docstring

**y up is this viewer's convention and not the SDK's** (register row RC-V8).
The SDK names no up axis at all: ``model/mesh.py`` says only that
"Coordinates are kept exactly as they came out of the file. No axis flipping,
no unit scaling", which is a statement about what the decoders do *not* do.
Two things do support drawing y up. The incumbent draws the same way --
``tools/viewport.py`` ``project`` yaws about y, pitches about x, and puts the
screen's y at ``oy - y * scale``. And Burnout 3's own data agrees about the
other two axes, measured rather than assumed: +x is the car's left on 133 of
133 ``LeftIndicators`` and +z is its front
(``Reversing/Documentation/GEN23_VEHICLE_TAG_POINTS.md``, sections 2 and 3),
and on retail ``CAR1.BGV`` the four ``GlassPoints`` sit at y = +0.688 to
+0.800 above two axle centres at y = 0.000 -- read for register row RC-V4 by
``srcexplorer/tests/test_view3d_camera.py``, which pins the six named views
against those same tags.

Nothing here flips an axis. A model that looks wrong is wrong in its decoder.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

#: Pitch is clamped just inside the poles. At exactly +-90 degrees the view
#: direction is parallel to *up* and the cross product that builds the right
#: vector is zero, which produces a matrix of NaNs and a viewport that goes
#: blank at the top of a drag. One degree is invisible and total.
PITCH_LIMIT = math.radians(89.0)

#: How far one pixel of drag turns the model. 0.4 degrees per pixel puts a
#: full turn at 900 px, which is about one comfortable sweep across a
#: maximized window on this project's 2560-wide reference size.
ORBIT_PER_PIXEL = math.radians(0.4)

#: One wheel notch is 120 eighths of a degree in Qt; this is the zoom factor
#: applied per notch. 1.15 gives a doubling in five notches, which reaches a
#: car's wheel arch from a whole-car framing in about the flick a person makes.
ZOOM_PER_NOTCH = 1.15

#: A camera never gets closer than this fraction of the framed radius, nor
#: further than this multiple of it. Without the near clamp a fast wheel puts
#: the eye inside the model and the scene vanishes; without the far one it
#: leaves the scene a speck and the person has to reframe to recover.
NEAR_FACTOR = 0.02
FAR_FACTOR = 40.0


@dataclass(frozen=True)
class Camera:
    """Where the eye is, as five numbers a test can read.

    Immutable: every gesture returns a new camera. That is what lets an
    interaction test say *this drag produced this rotation* by comparing two
    values, instead of poking a widget and hoping.
    """

    target: tuple[float, float, float] = (0.0, 0.0, 0.0)
    distance: float = 5.0
    yaw: float = math.radians(35.0)
    pitch: float = math.radians(18.0)
    fov: float = math.radians(45.0)
    #: The radius the camera was last framed against. Kept so zoom clamps and
    #: the near/far planes stay proportional to the *subject*, not to a
    #: constant that is wrong for both a wheel nut and a race track.
    radius: float = 1.0
    ortho: bool = False
    #: The shortest distance the scene is worth looking at from, or 0.0 for
    #: the subject's own share (:data:`NEAR_FACTOR`). A track is thousands of
    #: units long and driven through at the height of a car.
    closest: float = 0.0

    # -- derived ---------------------------------------------------------
    @property
    def eye(self) -> tuple[float, float, float]:
        cp = math.cos(self.pitch)
        return (self.target[0] + self.distance * cp * math.sin(self.yaw),
                self.target[1] + self.distance * math.sin(self.pitch),
                self.target[2] + self.distance * cp * math.cos(self.yaw))

    @property
    def near(self) -> float:
        # The eye's distance once it is inside the subject: a share of a whole
        # track would cut away the street a person has come down to.
        return max(1e-4, min(self.radius, self.distance) * NEAR_FACTOR)

    @property
    def far(self) -> float:
        return max(self.near * 10.0, self.radius * FAR_FACTOR + self.distance)

    def basis(self) -> tuple[tuple, tuple, tuple]:
        """``(right, up, forward)`` unit vectors, forward pointing at the
        target. The renderer needs these for the view matrix and the software
        path needs them again for its own projection, so they are computed in
        one place."""
        ex, ey, ez = self.eye
        fx, fy, fz = (self.target[0] - ex, self.target[1] - ey,
                      self.target[2] - ez)
        fl = math.sqrt(fx * fx + fy * fy + fz * fz) or 1.0
        f = (fx / fl, fy / fl, fz / fl)
        # ``right = forward x up`` with world up = +y, which for up = (0,1,0)
        # is (-f.z, 0, f.x). Writing it the other way round — ``up x forward``
        # — negates the right vector and silently **mirrors the whole view**:
        # every model is drawn as its own reflection, so a car's left door
        # appears on its right and nothing on screen says so. Near the poles
        # the pitch clamp keeps this cross product well conditioned.
        rx, ry, rz = (-f[2], 0.0, f[0])
        rl = math.sqrt(rx * rx + ry * ry + rz * rz) or 1.0
        r = (rx / rl, ry / rl, rz / rl)
        u = (r[1] * f[2] - r[2] * f[1],
             r[2] * f[0] - r[0] * f[2],
             r[0] * f[1] - r[1] * f[0])
        return r, u, f

    def view_matrix(self) -> list[float]:
        """Column-major 4x4 view matrix, ready for OpenGL."""
        r, u, f = self.basis()
        e = self.eye
        return [r[0], u[0], -f[0], 0.0,
                r[1], u[1], -f[1], 0.0,
                r[2], u[2], -f[2], 0.0,
                -(r[0] * e[0] + r[1] * e[1] + r[2] * e[2]),
                -(u[0] * e[0] + u[1] * e[1] + u[2] * e[2]),
                (f[0] * e[0] + f[1] * e[1] + f[2] * e[2]), 1.0]

    def projection_matrix(self, aspect: float) -> list[float]:
        """Column-major 4x4 projection. Orthographic when :attr:`ortho`, which
        is what an engineering view of a car wants — parallel edges stay
        parallel and two wheels on one axle measure the same."""
        aspect = aspect if aspect > 1e-6 else 1.0
        n, fp = self.near, self.far
        if self.ortho:
            h = self.distance * math.tan(self.fov / 2.0)
            w = h * aspect
            return [1.0 / w, 0, 0, 0,
                    0, 1.0 / h, 0, 0,
                    0, 0, -2.0 / (fp - n), 0,
                    0, 0, -(fp + n) / (fp - n), 1.0]
        t = 1.0 / math.tan(self.fov / 2.0)
        return [t / aspect, 0, 0, 0,
                0, t, 0, 0,
                0, 0, (fp + n) / (n - fp), -1.0,
                0, 0, (2 * fp * n) / (n - fp), 0.0]

    # -- gestures --------------------------------------------------------
    def orbit(self, dx: float, dy: float) -> "Camera":
        """Left-drag. Positive ``dx`` turns the model to the right."""
        pitch = self.pitch + dy * ORBIT_PER_PIXEL
        pitch = max(-PITCH_LIMIT, min(PITCH_LIMIT, pitch))
        return replace(self, yaw=self.yaw + dx * ORBIT_PER_PIXEL, pitch=pitch)

    def pan(self, dx: float, dy: float, viewport_height: int = 600) -> "Camera":
        """Right-drag. The target slides in the camera's own plane, and the
        distance it slides per pixel is set by how much world one pixel covers
        at the target — so panning feels the same close up and far away."""
        r, u, _f = self.basis()
        per_pixel = (2.0 * self.distance * math.tan(self.fov / 2.0)
                     / max(1, viewport_height))
        tx = self.target[0] - (r[0] * dx - u[0] * dy) * per_pixel
        ty = self.target[1] - (r[1] * dx - u[1] * dy) * per_pixel
        tz = self.target[2] - (r[2] * dx - u[2] * dy) * per_pixel
        return replace(self, target=(tx, ty, tz))

    def zoom(self, notches: float) -> "Camera":
        """Wheel. Positive notches move the eye towards the target."""
        d = self.distance * (ZOOM_PER_NOTCH ** -notches)
        least = self.radius * NEAR_FACTOR * 2.0
        least = min(least, self.closest) if self.closest > 0.0 else least
        d = max(least, min(self.radius * FAR_FACTOR, d))
        return replace(self, distance=d)

    def frame(self, lo, hi, keep_orientation: bool = True) -> "Camera":
        """Fit a box. ``F`` in the current Explorer, and the same idea: put
        the box's center at the target and back off until it fits the field of
        view. The orientation is kept by default because reframing is a *fix
        my framing* gesture, not a *reset my view* one."""
        center = tuple((lo[i] + hi[i]) / 2.0 for i in range(3))
        span = [max(1e-4, hi[i] - lo[i]) for i in range(3)]
        radius = max(1e-4, math.sqrt(sum(s * s for s in span)) / 2.0)
        distance = radius / max(1e-4, math.tan(self.fov / 2.0)) * 1.05
        out = replace(self, target=center, distance=distance, radius=radius)
        if keep_orientation:
            return out
        return replace(out, yaw=math.radians(35.0), pitch=math.radians(18.0))

    def over(self, lo, hi, aspect: float = 1.5) -> "Camera":
        """The overview of a track: a flat thing, so seen from higher up than
        a model, and from as close as the whole of its box stays in view."""
        out = replace(self.frame(lo, hi, keep_orientation=False), pitch=math.radians(42.0))
        r, u, f = out.basis()
        up = math.tan(self.fov / 2.0)
        across = up * max(0.1, aspect)
        least = 0.0
        for x in (lo[0], hi[0]):
            for y in (lo[1], hi[1]):
                for z in (lo[2], hi[2]):
                    p = (x - out.target[0], y - out.target[1], z - out.target[2])
                    away = sum(a * b for a, b in zip(f, p))
                    least = max(least, abs(sum(a * b for a, b in zip(u, p))) / up - away,
                                abs(sum(a * b for a, b in zip(r, p))) / across - away)
        return replace(out, distance=max(least, 1e-4) * 1.03)

    def around(self, boxes, aspect: float = 1.5,
               keep_orientation: bool = True) -> "Camera":
        """The nearest place from which every one of ``boxes`` is in view.

        For things that stand apart, such as the vehicles of one file: a sphere
        around a street of cars and the airliner behind it is mostly air, and
        backing off until it fits made each car a speck. The eye goes where the
        four sides of the picture touch the outermost corners, and what it
        turns about is in the middle of the picture, among the things most of
        them are near.
        """
        out = self if keep_orientation else replace(
            self, yaw=math.radians(20.0), pitch=math.radians(18.0))
        r, u, f = replace(out, target=(0.0, 0.0, 0.0), distance=1.0).basis()

        def along(axis, point):
            return sum(a * b for a, b in zip(axis, point))
        corners = [(x, y, z) for lo, hi in boxes for x in (lo[0], hi[0])
                   for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        up = math.tan(self.fov / 2.0)
        sides, back = [], float("inf")
        for axis, half in ((r, up * max(0.1, aspect)), (u, up)):
            points = [(along(axis, p), along(f, p)) for p in corners]
            more = max(a - half * d for a, d in points)
            less = max(-a - half * d for a, d in points)
            back = min(back, -(more + less) / (2.0 * half))
            sides.append(points)
        depths = sorted(along(f, lo) + along(f, hi) for lo, hi in boxes)
        middle = depths[len(depths) // 2] / 2.0
        # A little air at the rim, as `frame` leaves.
        distance = max(1e-4, middle - back) * 1.05
        eye, place = middle - distance, []
        for points in sides:        # as much air on the one side as the other
            low, high = min(a for a, _d in points), max(a for a, _d in points)
            for _step in range(40):
                at = (low + high) / 2.0
                off = [(a - at) / max(1e-6, d - eye) for a, d in points]
                low, high = (at, high) if max(off) > -min(off) else (low, at)
            place.append((low + high) / 2.0)
        spans = [max(p[k] for p in corners) - min(p[k] for p in corners)
                 for k in range(3)]
        radius = max(1e-4, math.sqrt(sum(s * s for s in spans)) / 2.0)
        return replace(out, radius=radius, distance=distance, target=tuple(
            place[0] * r[k] + place[1] * u[k] + middle * f[k]
            for k in range(3)))

    def standing(self, eye, direction, lo, hi) -> "Camera":
        """On the road, looking along ``direction`` and a little down it, in
        a scene of which ``lo``/``hi`` is the overview. What the eye turns
        about is a few car lengths ahead."""
        ahead, down = 18.0, 1.4
        out = self.frame(lo, hi, keep_orientation=False)
        return replace(out, target=(eye[0] + direction[0] * ahead, eye[1] - down,
                                    eye[2] + direction[2] * ahead),
                       distance=math.hypot(ahead, down),
                       yaw=math.atan2(-direction[0], -direction[2]),
                       pitch=math.atan2(down, ahead))

    def centered_on(self, point) -> "Camera":
        """Turn about ``point`` from now on. The distance and the direction
        of view are kept, so what was at ``point`` comes to the middle of the
        picture and the picture is otherwise the one it was."""
        return replace(self, target=tuple(float(v) for v in point))

    def looking_at(self, name: str) -> "Camera":
        """A named standard view. The current Explorer's preview offered a top
        and a side projection and nothing else; these are the same two plus the
        four that complete the set, so nothing that could be seen before is
        lost when the fixed projections go away.

        **A view is named for the face of the model it shows, not for where
        the eye sits**, and the four horizontal names were the other way round
        until register row RC-V4. Burnout 3's axes are measured -- 133 of 133
        `LeftIndicators` have x > 0 and front indicators face `(0, 0, +1)`
        (`Reversing/Documentation/GEN23_VEHICLE_TAG_POINTS.md`, sections 2 and
        3) -- so the car's front is +z and its left is +x, and the eye that
        sees the front belongs at +z. *Front* had it at -z and showed the
        rear; *Left* had it at -x and showed the right side. Nothing on screen
        says so, which is why the yaws are pinned to the file's own axle
        centres and indicator arrays now, in
        `srcexplorer/tests/test_view3d_camera.py`, rather than to each other.
        """
        angles = {
            "front":  (0.0, 0.0),
            "back":   (math.radians(180.0), 0.0),
            "left":   (math.radians(90.0), 0.0),
            "right":  (math.radians(-90.0), 0.0),
            "top":    (0.0, PITCH_LIMIT),
            "bottom": (0.0, -PITCH_LIMIT),
            "home":   (math.radians(35.0), math.radians(18.0)),
        }
        yaw, pitch = angles.get(name, angles["home"])
        return replace(self, yaw=yaw, pitch=pitch)


def project(camera: Camera, width: int, height: int):
    """A ``point -> (sx, sy, depth)`` callable for the software path.

    Returned as a closure over the matrices so the per-vertex cost is three
    multiply-adds and no attribute lookups; a software rasterizer calls this
    once per vertex per frame and the difference is measurable.
    """
    view = camera.view_matrix()
    proj = camera.projection_matrix(width / max(1, height))
    hw, hh = width / 2.0, height / 2.0

    def go(p):
        x, y, z = p
        vx = view[0] * x + view[4] * y + view[8] * z + view[12]
        vy = view[1] * x + view[5] * y + view[9] * z + view[13]
        vz = view[2] * x + view[6] * y + view[10] * z + view[14]
        cw = proj[3] * vx + proj[7] * vy + proj[11] * vz + proj[15]
        if cw <= 1e-6:
            return None
        cx = (proj[0] * vx + proj[4] * vy + proj[8] * vz + proj[12]) / cw
        cy = (proj[1] * vx + proj[5] * vy + proj[9] * vz + proj[13]) / cw
        return (hw + cx * hw, hh - cy * hh, vz)

    return go
