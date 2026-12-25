"""EXPLORE surface. The GPU path: the same scene, drawn by the graphics card.

Why this exists when the software renderer already draws everything correctly:
**a track is not a car.** A retail vehicle is around 4,600 triangles and a
software rasterizer handles it. A Burnout track is in the hundreds of
thousands, and no per-triangle Python loop reaches an interactive frame rate on
one — the incumbent's answer was to draw a *sample* of the scene while the
camera moves, which is honest and still means the thing you are dragging is not
the thing you are looking at. A vertex buffer uploaded once and drawn by the
card has no such tradeoff: the whole scene, every frame.

It is the *optional* path on purpose. It is selected when a context creates and
silently falls back otherwise, because a viewport that needs a driver is a
viewport that is sometimes missing, and the software renderer beside it is the
guarantee that never happens. The two implement one protocol and the widget
above them does not know which it got.

Picking is done by drawing the scene a second time into an off-screen buffer
with each placement's index encoded as a color, then reading one pixel. That is
exact — it picks what is actually in front, through a transparent windscreen
and past a hidden object — where a ray cast against triangles would have to
re-derive the depth ordering the card has already computed.
"""
from __future__ import annotations

import math
import struct
import weakref
from dataclasses import dataclass, replace
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import (QColor, QImage, QMatrix4x4, QOpenGLFunctions,
                           QPainter, QSurfaceFormat)
from PySide6.QtOpenGL import (QOpenGLBuffer, QOpenGLFramebufferObject,
                              QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture,
                              QOpenGLVertexArrayObject)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QSizePolicy

from . import overlays, palette
from .camera import Camera

GL_TRIANGLES = 0x0004
GL_LINES = 0x0001
GL_POINTS = 0x0000
GL_UNSIGNED_INT = 0x1405
GL_DEPTH_TEST = 0x0B71
GL_BLEND = 0x0BE2
GL_SRC_ALPHA = 0x0302
GL_ONE_MINUS_SRC_ALPHA = 0x0303
GL_ZERO, GL_ONE = 0, 1
#: The footprint `GLView._along` asks the card for; every card since 2004 has 8.
ANISOTROPY = 8.0
GL_FUNC_ADD, GL_FUNC_REVERSE_SUBTRACT = 0x8006, 0x800B
GL_COLOR_BUFFER_BIT = 0x00004000
GL_DEPTH_BUFFER_BIT = 0x00000100
GL_CULL_FACE = 0x0B44
GL_LEQUAL = 0x0203
GL_LESS = 0x0201
GL_NEVER = 0x0200
GL_ALWAYS = 0x0207
GL_POLYGON_OFFSET_FILL = 0x8037
GL_RGBA = 0x1908
GL_UNSIGNED_BYTE = 0x1401

#: Where a mirrored picture is read (`srcsdk.model.b2reflection`), for the two
#: programs below: the older consoles work it out at each corner, and the Xbox
#: 360 at each pixel.
SKY_PICTURE = """
uniform float u_sky_picture;  // palette.reflects: 1 PlayStation 2, 2 and 3 Xbox, 4 Xbox 360
uniform vec3 u_eye;
uniform vec2 u_right;         // the camera's right axis from above, unit
vec2 sky_picture(vec3 place, vec3 normal) {
    bool twice = u_sky_picture > 1.5 && u_sky_picture < 3.5;
    vec3 away = reflect(normalize(place - u_eye), normal);
    float depth = twice ? 2.0 : 1.0;
    float across = sqrt(away.x * away.x + depth * away.z * away.z);
    if (u_sky_picture > 2.5)
        across *= sqrt(u_right.x * u_right.x + depth * u_right.y * u_right.y);
    float turn = across > 0.0
        ? (away.x * u_right.x + depth * away.z * u_right.y) / across : 0.0;
    return vec2(0.5 + (u_sky_picture > 1.5 ? 0.5 : 0.25) * turn, 0.5 - 0.5 * away.y);
}
"""

VERTEX_SHADER = """
#version 330 core
layout(location = 0) in vec3 in_pos;
layout(location = 1) in vec3 in_normal;
layout(location = 2) in vec2 in_uv;
layout(location = 3) in vec3 in_color;
uniform mat4 u_mvp;
uniform mat4 u_model_view;
uniform vec3 u_vehicle_eye;   // unit direction from the vehicle origin to the eye
uniform vec2 u_reflect_alpha; // decoded reflection coverage: (facing, grazing)
uniform vec2 u_depth_push;    // backdrops only: palette.depth_push
uniform float u_depth_reach;  // palette.BACKDROP_REACH
uniform vec4 u_depth_rows;    // the projection's z and w rows, for that depth
""" + SKY_PICTURE + """
out vec3 v_place;
out vec3 v_outward;
out vec3 v_normal;
out vec3 v_view;
out vec2 v_uv;
out vec3 v_color;
out vec3 v_edge;
out float v_reflect_alpha;
// The light, the reflection, and the corners' shares, times the corner's w.
// Over the pixel's own w they are spread evenly over the screen, as the older
// consoles do it. GLSL has a word for that, `noperspective`, and the OpenGL
// that runs without a card (Mesa 11.2.2) paints black with it where a surface
// goes on behind the eye.
out vec3 v_color_by_w;
out float v_reflect_by_w;
out vec3 v_share_by_w;
// Every pass and the picking program share this transform, so a surface
// drawn twice (an overlay over its base, a reflection over its glass) lands
// on the same depth bit for bit.
invariant gl_Position;
void main() {
    gl_Position = u_mvp * vec4(in_pos, 1.0);
    if (u_depth_push.y > 0.0) {
        // How far the eye is from the plane of this face (SceneData.planes).
        float plane = abs(dot(in_normal, in_pos - u_eye));
        float share = min(u_depth_push.x, u_depth_reach / max(plane, 0.001));
        float z = (u_model_view * vec4(in_pos, 1.0)).z * (1.0 + share) - u_depth_push.y;
        float far = (u_depth_rows.x * z + u_depth_rows.y) / (u_depth_rows.z * z + u_depth_rows.w);
        // Not past the far plane: the horizon must stay in the picture.
        gl_Position.z = max(gl_Position.z, min(far, 0.999999) * gl_Position.w);
    }
    // VU1's per-vertex reflection alpha: grazing - (grazing - facing)(2c - c^2).
    float c = min(1.0, abs(dot(in_normal, u_vehicle_eye)));
    v_reflect_alpha = u_reflect_alpha.y - (u_reflect_alpha.y - u_reflect_alpha.x) * (2.0 * c - c * c);
    v_normal = mat3(u_model_view) * in_normal;
    v_view = (u_model_view * vec4(in_pos, 1.0)).xyz;
    v_uv = u_sky_picture > 0.5 ? sky_picture(in_pos, in_normal) : in_uv;
    v_place = in_pos;
    v_outward = in_normal;
    v_color = in_color;
    v_edge = vec3(0.0);
    v_edge[gl_VertexID % 3] = 1.0;
    v_color_by_w = in_color * gl_Position.w;
    v_reflect_by_w = v_reflect_alpha * gl_Position.w;
    v_share_by_w = v_edge * gl_Position.w;
    gl_PointSize = 3.0;
}
"""

FRAGMENT_SHADER = """
#version 330 core
""" + SKY_PICTURE + """
in vec3 v_place;
in vec3 v_outward;
in vec3 v_normal;
in vec3 v_view;
in vec2 v_uv;
in vec3 v_color;
in vec3 v_edge;
in float v_reflect_alpha;
in vec3 v_color_by_w;
in float v_reflect_by_w;
in vec3 v_share_by_w;
uniform vec4 u_color;
uniform float u_reflect;      // 1: the vehicle reflection overlay pass
uniform vec3 u_reflect_rgb;
uniform sampler2D u_tex;
uniform float u_use_tex;
uniform float u_tex_premultiplied;  // palette.premultiplied
uniform float u_tex_cutout;         // palette.cutouts
uniform float u_fringe;             // palette.draw_passes: what the core left
uniform float u_along;              // ANISOTROPY, or 1 where the card has none
uniform float u_reach;              // palette.WIRE_REACH for a wire, or 0
uniform float u_dim;
uniform vec3 u_ground;
uniform float u_prelit;
uniform float u_lift_light;  // palette.lifted
uniform float u_color_screen;
uniform float u_alpha_mode; // 0: coverage, 1: opaque, 2: cutout
uniform float u_alpha_cutoff;
uniform float u_cull_backfaces;
uniform float u_flat;      // 1.0 when the mesh supplied no normals
uniform float u_selected;
uniform float u_wire;
out vec4 frag;
// palette.display, and back.
vec3 to_display(vec3 c) {
    return mix(12.92 * c, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c));
}
vec3 to_linear(vec3 c) {
    return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c));
}
// palette.cutouts: the shape is the picture's at full size, so the threshold
// rises to one half as the picture shrinks.
float shrunk(vec2 uv) {
    vec2 size = vec2(textureSize(u_tex, 0));
    vec2 dx = dFdx(uv) * size, dy = dFdy(uv) * size;
    float wide = max(dot(dx, dx), dot(dy, dy)), narrow = min(dot(dx, dx), dot(dy, dy));
    float level = 0.5 * log2(max(max(narrow, wide / (u_along * u_along)), 1e-12));
    return u_tex_cutout * clamp(level, 0.0, 1.0);
}
float cutoff_at(vec2 uv) { return mix(u_alpha_cutoff, 0.5, shrunk(uv)); }
// A card shows one part of a picture that holds others. The filter at its edge
// takes in a little of the part beyond, more as the picture shrinks, and a
// hairline stood along the card (`CTY_trunk` on Burnout 2 CSTL). Within a pixel
// of a triangle's edge the picture is read as if one pixel inside it.
vec4 card(vec2 uv) {
    vec2 across = dFdx(uv), down = dFdy(uv);
    vec3 ex = dFdx(v_edge), ey = dFdy(v_edge);
    vec2 inward = vec2(0.0);
    // Twice around, for in a sharp corner one edge pushes out over another.
    for (int k = 0; k < 6; ++k) {
        vec2 slope = vec2(ex[k % 3], ey[k % 3]);
        float steep = length(slope);
        if (steep > 1e-6)
            inward += slope / steep
                * max(1.0 - (v_edge[k % 3] + dot(slope, inward)) / steep, 0.0);
    }
    return textureGrad(u_tex, uv + across * inward.x + down * inward.y, across, down);
}
void main() {
    // A corner behind the eye has a share below nothing. Spread evenly over
    // the screen from there, the light ran past anything the corners hold. The
    // console cuts such a triangle first, in space.
    vec3 share = v_share_by_w * gl_FragCoord.w;
    bool behind = min(min(share.x, share.y), share.z) < -0.0001;
    if (u_cull_backfaces > 0.5 && !gl_FrontFacing) discard;
    if (u_reflect > 0.5) {
        // The base pass's alpha test holds for its reflection too: a texel
        // the base discards gets no reflection either.
        if (u_use_tex > 0.5 && u_alpha_cutoff >= 0.0 && texture(u_tex, v_uv).a < u_alpha_cutoff) discard;
        // (Cs - Cd) * Ad + Cd with Ad the decoded coverage; Cs is the
        // reflection color over palette.reflection_stand_in(clear color).
        vec3 shine = mix(u_reflect_rgb, u_ground, u_dim * 0.62);
        shine = mix(shine, vec3(0.30, 0.62, 0.98), u_selected * 0.35);
        frag = vec4(shine, clamp(behind ? v_reflect_alpha : v_reflect_by_w * gl_FragCoord.w, 0.0, 1.0));
        return;
    }
    if (u_wire > 0.5) {
        vec3 distance = v_edge / max(fwidth(v_edge), vec3(0.000001));
        float edge = min(min(distance.x, distance.y), distance.z);
        if (edge > 0.55) discard;
        vec3 wire = mix(u_color.rgb, vec3(0.42, 0.70, 1.0), u_selected);
        frag = vec4(wire, u_color.a * (1.0 - smoothstep(0.20, 0.55, edge)));
        return;
    }
    // A mesh with no normals is an ordinary case, not an error: model.mesh
    // says so. Its normal comes from the screen-space derivative of the view
    // position instead, which is exactly the flat shade a face winding gives.
    vec3 n = normalize(mix(v_normal, cross(dFdx(v_view), dFdy(v_view)), u_flat));
    // Two lights: a key from above-front and a dim fill from behind, so a
    // surface turned away from the key is dark but never black. A model whose
    // far side is pure black reads as a hole in the geometry.
    float key  = max(dot(n, normalize(vec3(0.35, 0.80, 0.48))), 0.0);
    float fill = max(dot(n, normalize(vec3(-0.4, -0.2, -0.7))), 0.0);
    float lit = 0.52 + 0.55 * key + 0.14 * fill;
    vec2 uv = u_sky_picture > 3.5 ? sky_picture(v_place, v_outward) : v_uv;
    vec4 texel = u_use_tex < 0.5 ? vec4(1.0) : u_alpha_mode == 1.0 ? texture(u_tex, uv) : card(uv);
    if (u_tex_premultiplied > 0.5 && u_use_tex > 0.5)
        texel.rgb /= max(texel.a, 0.0039);
    float least = u_use_tex > 0.5 ? cutoff_at(uv) : 0.0;
    if (u_fringe > 0.5) {
        if (texel.a >= least) discard;
        texel.a *= shrunk(uv);
    } else {
        if (u_alpha_cutoff >= 0.0 && texel.a < least) discard;
        if (u_alpha_mode > 0.5) texel.a = 1.0;
    }
    if (texel.a * u_color.a <= 0.0039) discard;
    vec3 source_color = u_color_screen > 0.5 && !behind ? v_color_by_w * gl_FragCoord.w : v_color;
    vec3 rgb = u_color.rgb * texel.rgb;
    if (u_prelit < 0.5) rgb *= lit;
    else if (u_lift_light < 0.5) rgb *= source_color;
    else rgb = to_display(to_linear(rgb) * max(source_color, vec3(0.0)));
    rgb = mix(rgb, u_ground, u_dim * 0.62);
    rgb = mix(rgb, vec3(0.30, 0.62, 0.98), u_selected * 0.35);
    frag = vec4(rgb, u_color.a * texel.a);
    if (u_reach > 0.0) frag.a *= min(1.0, u_reach / length(v_view));
}
"""

PICK_FRAGMENT = """
#version 330 core
in vec2 v_uv;
uniform vec4 u_color;
uniform float u_cull_backfaces;
uniform sampler2D u_tex;
uniform float u_use_tex;
uniform float u_alpha_mode;
uniform float u_alpha_cutoff;
uniform float u_opacity;
uniform float u_tex_cutout;
uniform float u_along;
out vec4 frag;
// palette.cutouts: the shape is the picture's at full size, so the threshold
// rises to one half as the picture shrinks.
float cutoff_at(vec2 uv) {
    vec2 size = vec2(textureSize(u_tex, 0));
    vec2 dx = dFdx(uv) * size, dy = dFdy(uv) * size;
    float wide = max(dot(dx, dx), dot(dy, dy)), narrow = min(dot(dx, dx), dot(dy, dy));
    float level = 0.5 * log2(max(max(narrow, wide / (u_along * u_along)), 1e-12));
    return mix(u_alpha_cutoff, 0.5, u_tex_cutout * clamp(level, 0.0, 1.0));
}
void main() {
    if (u_cull_backfaces > 0.5 && !gl_FrontFacing) discard;
    // FRAGMENT_SHADER's coverage rule: a texel the display discards (below
    // the alpha cutoff, or no alpha left) is not picked either.
    float a = 1.0;
    if (u_use_tex > 0.5) {
        a = texture(u_tex, v_uv).a;
        if (u_alpha_cutoff >= 0.0 && a < cutoff_at(v_uv)) discard;
        if (u_alpha_mode > 0.5) a = 1.0;
    }
    if (a * u_opacity <= 0.0039) discard;
    frag = u_color;
}
"""


#: An inspection mark is laid out on the screen, not in the world
#: (``palette.MARK_FEW``): a point becomes a disc and a line a band, each never
#: smaller than its least size. Geometry shaders, because a card may draw a
#: line of one width only, and a point of its own choice of sizes.
MARK_VERTEX = """
#version 330 core
layout(location = 0) in vec3 in_pos;
uniform mat4 u_mvp;
out vec3 v_world;
void main() { gl_Position = u_mvp * vec4(in_pos, 1.0); v_world = in_pos; }
"""

MARK_COMMON = """
in vec3 v_world[];
uniform vec2 u_screen;       // the picture, in pixels
uniform float u_world_px;    // palette.world_pixels
uniform vec4 u_size;         // least, most, reach in the world, and the edge
uniform vec3 u_eye;
uniform vec4 u_depth_rows;   // the projection's z and w rows
uniform float u_depth_bias;  // palette.logical_bias, the least it comes nearer
noperspective out vec2 v_at;
flat out vec2 v_shape;       // half the length, and the radius
// A mark lies on the road and faces the eye, so its lower half stands behind
// the road just in front of it. It is compared as near as that road is.
float depth_of(vec4 place, vec3 world, float reach) {
    float least = place.z - u_depth_bias * place.w;
    if (u_depth_rows.z == 0.0) return least;            // drawn without distance
    float far = place.w;
    float above = max(abs(u_eye.y - world.y), 0.02 * far);
    float z = min(far * far * reach / (u_world_px * above), 0.5 * far) - far;
    return min(least, (u_depth_rows.x * z + u_depth_rows.y)
                      / (u_depth_rows.z * z + u_depth_rows.w) * far);
}
void corner(vec2 pixel, float depth, float w, vec2 at) {
    gl_Position = vec4(pixel / (0.5 * u_screen) * w, depth, w);
    v_at = at;
    EmitVertex();
}
"""

MARK_POINTS = """
#version 330 core
layout(points) in;
layout(triangle_strip, max_vertices = 4) out;
""" + MARK_COMMON + """
void main() {
    vec4 place = gl_in[0].gl_Position;
    if (place.w <= 0.0) return;
    float radius = 0.5 * clamp(u_size.z * u_world_px / place.w, u_size.x, u_size.y);
    // One depth for a mark and its edge, or the edge would hide the mark.
    float depth = depth_of(place, v_world[0], radius + 3.0);
    radius += u_size.w;
    float r = radius + 0.5;
    vec2 at = place.xy / place.w * 0.5 * u_screen;
    v_shape = vec2(0.0, radius);
    corner(at + vec2(-r, -r), depth, place.w, vec2(-r, -r));
    corner(at + vec2(r, -r), depth, place.w, vec2(r, -r));
    corner(at + vec2(-r, r), depth, place.w, vec2(-r, r));
    corner(at + vec2(r, r), depth, place.w, vec2(r, r));
    EndPrimitive();
}
"""

MARK_LINES = """
#version 330 core
layout(lines) in;
layout(triangle_strip, max_vertices = 4) out;
""" + MARK_COMMON + """
void main() {
    vec4 a = gl_in[0].gl_Position, b = gl_in[1].gl_Position;
    vec3 wa = v_world[0], wb = v_world[1];
    float near = 0.001;
    if (a.w < near && b.w < near) return;
    if (a.w < near) { float t = (near - a.w) / (b.w - a.w); a = mix(a, b, t); wa = mix(wa, wb, t); }
    if (b.w < near) { float t = (near - b.w) / (a.w - b.w); b = mix(b, a, t); wb = mix(wb, wa, t); }
    vec2 pa = a.xy / a.w * 0.5 * u_screen, pb = b.xy / b.w * 0.5 * u_screen;
    float l = length(pb - pa);
    vec2 along = l > 0.001 ? (pb - pa) / l : vec2(1.0, 0.0), side = vec2(-along.y, along.x);
    float whole = max(l, u_size.y), more = 0.5 * (whole - l);
    float r = u_size.x + u_size.w + 0.5, half_ = 0.5 * whole + r;
    float da = depth_of(a, wa, u_size.x + 3.0), db = depth_of(b, wb, u_size.x + 3.0);
    pa -= along * (more + r); pb += along * (more + r);
    v_shape = vec2(0.5 * whole, u_size.x + u_size.w);
    corner(pa - side * r, da, a.w, vec2(-half_, -r));
    corner(pa + side * r, da, a.w, vec2(-half_, r));
    corner(pb - side * r, db, b.w, vec2(half_, -r));
    corner(pb + side * r, db, b.w, vec2(half_, r));
    EndPrimitive();
}
"""

MARK_FRAGMENT = """
#version 330 core
noperspective in vec2 v_at;
flat in vec2 v_shape;
uniform vec4 u_color;
out vec4 frag;
void main() {
    float d = length(vec2(max(abs(v_at.x) - v_shape.x, 0.0), v_at.y)) - v_shape.y;
    float cover = clamp(0.5 - d, 0.0, 1.0);
    if (cover <= 0.0) discard;
    frag = vec4(u_color.rgb, u_color.a * cover);
}
"""


_GL_PROBES = weakref.WeakKeyDictionary()


def gl_available() -> bool:
    """Probe once per Qt application, rather than create a native helper per file."""
    from PySide6.QtGui import QGuiApplication
    app=QGuiApplication.instance()
    if app is None:return False
    if app not in _GL_PROBES:_GL_PROBES[app]=_probe_gl_context()
    return _GL_PROBES[app]


def _probe_gl_context() -> bool:
    try:
        from PySide6.QtGui import QOffscreenSurface, QOpenGLContext  # noqa: PLC0415
        # 3.3 is what the shaders declare. Below that, fall back rather than
        # fail at first paint with a compile error nobody sees. Asked for as
        # the view asks: a driver may give an older one to who does not.
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        surface = QOffscreenSurface()
        surface.setFormat(fmt)
        surface.create()
        ctx = QOpenGLContext()
        ctx.setFormat(fmt)
        if not ctx.create():
            return False
        ok = ctx.makeCurrent(surface)
        if ok:
            got = ctx.format()
            ctx.doneCurrent()
            return (got.majorVersion(), got.minorVersion()) >= (3, 3)
        return False
    except Exception:                                        # noqa: BLE001
        return False


def expand(positions, normals, indices):
    """``(positions, normals)`` for one index array, flattened.

    **Module level, and the adapter's loop.** This was a closure inside
    :meth:`GLView._upload`, which made it unreachable by anything but a paint
    and made the same arithmetic exist twice once the worker began preparing
    it. It now delegates to ``adapter.tasks_scene.expand_indexed``, so the
    buffers a prepared scene carries and the buffers this fallback builds
    come out of one function and cannot drift apart.

    This is the fallback path: it runs on the UI thread, inside the paint
    handler, for a scene nobody prepared — a fixture, a hand-built
    :class:`~srcexplorer.adapter.tasks_scene.SceneData`, the refresh after a
    texture write. A renderer that could only draw a prepared scene would be
    a renderer with a precondition, and the empty state is what a precondition
    becomes when it is not met.
    """
    from ..adapter import tasks_scene                        # noqa: PLC0415
    buffers = tasks_scene.expand_indexed(positions, normals, indices)
    return buffers.positions, buffers.normals


def buffers_for(data):
    """The three ``(positions, normals)`` pairs to upload for one scene.

    Triangles, lines and points, in that order — the same three channels
    :class:`~srcexplorer.adapter.tasks_scene.SceneData` carries indices for,
    and the order matters because the caller unpacks them positionally into
    three pairs of GL buffers. A channel swapped here would draw a lane graph
    as a point cloud and vice versa, silently.

    **A function rather than four lines inside ``_upload``** so that both
    branches can be asked without a GL context: ``test_scene_prep`` proves the
    prepared payload is taken when it is there and that the in-place expansion
    answers identically when it is not. A branch reachable only from a paint
    handler on a machine with a driver is a branch no suite on this project
    can measure.
    """
    if getattr(data, "prepared", False):
        return ((data.expanded_tris.positions, data.expanded_tris.normals),
                (data.expanded_lines.positions, data.expanded_lines.normals),
                (data.expanded_points.positions, data.expanded_points.normals))
    pos, nor = data.positions, data.normals
    return (expand(pos, nor, data.indices),
            expand(pos, nor, data.line_indices),
            expand(pos, nor, data.point_indices))


@dataclass(frozen=True, eq=False)
class Look:
    """Everything the card is told of one piece before it draws it. Two pieces
    that look the same hold the same object (:meth:`GLView._look`)."""

    kind: str
    equation: str
    #: The material whose picture is sampled, or ``""``.
    picture: str
    color: tuple
    push: tuple
    #: ``(name of the uniform, value)``, all of them numbers. The two about a
    #: picture are only there where one is sampled.
    numbers: tuple
    #: ``palette.reflection_pass``, or ``None``.
    shine: tuple | None


class GLView(QOpenGLWidget, QOpenGLFunctions):
    """Hardware renderer for a :class:`SceneData`, same protocol as SoftView."""

    def __init__(self, tokens: Any, parent=None) -> None:
        QOpenGLWidget.__init__(self, parent)
        QOpenGLFunctions.__init__(self)
        fmt = QSurfaceFormat()
        fmt.setDepthBufferSize(24)
        fmt.setSamples(4)
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        self.setFormat(fmt)
        self._wanted = fmt
        self._tokens = tokens
        self._data = None
        self._camera = Camera()
        self._visible: set[int] = set()
        self._selected: set[int] = set()
        self._mode = "textured"
        self._show_grid = True
        self._show_axes = True
        self._show_volumes = True
        #: The taxonomy's `effects` row, pushed in by the role model. Off
        #: because `roles.DEFAULTS` says HIDDEN (register row RC-V17).
        self._show_markers = False
        self._dimmed: set[int] = set()
        self._interactive = False
        self._colors: dict[str, tuple] = {}
        self._rasters: dict[str, tuple[int, int, bytes]] = {}
        self._textures: dict[str, QOpenGLTexture] = {}
        self._textures_dirty = False
        self._program = None
        self._pick_program = None
        self._u: dict[str, int] = {}
        self._pu: dict[str, int] = {}
        self._vao = None
        self._vbo = None
        self._nbo = None
        self._uvbo = None
        self._cbo = None
        self._lbo = None
        self._lnbo = None
        self._pbo = None
        self._pnbo = None
        self._ready = False
        self._dirty = True
        self._last_ms = 0.0
        self._last_drawn = 0
        self._has_normals = True
        self._overlay = None
        #: The scene's pieces as they lie in the buffer, and their order
        #: (:meth:`_lay_out`, ``palette.DrawOrder``).
        self._pieces: tuple = ()
        self._order = None
        self._forget_looks()
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(240)

    # -- protocol ----------------------------------------------------------
    def set_scene(self, data) -> None:
        ordered = palette.native_depth_batches(data) if data else None
        self._native_depth_batches = ordered
        self._data = data
        self._nearer = palette.coplanar_overlays(data) if data else frozenset()
        self._order = None
        self._set_pieces(data.batches if data else ())
        self._colors = palette.material_colors(data) if data else {}
        self._rasters = {}
        self._textures_dirty = True
        self._visible = palette.default_visible(data) if data else set()
        self._dimmed = set()
        self._selected = set()
        self._dirty = True
        self.update()

    def set_rasters(self, rasters) -> None:
        self._rasters = dict(rasters)
        self._textures_dirty = True
        self.update()

    def set_camera(self, camera: Camera) -> None:
        self._camera = camera
        self.update()

    def set_visible(self, parts: set[int]) -> None:
        self._visible = set(parts)
        self.update()

    def set_dimmed(self, parts: set[int]) -> None:
        """Which placements draw dimmed. Decided by the role model, never
        here: one vocabulary (register row RC-V7)."""
        self._dimmed = set(parts)
        self.update()

    def set_selection(self, parts: set[int]) -> None:
        self._selected = set(parts)
        self.update()

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self.update()

    def set_light_lift(self, on: bool) -> None:
        """Brighten baked light for viewing (``palette.lifted``)."""
        self._lift_light = bool(on)
        self.update()

    def set_overlays(self, grid=None, axes=None, volumes=None,
                     markers=None) -> None:
        """The four drawn decorations. **Dimming is not one of them** --
        it is a property of the role model and arrives through
        :meth:`set_dimmed` (register row RC-V7). ``markers`` are the effect
        points of a car, drawn by :meth:`_draw_effect_points`;
        ``test_card_views`` runs this renderer."""
        if grid is not None:
            self._show_grid = grid
        if axes is not None:
            self._show_axes = axes
        if volumes is not None:
            self._show_volumes = volumes
        if markers is not None:
            self._show_markers = markers
        self.update()

    def set_interactive(self, on: bool) -> None:
        # The GPU draws the whole scene either way; there is nothing to trade.
        # The flag is kept so the two renderers share one protocol.
        self._interactive = on

    @property
    def last_frame_ms(self) -> float:
        return self._last_ms

    @property
    def last_drawn(self) -> int:
        return self._last_drawn

    def budget(self) -> int:
        return 1 << 30

    # -- what is known of the pieces ---------------------------------------
    def _set_pieces(self, pieces) -> None:
        self._pieces = tuple(pieces)
        # Identity, not position, because the draw rows hand back batches.
        self._overlay_batches = {id(self._pieces[i]) for i in self._nearer}
        self._order = None
        self._forget_looks()

    def _forget_looks(self) -> None:
        #: What the looks were worked out for; ``id`` of a piece and its look;
        #: the looks themselves; the runs of each phase; and the marks.
        self._looked_at: tuple = ()
        self._looks: dict = {}
        self._shared: dict = {}
        self._runs: dict = {}
        self._mark_runs = None

    def _keep_order(self) -> None:
        """Have the order, and no look that something has changed since. Asked
        for each picture, so nothing that sets a mode, a selection, a paint, or
        a theme has to say so."""
        if self._order is None or self._order.data is not self._data:
            self._order = palette.DrawOrder(self._data, batches=self._pieces)
            self._forget_looks()
        now = (self._selected, self._dimmed, self._tokens, self._mode, self._colors,
               self._textures, getattr(self, "_cutouts", None),
               getattr(self, "_premultiplied", None), self._uvbo)
        was = self._looked_at
        if len(now) != len(was) or any(a is not b for a, b in zip(now[2:], was[2:])):
            self._forget_looks()
        elif now[0] is not was[0] or now[1] is not was[1]:
            # A selection or a dimming changes the look of its own parts alone.
            changed = (now[0] ^ was[0]) | (now[1] ^ was[1])
            for b in self._pieces if changed else ():
                if b.part in changed:
                    self._looks.pop((id(b), False), None)
                    self._looks.pop((id(b), True), None)
            self._runs, self._mark_runs = {}, None
        self._looked_at = now

    def _lay_out(self, data) -> list:
        """``[(start, count)]``: the triangle vertices in the order they go to
        the card, that of the picture (``palette.DrawOrder.sequence``), so that
        pieces drawn one after the other can be drawn at once.

        ``[]`` where the order stays that of the scene: where one is stated
        for every piece, or the pieces do not cover each vertex once."""
        self._set_pieces(data.batches)
        if self._native_depth_batches is not None:
            return []
        spans = sorted((b.start, b.count) for b in data.batches if b.kind == "tri")
        at = 0
        for start, count in spans:
            if start != at or count % 3:
                return []
            at += count
        if at != len(data.indices):
            return []
        pieces, moves, at = list(data.batches), [], 0
        for position in palette.DrawOrder(data).sequence():
            b = pieces[position]
            if moves and moves[-1][0] + moves[-1][1] == b.start:
                moves[-1] = (moves[-1][0], moves[-1][1] + b.count)
            else:
                moves.append((b.start, b.count))
            if b.start != at:
                pieces[position] = replace(b, start=at)
            at += b.count
        self._set_pieces(pieces)
        return moves

    # -- GL ----------------------------------------------------------------
    def initializeGL(self) -> None:                          # noqa: N802
        self.initializeOpenGLFunctions()
        # QOpenGLWidget can lose its context when its document is replaced.
        # Texture objects must be destroyed while the context that created
        # them is current, before Qt tears that context down.
        context = self.context()
        if context is not None:
            context.aboutToBeDestroyed.connect(self.release_gl)
        self._program = QOpenGLShaderProgram(self)
        self._program.addShaderFromSourceCode(
            QOpenGLShader.ShaderTypeBit.Vertex, VERTEX_SHADER)
        self._program.addShaderFromSourceCode(
            QOpenGLShader.ShaderTypeBit.Fragment, FRAGMENT_SHADER)
        if not self._program.link():
            self._program = None
            return
        self._pick_program = QOpenGLShaderProgram(self)
        self._pick_program.addShaderFromSourceCode(
            QOpenGLShader.ShaderTypeBit.Vertex, VERTEX_SHADER)
        self._pick_program.addShaderFromSourceCode(
            QOpenGLShader.ShaderTypeBit.Fragment, PICK_FRAGMENT)
        self._pick_program.link()
        self._mark_programs = {}
        for kind, shape in (("point", MARK_POINTS), ("line", MARK_LINES)):
            made = QOpenGLShaderProgram(self)
            for stage, text in ((QOpenGLShader.ShaderTypeBit.Vertex, MARK_VERTEX),
                                (QOpenGLShader.ShaderTypeBit.Geometry, shape),
                                (QOpenGLShader.ShaderTypeBit.Fragment, MARK_FRAGMENT)):
                made.addShaderFromSourceCode(stage, text)
            if made.link():
                self._mark_programs[kind] = (made, {
                    name: made.uniformLocation(name) for name in (
                        "u_mvp", "u_screen", "u_world_px", "u_size", "u_eye",
                        "u_depth_rows", "u_depth_bias", "u_color")})
        self._vao = QOpenGLVertexArrayObject(self)
        self._vao.create()
        # PySide6's ``setUniformValue`` binds only the integer-location
        # overloads, so every name is resolved once here rather than per draw
        # call — which is also where you want it: a track issues thousands of
        # draws per frame and a string lookup in each is measurable.
        self._u = {name: self._program.uniformLocation(name)
                   for name in ("u_mvp", "u_model_view", "u_color", "u_flat",
                                "u_selected", "u_tex", "u_use_tex", "u_dim",
                                "u_ground", "u_wire", "u_prelit", "u_lift_light", "u_tex_premultiplied", "u_tex_cutout", "u_fringe", "u_along", "u_reach", "u_color_screen", "u_alpha_mode", "u_alpha_cutoff", "u_cull_backfaces",
                                "u_reflect", "u_reflect_rgb", "u_reflect_alpha", "u_vehicle_eye",
                                "u_depth_push", "u_depth_reach", "u_depth_rows",
                                "u_sky_picture", "u_eye", "u_right")}
        self._pu = {name: self._pick_program.uniformLocation(name)
                    for name in ("u_mvp", "u_model_view", "u_color", "u_cull_backfaces",
                                 "u_tex", "u_use_tex", "u_alpha_mode", "u_alpha_cutoff", "u_opacity", "u_tex_cutout", "u_along",
                                 "u_depth_push", "u_depth_reach", "u_depth_rows", "u_eye")}
        self._ready = True

    def _destroy_scene(self) -> None:
        """The textures and the buffers. The context is current."""
        for texture in self._textures.values():
            texture.destroy()
        self._textures.clear()
        for name in ("_vbo", "_nbo", "_uvbo", "_cbo", "_lbo", "_lnbo", "_lcbo", "_pbo",
                     "_pnbo"):
            buf = getattr(self, name, None)
            if buf is not None:
                buf.destroy()
                setattr(self, name, None)

    def event(self, event) -> bool:
        # Qt takes the sample count out of the format once the view has a
        # context. A second one, after a trip to full screen or after the
        # page was let go, drew every edge as steps.
        if self.context() is None and \
                self.format().samples() != self._wanted.samples():
            self.setFormat(self._wanted)
        return super().event(event)

    def let_go(self) -> None:
        """Give back what the scene takes, here and on the card. The widget
        stays as it is and draws the next scene it is given."""
        if self.context() is not None:
            self.makeCurrent()
            try:
                self._destroy_scene()
            finally:
                self.doneCurrent()
        self.set_scene(None)

    def release_gl(self) -> None:
        """Release objects owned by this widget while its GL context lives."""
        if self.context() is None:
            return
        self.makeCurrent()
        try:
            self._destroy_scene()
            if self._vao is not None:
                self._vao.destroy()
                self._vao = None
            self._ready = False
            self._dirty = True
            self._textures_dirty = True
        finally:
            self.doneCurrent()

    def _upload(self) -> None:
        """Expand the indexed buffers into flat vertex arrays and upload them.

        **Why expanded rather than indexed.** PySide6 binds ``glDrawElements``
        with an integer ``indices`` parameter that it will not accept as a byte
        offset into a bound element buffer, so drawing one batch out of a
        shared index buffer is not expressible through this binding. Expanding
        costs memory — three vertices per triangle instead of an average of
        about one and a half — and buys a draw call that is one
        ``glDrawArrays(mode, first, count)`` with plain integers. On the
        largest subject this project has — a retail Burnout 2 track:
        ``FWYL.PSW``, 408,221 triangles, measured — the expanded arrays are
        29.4 MB, which is
        nothing to a card and would have been the wrong trade only if it were
        not.

        A batch's ``start``/``count`` are positions in the index array, so after
        expansion they are positions in the vertex array. The triangles are then
        laid out in the order of the picture (:meth:`_lay_out`), and the view
        keeps its own batches that say where each one went; the lines and the
        points stay where they are.

        **The expansion itself is no longer done here when the worker already
        did it** (register row D-3). Every index was walked in pure Python
        inside this method, which ``paintGL`` calls — measured 0.453 s for the
        three channels of retail ``FWYL.PSW`` (408,221 triangles) and 0.004 s
        for ``CAR1.BGV``. A scene that arrives
        ``prepared`` carries the same buffers, built on the worker while the
        window stayed live, and what is left on the UI thread is allocating
        and filling the GL buffers — which is the one part of this that must
        be here, because a ``QOpenGLBuffer`` belongs to the context.
        """
        data = self._data
        if not self._ready or data is None or self._program is None:
            return
        self._vao.bind()
        for name in ("_vbo", "_nbo", "_uvbo", "_cbo", "_lbo", "_lnbo", "_lcbo", "_pbo", "_pnbo"):
            buf = getattr(self, name, None)
            if buf is not None:
                buf.destroy()
                setattr(self, name, None)

        nor = data.normals

        moves = self._lay_out(data)

        def make(arr, wide=0):
            """``wide`` numbers to a vertex, where the triangles are laid out."""
            if not arr:
                return None
            buf = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            buf.create(); buf.bind()
            if wide and moves:
                held = memoryview(arr)
                raw = b"".join([held[start * wide:(start + count) * wide]
                                for start, count in moves])
            else:
                raw = arr.tobytes()
            buf.allocate(raw, len(raw))
            return buf

        (tp, tn), (lp, ln), (pp, pn) = buffers_for(data)
        planes = getattr(data, "planes", None)
        if planes and tn:
            from array import array                          # noqa: PLC0415
            tn = array("f", tn)                             # the scene keeps its own
            for start, faces in planes.items():
                tn[start * 3:start * 3 + len(faces)] = faces
        self._vbo, self._nbo = make(tp, 3), make(tn, 3)
        colors = getattr(data, "colors", ())
        if colors:
            from array import array
            expanded = getattr(data, "expanded_colors", ())
            if not data.prepared:
                expanded = array("f")
                for vertex in data.indices:
                    expanded.extend(colors[vertex * 3:vertex * 3 + 3])
            self._cbo = make(expanded, 3)
        if data.uvs:
            uv = (data.expanded_uvs if data.prepared else
                  self._expand_uvs(data.uvs, data.indices))
            self._uvbo = make(uv, 2)
        self._lbo, self._lnbo = make(lp), make(ln)
        if colors and self._lbo is not None:
            from array import array
            along = array("f")
            for vertex in data.line_indices:
                along.extend(colors[vertex * 3:vertex * 3 + 3])
            self._lcbo = make(along)
        self._pbo, self._pnbo = make(pp), make(pn)
        # A scene whose meshes supplied no normals is an ordinary case; the
        # fragment shader flat-shades from the view-space derivative instead.
        self._has_normals = any(nor[:min(len(nor), 3000)])
        self._vao.release()
        self._dirty = False

    def _feed(self, place, normal=None, uv=None, color=None) -> None:
        """Point every vertex attribute at its buffer, or turn it off.

        All four, unless the draw before was fed the same. One left on from
        the scene before still names a buffer that scene took with it, and the
        card's driver then read the first bytes of memory: a track followed by
        a file of points alone (*Only this file* on lanes, starts, or props)
        ended the program (2026-12-24)."""
        fed = place, normal, uv, color
        if self._fed is not None and all(a is b for a, b in zip(fed, self._fed)):
            return
        self._fed = fed
        for slot, buf, wide in ((0, place, 3), (1, normal, 3), (2, uv, 2),
                                (3, color, 3)):
            if buf is None:
                self._program.disableAttributeArray(slot)
                continue
            buf.bind()
            self._program.enableAttributeArray(slot)
            self._program.setAttributeBuffer(slot, 0x1406, 0, wide)  # GL_FLOAT
        if color is None:
            self.glVertexAttrib3f(3, 1.0, 1.0, 1.0)

    def _bind_pair(self, vbo, nbo) -> bool:
        """Feed the triangles, the lines, or the points of the scene."""
        if vbo is None:
            return False
        faces, lines = vbo is self._vbo, vbo is self._lbo
        self._feed(vbo, nbo, self._uvbo if faces else None,
                   self._cbo if faces else
                   getattr(self, "_lcbo", None) if lines else None)
        return True

    @staticmethod
    def _expand_uvs(uvs, indices):
        from array import array                              # noqa: PLC0415
        out = array("f")
        for vertex in indices:
            out.extend(uvs[vertex * 2:vertex * 2 + 2])
        return out

    def _upload_textures(self) -> None:
        """Create GL objects only while this widget's context is current."""
        if not self._textures_dirty:
            return
        for texture in self._textures.values():
            texture.destroy()
        self._textures = {}
        self._cutouts = palette.cutouts(self._data)
        rasters = {name: (width, height, palette.cut_alpha(rgba, self._cutouts[name])
                          if name in self._cutouts else rgba)
                   for name, (width, height, rgba) in self._rasters.items()}
        self._premultiplied = palette.premultiplied(self._data, rasters)
        for name, (width, height, rgba) in rasters.items():
            if width < 1 or height < 1 or len(rgba) != width * height * 4:
                continue
            image = QImage(rgba, width, height, width * 4,
                           QImage.Format.Format_RGBA8888).copy()
            if name in self._premultiplied:
                # Kept premultiplied through filtering and mip levels, so the
                # color of a texel that is not there never reaches an edge.
                # The bytes are labeled straight again: QOpenGLTexture would
                # otherwise convert them back.
                image = image.convertToFormat(
                    QImage.Format.Format_RGBA8888_Premultiplied)
                image = QImage(bytes(image.constBits()), width, height,
                               image.bytesPerLine(),
                               QImage.Format.Format_RGBA8888).copy()
            texture = QOpenGLTexture(
                image, QOpenGLTexture.MipMapGeneration.GenerateMipMaps)
            # Per axis, as the scene declares it (palette.texture_wrap);
            # repeat where it declares nothing, as before.
            wrap = {"repeat": QOpenGLTexture.WrapMode.Repeat,
                    "mirror": QOpenGLTexture.WrapMode.MirroredRepeat,
                    "clamp": QOpenGLTexture.WrapMode.ClampToEdge}
            s_mode, t_mode = palette.texture_wrap(self._data, name)
            texture.setWrapMode(QOpenGLTexture.CoordinateDirection.DirectionS, wrap[s_mode])
            texture.setWrapMode(QOpenGLTexture.CoordinateDirection.DirectionT, wrap[t_mode])
            texture.setMinificationFilter(QOpenGLTexture.Filter.LinearMipMapLinear)
            texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
            if self._along() > 1.0:
                texture.setMaximumAnisotropy(ANISOTROPY)
            self._textures[name] = texture
        self._textures_dirty = False

    def paintGL(self) -> None:                               # noqa: N802
        """One frame: the card draws the scene, ``QPainter`` draws the rest.

        The two are interleaved through ``beginNativePainting`` /
        ``endNativePainting`` rather than simply sequenced. ``QPainter`` on a
        ``QOpenGLWidget`` keeps its own GL state, and raw calls issued outside
        that bracket either corrupt it or are silently discarded — which is
        what happened first: the grid and the axis triad were painted after
        the scene, and nothing appeared.
        """
        import time                                          # noqa: PLC0415
        t0 = time.perf_counter()
        # Whatever drew since the last picture left the card as it liked.
        self._worn = self._fed = None
        # A clean start whatever an interrupted pass left behind: glClear
        # honors the color and depth masks, so a mask left off would leave
        # the previous frame on screen. The depth-only pass's offset is set
        # once per frame here and only enabled around that pass.
        self.glColorMask(True, True, True, True)
        self.glDepthMask(True)
        self.glDisable(GL_POLYGON_OFFSET_FILL)
        self.glPolygonOffset(*palette.BLEND_DEPTH_OFFSET)
        bg = QColor(self._tokens.surface.sunken)
        self.glClearColor(bg.redF(), bg.greenF(), bg.blueF(), 1.0)
        self.glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        data = self._data
        if not self._ready or self._program is None or data is None:
            return
        if self._dirty:
            self._upload()
        self._upload_textures()
        # **Not ``self._vbo is None``.** A scene with no triangles still has
        # something to draw: 77 placements and 6,790 points, measured on
        # ``EU21.SGD``. Bailing out on the absence of a *triangle* buffer is
        # how a lane graph became a blank rectangle — the same defect one
        # layer down from where the first proof of concept had it.
        if (self._vbo is None and self._lbo is None and self._pbo is None
                and not self._data.volumes):
            return
        self.glEnable(GL_DEPTH_TEST)
        self.glDepthFunc(GL_LEQUAL)
        self.glEnable(GL_BLEND)
        self._equation = None
        self._apply_equation("")

        mvp = self._mvp()
        model_view = self._model_view()
        self._program.bind()
        self._vao.bind()
        self._program.setUniformValue(self._u["u_mvp"], mvp)
        self._program.setUniformValue(self._u["u_model_view"], model_view)
        self.glUniform1f(self._u["u_flat"],
                         0.0 if self._has_normals else 1.0)
        self._program.setUniformValue(self._u["u_tex"], 0)
        ground = QColor(self._tokens.surface.sunken)
        self._program.setUniformValue(self._u["u_ground"],
                                      ground.redF(), ground.greenF(),
                                      ground.blueF())
        # The reflection pass sets its own eye direction per placement
        # (palette.reflection_eye); this default is the world origin's.
        self._program.setUniformValue(self._u["u_vehicle_eye"],
                                      *palette.reflection_eye(None, self._camera.eye))
        self.glUniform1f(self._u["u_reflect"], 0.0)
        self._program.setUniformValue(self._u["u_depth_rows"], *self._depth_rows())
        self.glUniform1f(self._u["u_along"], self._along())
        eye, (across, _up, _ahead) = self._camera.eye, self._camera.basis()
        self._program.setUniformValue(self._u["u_eye"], *(float(c) for c in eye))
        self.glUniform1f(self._u["u_depth_reach"], palette.BACKDROP_REACH)
        flat = math.hypot(across[0], across[2]) or 1.0
        self._program.setUniformValue(self._u["u_right"], across[0] / flat, across[2] / flat)
        self.glUniform1f(self._u["u_lift_light"],
                         float(getattr(self, "_lift_light", False)))
        drawn = self._draw_batches(self._program)
        self._apply_equation("")
        self.glUniform1f(self._u["u_prelit"], 0.0)
        drawn += self._draw_overlays()
        drawn += self._draw_effect_points()
        self._vao.release()
        self._program.release()
        # The picture is whole, whatever was mixed into it. Qt lays it over the
        # page by its own alpha, and each see-through surface takes from that:
        # a white page came through the panes, past what a color byte holds.
        self.glColorMask(False, False, False, True)
        self.glClearColor(0.0, 0.0, 0.0, 1.0)
        self.glClear(GL_COLOR_BUFFER_BIT)
        self.glColorMask(True, True, True, True)
        self._last_drawn = drawn
        self._last_ms = (time.perf_counter() - t0) * 1000.0

    def _draw_batches(self, program) -> int:
        """Opaque first, then transparent back to front, then overlays.

        The order matters and is not cosmetic: a windscreen drawn before the
        dashboard behind it writes depth and erases the dashboard. Sorting by
        the placement's distance from the eye is enough here because a car's
        transparent surfaces do not interpenetrate. A track's streamed world
        states its own submission order instead, and both lists follow it
        where it does, with each ranked blended batch's authored depth write
        (palette.draw_rows); logical inspection lines and points come last,
        depth-tested with their bias (palette.overlay_batches).
        """
        data = self._data
        kept = getattr(self, "_pieces", None) is not None
        if kept:
            self._keep_order()
            parts, materials = self._order.parts, self._order.materials
        else:                           # a stand-in: the plain rows, one by one
            parts = {p.index: p for p in data.parts}
            materials = {m.name: m for m in data.materials}
        drawn = 0
        ground = QColor(self._tokens.surface.sunken)
        ground_rgb = (ground.redF(), ground.greenF(), ground.blueF())
        ordered = getattr(self, '_native_depth_batches', None)
        if ordered is not None:
            # An explicit complete sequence is consumed identically by color
            # drawing and picking; no distance/phase regrouping is permitted.
            try:
                for b in ordered:
                    if b.part in self._visible:
                        part = parts[b.part]
                        self._apply_depth_state(part, True)
                        drawn += self._draw_one(program, b, part, palette.part_opacity(part),
                            ground_rgb, material=materials.get(b.material))
            finally:
                self.glDepthMask(True)
                self.glDepthFunc(GL_LEQUAL)
            return drawn
        sky = palette.sky_batches(data, self._visible, self._camera)
        if sky and kept:
            wanted = {b.part for b in sky}
            sky = [b for b in self._pieces if b.kind == "tri" and b.part in wanted]
        if sky:
            drawn += self._draw_sky(program, sky, parts, materials, ground_rgb)
        # Each row's depth mask, and any authored depth-only pass after it,
        # come from palette.draw_rows, which picking walks too.
        current = None
        # A picture's shape is only there to redraw where pictures are drawn.
        shapes = (getattr(self, "_cutouts", ())
                  if getattr(self, "_mode", "") in ("textured", "shaded") else ())
        faint = False
        rows = (self._rows(shapes, ground_rgb) if kept else
                [(*row[1:], None, id(row[1]) in getattr(self, "_overlay_batches", ()))
                 for row in palette.draw_passes(
                     data, self._visible, self._camera.eye, materials, shapes)])
        for b, part, alpha, write, depth_pass, fringe, look, nearer in rows:
            if fringe is not faint:
                self.glUniform1f(self._u["u_fringe"], 1.0 if fringe else 0.0)
                faint = fringe
            if write is not current:
                self.glDepthMask(write)
                self._depth_write = current = write
            if nearer:
                # An authored overlay lies on its base; compared a hair
                # nearer the eye so the two do not fight for the pixel.
                self.glPolygonOffset(*palette.OVERLAY_DEPTH_OFFSET)
                self.glEnable(GL_POLYGON_OFFSET_FILL)
            drawn += self._draw_one(program, b, part, alpha, ground_rgb,
                                    material=materials.get(b.material), look=look)
            if nearer:
                self.glDisable(GL_POLYGON_OFFSET_FILL)
                self.glPolygonOffset(*palette.BLEND_DEPTH_OFFSET)
            if depth_pass:
                self._write_depth(b)
        if faint:
            self.glUniform1f(self._u["u_fringe"], 0.0)
        self.glDepthMask(True)
        self._depth_write = True
        self.glDepthFunc(GL_LEQUAL)
        # The wires over a road darken what is behind them, and are often the
        # last thing drawn: the lanes after them came out black (2026-12-24).
        self._apply_equation("")
        marks = (self._marks() if kept else palette.mark_runs(
            palette.overlay_batches(data, self._visible),
            getattr(self, "_selected", ()), getattr(self, "_dimmed", ())))
        if marks:
            # Logical inspection lines/points lie on the surfaces they
            # describe; depth-tested as they are, they lose to those surfaces
            # on a share of their pixels. Drawn last, still depth-tested but
            # nearer the eye, without writing depth; occluded lanes stay
            # hidden.
            self.glDepthMask(False)
            try:
                # Every edge first: among thousands of nodes side by side, the
                # edge of the next one covered the color of the last.
                for edge in (True, False):
                    for kind, start, count, rgb, size, alpha in marks:
                        done = self._draw_mark(
                            kind, self._lbo if kind == "line" else self._pbo,
                            start, count, rgb, size, alpha, edge)
                        drawn += 0 if edge else done
            finally:
                program.bind()
                self.glDepthMask(True)
        return drawn

    def _rows(self, shapes, ground_rgb) -> list:
        """``palette.draw_passes`` for this picture, each row with its look and
        whether it lies on another surface, and each run of rows as one.

        A run is rows that follow each other in the picture, lie side by side
        in the buffer, and look the same. The card draws the triangles of one
        call in their order, so the picture is the same to the pixel; and that
        is why a see-through piece that writes its depth after its color
        stays by itself, or it would no longer hide the next."""
        rows = []
        for phase, fixed, loose in self._order.phases(
                self._visible, self._camera.eye, shapes):
            runs = self._runs.get(phase)
            if runs is None or runs[0] is not fixed:
                runs = self._runs[phase] = fixed, self._joined(fixed, ground_rgb)
            rows += runs[1]
            rows += self._joined(loose, ground_rgb)
        return rows

    def _joined(self, rows, ground_rgb) -> list:
        out, last = [], None
        for _phase, b, part, alpha, write, depth_pass, fringe in rows:
            look = self._look(b, part, alpha, ground_rgb)
            nearer = id(b) in self._overlay_batches
            if (last is not None and last[6] is look and last[3] is write
                    and last[5] is fringe and last[7] is nearer
                    and not depth_pass and not last[4] and look.shine is None
                    and last[0].start + last[0].count == b.start):
                last[0] = replace(last[0], count=last[0].count + b.count)
                continue
            last = [b, part, alpha, write, depth_pass, fringe, look, nearer]
            out.append(last)
        return out

    def _marks(self) -> list:
        """``palette.mark_runs`` of what is shown."""
        if self._mark_runs is None or self._mark_runs[0] is not self._visible:
            self._mark_runs = self._visible, palette.mark_runs(
                palette.marks_in_order(row for row in self._order.marks
                                        if row[0].part in self._visible),
                self._selected, self._dimmed)
        return self._mark_runs[1]

    def _draw_mark(self, kind, vbo, start, count, rgb, size, alpha=1.0,
                   edge=False) -> int:
        """Points or lines as marks of a size on the screen, or the dark edge
        that goes under them."""
        program, slots = self._mark_programs.get(kind, (None, None))
        if program is None or vbo is None:
            return 0
        # The screen's: asked of this widget, which is QOpenGLFunctions too, the
        # binding ends the program.
        dots = self.screen().devicePixelRatio()
        wide, high = self.width() * dots, self.height() * dots
        program.bind()
        program.setUniformValue(slots["u_mvp"], self._mvp())
        program.setUniformValue(slots["u_screen"], float(wide), float(high))
        self.glUniform1f(slots["u_world_px"], palette.world_pixels(self._camera, high))
        least, most = (size if kind == "point" else (palette.MARK_LINE, palette.MARK_LEAST))
        program.setUniformValue(slots["u_size"], least * dots, most * dots, palette.MARK_REACH,
                                palette.MARK_RIM * dots if edge else 0.0)
        program.setUniformValue(slots["u_eye"], *(float(c) for c in self._camera.eye))
        program.setUniformValue(slots["u_depth_rows"], *self._depth_rows())
        self.glUniform1f(slots["u_depth_bias"], palette.logical_bias(self._camera))
        program.setUniformValue(slots["u_color"], *(float(c) for c in (
            palette.MARK_EDGE if edge else rgb)), float(alpha))
        self._worn = None               # another program's uniforms are set now
        self._feed(vbo)
        self.glDrawArrays(GL_LINES if kind == "line" else GL_POINTS, start, count)
        return count // 2 if kind == "line" else count

    def _draw_effect_points(self) -> int:
        """The points a car states for its smoke, sparks, and lights. Most lie
        under its skin: what the car hides is drawn too, fainter."""
        from array import array                              # noqa: PLC0415
        rows = getattr(getattr(self._data, "markers", None), "rows", ())
        if not self._show_markers or not rows:
            return 0
        drawn = 0
        lines = overlays.marker_normal_segments(self._data)
        for kind, spots in (("line", [p for a, b, _k in lines for p in (a, b)]),
                            ("point", [m.position for m in rows])):
            if not spots:
                continue
            raw = array("f", [float(c) for p in spots for c in p]).tobytes()
            vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            vbo.create(); vbo.bind()
            vbo.allocate(raw, len(raw))
            self.glDepthMask(False)
            for hidden in (True, False):
                (self.glDisable if hidden else self.glEnable)(GL_DEPTH_TEST)
                for edge in (True, False):
                    drawn = self._draw_mark(
                        kind, vbo, 0, len(spots), palette.EFFECT_POINTS,
                        palette.MARK_FEW_SIZE, 0.45 if hidden else 1.0, edge)
            self.glDepthMask(True)
            vbo.destroy()
        self._program.bind()
        return drawn

    def _draw_sky(self, program, batches, parts, materials, ground_rgb) -> int:
        """The dome around the eye, before the world and behind all of it."""
        around = QMatrix4x4()
        around.translate(*self._camera.eye)
        around.scale(palette.sky_scale(self._camera))
        program.setUniformValue(self._u["u_mvp"], self._mvp() * around)
        self.glUniform1f(self._u["u_lift_light"], 0.0)
        self.glDepthMask(False)
        self.glDisable(GL_DEPTH_TEST)
        drawn = 0
        try:
            for b in batches:
                part = parts.get(b.part)
                drawn += self._draw_one(program, b, part, palette.part_opacity(part),
                                        ground_rgb, material=materials.get(b.material),
                                        both_sides=True)
        finally:
            self.glEnable(GL_DEPTH_TEST)
            self.glDepthMask(True)
            self.glUniform1f(self._u["u_lift_light"],
                             float(getattr(self, "_lift_light", False)))
            program.setUniformValue(self._u["u_mvp"], self._mvp())
        return drawn

    def _samples_texture(self, b, part) -> bool:
        """Whether this batch samples its texture: the one rule display and
        picking share, so their alpha coverage is the same."""
        return (b.kind == "tri" and self._mode in ("textured", "shaded")
                and (b.has_uvs and self._uvbo is not None or palette.reflects(part) > 0.0)
                and b.material in self._textures and palette.samples_texture(part))

    def _write_depth(self, b) -> None:
        """A blended batch's authored depth write, after its color: the same
        triangles again with color writes off, depth writes on, and the depth
        pushed back by :data:`palette.BLEND_DEPTH_OFFSET` (set once per frame
        in paintGL). The buffers and uniforms of the color draw stay bound, so
        nothing is re-bound and alpha-discarded texels write nothing."""
        if self._vbo is None:
            return
        self.glColorMask(False, False, False, False)
        self.glDepthMask(True)
        self.glEnable(GL_POLYGON_OFFSET_FILL)
        try:
            self.glDrawArrays(GL_POINTS if getattr(self, "_mode", "") == "points" else GL_TRIANGLES,
                              b.start, b.count)
        finally:
            self.glDisable(GL_POLYGON_OFFSET_FILL)
            self.glColorMask(True, True, True, True)
            self.glDepthMask(getattr(self, "_depth_write", True))

    def _apply_equation(self, word: str) -> None:
        """The file's own blend (palette.equation): a wire darkens what is
        behind it, a light glow adds to it, anything else mixes."""
        if word == self._equation:
            return
        self._equation = word
        self.glBlendEquationSeparate(
            GL_FUNC_REVERSE_SUBTRACT if word == "subtract" else GL_FUNC_ADD, GL_FUNC_ADD)
        if word:
            # The widget's own alpha stays as it is.
            self.glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE, GL_ZERO, GL_ONE)
        else:
            self.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)

    def _apply_depth_state(self, part, default_write):
        # Unknown and unsupported draws restore the ordinary viewer policy;
        # an explicit state from the previous part must never leak into them.
        comparison, write = palette.draw_depth(part) or ('GEQUAL', default_write)
        self.glDepthFunc({'NEVER': GL_NEVER, 'ALWAYS': GL_ALWAYS,
                          'GEQUAL': GL_LEQUAL, 'GREATER': GL_LESS}[comparison])
        self.glDepthMask(write)
        self._depth_write = write

    def _look(self, b, part, alpha, ground_rgb, both_sides=False) -> Look:
        """How one piece looks: every rule of ``palette`` about it, asked once
        for as long as :meth:`_keep_order` finds nothing changed."""
        key = id(b), both_sides
        look = self._looks.get(key)
        if look is not None:
            return look
        materials = self._order.materials
        state = getattr(part, "draw_state", None)
        textured = self._samples_texture(b, part)
        # The file's own color multiplies what is drawn (`palette.part_tint`):
        # the texel when textured, the whole surface when the file says the
        # surface is untextured — Burnout 2's glass is (0, 0, 0) at its alpha.
        rgb = palette.surface_rgb(
            part, textured, self._colors.get(b.material, (0.72, 0.72, 0.74)),
            b.material)
        if b.kind == "line":
            rgb = palette.line_rgb(part, rgb)
        dimmed = part is not None and palette.is_dimmed(b.part, self._dimmed)
        if dimmed and not textured:
            rgb = palette.blend(rgb, ground_rgb, palette.DIM_BLEND)
        if self._mode == "wireframe":
            color = QColor(self._tokens.text.secondary)
            rgb = (color.redF(), color.greenF(), color.blueF())
        mode, cutoff = self._order.alpha_of(part, materials.get(b.material))
        numbers = [
            ("u_cull_backfaces", 1.0 if b.kind == "tri" and not both_sides
             and getattr(state, "cull_backfaces", None) is True else 0.0),
            ("u_sky_picture", palette.reflects(part)),
            ("u_flat", 0.0 if getattr(part, "has_normals", False) else 1.0),
            ("u_alpha_mode", 1.0 if mode == "OPAQUE" else 2.0 if mode == "MASK" else 0.0),
            ("u_alpha_cutoff", float(cutoff) if cutoff is not None else -1.0),
            ("u_color_screen",
             1.0 if getattr(part, "color_interpolation", None) == "screen" else 0.0),
            ("u_prelit",
             1.0 if (b.kind in ("tri", "line") and getattr(part, "prelit", False)
                     and getattr(part, "role", "") != "collision"
                     and self._mode in ("textured", "shaded")) else 0.0),
            ("u_use_tex", 1.0 if textured else 0.0),
            ("u_dim", 1.0 if textured and dimmed else 0.0),
            ("u_selected", 1.0 if b.part in self._selected else 0.0),
            ("u_reach", palette.WIRE_REACH if palette.is_wire(part, b) else 0.0),
            ("u_wire", 1.0 if self._mode == "wireframe" and b.kind == "tri" else 0.0)]
        if textured:
            numbers += [
                ("u_tex_premultiplied",
                 1.0 if b.material in getattr(self, "_premultiplied", ()) else 0.0),
                ("u_tex_cutout",
                 1.0 if b.material in getattr(self, "_cutouts", ()) else 0.0)]
        shine = palette.reflection_pass(part, self._mode, ground_rgb) if b.kind == "tri" else None
        fields = (b.kind, palette.equation(part), b.material if textured else "",
                  (float(rgb[0]), float(rgb[1]), float(rgb[2]), float(alpha)),
                  palette.depth_push(part), tuple(numbers),
                  shine and (*shine, dimmed))
        look = self._shared.get(fields)
        if look is None:
            look = self._shared[fields] = Look(*fields)
        self._looks[key] = look
        return look

    def _wear(self, program, look: Look) -> None:
        """Tell the card what differs from the piece before."""
        last, self._worn = self._worn, look
        self._apply_equation(look.equation)
        if last is None or last.push != look.push:
            program.setUniformValue(self._u["u_depth_push"], *look.push)
        if last is None or last.color != look.color:
            program.setUniformValue(self._u["u_color"], *look.color)
        # PySide's scalar setUniformValue overload wrote zero to these
        # float uniforms on the Windows GL path. The direct GL call is
        # needed for the texture toggle as well as dimming/selection.
        known = dict(last.numbers) if last is not None else {}
        for name, value in look.numbers:
            if known.get(name) != value:
                self.glUniform1f(self._u[name], value)
        if look.picture and (last is None or last.picture != look.picture):
            self._textures[look.picture].bind(0)

    def _draw_one(self, program, b, part, alpha, ground_rgb,
                  material=None, both_sides=False, look=None) -> int:
        """One piece, or one run of pieces with the ``look`` they share."""
        if look is None:
            look = self._look(b, part, alpha, ground_rgb, both_sides)
        if look is not self._worn:
            self._wear(program, look)
        if b.kind == "tri":
            if not self._bind_pair(self._vbo, self._nbo):
                return 0
            mode = GL_POINTS if self._mode == "points" else GL_TRIANGLES
            self.glDrawArrays(mode, b.start, b.count)
            if look.shine is not None:
                # The second (reflection) context over the base pass, same
                # vertices, same depth test, no depth write of its own.
                facing, grazing, rgb, dimmed = look.shine
                program.setUniformValue(self._u["u_vehicle_eye"],
                                        *palette.reflection_eye(part, self._camera.eye))
                self.glUniform1f(self._u["u_reflect"], 1.0)
                program.setUniformValue(self._u["u_reflect_alpha"], float(facing), float(grazing))
                program.setUniformValue(self._u["u_reflect_rgb"], *(float(c) for c in rgb))
                self.glUniform1f(self._u["u_dim"], 1.0 if dimmed else 0.0)
                self.glDepthMask(False)
                self.glDrawArrays(GL_TRIANGLES, b.start, b.count)
                self.glDepthMask(getattr(self, "_depth_write", True))
                self.glUniform1f(self._u["u_reflect"], 0.0)
                self._worn = None
            return b.count // 3
        if b.kind == "line":
            if not self._bind_pair(self._lbo, self._lnbo):
                return 0
            self.glDrawArrays(GL_LINES, b.start, b.count)
            return b.count // 2
        if b.kind == "point":
            if not self._bind_pair(self._pbo, self._pnbo):
                return 0
            self.glDrawArrays(GL_POINTS, b.start, b.count)
            return b.count
        return 0

    def _draw_overlays(self) -> int:
        """Grid, extents and the origin triad, as GL lines.

        Drawn through the same shader as everything else rather than with
        ``QPainter`` over the surface: a painter over a ``QOpenGLWidget`` is
        not captured by ``QWidget.grab()``, so the overlays appeared on screen
        and were absent from every screenshot — and a viewport whose picture
        and whose evidence differ is worse than one with no overlay. The
        *segments* come from :mod:`overlays`, so the two renderers draw the
        same lines by construction rather than by agreement.
        """
        from array import array                              # noqa: PLC0415
        data = self._data
        segs = []
        if self._show_grid:
            segs += overlays.grid_segments(data)
        if self._show_volumes:
            segs += overlays.volume_segments(data)
        if self._show_axes:
            segs += overlays.axis_segments(data)
        if not segs:
            return 0
        table = overlays.colors(self._tokens)
        by_kind: dict[str, "array[float]"] = {}
        for a, b, kind in segs:
            buf = by_kind.setdefault(kind, array("f"))
            buf.extend((float(a[0]), float(a[1]), float(a[2]),
                        float(b[0]), float(b[1]), float(b[2])))
        # A line has no surface, so the lit term must not apply to it. The
        # shader's ``u_flat`` path derives a normal from the view-space
        # derivative, which for a degenerate line is meaningless; feeding a
        # zero normal with ``u_flat`` off leaves only the ambient term, which
        # is flat color — exactly what a grid line should be.
        self.glUniform1f(self._u["u_flat"], 0.0)
        self.glUniform1f(self._u["u_selected"], 0.0)
        self.glUniform1f(self._u["u_use_tex"], 0.0)
        self.glUniform1f(self._u["u_dim"], 0.0)
        self.glUniform1f(self._u["u_wire"], 0.0)
        drawn = 0
        buffers = []
        for kind, buf in by_kind.items():
            css, wide, _dashed = table.get(
                kind, (self._tokens.divider, 1.0, False))
            col = QColor(css)
            alpha = 0.55 if kind == overlays.GRID else 1.0
            self._program.setUniformValue(self._u["u_color"], col.redF(),
                                          col.greenF(), col.blueF(), alpha)
            vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            vbo.create()
            vbo.bind()
            raw = buf.tobytes()
            vbo.allocate(raw, len(raw))
            self._feed(vbo)
            self.glLineWidth(float(wide))
            self.glDrawArrays(GL_LINES, 0, len(buf) // 3)
            buffers.append(vbo)
            drawn += len(buf) // 6
        for vbo in buffers:
            vbo.destroy()
        return drawn

    def _mvp(self) -> QMatrix4x4:
        proj = QMatrix4x4(*_column_major_to_row(
            self._camera.projection_matrix(self.width() / max(1, self.height()))))
        return proj * self._model_view()

    def _along(self) -> float:
        """How many times longer than wide a texture's footprint may be read:
        a road runs away from the eye, and read as a square it is a blur."""
        got = getattr(self, "_anisotropy", None)
        if got is None:
            got = self._anisotropy = ANISOTROPY if QOpenGLTexture.hasFeature(
                QOpenGLTexture.Feature.AnisotropicFiltering) else 1.0
        return got

    def _depth_rows(self) -> tuple[float, float, float, float]:
        """What the projection does to a view-space z: ``(zz, zw, wz, ww)``."""
        m = self._camera.projection_matrix(self.width() / max(1, self.height()))
        return m[10], m[14], m[11], m[15]

    def _model_view(self) -> QMatrix4x4:
        return QMatrix4x4(*_column_major_to_row(self._camera.view_matrix()))

    # -- picking -----------------------------------------------------------
    def _under(self, x: float, y: float) -> set:
        """The visible parts whose box a line from the eye through the pointer
        meets, or passes within two pixels of. No other part can paint that
        pixel, and a click drew all of a track to read it (0.4 s, 2026-12-25)."""
        wide, high = max(1, self.width()), max(1, self.height())
        camera = self._camera
        right, up, ahead = camera.basis()
        half = math.tan(camera.fov / 2.0) * (camera.distance if camera.ortho else 1.0)
        across = (2.0 * x / wide - 1.0) * half * wide / high
        rise = (1.0 - 2.0 * y / high) * half
        aside = [right[k] * across + up[k] * rise for k in range(3)]
        reach = 2.0 * half * 2.0 / high         # two pixels, one unit away
        eye = camera.eye
        if camera.ortho:
            eye, line = [eye[k] + aside[k] for k in range(3)], ahead
        else:
            line = [ahead[k] + aside[k] for k in range(3)]
        steps = [1.0 / c if abs(c) > 1e-12 else math.copysign(1e12, c) for c in line]
        found = set()
        for part in self._data.parts:
            if part.index not in self._visible:
                continue
            lo, hi = part.lo, part.hi
            slack = reach
            if not camera.ortho:
                slack *= max(0.0, sum((hi[k] if ahead[k] > 0 else lo[k]) * ahead[k]
                                      - eye[k] * ahead[k] for k in range(3)))
            near, far = -math.inf, math.inf
            for k in range(3):
                a = (lo[k] - slack - eye[k]) * steps[k]
                b = (hi[k] + slack - eye[k]) * steps[k]
                near, far = max(near, min(a, b)), min(far, max(a, b))
            # Written so that a box that is not a number stays in.
            if not (near > far or (far < 0.0 and not camera.ortho)):
                found.add(part.index)
        return found

    def pick(self, x: float, y: float) -> int | None:
        """Draw placement indices as colors off-screen and read one pixel."""
        data = self._data
        if not self._ready or data is None or self._pick_program is None:
            return None
        self.makeCurrent()
        # A click can come before the first frame of a new scene, whose
        # batches count past the end of the buffers of the one before.
        if self._dirty:
            self._upload()
        self._upload_textures()
        fbo = QOpenGLFramebufferObject(
            self.width(), self.height(),
            QOpenGLFramebufferObject.Attachment.Depth)
        fbo.bind()
        self._fed = None
        self.glViewport(0, 0, self.width(), self.height())
        self.glClearColor(0.0, 0.0, 0.0, 0.0)
        self.glDepthMask(True)
        self.glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        self.glEnable(GL_DEPTH_TEST)
        self.glDepthFunc(GL_LEQUAL)
        self.glDisable(GL_BLEND)
        self._pick_program.bind()
        self._vao.bind()
        self._pick_program.setUniformValue(self._pu["u_mvp"], self._mvp())
        self._pick_program.setUniformValue(self._pu["u_model_view"],
                                           self._model_view())
        self._keep_order()
        parts, materials = self._order.parts, self._order.materials
        under = self._under(x, y)
        ordered = getattr(self, "_native_depth_batches", None)
        if ordered is None:
            # The display's own rows and depth masks (palette.draw_rows): a
            # blended row that writes no depth on screen writes none here,
            # so a later surface painted over it on screen wins here too;
            # LEQUAL lets the later of two coplanar surfaces win, as on screen.
            sequence = [row[1:6] for _phase, fixed, loose in self._order.phases(
                            self._visible, self._camera.eye)
                        for row in fixed + loose if row[1].part in under]
        else:
            sequence = [(b, parts.get(b.part), palette.part_opacity(parts.get(b.part)), None, False)
                        for b in ordered]
        self._pick_program.setUniformValue(self._pu["u_tex"], 0)
        self._pick_program.setUniformValue(self._pu["u_depth_rows"], *self._depth_rows())
        self._pick_program.setUniformValue(self._pu["u_eye"], *(float(c) for c in self._camera.eye))
        self.glUniform1f(self._pu["u_depth_reach"], palette.BACKDROP_REACH)
        self.glUniform1f(self._pu["u_along"], self._along())
        self.glPolygonOffset(*palette.BLEND_DEPTH_OFFSET)
        try:
            for b, part, alpha, write, depth_pass in sequence:
                if b.part not in self._visible or b.kind != "tri" or self._vbo is None:
                    continue
                if ordered is not None:
                    self._apply_depth_state(part, True)
                else:
                    self.glDepthMask(write)
                self.glUniform1f(self._pu["u_cull_backfaces"],
                    1.0 if getattr(getattr(part,"draw_state",None),"cull_backfaces",None) is True else 0.0)
                self._pick_program.setUniformValue(self._pu["u_depth_push"], *palette.depth_push(part))
                # The display's coverage: texture alpha, cutoff and opacity.
                textured = b.has_uvs and self._samples_texture(b, part)
                mode, cutoff = self._order.alpha_of(part, materials.get(b.material))
                self.glUniform1f(self._pu["u_use_tex"], 1.0 if textured else 0.0)
                self.glUniform1f(self._pu["u_alpha_mode"],
                                 1.0 if mode == "OPAQUE" else 2.0 if mode == "MASK" else 0.0)
                self.glUniform1f(self._pu["u_alpha_cutoff"], float(cutoff) if cutoff is not None else -1.0)
                self.glUniform1f(self._pu["u_opacity"], float(alpha))
                r, g, bl = _index_to_rgb(b.part)
                self._pick_program.setUniformValue(self._pu["u_color"],
                                                   r, g, bl, 1.0)
                self._feed(self._vbo, self._nbo, self._uvbo)
                if textured:
                    self.glUniform1f(self._pu["u_tex_cutout"],
                                     1.0 if b.material in getattr(self, "_cutouts", ()) else 0.0)
                    self._textures[b.material].bind(0)
                # The display's own offset for an authored overlay, so a
                # click returns what is painted on top there.
                nearer = (ordered is None
                          and id(b) in getattr(self, "_overlay_batches", ()))
                if nearer:
                    self.glPolygonOffset(*palette.OVERLAY_DEPTH_OFFSET)
                    self.glEnable(GL_POLYGON_OFFSET_FILL)
                self.glDrawArrays(GL_TRIANGLES, b.start, b.count)
                if nearer:
                    self.glDisable(GL_POLYGON_OFFSET_FILL)
                    self.glPolygonOffset(*palette.BLEND_DEPTH_OFFSET)
                if depth_pass:
                    self.glColorMask(False, False, False, False)
                    self.glDepthMask(True)
                    self.glEnable(GL_POLYGON_OFFSET_FILL)
                    try:
                        self.glDrawArrays(GL_TRIANGLES, b.start, b.count)
                    finally:
                        self.glDisable(GL_POLYGON_OFFSET_FILL)
                        self.glColorMask(True, True, True, True)
            image = fbo.toImage()
        finally:
            # Whatever happened above, the widget's own framebuffer, masks
            # and context are handed back as paintGL expects them.
            self._vao.release()
            self._pick_program.release()
            self.glColorMask(True, True, True, True)
            self.glDepthMask(True)
            self.glDepthFunc(GL_LEQUAL)
            fbo.release()
            self.doneCurrent()
        px = image.pixelColor(int(x), int(y))
        if px.alpha() == 0:
            return None
        found = _rgb_to_index(px.redF(), px.greenF(), px.blueF())
        return found if any(p.index == found for p in data.parts) else None


def _index_to_rgb(index: int) -> tuple[float, float, float]:
    """A placement index as a color, with enough range for a track's
    thousands of placements: 8 bits per channel is 16.7 million."""
    return (((index + 1) & 0xFF) / 255.0,
            (((index + 1) >> 8) & 0xFF) / 255.0,
            (((index + 1) >> 16) & 0xFF) / 255.0)


def _rgb_to_index(r: float, g: float, b: float) -> int:
    return (round(r * 255) | (round(g * 255) << 8)
            | (round(b * 255) << 16)) - 1


def _column_major_to_row(m: list[float]) -> list[float]:
    """``QMatrix4x4`` takes row-major arguments; the camera speaks OpenGL's
    column-major. Transposing here keeps the camera honest about which
    convention it produces rather than having two half-conventions."""
    return [m[0], m[4], m[8], m[12],
            m[1], m[5], m[9], m[13],
            m[2], m[6], m[10], m[14],
            m[3], m[7], m[11], m[15]]
