"""B1 GC local native raster descriptors; shared GX pixel algorithms, read-only.

Pixels at native+28 (raster+80); C8 TLUT at native+32 (raster+84),
TLUT format native+16 (raster+68), per held B1 GC consumer evidence.
External texture pointers do not become local image owners.
CMPR states depth 16 in a Burnout 1 car and 4 in a Burnout 2 one: 88 of 88
Burnout 2 `.rcx`/`.rcf` skins and 44 of 44 dials, whose pixel pointer is the
file's own offset (2026-12-23).
"""
import struct
from collections import namedtuple
Descriptor=namedtuple('Descriptor','raster pixels palette palette_format width height code size')
def descriptor(blob,raster,rel,forbidden=()):
 if raster is None or raster<0 or raster+100>len(blob):raise ValueError('native raster owner outside source')
 width,height,depth=struct.unpack_from('>3i',blob,raster+12)
 if not(4<=width<=4096 and 4<=height<=4096 and width&(width-1)==0 and height&(height-1)==0):raise ValueError('unsupported GX dimensions')
 code=struct.unpack_from('>I',blob,raster+64)[0]
 if (code,depth)not in ((9,8),(14,16),(14,4)):raise ValueError('unsupported inline GX format/depth')
 pixels=rel(struct.unpack_from('>I',blob,raster+80)[0]);palette=None;pf=None
 size=width*height if code==9 else ((width+7)//8)*((height+7)//8)*32
 spans=[(pixels,size)]
 if code==9:
  palette=rel(struct.unpack_from('>I',blob,raster+84)[0]);pf=struct.unpack_from('>I',blob,raster+68)[0]
  if pf not in(1,2):raise ValueError('unsupported C8 TLUT format')
  spans.append((palette,512))
 for at,n in spans:
  if at is None or at<raster+100 or at+n>len(blob):raise ValueError('local GX pixel/TLUT span outside owner image')
  if any(at<z and a<at+n for a,z in forbidden):raise ValueError('local GX pixels alias structural owner')
 if len(spans)==2 and spans[0][0]<spans[1][0]+512 and spans[1][0]<spans[0][0]+size:raise ValueError('GX pixels and TLUT overlap')
 return Descriptor(raster,pixels,palette,pf,width,height,code,size)
def rgba(blob,item):
 from . import pixels
 return pixels.gx_rgba(blob,item.pixels,item.width,item.height,item.code,item.palette,item.palette_format)
