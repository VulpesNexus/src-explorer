"""EXPLORE surface. Explicit native PS2 vehicle vertex program for the GPU
renderer.

The adapter supplies the recovered object/material uniforms. This module has
no executable/build lookup, stock light, inferred pass, or source environment.
Coordinates and normals are original local streams, never normalized world
preview buffers. A caller must separately provide verified texture/pass state.
"""
from PySide6.QtGui import QMatrix4x4
from PySide6.QtOpenGL import QOpenGLShader, QOpenGLShaderProgram

VERTEX_SHADER = """
#version 330 core
layout(location=0) in vec3 in_position;
layout(location=1) in vec3 in_normal;
layout(location=2) in vec2 in_uv;
uniform mat4 u_mvp;
uniform mat4 u_object;
uniform mat4 u_coefficients;
uniform vec3 u_lighting_eye;
uniform vec3 u_object_eye;
uniform vec3 u_reflection0;
uniform vec3 u_reflection1;
uniform vec3 u_reflection2;
uniform vec4 u_color0;
uniform vec4 u_color1;
noperspective out vec4 v_native_color;
out vec2 v_uv;
out vec2 v_reflection_uv;
void main() {
    gl_Position=u_mvp*u_object*vec4(in_position,1.0);
    gl_PointSize=1.0;
    // VU1 consumes the original decoded normal, without normalization.
    vec4 n=vec4(in_normal,1.0);
    float value=dot(n,u_coefficients*n);
    float angle=abs(dot(in_normal,u_lighting_eye));
    float angular=2.0*angle-angle*angle;
    vec3 rgb=u_color0.rgb+(u_color1.rgb-u_color0.rgb)*value;
    float a=max(0.0,u_color1.a)-(u_color1.a-u_color0.a)*angular;
    // FTOI0 occurs per vertex, before screen-linear color interpolation.
    // This finite implementation is not an exceptional VU conversion model.
    v_native_color=trunc(vec4(rgb,a));
    v_uv=in_uv;
    vec3 vector=in_position-u_object_eye;
    vec3 reflected=vector-2.0*dot(vector,in_normal)*in_normal;
    vec3 transformed=mat3(u_reflection0,u_reflection1,u_reflection2)*reflected;
    transformed.z+=length(vector);
    float denominator=length(transformed);
    v_reflection_uv=denominator>0.0 ? vec2(0.5)+0.5*transformed.xy/denominator : vec2(-1.0);
}
"""

# The diagnostic output is deliberately a distinct fragment program. It checks
# the actual GPU vertex program against native witnesses without presenting a
# partial material/reflection pass as the application's finished native mode.
VERTEX_WORD_FRAGMENT = """
#version 330 core
noperspective in vec4 v_native_color;
out vec4 frag;
void main() {
    // PACKED RGBA channels retain each FTOI0 word's low byte.
    frag=mod(v_native_color,256.0)/255.0;
}
"""


def matrix4(rows):
    rows=tuple(tuple(float(v) for v in row) for row in rows)
    if len(rows)!=4 or any(len(row)!=4 for row in rows):
        raise ValueError('Native GPU matrix requires four explicit rows')
    return QMatrix4x4(*(v for row in rows for v in row))


class NativeVehicleProgram:
    """Recovered vertex stage, with explicit compile/link failures.

    A current GL3.3 context is required. This owns only its shader program;
    buffers/textures/framebuffers and their pass ordering belong to the caller.
    """
    def __init__(self, fragment, parent=None):
        self.program=QOpenGLShaderProgram(parent)
        for stage,source in ((QOpenGLShader.ShaderTypeBit.Vertex,VERTEX_SHADER),
                             (QOpenGLShader.ShaderTypeBit.Fragment,fragment)):
            if not self.program.addShaderFromSourceCode(stage,source):
                raise RuntimeError('Native vehicle shader compile failed: '+self.program.log())
        if not self.program.link():
            raise RuntimeError('Native vehicle shader link failed: '+self.program.log())
        self.locations={name:self.program.uniformLocation(name) for name in (
            'u_mvp','u_object','u_coefficients','u_lighting_eye','u_object_eye',
            'u_reflection0','u_reflection1','u_reflection2','u_color0','u_color1')}

    def bind(self, object_uniforms, material_uniforms, *, mvp, object_matrix):
        if not self.program.bind():
            raise RuntimeError('Native vehicle shader could not be bound')
        for name,value in (('u_mvp',mvp),('u_object',object_matrix),
                ('u_coefficients',matrix4(object_uniforms.coefficient_matrix))):
            if self.locations[name]>=0:self.program.setUniformValue(self.locations[name],value)
        vectors=(('u_lighting_eye',object_uniforms.lighting_eye_direction),
            ('u_object_eye',object_uniforms.object_eye),
            ('u_color0',material_uniforms.color0),('u_color1',material_uniforms.color1))
        vectors+=tuple(('u_reflection'+str(i),column)
                       for i,column in enumerate(object_uniforms.reflection_columns))
        for name,value in vectors:
            if self.locations[name]>=0:
                self.program.setUniformValue(self.locations[name],*(float(v) for v in value))

    def release(self):
        self.program.release()
