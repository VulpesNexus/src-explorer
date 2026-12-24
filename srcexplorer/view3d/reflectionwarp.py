"""EXPLORE surface. Restricted recovered front-end warp; general triangles
retain their reference."""
from .gsinterlock import InterlockedTriangles,BATCH_FRAGMENT,_replace
from .gstriangle import TrianglePacket
from .gsfragment import FragmentState
from srcexplorer.adapter.nativegraphics import frontend_reflection_stq

_COORDINATE_LINE='    vec3 coordinate=vec3((dvec3(u_coord0)*weights.x+dvec3(u_coord1)*weights.y+dvec3(u_coord2)*weights.z)/area);'
_SCANLINE=r'''
    // Measured Q1/equal-Z reflection-only software scanline staging.
    vec2 pv[3]=vec2[3](vec2(u_ab.xy-u_c_offset.zw)/16.0,vec2(u_ab.zw-u_c_offset.zw)/16.0,vec2(u_c_offset.xy-u_c_offset.zw)/16.0);
    vec3 tv[3]=vec3[3](u_coord0,u_coord1,u_coord2);
    for(int i=0;i<2;i++)for(int j=0;j<2-i;j++)if(pv[j].y>pv[j+1].y){vec2 p=pv[j];pv[j]=pv[j+1];pv[j+1]=p;vec3 t=tv[j];tv[j]=tv[j+1];tv[j+1]=t;}
    precise vec3 scale=vec3(float(u_axis_u.w)*65536.0,float(u_axis_v.w)*65536.0,1.0);
    precise vec3 t0=tv[0]*scale-vec3(32768,32768,0),t1=tv[1]*scale-vec3(32768,32768,0),t2=tv[2]*scale-vec3(32768,32768,0);
    precise vec2 d0=pv[1]-pv[0],d1=pv[2]-pv[0];
    precise float cross=d0.y*d1.x-d0.x*d1.y;
    precise vec3 dt0=t1-t0,dt1=t2-t0;
    precise vec3 dx=dt1*(d0.y/cross)-dt0*(d1.y/cross);
    precise vec3 dy=dt0*(d1.x/cross)-dt1*(d0.x/cross);
    int section=(float(point.y)>=ceil(pv[1].y)&&pv[0].y!=pv[1].y)?1:0;
    bool long_left=cross<0.0;
    precise float upper_slope=long_left?d1.x/d1.y:d0.x/d0.y;
    precise float lower_slope=long_left?d1.x/d1.y:(pv[2].x-pv[1].x)/(pv[2].y-pv[1].y);
    precise float left;
    if(pv[0].y==pv[1].y){
        section=long_left?0:1;
        precise float flat_slope=(pv[2].x-pv[section].x)/(pv[2].y-pv[section].y);
        left=pv[section].x+flat_slope*(float(point.y)-pv[section].y);
    }else if(section==0){
        left=pv[0].x+upper_slope*(float(point.y)-pv[0].y);
    }else{
        precise float lower_edge=pv[0].x+upper_slope*d0.y;
        left=lower_edge+lower_slope*(float(point.y)-pv[1].y);
    }
    int start=max(u_clip.x,int(ceil(left)));
    precise vec3 origin=section==0?t0:t1;
    precise vec3 base=origin+dy*(float(point.y)-pv[section].y)+dx*(float(start)-pv[section].x);
    int lane=point.x%8-start%8,groups=point.x/8-start/8;
    precise vec3 stepped=base+dx*float(lane);
    precise vec3 step8=dx*8.0;
    for(int i=0;i<groups;i++)stepped=stepped+step8;
    ivec3 fixedST=ivec3(trunc(base))+ivec3(trunc(dx*float(lane)))+groups*ivec3(trunc(step8));
    vec3 coordinate=stepped/scale;
'''

class _ReflectionWarpTriangles(InterlockedTriangles):
    """Private constant-color/Q1 warp backend, owned by composition only.

    Source STQ precision is normalized by reflection_packets. This backend
    retains literal strip order, binary32 row setup and integer eight-lane
    texture stepping from the pinned software reference. No general source
    geometry, Gouraud, perspective, mip, viewport or hardware claim follows.
    """
    FRAGMENT_SOURCE=_replace(_replace(BATCH_FRAGMENT,_COORDINATE_LINE,_SCANLINE),
        'uv4=ivec2(trunc(projected))>>12;','uv4=(fixedST.xy>>12)+ivec2(8);')

    def draw_many(self,target,packets):
        packets=tuple(packets)
        if (target.width,target.height)!=(256,256):
            raise ValueError('Reflection warp requires a 256-square destination')
        fragment=FragmentState(0x30000,0x80000000A8,0,True,True,True,False,False)
        for packet in packets:
            if (not isinstance(packet,TrianglePacket) or packet.xyoffset!=(2048,2048)
                    or packet.scissor!=(0,0,255,255) or packet.z!=(0,0,0)
                    or packet.fst or packet.gouraud or packet.rgba!=((128,128,128,128),)*3
                    or packet.fog_enabled or packet.texture_function!=0 or not packet.texture_alpha
                    or packet.fragment!=fragment or packet.texture.width not in (64,128)
                    or packet.texture.height!=128 or packet.texture.clamp!=5
                    or not packet.texture.linear or packet.texture.tex1 is not None):
                raise ValueError('Reflection warp requires measured constant Q1/equal-Z state')
            if any(row[2]!=1. or row!=frontend_reflection_stq(*row[:2]) for row in packet.coordinates):
                raise ValueError('Reflection warp requires normalized unit STQ1')
        return super().draw_many(target,packets)
