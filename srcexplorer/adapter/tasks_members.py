"""EXPLORE surface. Contextual member previews retain their container's decoder
and identity."""
from . import bootstrap
bootstrap.import_sdk()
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
