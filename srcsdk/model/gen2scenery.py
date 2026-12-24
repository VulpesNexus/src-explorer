"""srcsdk.model.gen2scenery -- which far scenery a unit of a track shows.

Burnout 3, Revenge, Dominator, and Legends keep their backdrops whole in
`STATIC.DAT` (`gen2track.StaticTrackObject`), and many are a low-detail copy of
a part of the track itself. Drawn all at once, such a copy lies on the real
road: eight of the backdrops sampled on PS2 have 0.89 to 1.0 of their area
within half a unit of it. **The game never draws them all in a race.** A
high-detail unit names the ones it shows, at the head of its
`CB4StreamedTrackPVS`, and the unit the player is in is the one asked.

*Decoded* from the code: `CB4StreamedTrack::RenderBeforeVehicles` of the Revenge
prototype of 2005-07-14 (0x2D7458, named by its map) loads eight signed bytes
from +4 of the current unit's PVS and hands each one that is not negative, times
eight, to `CB4StaticTrack::RenderBackdrop` as an address in `mpaBackdrops`,
before any streamed mesh. Burnout 3's retail SLUS_210.50 has the same loop once,
at file offset 0x11C924. `RenderAllBackdrops`, which draws every backdrop of a
range, is called by `CB4World::RenderFrontEnd` alone.

**Legends has no program with names here.** That its units' lists mean the same
rests on the files, whose record is the one above, and on pictures: from the
road, with the pieces no unit names left out, no hole opens in the skyline
[observed 2026-12-23, three courses of the prototype of 2005-06-06 at four
places each].

**One track slot of each title is the front end's room**, not a road: Burnout 3
and Legends `US/C5_V1`, Revenge and Dominator `US/S7_V1`, the place the cars
are shown in. It is made of backdrops alone. Its `STREAMED.DAT` holds one unit
of one triangle, or no byte at all, and no unit names a backdrop.
`RenderFrontEnd` (0x2D8A60) calls `RenderAllBackdrops` (0x2D6E60) with the
ranges 0, 1, and 2 in every frame: the backdrops up to the count at +20 of
`STATIC.DAT`, from there to the count at +21, and the rest. So all of them are
the room, at once. `STATIC.DAT` states 4 hulls or fewer for the 16 distinct
rooms of the corpus, and for each of the 482 distinct tracks as many as
`STREAMED.DAT` holds, 22 or more: a track whose file came out empty is told
from a room by that (`is_room`).

The names are Criterion's (`CB4StreamedTrackPVS` in both `.mdebug` witnesses;
Dominator's lacks the unused byte in front, so all of it is one byte lower)::

    +0  mn8NOTUSED                    +13  mn8ChevronToDraw
    +1  mn8VisibleMaterialCount       +14  mn8WaterBackdrop
    +2  mn8TransparentMaterialOffset  +15  mn8ReflectionBackdrop
    +3  mn8StopToDrawVehiclesOffset   +16  mrWaterPlaneHeight, f32
    +4  man8Backdrops[8]              +20  man16MaterialIndices
    +12 mn8TransparentBackdropOffset

**The reflection is drawn upside down, and nowhere else.** `RenderBeforeVehicles`
hands the unit's water, its reflection, and `mrWaterPlaneHeight` to
`CB4StaticTrack::RenderWater` (0x2D6D98), which sends each object of the
reflection through `RenderStaticObjectToReflectedCamera` (0x2D6C20) before it
draws the water over them. That function has no other caller, and no other code
of the build reads `mpaReflection` for drawing. The objects are a dark copy of a
skyline, standing where the skyline stands; they were drawn there too, over it,
on 102 of 1,118 distinct tracks until 2026-12-23. `mirror` is where they belong.

*Measured* over 48 tracks, six of each title and platform (2,526 units): every
index is -1 or one of `STATIC.DAT`'s own array, and the -1s come last, on all of
them. PS2 and Xbox state the same twelve bytes hull by hull (236 of 236 on two
Burnout 3 and two Revenge tracks); so do Xbox 360 on Revenge `AS/K1_V1` (26 of
26) and PSP on Dominator `RK/01_V1` (59 of 59). A track rebuilt for a platform
has its own lists, for its own arrays.

**Which unit the player is in** is `CB4StreamedTrack::TestPosition` (0x2D7090):
the four upright planes of `mTrackHull`, tried on nine hulls around the current
one (`gen2units.track_hulls`). It has no height. `Place.hull` adds the floor and
the top of the unit's own `mBoundingBox`, whose range is that of the unit's
meshes on all 509 units compared, because a viewer's eye can be far above a
track and is then in no unit.
"""
import collections
import struct

from . import bounds, gen2track, gen2units

#: The most hulls `STATIC.DAT` states for a front end's room.
ROOM_HULLS = 4


def is_room(static):
    """Whether a `gen2track.Track` is the front end's room."""
    return static is not None and static.hull_count <= ROOM_HULLS


#: Bytes from the PVS head's visible-material count to `man8Backdrops`.
FROM_VISIBLE_COUNT = 3
BACKDROP_SLOTS = 8

#: What one high-detail unit names, `backdrops` without the -1s. The other
#: three indices are None where the file has -1. `water_height` is stated for
#: every unit and means something where `water` is.
Named = collections.namedtuple(
    "Named", "backdrops transparent chevron water reflection water_height")


def named(pvs):
    """The `Named` of a `gen2track.UnitPVS`, or None where its head is cut."""
    at = gen2track.PVS_AT + pvs._geom[0] + FROM_VISIBLE_COUNT
    blob = pvs._blob
    if at + BACKDROP_SLOTS + 4 > len(blob):
        return None
    row = struct.unpack_from("%db" % (BACKDROP_SLOTS + 4), blob, at)
    height, = struct.unpack_from((">" if pvs.unit.be else "<") + "f", blob,
                                 gen2track.PVS_AT + 16)
    transparent, chevron, water, reflection = row[BACKDROP_SLOTS:]
    return Named(tuple(i for i in row[:BACKDROP_SLOTS] if i >= 0), transparent,
                 *((i if i >= 0 else None)
                   for i in (chevron, water, reflection)),
                 water_height=height)


def mirror_heights(streamed):
    """`{reflection index: height of the water it is mirrored in}`."""
    from ..codecs import base as codec_base
    codec, out = codec_base.get_codec("gen2streamed"), {}
    for place in streamed.places():
        pvs = codec.unit_pvs(streamed, place.index)
        row = named(pvs) if pvs is not None else None
        if row is not None and row.reflection is not None:
            out.setdefault(row.reflection, row.water_height)
    return out


def mirror(height):
    """The placement that turns a thing over in the water at `height`."""
    from . import mesh
    return mesh.from_rw_basis((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0),
                              (0.0, 2.0 * height, 0.0))


class PlaceHull(object):
    """The space of one unit: `mTrackHull`'s four planes, floor, and top.

    `margin` and `contains` answer as `bounds.Prism`'s do.
    """

    __slots__ = ("lanes", "base_y", "top_y")

    def __init__(self, lanes, base_y, top_y):
        self.lanes = tuple(lanes)
        self.base_y = base_y
        self.top_y = top_y

    def margin(self, point):
        """Signed distance to the nearest side; >= 0 means inside."""
        x, y, z = point[:3]
        return min(min(nx * x + nz * z - d for nx, nz, d in self.lanes),
                   y - self.base_y, self.top_y - y)

    def contains(self, point, tolerance=0.0):
        return self.margin(point) >= -tolerance


class Place(object):
    """One hull of the track. `index` is its high-detail unit's."""

    __slots__ = ("index", "hull_id", "_hull")

    def __init__(self, index, hull_id, hull):
        self.index = index
        self.hull_id = hull_id
        self._hull = hull

    def hull(self):
        """The `PlaceHull`, or None where the LOD unit states no hull."""
        return self._hull


def places(streamed):
    """`[Place]` of a `gen2track.StreamedFile`, in high-detail unit order."""
    lanes = dict((h.hull_id, h.lanes) for h in gen2units.track_hulls(streamed))
    out = []
    for hull_id, pair in streamed.hull_pairs().items():
        for index in pair:
            if streamed.classify(index)[0] != gen2track.Unit.HIGH_DETAIL:
                continue
            box = streamed.unit(index).bbox
            box = bounds.Prism([box[4 * k:4 * k + 4] for k in range(4)])
            out.append(Place(index, hull_id, PlaceHull(
                lanes[hull_id], box.base_y, box.top_y)
                if hull_id in lanes else None))
    out.sort(key=lambda place: place.index)
    return out
