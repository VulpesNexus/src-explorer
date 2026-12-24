"""Bounded same-stem DS map/tile composition for read-only previews.

The existing text-BG layout is inferred, not native display acceptance.
Tile sheets remain available; map placement and palette banks produce the
separate composed view. No cross-directory or global companion search.
"""
from dataclasses import dataclass
from types import SimpleNamespace
from ..core import locator,openable,decodecontrol,preview

MAX_BYTES=4*1024*1024

@dataclass(frozen=True)
class ScreenResult:
    tracks: tuple=()
    companion: str=''
    reason: str=''

def _source(path):
    loc=locator.parse(str(path))
    if loc.last and loc.last.resolver in ('ds-chr','ds-container') and loc.last.key=='payload':loc=loc.parent
    if loc.segments and (len(loc.segments)!=1 or loc.last.resolver!=locator.DISC):raise ValueError('DS screen companion requires a direct file or disc member')
    name=loc.last.key if loc.last else loc.host
    stem,sep,ext=name.rpartition('.')
    if not sep or ext.lower() not in ('chr','map'):raise ValueError('DS screen companion requires a .chr or .map source')
    other=stem+('.map' if ext.lower()=='chr' else '.chr')
    return ext.lower(),str(loc.parent.child(locator.DISC,other)) if loc.last else other

def screen_for(path,model):
    """Compose a validated matching tile/map pair, retaining explicit limits."""
    from ..codecs import dscontainer as ds
    companion=''
    try:
        ext,companion=_source(path);decodecontrol.poll()
        got=openable.read(companion,limit=MAX_BYTES+1)
        if got.problem or getattr(got,'truncated',False):raise ValueError('DS screen companion unavailable or exceeds bounded read')
        if len(got.blob)>MAX_BYTES:raise ValueError('DS screen companion exceeds preview byte limit')
        # An LZSS pair emits at most18bytes from2inputbytes;9x is a
        # conservative upper bound before the size-less stream is expanded.
        if got.blob[:4]==ds.MAGIC_CHR:
            if 9*max(0,len(got.blob)-8)>MAX_BYTES:raise ValueError('DS companion expansion exceeds preview byte limit')
            other=ds.parse_chr(got.blob,'.map' if ext=='chr' else '.chr')
        elif ext=='map':other=SimpleNamespace(payload=ds.tiles_payload(got.blob))
        else:raise ValueError('DS map companion is not a measured compressed tile map')
        own=getattr(model,'payload',model)
        if not hasattr(own,'data') or len(own.data)>MAX_BYTES:raise ValueError('DS screen own payload exceeds preview byte limit')
        m,c=(other.payload,own) if ext=='chr' else (own,other.payload)
        if m.kind!='map' or c.kind!='tiles' or m.rows not in (24,32) or not 0<=m.extra<=15:raise ValueError('DS screen pair is outside measured map layout')
        if len(m.entries)!=m.rows*32:raise ValueError('DS screen map entry extent invalid')
        tiles=c.data[ds.PALETTE_BYTES:];highest=max(e&1023 for e in m.entries)
        bpp=c.bpp;count=len(tiles)//(64 if bpp==8 else 32);evidence='neighbor-repetition bit-depth inference'
        if highest>=count and len(tiles)%32==0 and highest<len(tiles)//32:
            bpp=4;count=len(tiles)//32;evidence='4 bpp required by the map tile index extent'
        if bpp not in (4,8) or not tiles or len(tiles)%(64 if bpp==8 else 32) or highest>=count:raise ValueError('DS map references a tile outside its matching sheet')
        decodecontrol.poll()
        picture=ds.compose_screen(m,SimpleNamespace(kind='tiles',data=c.data,bpp=bpp,count=count),transparent_index_zero=True)
        decodecontrol.poll()
        note='Composed from the same-stem .map and .chr using recorded tile indices, flips, and 4-bpp palette banks; '+evidence+'. Color index zero is transparent under the text-BG convention. The 180-byte map header and native background priority remain unmeasured.'
        return ScreenResult((preview.ImageTrack('Mapped image — %d bpp'%bpp,width=picture.width,height=picture.height,rgba=picture.rgba,note=note),),companion)
    except (OSError,ValueError,TypeError,IndexError) as error:
        return ScreenResult(companion=companion,reason=str(error))
