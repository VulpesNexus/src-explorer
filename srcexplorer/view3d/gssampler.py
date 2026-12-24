"""EXPLORE surface. Owned native RGBA level-zero or explicit repeat/edge-clamp
mip sampling."""
from dataclasses import dataclass


@dataclass(frozen=True)
class TextureState:
    width: int
    height: int
    rgba: bytes
    clamp: int
    linear: bool
    mipmaps: tuple = ()
    tex1: int | None = None

    def __post_init__(self):
        from srcexplorer.adapter.nativegraphics import sample_rgba32
        sample_rgba32(self.rgba,self.width,self.height,(0,0),
                      clamp=self.clamp,linear=self.linear)
        object.__setattr__(self,'rgba',bytes(self.rgba))
        try:levels=tuple(self.mipmaps)
        except TypeError as error:raise ValueError('Owned mip levels require an explicit sequence') from error
        if self.tex1 is None:
            if levels:raise ValueError('Mip levels require an explicit TEX1 word')
        else:
            if self.clamp not in (0,5):raise ValueError('Explicit mip sampling requires repeat0 or edge clamp5')
            if type(self.tex1) is not int:raise ValueError('Mip TEX1 requires an explicit register word')
            from srcexplorer.adapter.nativegraphics import sample_mip_rgba32,sample_stq_mip_rgba32
            if self.tex1&1:
                sample_mip_rgba32((self.rgba,)+levels,self.width,self.height,(0,0),tex1=self.tex1,clamp=self.clamp)
            else:
                sample_stq_mip_rgba32((self.rgba,)+levels,self.width,self.height,(0.,0.,1.),tex1=self.tex1,clamp=self.clamp)
            if len(levels)>=max(self.width,self.height).bit_length():
                raise ValueError('Owned GPU mip chain cannot extend beyond its terminal1x1level')
        object.__setattr__(self,'mipmaps',tuple(bytes(level) for level in levels))

    @property
    def levels(self):
        return (self.rgba,)+self.mipmaps

    @property
    def mip_uniform(self):
        if self.tex1 is None:return (0,-1,0,0)
        bias=(self.tex1>>32)&4095
        if bias&2048:bias-=4096
        maximum=(self.tex1>>2)&7
        if not self.tex1&1:maximum|=16|(((self.tex1>>19)&3)<<8)
        if self.clamp==0:maximum|=32
        return (maximum,(self.tex1>>6)&7,(self.tex1>>5)&1,bias)

    @property
    def axes(self):
        c=self.clamp
        return ((c&3,(c>>4)&1023,(c>>14)&1023,self.width),
                ((c>>2)&3,(c>>24)&1023,(c>>34)&1023,self.height))


SAMPLER_FUNCTIONS = r"""
int gs_address(int coordinate, ivec4 axis) {
    if(axis.x==0)return coordinate&(axis.w-1);
    if(axis.x==1)return clamp(coordinate,0,axis.w-1);
    if(axis.x==2)return clamp(coordinate,axis.y,axis.z);
    return (coordinate&axis.y)|axis.z;
}
ivec4 gs_texel(sampler2D image, ivec2 point, ivec4 axis_u, ivec4 axis_v) {
    ivec2 addressed=ivec2(gs_address(point.x,axis_u),gs_address(point.y,axis_v));
    // GL_RGBA8 stores raw bytes, including alpha above128, without sRGB.
    return ivec4(round(texelFetch(image,addressed,0)*255.0));
}
ivec4 gs_lerp4(ivec4 a, ivec4 b, int fraction) {
    return a+(((b-a)*fraction)>>4);
}
uvec4 gs_sample(sampler2D image, ivec2 uv4, ivec4 axis_u, ivec4 axis_v, bool linear) {
    if(!linear)return uvec4(gs_texel(image,uv4>>4,axis_u,axis_v));
    ivec2 shifted=uv4-ivec2(8),point=shifted>>4,fraction=shifted&ivec2(15);
    ivec4 top=gs_lerp4(gs_texel(image,point,axis_u,axis_v),
        gs_texel(image,point+ivec2(1,0),axis_u,axis_v),fraction.x);
    ivec4 bottom=gs_lerp4(gs_texel(image,point+ivec2(0,1),axis_u,axis_v),
        gs_texel(image,point+ivec2(1,1),axis_u,axis_v),fraction.x);
    return uvec4(gs_lerp4(top,bottom,fraction.y));
}
// Explicit owned repeat or edge-clamp levels; no generated GL mip state.
// Automatic QLOD follows the finite mathematical CPU reference, not a
// private GS logarithm approximation. Positive normal Q is packet-validated.
ivec4 gs_mip_texel(sampler2D image,ivec2 point,ivec2 size,int level,bool repeat) {
    return ivec4(round(texelFetch(image,repeat ? (point&(size-ivec2(1))) : clamp(point,ivec2(0),size-ivec2(1)),level)*255.0));
}
ivec4 gs_mip_at(sampler2D image,ivec2 uv4,ivec2 size,int level,bool linear,bool repeat) {
    uv4>>=level;size=max(ivec2(1),size>>level);
    if(!linear)return gs_mip_texel(image,uv4>>4,size,level,repeat);
    ivec2 shifted=uv4-ivec2(8),point=shifted>>4,fraction=shifted&ivec2(15);
    ivec4 top=gs_lerp4(gs_mip_texel(image,point,size,level,repeat),gs_mip_texel(image,point+ivec2(1,0),size,level,repeat),fraction.x);
    ivec4 bottom=gs_lerp4(gs_mip_texel(image,point+ivec2(0,1),size,level,repeat),gs_mip_texel(image,point+ivec2(1,1),size,level,repeat),fraction.x);
    return gs_lerp4(top,bottom,fraction.y);
}

double gs_log2_binary32(float value) {
    uint bits=floatBitsToUint(value);
    int exponent=int((bits>>23u)&255u)-127;
    double mantissa=1.0LF+double(bits&0x7fffffu)/8388608.0LF;
    double z=(mantissa-1.0LF)/(mantissa+1.0LF),power=z,sum=0.0LF;
    for(int n=1;n<74;n+=2){sum+=power/double(n);power*=z*z;}
    return double(exponent)+2.0LF*sum*1.4426950408889634LF;
}

uvec4 gs_sample_mip(sampler2D image,ivec2 uv4,ivec2 size,ivec4 mip,float q) {
    bool repeat=(mip.x&32)!=0;
    int maximum=mip.x&7;
    int lod=clamp(mip.w*4096,0,maximum*65536),mode=mip.y;
    bool linear=mip.w<=0 ? mip.z!=0 : (mode==1 || mode==4 || mode==5);
    if((mip.x&16)!=0) {
        float logvalue=float(-gs_log2_binary32(q));
        float lod_value=float(double(logvalue)*double(1<<((mip.x>>8)&3))+double(mip.w)*0.0625LF);
        linear=lod_value<=0.0 ? mip.z!=0 : (mode==1 || mode==4 || mode==5);
        lod=int(roundEven(clamp(lod_value,0.0,float(maximum))*65536.0));
    }
    int selected=mode<2 ? 0 : (mode==2 || mode==4) ? ((lod+32768)>>16) : (lod>>16);
    int fraction=(mode==3 || mode==5) ? (lod&65535) : 0;
    ivec4 first=gs_mip_at(image,uv4,size,selected,linear,repeat);
    if(fraction==0)return uvec4(first);
    ivec4 second=gs_mip_at(image,uv4,size,selected+1,linear,repeat);
    return uvec4(first+(((second-first)*fraction)>>16));
}


"""
