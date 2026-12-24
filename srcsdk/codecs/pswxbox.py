"""srcsdk.codecs.pswxbox — an Xbox Burnout 2 world with no `.pss` beside it.

The element of an Xbox world mesh is chosen by its material, and the materials
are in the sibling `.pss` (`StreamedWorld.bind_material_properties`). Without
that file the element can still be told, because a world uses four and each has a
size of its own::

    16 bytes  position, color                        world16, drawn as lines
    20 bytes  position, normal, color                world20
    24 bytes  position, color, texture coordinates   world24
    28 bytes  the same, with a normal                world28

A unit packs its buffers on 16-byte boundaries, so the distance from a vertex
buffer to the next record allows one size only: the count of vertices times the
size, plus at most 15 bytes. Over the 180 world files of the three builds that
is the material's own answer on 246,306 meshes of 255,876, and it is never a
different one [observed].

The other 9,570 are each the last buffer of their unit [observed, 841 of 841
units of one build], which nothing follows. There the vertices decide: with the
right size every position lies in the unit's own prism, and only a size that
passes alone is taken.

This names no texture and no material. It gives a world opened on its own its
shape and its painted light.
"""
import math
import struct

from ..model import xboxmesh

#: Element size to `xboxmesh.LAYOUTS` key, for a streamed world.
BY_SIZE = {xboxmesh.LAYOUTS[name]["stride"]: name
           for name in ("world16", "world20", "world24", "world28")}
ALIGNMENT = 16
#: How far outside its unit's prism a vertex may lie, in world units.
SLACK = 1.0


def _fits(world, unit, mesh, used, size):
    """Whether every vertex the mesh draws lies in the unit's prism."""
    blob, start = world.blob, mesh.vertex_buffer
    prism = unit.hull()
    if prism is None \
            or start + (max(used) + 1) * size > unit.offset + unit.size:
        return False
    (x0, x1), (z0, z1) = prism.xz_extent()
    y0 = unit.base_y
    low = [v - SLACK for v in (x0, y0, z0)]
    high = [v + SLACK for v in (x1, y0 + unit.height, z1)]
    for index in used:
        point = struct.unpack_from(world.endian + "3f", blob,
                                   start + size * index)
        if not all(math.isfinite(v) and low[k] <= v <= high[k]
                   for k, v in enumerate(point)):
            return False
    return True


def layouts_by_extent(world):
    """`(mesh, layout or None, refusal)` for every indexed mesh."""
    for unit in world.units:
        meshes = [m for m in unit.meshes if m.index_count and m.vertex_buffer]
        marks = sorted({at for m in meshes for at in
                        (m.vertex_buffer, m.index_buffer, m.record_offset)})
        following = dict(zip(marks, marks[1:]))
        for mesh in meshes:
            used = set(xboxmesh.indices(world.blob, mesh.index_buffer,
                                        mesh.index_count))
            if not used:
                yield mesh, None, "its index list names no vertex"
                continue
            end = following.get(mesh.vertex_buffer)
            if end is None:
                sizes = [s for s in BY_SIZE if _fits(world, unit, mesh, used, s)]
            else:
                room = end - mesh.vertex_buffer
                sizes = [s for s in BY_SIZE
                         if 0 <= room - s * (max(used) + 1) < ALIGNMENT]
            if len(sizes) == 1:
                yield mesh, BY_SIZE[sizes[0]], None
            else:
                yield mesh, None, (
                    "%s vertex size fits its buffer, and the .pss that names "
                    "its material is not here"
                    % ("no" if not sizes else "more than one"))


def bind_by_extent(world):
    """Give every indexed mesh the element its buffer has room for.

    Returns how many meshes took one. A mesh with no single answer keeps
    `layout` None and says why, as it does when a material selects none.
    """
    bound = 0
    for mesh, layout, refusal in layouts_by_extent(world):
        mesh.layout, mesh.layout_refusal = layout, refusal
        mesh.stride = xboxmesh.LAYOUTS[layout]["stride"] if layout else 0
        bound += layout is not None
    return bound


def agreement(world, properties):
    """The share of meshes whose material selects the element that fits them.

    `properties` is a `.pss`'s `mxProperties` by material index. The answer is
    1.0 on all 180 worlds with their own `.pss`, and at most 0.931 on the 5,220
    pairings of a world with any other `.pss` of its build, its own reverse twin
    included [observed]. None when nothing can be compared.
    """
    assigned = world.mesh_materials()
    chosen = [xboxmesh.world_layout_for(p) for p in properties]
    agree = total = 0
    for mesh, layout, _refusal in layouts_by_extent(world):
        slot = assigned.get((mesh.unit, mesh.index))
        if slot is None or layout is None:
            continue
        total += 1
        agree += 0 <= slot < len(chosen) and chosen[slot] == layout
    return agree / total if total else None
