"""srcsdk.knowledge.startline -- where a race on a track begins.

Every game states its start grid in the file that holds the track's gameplay:
Burnout 1 in its `.sgd`, Burnout 2 in its `.bgd`, Burnout 3 and later in
`GAMEDATA.BGD`, and Legends DS along the route of its `.ngp`. Each slot is a
position on the road and the direction a car faces there. This module gives the
one shape for all of them, for a viewer that wants to stand on the road.
"""


def grid(model):
    """`[(position, direction)]` of one decoded gameplay file, or `[]`."""
    for places, headings in (("start_positions", "start_directions"),
                             ("grid_positions", "grid_directions")):
        rows = getattr(model, places, None)
        if rows:
            return [(tuple(p[:3]), tuple(d[:3]))
                    for p, d in zip(rows, getattr(model, headings))]
    if getattr(model, "stages", None) and hasattr(model, "endian"):
        return _stage_grid(model)
    return []


def _stage_grid(model):
    from ..model import gameplay
    read = gameplay.read(model, model.stages[0])
    for layer in read.layers:
        if layer.name == "start positions":
            rows = [row.get("mMatrix") or ()
                    for row in read.records(layer, model.blob, model.endian)]
            return [(tuple(m[12:15]), tuple(m[8:11]))
                    for m in rows if len(m) >= 16]
    return []


def ds_grid(name, races):
    """The same for a Legends DS track, in the list's units."""
    from ..model import dsraces, dstrack
    for layout in races:
        rows = dsraces.start_grid(name, layout)
        if rows:
            return [(tuple(dstrack.from_world(*p)), tuple(d)) for p, d in rows]
    return []


def behind(rows):
    """Where to stand to see the whole grid: `[(position, direction)]`, the
    best place first and the slots themselves after it. Level with the last
    car and halfway between the outer ones; `[]` for an empty grid."""
    usable = [(p, d) for p, d in rows
              if d[0] * d[0] + d[2] * d[2] > 0.25]
    if not usable:
        return []
    ahead = usable[0][1]

    def along(row):
        return row[0][0] * ahead[0] + row[0][2] * ahead[2]

    def across(row):
        return row[0][0] * ahead[2] - row[0][2] * ahead[0]

    last = min(usable, key=along)
    sides = [across(row) for row in usable]
    step = (min(sides) + max(sides)) / 2.0 - across(last)
    size = ahead[0] * ahead[0] + ahead[2] * ahead[2]
    middle = (last[0][0] + ahead[2] * step / size, last[0][1],
              last[0][2] - ahead[0] * step / size)
    return [(middle, ahead)] + usable
