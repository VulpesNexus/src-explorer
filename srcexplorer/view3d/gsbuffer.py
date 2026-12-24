"""EXPLORE surface. Ordered explicit native RGBA32/depth storage for a current
GL context.

Each submitted primitive draws against the previous stored result, then its
bounded rectangle is copied back. The destination is never simultaneously
sampled and rendered. RGBA32F stores exact byte integers; depth is four byte
lanes alongside color, avoiding normalized depth precision and host blending.
This is a pass building block, not source/pass discovery or a viewport mode.
"""
import ctypes
from PySide6.QtGui import QOpenGLContext
from PySide6.QtOpenGL import QOpenGLFramebufferObject,QOpenGLFramebufferObjectFormat

DESTINATION_FUNCTIONS = r"""
uniform sampler2D u_previous;
uniform int u_frame_width;
uniform int u_store_depth;
ivec2 gs_destination_point() {
    return ivec2(gl_FragCoord.xy)-ivec2(u_store_depth*u_frame_width,0);
}
uvec4 gs_previous_color() {
    return uvec4(round(texelFetch(u_previous,gs_destination_point(),0)));
}
uint gs_previous_depth() {
    uvec4 bytes=uvec4(round(texelFetch(u_previous,
        gs_destination_point()+ivec2(u_frame_width,0),0)));
    return bytes.x|(bytes.y<<8u)|(bytes.z<<16u)|(bytes.w<<24u);
}
vec4 gs_store_result(GSResult result) {
    if(u_store_depth==0)return vec4(result.rgba);
    uint z=result.depth;
    return vec4(z&255u,(z>>8u)&255u,(z>>16u)&255u,(z>>24u)&255u);
}
"""


class OrderedBuffer:
    """Primitive-ordered finite storage; current owning context required.

    Caller owns the shader/geometry and raster bounds. draw() invokes its
    callback twice with the same geometry, once for color and once for depth.
    Explicit clear is required before first draw; no initial VRAM is inferred.
    Callback must not mutate the destination, shader or external frame state.
    Color/depth/test/blend arithmetic belongs to gsfragment. Texture unit7 is
    reserved while drawing. Caller restores its viewport/default framebuffer
    and enables after use. Source bytes and pass order are never inferred.
    """
    def __init__(self,width,height):
        if any(type(v) is not int or not 1<=v<=2048 for v in (width,height)):
            raise ValueError('Native target dimensions require explicit1..2048 integers')
        context=QOpenGLContext.currentContext()
        if context is None:raise RuntimeError('Native target requires a current GL context')
        address=context.getProcAddress(b'glBlitFramebuffer')
        if not address:raise RuntimeError('Native target requires framebuffer blit support')
        prototype=ctypes.WINFUNCTYPE(None,*([ctypes.c_int]*8),ctypes.c_uint,ctypes.c_uint)
        self._blit=prototype(int(address));self._context=context
        sampler=context.getProcAddress(b'glBindSampler')
        if not sampler:raise RuntimeError('Native target requires sampler binding support')
        self._bind_sampler=ctypes.WINFUNCTYPE(None,ctypes.c_uint,ctypes.c_uint)(int(sampler))
        self.width,self.height=width,height
        self._initialized=False
        polygon=context.getProcAddress(b'glPolygonMode')
        if not polygon:raise RuntimeError('Native target requires polygon fill support')
        self._polygon=ctypes.WINFUNCTYPE(None,ctypes.c_uint,ctypes.c_uint)(int(polygon))
        self._clip_control=native_clip_control(context)
        fmt=QOpenGLFramebufferObjectFormat();fmt.setSamples(0);fmt.setInternalTextureFormat(0x8814)
        self._stored=QOpenGLFramebufferObject(width*2,height,fmt)
        self._working=QOpenGLFramebufferObject(width*2,height,fmt)
        if not self._stored.isValid() or not self._working.isValid():
            self.close();raise RuntimeError('Native target allocation failed')

    def _functions(self):
        if self._stored is None:raise RuntimeError('Native target is closed')
        if QOpenGLContext.currentContext()!=self._context:
            raise RuntimeError('Native target requires its owning context')
        return self._context.functions()

    def _baseline(self,f):
        native_write_baseline(f,self._polygon,self._clip_control)

    def clear(self,rgba,depth):
        from srcexplorer.adapter.nativegraphics import fragment_rgba32
        # Shared strict byte/depth validation, without inferring draw state.
        fragment_rgba32(rgba,rgba,depth,depth,test1=0,alpha1=0x64,
            framebuffer_mask=0,z_mask=True,abe=False,colclamp=True,pabe=False,fba=False)
        f=self._functions();self._baseline(f);assert self._stored.bind()
        f.glEnable(0x0C11)
        for offset,value in ((0,rgba),(self.width,tuple((depth>>(8*i))&255 for i in range(4)))):
            f.glScissor(offset,0,self.width,self.height)
            f.glClearColor(*(float(v) for v in value));f.glClear(0x4000)
        f.glDisable(0x0C11);self._stored.release();self._initialized=True

    @property
    def handle(self):
        self._functions()
        return self._stored.handle()

    def draw(self,program,callback,*,bounds):
        try:bounds=tuple(bounds)
        except TypeError as exc:raise ValueError('Bounds require left,bottom,right,top') from exc
        if len(bounds)!=4 or any(type(v) is not int for v in bounds):
            raise ValueError('Bounds require four integer pixel boundaries')
        left,bottom,right,top=bounds
        if not(0<=left<=right<=self.width and 0<=bottom<=top<=self.height):
            raise ValueError('Bounds must lie inside the owned target')
        f=self._functions()
        if not self._initialized:raise RuntimeError('Native target requires explicit clear before draw')
        if left==right or bottom==top:return
        for name in ('u_previous','u_frame_width','u_store_depth'):
            if program.uniformLocation(name)<0:raise ValueError('Native pass lacks destination uniform '+name)
        if not program.bind():raise RuntimeError('Native pass program bind failed')
        assert self._working.bind()
        self._baseline(f);f.glEnable(0x0C11)
        # Seed both bounded regions so discarded/uncovered samples survive.
        f.glBindFramebuffer(0x8CA8,self._stored.handle())
        f.glBindFramebuffer(0x8CA9,self._working.handle())
        for offset in (0,self.width):
            f.glScissor(offset+left,bottom,right-left,top-bottom)
            self._blit(offset+left,bottom,offset+right,top,
                       offset+left,bottom,offset+right,top,0x4000,0x2600)
        assert self._working.bind()
        self._bind_sampler(7,0)
        f.glActiveTexture(0x84C7);f.glBindTexture(0x0DE1,self._stored.texture())
        f.glUniform1i(program.uniformLocation('u_previous'),7)
        f.glUniform1i(program.uniformLocation('u_frame_width'),self.width)
        try:
            for depth in (0,1):
                offset=depth*self.width
                f.glViewport(offset,0,self.width,self.height)
                f.glScissor(offset+left,bottom,right-left,top-bottom)
                f.glUniform1i(program.uniformLocation('u_store_depth'),depth)
                callback()
            # No read/write framebuffer feedback; commit after both draws.
            f.glBindTexture(0x0DE1,0)
            f.glBindFramebuffer(0x8CA8,self._working.handle())
            f.glBindFramebuffer(0x8CA9,self._stored.handle())
            for offset in (0,self.width):
                # Blit respects SCISSOR; apply the matching owned rectangle.
                f.glScissor(offset+left,bottom,right-left,top-bottom)
                self._blit(offset+left,bottom,offset+right,top,
                           offset+left,bottom,offset+right,top,0x4000,0x2600)
        finally:
            f.glActiveTexture(0x84C7);f.glBindTexture(0x0DE1,0);f.glActiveTexture(0x84C0)
            f.glDisable(0x0C11);program.release();QOpenGLFramebufferObject.bindDefault()

    def close(self):
        if getattr(self,'_stored',None) is not None:self._functions()
        self._stored=None;self._working=None


def native_write_baseline(f,polygon,clip_control=None):
    """Canonical write state shared by native destination storage backends."""
    if clip_control is not None:clip_control(0x8CA1,0x935E) # LOWER_LEFT/NEGATIVE_ONE_TO_ONE
    f.glColorMask(True,True,True,True)
    # GS primitive ownership is explicit: no inherited GL tests, blend,
    # clipping, logic, coverage conversion or polygon mode may alter it.
    for state in (0x0BE2,0x0B71,0x0B90,0x0B44,0x8C89,0x0BF2,
              0x8DB9,0x0BD0,0x809D,0x809E,0x80A0,0x8E51,0x8037):
        f.glDisable(state)
    for index in range(8):f.glDisable(0x3000+index)
    polygon(0x0408,0x1B02) # FRONT_AND_BACK/FILL



def native_clip_control(context):
    """Optional host clip-origin reset; older contexts cannot change it."""
    version=(context.format().majorVersion(),context.format().minorVersion())
    if version<(4,5) and not context.hasExtension(b'GL_ARB_clip_control'):return None
    address=context.getProcAddress(b'glClipControl')
    if not address:raise RuntimeError('Native target cannot reset supported clip control')
    return ctypes.WINFUNCTYPE(None,ctypes.c_uint,ctypes.c_uint)(int(address))
