"""EXPLORE surface. Integer PSMCT32 with PSMZ32/PSMZ24 fragment arithmetic for
the native GPU path.

Explicit inputs only. Destination storage/order, coverage, interpolation,
texture/fog production and other target formats belong to the render pass owner.
The shared SDK's gsstate owns the CPU contract; this is its GPU implementation.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class FragmentState:
    """Validated explicit PSMCT32 with PSMZ32/PSMZ24 uniforms for a native pass.

    Depth defaults to the existing32-bit contract;24-bit storage is explicit.
    The pass owner supplies every other field. Reserved
    ALPHA operands are refused even when a test would reject all fragments.
    """
    test: int
    alpha: int
    framebuffer_mask: int
    z_mask: bool
    abe: bool
    colclamp: bool
    pabe: bool
    fba: bool
    depth_bits: int = 32

    def __post_init__(self):
        from srcexplorer.adapter.nativegraphics import blend_rgba32, fragment_rgba32
        # Validate ALPHA independently of runtime early-test rejection.
        blend_rgba32(self.alpha,(0,0,0,0),(0,0,0,0),
                     colclamp=self.colclamp,pabe=self.pabe,fba=self.fba)
        fragment_rgba32((0,0,0,0),(0,0,0,0),0,0,
            test1=self.test,alpha1=self.alpha,
            framebuffer_mask=self.framebuffer_mask,z_mask=self.z_mask,
            abe=self.abe,colclamp=self.colclamp,pabe=self.pabe,fba=self.fba,depth_bits=self.depth_bits)

    @property
    def controls(self):
        return sum(int(v)<<i for i,v in enumerate((
            self.z_mask,self.abe,self.colclamp,self.pabe,self.fba,self.depth_bits==24)))

    @property
    def alpha_words(self):
        return self.alpha & 0xffffffff,(self.alpha>>32)&255


FRAGMENT_FUNCTIONS = r"""
// Source channels are packed native bytes before texture/fog/tests.
uvec4 gs_modulate_fixed7(uvec4 vertex7, uvec4 texel, bool tcc) {
    uvec4 value=min(uvec4(255),(vertex7*texel)>>14u);
    if(!tcc)value.a=vertex7.a>>7u;
    return value;
}
uvec4 gs_texture(uvec4 vertex, uvec4 texel, uint function, bool tcc) {
    if(function==0u) {
        uvec4 value=min(uvec4(255),(vertex*texel)>>7u);
        if(!tcc)value.a=vertex.a;
        return value;
    }
    if(function==1u)return uvec4(texel.rgb,tcc?texel.a:vertex.a);
    uvec3 rgb=min(uvec3(255),((vertex.rgb*texel.rgb)>>7u)+uvec3(vertex.a));
    uint a=!tcc?vertex.a:function==2u?min(255u,texel.a+vertex.a):texel.a;
    return uvec4(rgb,a);
}
uvec4 gs_fog(uvec4 source, uvec3 color, uint factor, bool enabled) {
    if(!enabled)return source;
    ivec3 rgb=ivec3(color)+(((ivec3(source.rgb)-ivec3(color))*int(factor))>>8);
    return uvec4(uvec3(rgb),source.a);
}
struct GSResult { uvec4 rgba; uint depth; };
bool gs_alpha_pass(uint test, uint alpha) {
    if ((test&1u)==0u) return true;
    uint mode=(test>>1u)&7u;
    uint reference=(test>>4u)&255u;
    if(mode==0u) return false;
    if(mode==1u) return true;
    if(mode==2u) return alpha<reference;
    if(mode==3u) return alpha<=reference;
    if(mode==4u) return alpha==reference;
    if(mode==5u) return alpha>=reference;
    if(mode==6u) return alpha>reference;
    return alpha!=reference;
}
ivec3 gs_operand(uint selector, uvec4 source, uvec4 destination) {
    if(selector==0u) return ivec3(source.rgb);
    if(selector==1u) return ivec3(destination.rgb);
    return ivec3(0);
}
GSResult gs_fragment(uvec4 source, uvec4 destination, uint source_z,
                     uint destination_z, uint test, uvec2 alpha,
                     uint framebuffer_mask, uint controls) {
    GSResult result=GSResult(destination,destination_z);
    bool depth24=(controls&32u)!=0u;
    uint compare_source=depth24 ? min(source_z,0x00ffffffu) : source_z;
    uint compare_destination=depth24 ? (destination_z&0x00ffffffu) : destination_z;
    bool z_enabled=(test&(1u<<16u))!=0u;
    uint z_compare=(test>>17u)&3u;
    if(z_enabled && (z_compare==0u ||
        (z_compare==2u && compare_source<compare_destination) ||
        (z_compare==3u && compare_source<=compare_destination))) return result;
    if((test&(1u<<14u))!=0u &&
       (destination.a>>7u)!=((test>>15u)&1u)) return result;
    bool rgb_write=true,alpha_write=true;
    bool depth_write=z_enabled && (controls&1u)==0u;
    if(!gs_alpha_pass(test,source.a)) {
        uint fail=(test>>12u)&3u;
        rgb_write=fail==1u || fail==3u;
        alpha_write=fail==1u;
        depth_write=depth_write && fail==2u;
    }
    uvec4 value=source;
    bool abe=(controls&2u)!=0u;
    bool colclamp=(controls&4u)!=0u;
    bool pabe=(controls&8u)!=0u;
    bool fba=(controls&16u)!=0u;
    if(abe && (!pabe || (source.a&128u)!=0u)) {
        ivec3 a=gs_operand(alpha.x&3u,source,destination);
        ivec3 b=gs_operand((alpha.x>>2u)&3u,source,destination);
        ivec3 d=gs_operand((alpha.x>>6u)&3u,source,destination);
        uint selector=(alpha.x>>4u)&3u;
        int factor=int(selector==0u ? source.a : selector==1u ? destination.a : alpha.y);
        // FragmentState refuses selector3 in every ALPHA operand.
        ivec3 rgb=(((a-b)*factor)>>7)+d;
        value.rgb=uvec3(colclamp ? clamp(rgb,ivec3(0),ivec3(255)) : (rgb&ivec3(255)));
    }
    value.a=source.a|(fba ? 128u : 0u);
    uint keep=framebuffer_mask;
    if(!rgb_write)keep|=0x00ffffffu;
    if(!alpha_write)keep|=0xff000000u;
    for(int channel=0;channel<4;channel++) {
        uint mask=(keep>>uint(8*channel))&255u;
        result.rgba[channel]=(value[channel]&(~mask&255u))|(destination[channel]&mask);
    }
    if(depth_write)result.depth=depth24 ? ((destination_z&0xff000000u)|compare_source) : source_z;
    return result;
}
"""
