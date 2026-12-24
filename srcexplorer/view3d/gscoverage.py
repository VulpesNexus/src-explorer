"""EXPLORE surface. Original-order GS triangle edge weights for an explicit
packet renderer.

Include under GLSL330 with GL_ARB_gpu_shader_fp64 required. Integer16-bit
coordinates and their exact edge products fit binary64; double arithmetic
avoids signed32 edge overflow without inferring geometry projection/clipping.
"""
COVERAGE_FUNCTIONS = r"""
double gs_edge(ivec2 a, ivec2 b, ivec2 point) {
    dvec2 delta=dvec2(b-a),relative=dvec2(point-a);
    return delta.x*relative.y-delta.y*relative.x;
}
bool gs_inclusive(ivec2 a, ivec2 b) {
    return b.y<a.y || (b.y==a.y && b.x>a.x);
}
bool gs_triangle_weights(ivec2 raw_a,ivec2 raw_b,ivec2 raw_c,
    ivec2 offset,ivec4 scissor,ivec2 pixel,out dvec3 weights,out double area) {
    weights=dvec3(0);area=0.0;
    if(pixel.x<scissor.x || pixel.y<scissor.y ||
       pixel.x>scissor.z || pixel.y>scissor.w)return false;
    ivec2 a=raw_a-offset,b=raw_b-offset,c=raw_c-offset;
    area=gs_edge(a,b,c);
    if(area==0.0)return false;
    ivec2 p=pixel*16;
    weights=dvec3(gs_edge(b,c,p),gs_edge(c,a,p),gs_edge(a,b,p));
    bvec3 inclusive;
    if(area<0.0) {
        area=-area;weights=-weights;
        inclusive=bvec3(gs_inclusive(c,b),gs_inclusive(a,c),gs_inclusive(b,a));
    } else inclusive=bvec3(gs_inclusive(b,c),gs_inclusive(c,a),gs_inclusive(a,b));
    return all(greaterThan(weights,dvec3(0)) ||
        (equal(weights,dvec3(0)) && inclusive));
}
"""
