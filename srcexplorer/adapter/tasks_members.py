"""EXPLORE surface. Contextual member previews retain their container's decoder
and identity."""
from . import bootstrap
bootstrap.import_sdk()
from srcsdk.bin.pe import machine_name
from srcsdk.core import locator as locators
from . import tasks_preview


def navigation_members(asset, members, address):
    """Project one decoded loading-picture wrapper as a leaf, by identity.

    Its explicit raw TXD locator remains resolvable. No name comparison or
    general single-child collapsing: standalone/multi-record TXDs stay whole.
    """
    members=tuple(members)
    loc=locators.parse(address)
    if (loc.last is not None and loc.last.resolver=='loadscrn'
            and getattr(getattr(asset,'codec',None),'name','')=='txd'
            and len(members)==1):
        tracks=(getattr(asset,'previews',None) or {}).get('image',())
        if len(tracks)==1 and tracks[0].viewable:
            return ()
    return members


#: What an Xbox 360 package brings, by the content type it states. The disc's
#: own console update and a game's update are one type, told by the title.
_PACKAGES={0x2:"Downloaded content (Xbox 360)",0xB0000:"Game update (Xbox 360)"}
_CONSOLE=0xFFFE07D1


def stated_words(asset):
    """``(name, kind)`` of a file that says itself what it is, or ``None``.

    An Xbox 360 package has a serial number for a file name, and states its
    name: *Your new Dolby car*. A program file states its processor."""
    codec,model=getattr(getattr(asset,"codec",None),"name",""),getattr(asset,"model",None)
    if codec=="pe" and model is not None and machine_name(model.machine).startswith("powerpc"):
        return "","Program (Xbox 360)"
    if codec!="stfs" or model is None:
        return None
    if model.content_type==0x2 and [f.name for f in model.files]==["Content.txt"]:
        # Fifteen bytes that say *ThisIsContent*: it opens a car the disc has.
        return model.display_name,"Downloaded key (Xbox 360) for a car that is on the disc"
    kind="Console update (Xbox 360)" if model.title_id==_CONSOLE else \
        _PACKAGES.get(model.content_type,"Xbox 360 package")
    return model.display_name,kind


def image_context(session, address):
    """Return (parent asset, raster index, context) for an actual TXD record.

    No records are decoded as standalone formats. The parent must already be
    open (it supplied the member listing); missing/ambiguous records refuse.
    """
    loc = locators.parse(address)
    if not loc.last or loc.last.resolver != 'txd':
        return None
    parent = session.asset(str(loc.parent)) if session is not None else None
    if parent is None:
        return None
    tracks = (getattr(parent, 'previews', None) or {}).get('image', ())
    hits = [(i, t) for i,t in enumerate(tracks)
            if str(getattr(t.obj, 'index', '')) == loc.last.key]
    if len(hits) != 1:
        return None
    index, track = hits[0]
    return parent, index, 'Texture %s in %s' % (track.label, str(loc.parent))
