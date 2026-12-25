"""srcsdk.tools.rcxreturn — an edited Burnout 2 PS2 car back into its file.

    python -m srcsdk.tools.rcxreturn <bundle> <source.rcx> [--out DIR] [--plan] [--glass V]

The Blender return route for Generation 1 cars (RC21; topology, removals,
tags and replacement bodies RC23). Until RC21 a Burnout 2 `.rcx` exported to
Blender and nothing came back. The pieces existed separately, and this module
joins them:

* `blender.sceneread` writes `vehicle_geometry.json` for every render mesh
  whose fingerprint moved: three engine-space positions per face, in face
  order, named by `(kind, index)` (`codecs.rcx.RCX_INDEX`); since BA² 0.13.0
  (route 2) also the texture coordinates per corner, the objects deleted or
  emptied, and the car's tag points when the author moved, added or removed
  one (the *Burnout 2 Tags* collection);
* a mesh that kept its topology is joined to the object's own triangle list
  (`model.worldedit.vertices_from_corners`) and its positions regenerated in
  the source's own strips (`tools.vehiclegen`), byte-identical where nothing
  moved;
* a mesh whose faces changed -- added, deleted, split, or a whole new body in
  the object's slot -- is **rebuilt from its triangles** (`model.rcxauthor`:
  welded, stripped under Burnout 2's own winding rule, encoded, its damage
  morph transferred from the source car's stored field), and the container
  is re-laid out around it (`codecs.rcxlayout`);
* an object deleted in Blender (a body panel, a flying part, a whole flying
  slot) is removed, and the flying slots close up.

**What follows the body** (`finish`, owner `model.rcxbody`): the bounding box
(re-derived), the collision cage and the flying boxes (`model.rcxhull`), the
body shadow (`model.rcxshadow`: moved with the body, or built from the new
body when most of it was replaced), the light, glass and exhaust tags
(`model.rcxtags`: moved with the body, unless the author placed them, and
checked against the body either way) and the bounding sphere (kept while it
holds the body, re-derived when it does not). The wheels, their placements
and radii, the physics and the skin are never moved because the body moved.

**What the author sets beside the body (RC24).** A body panel or flying part
moved, turned or scaled in Blender's Object Mode arrives baked into its own
vertices (`blender.sceneread`), and is written as any reshape is. When every
part of one flying slot moved by the same pure translation, the move is
written where retail keeps it instead -- the slot's matrix and its cache
(`_plan_placements`), so the detached part tumbles about its own place in a
crash. The glass transparency (`mrGlassOpacity`, +140) is written when the
caller sets it (`glass_opacity=`, `with_glass_opacity`); unset, the source's
four bytes stay.

**What it does not write.** The other file of the pair: a car's `.rcx` (race
model) and `.rcf` (front-end model) are different meshes (measured RC21: 2 of
26-31 objects agree per car), so an edit to one is not an edit to the other;
the car project (`tools.b2carproject`) keeps their shared shadow and tags
equal. Xbox, GameCube and layout revisions 0x0009 and 0x000A are refused,
because the generator writes PS2 revision 0x000B only; the 2002-08-31
prototypes share that layout and are admitted.

**Never in place.** The destination is refused before anything is read when
it is the source (`core.atomicwrite.destination_refusal`), the write is
verify-then-commit, and the committed file is read back and re-parsed.
"""
import argparse
import hashlib
import json
import os
import struct
import sys

from ..codecs import base as codec_base
from ..codecs import rcx as rcx_mod
from ..core import atomicwrite
from ..model import bundle as bundle_mod
from ..model import (ps2mesh, rcxauthor, rcxbody, rcxhull, rcxshadow,
                     rcxtags, vehicleskinb2, vifencode, worldedit)
from . import vehiclegen


class RcxReturnError(ValueError):
    """The edit cannot be written; the sentence says why."""


class NoRecord(RcxReturnError):
    """The bundle carries no reshaped mesh: nothing to apply, not a fault."""


class NotTheSource(RcxReturnError):
    """The chosen file is not the one the bundle was exported from."""


class OldAddon(RcxReturnError):
    """The bundle was saved in Blender by an add-on older than the route."""


#: The oldest car-route revision this module accepts (BA² 0.11.0). A bundle
#: saved in Blender without it is refused as `OldAddon`.
CAR_ROUTE = 1
#: The route BA² 0.13.0 writes (RC23): texture coordinates per corner,
#: removed objects, tag points. Restated across the add-on's process boundary
#: as `blender.sceneread.CAR_ROUTE`; `test_rc21_closure` holds the two equal.
CURRENT_ROUTE = 2
#: The route a rebuilt mesh, a removed object or authored tags need.
TOPOLOGY_ROUTE = 2
#: The first add-on that writes the route, the first that writes topology,
#: and the archive a package ships it in, for the sentence a person reads.
ADDON_REQUIRED = "0.11.0"
TOPOLOGY_ADDON = "0.13.0"
ADDON_ARCHIVE = "blender/BABA.zip"

#: A body counts as **replaced** when the objects rebuilt or removed held at
#: least this share of the source body's vertices: its shadow is then built
#: from the new body rather than moved, and the donor's tags must be placed
#: by the author or pass the envelope check after a box mapping.
REPLACED_SHARE = 0.5

EXTENSIONS = (".rcx", ".rcf")

#: `mrGlassOpacity`: one float32 at +140 in the race and the front-end model.
#: The race model's is the glass material's alpha at Init and in every frame
#: of the NORMAL glass state (*CRaceCar.cpp:2771*, *:1173*; reconstructed
#: source, inferred for retail). Retail (22 NTSC-U cars, decoded): 0.15
#: (CLASSIC), 0.5 (12 cars), 0.75 (9 cars), equal in both models on 22 of 22
#: (*rc24/research/CARRIED_DOMAINS.md* §1.2).
GLASS_RANGE = (rcx_mod.OFF_GLASS_OPACITY, rcx_mod.OFF_GLASS_OPACITY + 4)
#: The values retail ships; outside them the look is unmeasured.
GLASS_RETAIL = (0.15, 0.75)

#: A flying slot's matrix and its cache (`mFlyingMatrices[s]`,
#: `mFlyingMatrixCache[s]`): `RwMatrixTag` rows, right, up, and at, then the
#: position at +48. Retail: 175 of 175 slot matrices are pure translations
#: and every matrix equals its cache (22 cars, decoded).
SLOT_ROWS = (rcx_mod.OFF_FLYING_MATRICES, rcx_mod.OFF_FLYING_MATRIX_CACHE)
POS_IN_ROW = 48
#: How near a part's Object Mode move must be to a pure translation, and two
#: parts' translations to each other, to count as one slot move (meters and
#: matrix entries). The add-on stamps the import's world matrix at six
#: decimals, so a pure drag reads back within about 1e-6.
PLACEMENT_TOL = 1e-5


def writable(path, blob=None):
    """`(ok, why)` — can an edited bundle of this car go home?

    Cheap enough for a button: the extension, then a parse of the header.
    """
    ext = os.path.splitext(path or "")[1].lower()
    name = os.path.basename(path or "") or "This file"
    if ext not in EXTENSIONS:
        return False, "%s is not a Burnout 2 car (.rcx or .rcf)." % name
    try:
        if blob is None:
            from ..core import openable
            blob = openable.read_bytes(path)
        car = codec_base.get_codec("rcx").parse(
            blob, codec_base.Context(source=path))
    except Exception as exc:                                 # noqa: BLE001
        return False, "%s could not be read: %s" % (name, exc)
    revision = car.version & 0xFFFF
    if car.endian != "<" or revision != vifencode.SUPPORTED_REVISION:
        return False, (
            "%s is a Burnout 2 car the SDK reads and does not regenerate: "
            "geometry goes back into PlayStation 2 cars of layout revision "
            "0x%04X only (the retail builds and the 2002-08-31 prototypes), "
            "and this one declares 0x%04X%s."
            % (name, vifencode.SUPPORTED_REVISION, revision,
               "" if car.endian == "<" else " in big-endian byte order"))
    return True, ""


def _endian(blob):
    return rcx_mod.RcxCodec()._endian(blob)


def glass_value(value):
    """`value` as the float32 the file stores, or `RcxReturnError` naming
    the range.

    **(0, 1], and nothing else.** The game writes it into the glass
    material's alpha (an opacity), so 0 would draw no glass at all and above
    1 has no meaning; a value outside retail's 0.15-0.75 is accepted and its
    look is unmeasured."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise RcxReturnError("the glass transparency must be a number "
                             "between 0 and 1, and %r is not one" % (value,))
    v32 = struct.unpack("<f", struct.pack("<f", v))[0] if v == v and \
        abs(v) < 3.4e38 else v
    if not (0.0 < v32 <= 1.0):
        raise RcxReturnError(
            "the glass transparency must be above 0 and at most 1 (the "
            "glass material's opacity: 0 draws no glass, 1 is opaque); %r "
            "is outside that range. Retail cars use 0.15, 0.5, and 0.75."
            % (value,))
    return v32


def glass_opacity_of(blob):
    """The model's `mrGlassOpacity` (+140), as the game reads it."""
    return struct.unpack_from(_endian(blob) + "f", blob,
                              rcx_mod.OFF_GLASS_OPACITY)[0]


def with_glass_opacity(blob, value):
    """`blob` with `mrGlassOpacity` set to `value` (`glass_value`); exactly
    four bytes change, or none when it already holds that value. `None`
    returns `blob` unchanged."""
    if value is None:
        return blob
    v = glass_value(value)
    word = struct.pack(_endian(blob) + "f", v)
    a, b = GLASS_RANGE
    if blob[a:b] == word:
        return blob
    return blob[:a] + word + blob[b:]


def _read_record(bundle):
    path = os.path.join(bundle, bundle_mod.VEHICLE_GEOMETRY_DATA)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _identity(bundle):
    """`(path, sha256, bytes)` the bundle's manifest records, or None."""
    try:
        doc = bundle_mod.read(bundle)
    except Exception:                                        # noqa: BLE001
        return None
    ref = (doc or {}).get("source_ref") or {}
    if not ref.get("sha256"):
        return None
    return ref.get("path"), ref.get("sha256"), ref.get("bytes")


def _refuse_old_addon(bundle):
    """Raise `OldAddon` when Blender saved this bundle without the route.

    **An older add-on's save is not an untouched car** (RC21 Candidate 2,
    audit item 6). Both carry no `vehicle_geometry.json`, and RC21 Candidate 1
    answered both *nothing to apply*; a tester with RC20's add-on installed by
    hand reshaped a car and was told nothing had changed. A bundle saved in
    Blender (`edited_in`) by 0.11.0 or later carries `saved_by.car_route`.
    """
    try:
        doc = bundle_mod.read(bundle) or {}
    except Exception:                                        # noqa: BLE001
        return
    if doc.get("edited_in") != "blender":
        return
    stamp = doc.get("saved_by") or {}
    try:
        route = int(stamp.get("car_route") or 0)
    except (TypeError, ValueError):
        route = 0
    if route >= CAR_ROUTE:
        return
    said = stamp.get("addon") or "an add-on older than %s" % ADDON_REQUIRED
    raise OldAddon(
        "This bundle was saved in Blender by %s, which does not record a "
        "reshaped Burnout 2 car, so SRC cannot see your edit. Install BA² %s "
        "or later from %s (Blender: Edit > Preferences > Add-ons > Install), "
        "export the car again, and reshape the new import: a scene imported "
        "by the older add-on carries no record of the car's meshes."
        % ("BA² " + said if stamp.get("addon") else said, ADDON_REQUIRED,
           ADDON_ARCHIVE))


def _upgrade(what):
    return ("%s needs the edit recorded by BA² %s or later (it records the "
            "texture coordinates a rebuilt mesh needs): install it from %s, "
            "export the car again, and repeat the edit"
            % (what, TOPOLOGY_ADDON, ADDON_ARCHIVE))


class Plan(object):
    """What a return would do.

    `tables` maps `(kind, index)` to `{source position: edited position}` for
    every vertex that moved (an object that kept its topology); `rebuilt`
    maps `(kind, index)` to the `model.rcxauthor.Mesh` of an object whose
    faces changed; `removed` names objects to drop; `tags` is the author's
    `{class: [(position, direction)]}` or None (the car's own tags follow).
    `glass` is the glass transparency to write (a float32 value) or None
    (the source's stays); `placements` maps a source flying slot to its new
    position, float32 (`_plan_placements`); `object_moves` keeps each
    record entry's Object Mode move (`blender.sceneread`), engine-space 4x3.
    """

    def __init__(self, source, blob, car):
        self.source = source
        self.blob = blob
        self.car = car
        self.tables = {}
        self.moved = {}
        self.rebuilt = {}
        self.removed = set()
        self.tags = None
        #: `(model.vehicleskinb2.Raster, report)` of a painted skin, or None.
        self.skin = None
        self.glass = None
        self.placements = {}
        self.object_moves = {}
        self.route = CAR_ROUTE
        self.refused = []
        self.checked = 0
        self.reports = {}

    @property
    def applicable(self):
        return bool(self.tables or self.rebuilt or self.removed
                    or self.tags is not None or self.skin is not None
                    or self.glass is not None or self.placements)

    def derives_shadow(self):
        """True when the write builds the body shadow from the new body
        (`finish`): the body was replaced (`REPLACED_SHARE`) and the author
        neither reshaped nor drew the shadow. **Said in the plan** (RC24): the
        independent verifier V-B2-AUTHOR-SKIN-FRONT found the race write's
        lists and the Explorer plan silent about it, the shadow named only
        inside `reports["shadow"]`."""
        own = (rcxshadow.BODY_SHADOW in self.tables
               or rcxshadow.BODY_SHADOW in self.rebuilt)
        return not own and replaced_share(self.blob, self) >= REPLACED_SHARE

    def derived(self):
        """The objects the write derives rather than takes from Blender."""
        return (["%s[%d]" % rcxshadow.BODY_SHADOW] if self.derives_shadow()
                else [])

    def as_dict(self):
        return {"source": self.source,
                "objects": [{"object": "%s[%d]" % k, "moved": self.moved[k]}
                            for k in sorted(self.tables)],
                "rebuilt": [{"object": "%s[%d]" % k,
                             "triangles": len(m.faces)}
                            for k, m in sorted(self.rebuilt.items())],
                "removed": ["%s[%d]" % k for k in sorted(self.removed)],
                "derived": self.derived(),
                "tags": (None if self.tags is None else
                         dict((k, len(v)) for k, v in self.tags.items())),
                "skin": (None if self.skin is None else self.skin[1]),
                "glass_opacity": self.glass,
                "flying_placements": placement_rows(self.placements),
                "refused": list(self.refused),
                "checked": self.checked}


def placement_rows(placements):
    """`[[slot, [x, y, z]], ...]`: a plan's slot placements as JSON rows,
    in slot order (`facts_of`, the build summary)."""
    return [[int(s), [float(c) for c in p]]
            for s, p in sorted((placements or {}).items())]


def _object(car, kind, index):
    for obj in car.objects:
        if obj.kind == kind and obj.index == index:
            return obj
    return None


def _triples(flat):
    """A flat per-corner list as one triple per face."""
    if flat is None:
        return None
    return [flat[i:i + 3] for i in range(0, len(flat), 3)]


def _plan_tags(record, out):
    tags = record.get("tags")
    if tags is None:
        return
    if out.route < TOPOLOGY_ROUTE:
        out.refused.append(_upgrade("Moving or adding a tag point"))
        return
    parsed = {}
    for name, rows in (tags or {}).items():
        if name not in rcxtags.CLASS_WORD:
            out.refused.append(
                "%s: tag points of this class cannot be written (no retail "
                "car uses the class, so its number is unmeasured)" % name)
            continue
        good = []
        for row in rows or ():
            pos = [float(c) for c in (row.get("position") or ())][:3]
            d = [float(c) for c in (row.get("direction") or (0, 0, 0))][:3]
            if len(pos) != 3 or len(d) != 3:
                out.refused.append("%s: a tag point without a position" % name)
                continue
            good.append((tuple(pos), tuple(d)))
        parsed[name] = good
    out.tags = parsed


def _plan_skin(bundle, out):
    """A painted skin the add-on saved beside the indexed original
    (`blender.sceneread.EDITED_SUFFIX`), requantised against the source
    car's own raster (`model.vehicleskinb2.from_png`). An unpainted picture
    is byte-identical and plans nothing."""
    try:
        doc = bundle_mod.read(bundle) or {}
    except Exception:                                        # noqa: BLE001
        return
    folder = bundle_mod.textures_path(bundle)
    for entry in doc.get(bundle_mod.TEXTURE_INDEX) or ():
        edited = entry.get("edited_file")
        if not edited:
            continue
        path = os.path.join(folder, edited)
        if not os.path.isfile(path):
            out.refused.append("the painted skin %s is named and missing"
                               % edited)
            continue
        try:
            site = vehicleskinb2.skin_site(out.blob, out.source)
        except vehicleskinb2.SkinRefused as exc:
            out.refused.append(str(exc))
            continue
        name = (entry.get("name") or "").lower()
        if name and site.name and name != site.name.lower():
            # The rev counter, or an image the car does not hold: offered
            # nowhere, refused by name.
            out.refused.append(
                "%s was painted, and only the car's skin (%s) is written"
                % (entry.get("name"), site.name))
            continue
        old = vehicleskinb2.read(out.blob, site)
        with open(path, "rb") as fh:
            png = fh.read()
        try:
            raster, report = vehicleskinb2.from_png(png, old, site.width,
                                                    site.height)
        except (vehicleskinb2.SkinRefused, ValueError, TypeError) as exc:
            out.refused.append("the painted skin could not be read: %s"
                               % exc)
            continue
        if raster.indices == old.indices and raster.palette == old.palette:
            continue
        out.skin = (raster, report)


def _plan_glass(out, glass_opacity):
    """`out.glass` set to `glass_opacity` (`glass_value`), or left None when
    it is None or the source already holds that value."""
    if glass_opacity is None:
        return
    v = glass_value(glass_opacity)
    if struct.pack(out.car.endian + "f", v) != \
            out.blob[GLASS_RANGE[0]:GLASS_RANGE[1]]:
        out.glass = v


def plan(bundle, source, glass_opacity=None):
    """Read the bundle's record against the source car. Writes nothing.

    Raises `RcxReturnError` when the car is not writable, the bundle holds no
    record, or the source is not the file the bundle was made from. A refusal
    about one mesh is recorded in `Plan.refused` and does not stop the others.
    `glass_opacity` (RC24) is the glass transparency to write, or None to
    keep the source's; a value outside (0, 1] raises.
    """
    from ..core import openable
    blob = openable.read_bytes(source)
    ok, why = writable(source, blob)
    if not ok:
        raise RcxReturnError(why)
    identity = _identity(bundle)
    if identity is None:
        # **Fail closed** (RC21 verifier D8). Without the digest only the face
        # count separates two cars, and the same body ships in several
        # regions with identical topology.
        raise NotTheSource(
            "This bundle does not name the file it was exported from (its "
            "manifest is missing, unreadable, or records no digest), so SRC "
            "cannot confirm that %s is that file. Export the car again and "
            "edit the new bundle." % os.path.basename(source))
    _path, digest, size = identity
    got = hashlib.sha256(blob).hexdigest()
    if got != digest:
        raise NotTheSource(
            "%s is not the file this bundle was made from (%d bytes, "
            "sha256 %s…; the bundle names %s bytes, %s…). Applying it "
            "would put the edit into another car."
            % (os.path.basename(source), len(blob), got[:12], size,
               str(digest)[:12]))
    record = _read_record(bundle)
    if record is None:
        car = codec_base.get_codec("rcx").parse(
            blob, codec_base.Context(source=source))
        painted = Plan(source, blob, car)
        _plan_skin(bundle, painted)
        _plan_glass(painted, glass_opacity)
        if painted.skin is not None or painted.refused or \
                painted.glass is not None:
            return painted
        _refuse_old_addon(bundle)
        raise NoRecord(
            "This bundle carries no %s: nothing in it was reshaped, or it was "
            "saved by an add-on older than RC21."
            % bundle_mod.VEHICLE_GEOMETRY_DATA)
    car = codec_base.get_codec("rcx").parse(
        blob, codec_base.Context(source=source))
    out = Plan(source, blob, car)
    try:
        out.route = int(record.get("route") or CAR_ROUTE)
    except (TypeError, ValueError):
        out.route = CAR_ROUTE
    ext = os.path.splitext(source)[1].lower()
    rebuildable = rcxauthor.REBUILDABLE.get(ext, ())
    for entry in record.get("meshes") or ():
        kind, index = str(entry.get("kind")), int(entry.get("index"))
        key = (kind, index)
        label = "%s[%d]" % key
        out.checked += 1
        obj = _object(car, kind, index)
        if obj is None or obj.block is None or \
                not hasattr(obj.block, "unpacks"):
            out.refused.append(
                "%s: this car has no render object %s" % (label, label))
            continue
        corners = entry.get("corners") or []
        uvs = entry.get("uvs")
        move = entry.get("object_move")
        if move is not None and len(move) == 12:
            out.object_moves[key] = tuple(float(c) for c in move)
        if not corners:
            if out.route >= TOPOLOGY_ROUTE and kind in rcxauthor.REMOVABLE:
                out.removed.add(key)
            elif kind not in rcxauthor.REMOVABLE:
                out.refused.append(
                    "%s: every face was deleted, and a Burnout 2 car needs "
                    "its %s object; keep at least one face" % (label, kind))
            else:
                out.refused.append("%s: %s" % (label, _upgrade(
                    "Removing a part")))
            continue
        mesh = rcx_mod.car_mesh(blob, obj.block, car.endian, name=label)
        why = None
        try:
            vertices, moved = worldedit.vertices_from_corners(mesh, corners)
        except worldedit.WorldEditError as exc:
            why = str(exc)
        table = {}
        if why is None and moved:
            # Only a vertex a face reaches votes. One no triangle references
            # keeps its source position in `vertices`, and a strip-seam twin
            # of a moved vertex would otherwise read as a clash; the
            # transform is a function of position, so it moves the twin
            # along with the vertex it repeats.
            referenced = set()
            for t in worldedit.emitted_triangles(mesh):
                referenced.update((t.a, t.b, t.c))
            for i, (before, after) in enumerate(zip(mesh.vertices, vertices)):
                if i not in referenced:
                    continue
                k = tuple(float(c) for c in before[:3])
                value = tuple(float(c) for c in after[:3])
                first = table.setdefault(k, value)
                if worldedit._apart(first, value):
                    why = (
                        "two vertices share the position %r in the file and "
                        "were moved apart. The file stores one position for "
                        "both (a strip seam, or a hard edge or UV seam where "
                        "Blender shows two vertices), so they must move "
                        "together: select every vertex at that point (or "
                        "merge by distance first), or none."
                        % (tuple(round(c, 4) for c in k),))
                    break
        if (why is None and uvs is not None
                and out.route >= TOPOLOGY_ROUTE
                and _uvs_changed(mesh, uvs)):
            # **The texture coordinates changed** (RC23 audit F3): the
            # strips hold one UV per vertex, and a re-unwrap may split a
            # vertex, so the object is rebuilt from its faces, which carry
            # the author's UVs. Before RC23 they were dropped.
            why = "the texture coordinates changed"
        if why is not None:
            # **The topology changed**: rebuild the object from its
            # triangles, when the record carries what a rebuild needs.
            if kind not in rebuildable:
                out.refused.append("%s: %s" % (label, why))
                continue
            if out.route < TOPOLOGY_ROUTE:
                out.refused.append("%s: %s %s." % (label, why, _upgrade(
                    "Rebuilding this mesh from its faces")))
                continue
            if uvs is None and kind != "shadow":
                out.refused.append(
                    "%s: the faces changed and the record carries no texture "
                    "coordinates for them, so the mesh cannot be rebuilt "
                    "(give it a UV map in Blender)" % label)
                continue
            try:
                welded = rcxauthor.weld(_triples(corners), _triples(uvs)
                                        if kind != "shadow" else None)
            except rcxauthor.AuthorError as exc:
                out.refused.append("%s: %s" % (label, exc))
                continue
            if not welded.faces:
                out.refused.append("%s: no drawable triangle is left" % label)
                continue
            if (kind == "shadow"
                    and len(welded.faces) > rcxshadow.TRIANGLE_BUDGET):
                # **A shadow drawn in Blender wins** over the one SRC
                # follows or builds, within what retail shows the game
                # drawing: the largest retail body shadow has 890
                # triangles (22 NTSC-U cars). Beyond it is unmeasured.
                out.refused.append(
                    "%s: the shadow drawn in Blender has %d triangles and no "
                    "retail car's has more than %d, so SRC does not write it "
                    "(a larger one has never been seen in the game). Reduce "
                    "it (Decimate) or delete its faces to let SRC build one "
                    "from the body" % (label, len(welded.faces),
                                       rcxshadow.TRIANGLE_BUDGET))
                continue
            out.rebuilt[key] = welded
            continue
        if not moved:
            continue
        out.tables[key] = dict(
            (k, v) for k, v in table.items() if worldedit._apart(k, v))
        out.moved[key] = moved
    for entry in record.get("removed") or ():
        key = (str(entry.get("kind")), int(entry.get("index", -1)))
        label = "%s[%d]" % key
        if _object(car, *key) is None:
            out.refused.append(
                "%s: this car has no render object %s" % (label, label))
        elif key[0] not in rcxauthor.REMOVABLE:
            out.refused.append(
                "%s was deleted, and a Burnout 2 car needs its %s object: it "
                "is kept as it was" % (label, key[0]))
        elif out.route < TOPOLOGY_ROUTE:
            out.refused.append("%s: %s" % (label, _upgrade("Removing a part")))
        else:
            out.removed.add(key)
    _plan_tags(record, out)
    _plan_skin(bundle, out)
    for key in list(out.removed):
        out.tables.pop(key, None)
        out.rebuilt.pop(key, None)
    _plan_placements(out)
    _plan_glass(out, glass_opacity)
    return out


def _translation(move):
    """The translation of an engine-space 4x3 move when its 3x3 is the
    identity (`PLACEMENT_TOL`), else None."""
    eye = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    if any(abs(a - b) > PLACEMENT_TOL for a, b in zip(move[:9], eye)):
        return None
    return tuple(move[9:12])


def _f32(values):
    return tuple(struct.unpack("<3f", struct.pack("<3f", *values)))


def _plan_placements(out):
    """Whole-slot translations written as the slot's matrix (RC24, P3).

    The add-on bakes an Object Mode move into the part's vertices and says
    what the move was (`object_move`). When **every** part of flying slot
    `s` moved by the same pure translation `t`, the slot's matrix carries
    it instead, as retail does (175 of 175 slot matrices are translations;
    the vertices stay local): `M' = M @ T(t)`, its position `M` applied to
    `t`, written to the matrix and its cache. Each part's table becomes
    what is left after taking `t` off its vertices, so a part also reshaped
    in Edit Mode keeps that reshape, and a part that only moved leaves the
    tables. A slot with a rebuilt part, a part that did not move, a turn or
    a scale falls back to the baked vertices, which are already planned."""
    by_slot = {}
    for obj in out.car.objects:
        if obj.kind == "flying":
            by_slot.setdefault(obj.index // rcx_mod.FLYING_INDEX_STRIDE,
                               []).append((obj.kind, obj.index))
    for slot, keys in sorted(by_slot.items()):
        present = [k for k in keys if k not in out.removed]
        if not present or slot >= len(out.car.flying_matrices):
            continue
        matrix = out.car.flying_matrices[slot]
        if matrix is None:
            continue
        if any(k in out.rebuilt or k not in out.tables
               or k not in out.object_moves for k in present):
            continue
        moves = [_translation(out.object_moves[k]) for k in present]
        if any(t is None for t in moves):
            continue
        t = moves[0]
        if any(max(abs(a - b) for a, b in zip(t, u)) > PLACEMENT_TOL
               for u in moves[1:]):
            continue
        if not worldedit._apart(t, (0.0, 0.0, 0.0)):
            continue
        for key in present:
            table = {}
            for k, v in out.tables[key].items():
                left = (v[0] - t[0], v[1] - t[1], v[2] - t[2])
                if worldedit._apart(k, left):
                    table[k] = left
            if table:
                out.tables[key] = table
                out.moved[key] = len(table)
            else:
                out.tables.pop(key)
                out.moved.pop(key, None)
        out.placements[slot] = _f32(
            rcx_mod.mesh_mod.transform_point(matrix, t))


def _apply_placements(planned, blob):
    """`blob` with each planned slot's position written into its matrix and
    its cache (`SLOT_ROWS`), in the source's slot numbering: done before
    any slot closes up, so the rows travel with their slot."""
    if not planned.placements:
        return blob
    buf = bytearray(blob)
    e = planned.car.endian
    for slot, pos in planned.placements.items():
        for base in SLOT_ROWS:
            struct.pack_into(e + "3f", buf, base + rcx_mod.MATRIX_SIZE * slot
                             + POS_IN_ROW, *pos)
    return bytes(buf)


def facts_of(summary):
    """What a `build` summary says it did, as the dict `plan_from_facts`
    reads back: kept by `tools.b2carproject` so a written model can be
    re-validated later without its bundle."""
    out = {"applied": list(summary.get("applied") or ()),
           "rebuilt": list(summary.get("rebuilt") or ()),
           "removed": list(summary.get("removed") or ()),
           "tags_authored": bool(summary.get("tags_authored")),
           "skin_painted": bool(summary.get("skin_painted"))}
    # RC24: only when written, so a model written before keeps its facts.
    if summary.get("glass_opacity") is not None:
        out["glass_opacity"] = float(summary["glass_opacity"])
    if summary.get("flying_placements"):
        out["flying_placements"] = [[int(s), [float(c) for c in p]]
                                    for s, p in summary["flying_placements"]]
    return out


def _key(label):
    kind, _sep, index = label.partition("[")
    return kind, int(index.rstrip("]"))


def plan_from_facts(source_blob, path, facts):
    """A `Plan` holding only the identities a written model's summary
    recorded (no geometry), which is what `semantic_diff` reads."""
    car = codec_base.get_codec("rcx").parse(
        source_blob, codec_base.Context(source=path))
    out = Plan(path, source_blob, car)
    facts = facts or {}
    for label in facts.get("applied") or ():
        out.tables[_key(label)] = {}
    for label in facts.get("rebuilt") or ():
        out.rebuilt[_key(label)] = None
    out.removed = set(_key(l) for l in facts.get("removed") or ())
    out.tags = {} if facts.get("tags_authored") else None
    out.skin = True if facts.get("skin_painted") else None
    if facts.get("glass_opacity") is not None:
        out.glass = glass_value(facts["glass_opacity"])
    for slot, pos in facts.get("flying_placements") or ():
        out.placements[int(slot)] = _f32(pos)
    return out


#: Below this a texture-coordinate difference is the file's own 12.4 fixed
#: point (1/4096) seen through float32, not an edit.
UV_TOLERANCE = 1.0 / 8192


def _uvs_changed(mesh, uvs):
    """Whether the record's per-corner UVs differ from the source mesh's."""
    if not mesh.uvs:
        return False
    source = mesh.uvs[0]
    k = 0
    for t in worldedit.emitted_triangles(mesh):
        for i in (t.a, t.b, t.c):
            if k >= len(uvs):
                return True
            a, b = source[i], uvs[k]
            if (abs(a[0] - b[0]) > UV_TOLERANCE
                    or abs(a[1] - b[1]) > UV_TOLERANCE):
                return True
            k += 1
    return k != len(uvs)


def _lookup(table):
    def apply(p):
        return table.get(tuple(float(c) for c in p[:3]), tuple(p))
    return apply


def _bbox_off(car):
    """`(off, tol, lo, hi)`: how far `mBBox` is from the placed body.

    The rule is `codecs.rcx.RcxCodec._check_placement`'s, which is exact on
    every retail file: `mBBox` is the AABB of the `bbox_subject` objects
    with their matrices applied. Restated as arithmetic rather than by
    running the checker, because the writer needs the derived box itself.
    """
    subject = rcx_mod.bbox_subject(car.version)
    body = [o for o in car.geometry_objects() if o.kind in subject]
    if not car.bbox or not body:
        return 0.0, 0.0, None, None
    lo, hi = rcx_mod._placed_bounds(car, body)
    inf, sup = car.bbox
    tol = max(abs(v) for v in tuple(inf) + tuple(sup)) * 1e-4
    off = max(max(abs(lo[i] - inf[i]) for i in range(3)),
              max(abs(hi[i] - sup[i]) for i in range(3)))
    return off, tol, lo, hi


def rederive_bbox(blob, path):
    """`blob` with `mBBox` re-derived from its placed body, when it no longer
    fits it (RC21 verifier D1).

    An untouched car is returned unchanged, so an unedited generation stays
    byte-identical: the box is rewritten only when the edit moved the body's
    extent beyond the validator's own tolerance.
    """
    codec = codec_base.get_codec("rcx")
    car = codec.parse(blob, codec_base.Context(source=path))
    off, tol, lo, hi = _bbox_off(car)
    if lo is None or off <= tol:
        return blob
    car.bbox = (tuple(lo), tuple(hi))
    from ..codecs import rcfwrite, rcxwrite
    if path.lower().endswith(".rcf"):
        return rcfwrite.emit(car, name=path, require_front_end=False)
    return rcxwrite.emit(car, name=path)


def _source_mapper(planned, out_blob):
    """Where a car-space point of the edited body was in the source: itself
    when it is a source body position (an untouched vertex keeps its own
    damage exactly), otherwise the per-axis map of the edited body's box onto
    the source body's (`model.rcxbody._box_map`) -- exact for a box-preserving
    retopology, and what puts a larger replacement body's damage where the
    donor's was."""
    src_pts = [p for ps in rcxbody.placed_body(planned.car,
                                               planned.blob).values()
               for p in ps]
    out_car = rcxauthor._parse(out_blob, planned.source)
    new_pts = [p for key, ps in rcxbody.placed_body(out_car,
                                                    out_blob).items()
               if key[:2] not in planned.rebuilt
               and key[:2] not in planned.removed for p in ps]
    for key, mesh in planned.rebuilt.items():
        if key[0] not in ("main", "flying"):
            continue
        obj = _object(planned.car, *key)
        for t in planned.car.placements_for(obj):
            new_pts += [tuple(rcx_mod.mesh_mod.transform_point(t, p)[:3])
                        for p in mesh.positions]
    if not src_pts or not new_pts:
        return lambda p: p
    known = set(tuple(round(c, 5) for c in p) for p in src_pts)
    mapping = rcxbody._box_map(rcxbody._box(new_pts), rcxbody._box(src_pts))

    def back(p):
        if tuple(round(c, 5) for c in p) in known:
            return tuple(p)
        return mapping(p)
    return back


def generate(planned):
    """The edited car's bytes, from a `Plan`. Raises on an empty plan."""
    if not planned.applicable:
        if planned.refused:
            raise RcxReturnError(
                "nothing was written: every edit was refused. %s"
                % " ".join(planned.refused))
        raise RcxReturnError("nothing to write: no edit is applicable")
    out = _apply_placements(planned, planned.blob)
    if planned.tables:
        transforms = dict((key, _lookup(table))
                          for key, table in planned.tables.items())
        try:
            out = vehiclegen.generate(out, planned.source,
                                      transforms=transforms)
        except vehiclegen.GenerateError as exc:
            # A position-only edit at fixed topology keeps every chain its
            # size, so no relayout is ever needed; a request for one is a
            # defect.
            raise RcxReturnError(str(exc))
    if planned.rebuilt or planned.removed:
        out = _rebuild(planned, out)
    if planned.tags is not None:
        try:
            out = rcxtags.author(out, planned.source, planned.tags)
        except rcxtags.TagRefused as exc:
            raise RcxReturnError("the tag points were not written: %s" % exc)
    out = finish(planned.blob, out, planned.source, planned)
    if planned.skin is not None:
        try:
            out = vehicleskinb2.write(out, planned.source,
                                      planned.skin[0])[0]
        except vehicleskinb2.SkinRefused as exc:
            raise RcxReturnError("the skin was not written: %s" % exc)
    return out


def _rebuild(planned, out):
    from ..codecs import rcxwrite
    ext = os.path.splitext(planned.source)[1].lower()
    damage = (rcxauthor.DamageField.of(planned.blob, planned.source,
                                       planned.car) if ext == ".rcx" else None)
    back = _source_mapper(planned, out)
    chains, wheel = {}, None
    for key, mesh in sorted(planned.rebuilt.items()):
        obj = _object(planned.car, *key)
        placements = planned.car.placements_for(obj)
        place = placements[0] if key[0] in ("main", "flying") else None

        def to_car(p, t=place):
            if t is None:
                return tuple(p)
            return tuple(rcx_mod.mesh_mod.transform_point(t, p)[:3])
        try:
            body = key[0] in ("main", "flying")
            chain, report = rcxauthor.build_chain(
                ext, key[0], mesh,
                damage=damage if body else None,
                to_source=back, placement=to_car,
                envelope=(damage.envelope(key) if damage is not None and body
                          else None))
        except (rcxauthor.AuthorError, vifencode.EncodeError,
                ValueError) as exc:
            raise RcxReturnError("%s[%d] could not be rebuilt: %s"
                                 % (key + (exc,)))
        chains[key] = chain
        planned.reports["%s[%d]" % key] = report
        if key[0] == "wheel":
            wheel = report.get("wheel_vertices")
    try:
        return rcxauthor.replace_objects(out, planned.source, chains=chains,
                                         removed=planned.removed,
                                         wheel_vertices=wheel)
    except rcxwrite.OverBudget as exc:
        raise RcxReturnError(
            "the edited car does not fit the game's buffer for it: %s. Use "
            "fewer triangles (Decimate in Blender) and export again." % exc)
    except rcxauthor.AuthorError as exc:
        raise RcxReturnError(str(exc))


def _ids(planned):
    """The plan's object identity map (`model.rcxbody.ids_after_removal`),
    or None to let the body edit infer it."""
    if planned is None or not planned.removed:
        return None
    return rcxbody.ids_after_removal(planned.car, planned.removed)


def replaced_share(source_blob, planned):
    """The share of the source body's vertices held by objects the plan
    rebuilt or removed."""
    if planned is None or not (planned.rebuilt or planned.removed):
        return 0.0
    total = touched = 0
    for key, pts in rcxbody.placed_body(planned.car, source_blob).items():
        total += len(pts)
        if key[:2] in planned.rebuilt or key[:2] in planned.removed:
            touched += len(pts)
    return touched / float(total) if total else 0.0


def finish(source_blob, out, path, planned=None):
    """What the route does to a regenerated car after its objects: the
    bounding box re-derived (`rederive_bbox`); then everything that depends
    on the body, from one body edit (`model.rcxbody.BodyEdit`): the
    collision cage and flying boxes (`model.rcxhull`), the body shadow
    (`model.rcxshadow`: followed, or derived when the body was replaced, or
    the author's), the tag points (`model.rcxtags`: followed, or the
    author's, or for a replaced body the donor's mapped onto the new body's
    box) and the bounding sphere (`model.rcxauthor.derived_radius`); last,
    the glass transparency the plan sets (`with_glass_opacity`, RC24).
    A slot placement (`_plan_placements`) is already in `out`, so the box,
    the cage, the shadow and the tags all see the part where it now is."""
    out = rederive_bbox(out, path)
    ids = _ids(planned)
    edit = rcxbody.BodyEdit.between(source_blob, out, path, ids=ids)
    out = rcxhull.follow(source_blob, out, path, edit)[0]
    shadow_own = planned is not None and (
        rcxshadow.BODY_SHADOW in planned.tables
        or rcxshadow.BODY_SHADOW in planned.rebuilt)
    replaced = replaced_share(source_blob, planned) >= REPLACED_SHARE
    if planned is not None:
        planned.reports["replaced_body"] = replaced
    # The same decision as `Plan.derives_shadow`, which the plan shows.
    if not shadow_own and replaced:
        car = rcxauthor._parse(out, path)
        positions, faces, cell = rcxshadow.derive(
            rcxshadow.body_triangles(car))
        out = rcxauthor.replace_chains(
            out, path, {rcxshadow.BODY_SHADOW: rcxshadow.encode(positions,
                                                                faces)})
        if planned is not None:
            planned.reports["shadow"] = {"derived": True,
                                         "triangles": len(faces),
                                         "cell_m": round(cell, 4)}
        edit = rcxbody.BodyEdit.between(source_blob, out, path, ids=ids)
    elif not shadow_own:
        out = rcxshadow.follow(source_blob, out, path, edit)[0]
    authored = planned is not None and planned.tags is not None
    if not authored and replaced:
        src_car = rcxauthor._parse(source_blob, path)
        new_car = rcxauthor._parse(out, path)
        src_pts = [p for ps in rcxbody.placed_body(src_car,
                                                   source_blob).values()
                   for p in ps]
        new_pts = [p for ps in rcxbody.placed_body(new_car, out).values()
                   for p in ps]
        mapping = rcxbody._box_map(rcxbody._box(src_pts),
                                   rcxbody._box(new_pts))
        mapped = {}
        for name, rows in rcxtags.by_class(src_car).items():
            mapped[name] = [(mapping(p), d) for p, d in rows]
        out = rcxtags.author(out, path, mapped)
        if planned is not None:
            planned.reports["tags"] = "donor tags mapped onto the new body"
    elif not authored:
        out = rcxtags.follow(source_blob, out, path, edit)[0]
    out = _wheel_radii(source_blob, out, path, planned)
    car = rcxauthor._parse(out, path)
    radius = rcxauthor.derived_radius(car, car.object_radius)
    if radius != car.object_radius:
        buf = bytearray(out)
        struct.pack_into(car.endian + "f", buf, rcx_mod.OFF_OBJECT_RADIUS,
                         radius)
        out = bytes(buf)
        if planned is not None:
            planned.reports["radius"] = {"carried": car.object_radius,
                                         "derived": radius}
    if planned is not None and planned.glass is not None:
        out = with_glass_opacity(out, planned.glass)
        planned.reports["glass_opacity"] = {
            "carried": glass_opacity_of(source_blob),
            "written": planned.glass}
    if planned is not None and planned.placements:
        planned.reports["flying_placements"] = placement_rows(
            planned.placements)
    return out


def _wheel_extent(car):
    """The wheel mesh's radius in its own space: the largest distance from
    the axle (x) of any vertex. None when the car has no decodable wheel."""
    import math
    for obj in car.objects:
        if obj.kind == "wheel" and obj.block is not None:
            mesh = rcx_mod._build_mesh(car, obj)
            if mesh and mesh.vertices:
                return max(math.sqrt(v[1] * v[1] + v[2] * v[2])
                           for v in mesh.vertices)
    return None


def _wheel_radii(source_blob, out, path, planned):
    """`mrWheelRadii` scaled with an edited wheel (RC23 audit F6).

    Retail's radius sits 1.06-1.14 times the wheel mesh's own extent, per
    car; when the author reshaped or rebuilt the wheel, each radius keeps its
    car's ratio to the new extent. A body edit never touches it (physics is
    not moved because the body moved), nor does an unedited wheel."""
    if planned is None or not (("wheel", 0) in planned.tables
                               or ("wheel", 0) in planned.rebuilt):
        return out
    src = rcxauthor._parse(source_blob, path)
    new = rcxauthor._parse(out, path)
    a, b = _wheel_extent(src), _wheel_extent(new)
    if not a or not b or abs(b / a - 1.0) < 1e-6:
        return out
    ratio = b / a
    buf = bytearray(out)
    radii = list(src.wheel_radii)
    for i, r in enumerate(radii):
        struct.pack_into(new.endian + "f", buf,
                         rcx_mod.OFF_WHEEL_RADII + 4 * i, float(r) * ratio)
    planned.reports["wheel_radii"] = {"scale": round(ratio, 6),
                                      "carried": [round(float(r), 6)
                                                  for r in radii]}
    return bytes(buf)


#: `semantic_diff` keys that report what the route re-derived or rebuilt;
#: every other key is a component that must not move, and `False` there is
#: a defect.
REPORTED = ("objects", "bbox_rederived", "hull_moved", "flying_boxes_moved",
            "shadow_moved", "tags_moved", "rebuilt", "removed",
            "radius_derived", "size_changed", "skin_painted", "flying_placed")


def _position_ranges(car):
    """`{(kind, index): [(start, end), ...]}` of every position payload."""
    out = {}
    for obj in car.objects:
        if obj.block is None or not hasattr(obj.block, "unpacks"):
            continue
        rows = out.setdefault((obj.kind, obj.index), [])
        for batch in ps2mesh.batches(obj.block):
            u = batch.position
            rows.append((u.payload_offset, u.payload_offset + u.payload_size))
    return out


def _normal_ranges(car, path):
    """`{(kind, index): [(start, end), ...]}` of every normal payload: a
    reshaped object's normals turn with its surface (`vehiclegen`, audit
    F5)."""
    import os
    ext = os.path.splitext(path)[1].lower()
    out = {}
    for obj in car.objects:
        if (obj.block is None or not hasattr(obj.block, "unpacks")
                or obj.kind == "shadow"):
            continue
        try:
            layout = vifencode.layout_for(ext, obj.kind,
                                          vifencode.SUPPORTED_REVISION)
        except Exception:                                    # noqa: BLE001
            continue
        rows = out.setdefault((obj.kind, obj.index), [])
        for group in vehiclegen._arrays(obj, layout) or ():
            u = group.get("normal")
            if u is not None:
                rows.append((u.payload_offset,
                             u.payload_offset + u.payload_size))
    return out


def _translated_slots(source_blob, out_blob):
    """Flying slots whose matrix and cache changed **only in their position,
    identically**: the form a slot placement takes (`_apply_placements`),
    and nothing else can produce it."""
    out = []
    for slot in range(rcx_mod.MAX_FLYING_SLOTS):
        size = rcx_mod.MATRIX_SIZE
        rows = [(base + size * slot, base + size * (slot + 1))
                for base in SLOT_ROWS]
        if all(source_blob[a:b] == out_blob[a:b] for a, b in rows):
            continue
        ok = out_blob[rows[0][0]:rows[0][1]] == out_blob[rows[1][0]:rows[1][1]]
        for a, b in rows:
            p = a + POS_IN_ROW
            ok = ok and source_blob[a:p] == out_blob[a:p] and \
                source_blob[p + 12:b] == out_blob[p + 12:b]
        if ok:
            out.append(slot)
    return out


def outside_changes(source_blob, out_blob, planned_keys, path, glass=True,
                    slots=None):
    """Byte offsets that changed outside what the route may change.

    **The check that cannot be satisfied by a field that hides content**
    (RC21 verifier D6): a fixed-topology position edit keeps every chain
    its size and place, so the only bytes allowed to move are the planned
    objects' position payloads and their normals (which turn with the
    surface, audit F5, RC23), `mBBox`, the used cage vertex and plane
    slots and flying boxes `model.rcxhull` re-derives, the body shadow's
    positions (`model.rcxshadow`), the used tag positions (`model.rcxtags`)
    and the bounding sphere (whose content `semantic_diff` checks).
    Everything else -- colors, morphs, other objects' normals, UVs, the
    skin's pixels and
    palette, the cage's edges and counts, tag directions and classes,
    matrices -- must be byte-identical, which is stronger than comparing
    decoded summaries. Returns the first few offenders, or `[]`.

    **Two authored fields (RC24).** `glass` admits the glass transparency's
    four bytes (`GLASS_RANGE`); `slots` admits the matrix and cache rows of
    those flying slots (a slot placement). The build passes exactly what it
    planned. A caller that holds no plan (`tools.b2carvalidate`) gets the
    glass word and the slots whose rows moved as a placement does
    (`_translated_slots`); that they are what the write said is then
    `semantic_diff`'s `glass_is_the_plan` and `flying_placements_are_the_plan`.
    """
    if len(source_blob) != len(out_blob):
        return ["size %d -> %d" % (len(source_blob), len(out_blob))]
    codec = codec_base.get_codec("rcx")
    car = codec.parse(source_blob, codec_base.Context(source=path))
    allowed = []
    ranges = _position_ranges(car)
    for key in set(planned_keys) | {rcxshadow.BODY_SHADOW}:
        allowed += ranges.get(key, [])
    normals = _normal_ranges(car, path)
    for key in set(planned_keys):
        allowed += normals.get(key, [])
    if car.bbox_offset is not None:
        allowed.append((car.bbox_offset, car.bbox_offset + 32))
    allowed += rcxhull.allowed_ranges(source_blob, path)
    for slot, _n, _p, _d in rcxtags.used(car):
        at = rcx_mod.OFF_TAGS + 48 * slot
        allowed.append((at, at + 12))
    allowed.append((rcx_mod.OFF_OBJECT_RADIUS, rcx_mod.OFF_OBJECT_RADIUS + 4))
    if ("wheel", 0) in set(planned_keys):
        # An edited wheel's radii follow it (`_wheel_radii`, audit F6).
        allowed.append((rcx_mod.OFF_WHEEL_RADII,
                        rcx_mod.OFF_WHEEL_RADII + 4 * rcx_mod.MAX_WHEEL_MATRICES))
    if glass:
        allowed.append(GLASS_RANGE)
    if slots is None:
        slots = _translated_slots(source_blob, out_blob)
    for slot in slots:
        for base in SLOT_ROWS:
            at = base + rcx_mod.MATRIX_SIZE * int(slot)
            allowed.append((at, at + rcx_mod.MATRIX_SIZE))
    allowed.sort()
    bad = []
    for i, (a, b) in enumerate(zip(source_blob, out_blob)):
        if a == b:
            continue
        if not any(s <= i < e for s, e in allowed):
            bad.append(i)
            if len(bad) >= 8:
                break
    return bad


def _beyond_radius(blob, path):
    """Placed body vertices farther from the origin than `mrObjectRadius`.

    The radius is a generous sphere on every retail car (1.026 to 1.278 times
    the farthest body vertex). `finish` re-derives it when an edit leaves it
    (`model.rcxauthor.derived_radius`); this is the check that it did.
    """
    import math
    codec = codec_base.get_codec("rcx")
    car = codec.parse(blob, codec_base.Context(source=path))
    if not car.object_radius:
        return 0.0
    far = 0.0
    for obj in car.geometry_objects():
        if obj.kind not in ("main", "flying"):
            continue
        pts = rcx_mod._build_mesh(car, obj).vertices
        for t in car.placements_for(obj):
            for v in pts:
                w = rcx_mod.mesh_mod.transform_point(t, v)
                far = max(far, math.sqrt(sum(c * c for c in w[:3])))
    return far if far > car.object_radius * (1 + 1e-5) else 0.0


def semantic_diff(source_blob, out_blob, path, planned=None):
    """What changed between two cars, by decoded component. Pure reads.

    `objects` lists the kept render objects whose positions moved, with
    counts; `rebuilt` and `removed` what the plan rebuilt and dropped; every
    other key is a component that must not move under this route, and says
    whether it did. A caller treats any `False` as a defect.
    """
    codec = codec_base.get_codec("rcx")
    ctx = codec_base.Context(source=path)
    a, b = codec.parse(source_blob, ctx), codec.parse(out_blob, ctx)
    rebuilt = set(planned.rebuilt) if planned is not None else set()
    removed = set(planned.removed) if planned is not None else set()
    ids = dict((k, v) for k, v in rcxbody.ids_after_removal(
        a, removed).items() if v is not None)
    for o in a.objects:
        if o.kind in ("wheel", "shadow"):
            ids[(o.kind, o.index)] = (o.kind, o.index)
    edit = rcxbody.BodyEdit.between_cars(a, source_blob, b, out_blob,
                                         ids=_ids(planned))
    by_b = dict(((o.kind, o.index), o) for o in b.objects)
    moved = []
    topology = uvs = morph = True
    planned_keys = set(planned.tables) if planned is not None else set()
    for oa in a.objects:
        key = (oa.kind, oa.index)
        if key in removed or key in rebuilt:
            continue
        # The body shadow follows the body (`shadow_moved`,
        # `shadow_follows_body`); it is an object the author moved only when
        # the plan says so, and it is rebuilt when the body was replaced.
        follows = key == rcxshadow.BODY_SHADOW and key not in planned_keys
        if follows and planned is not None and                 replaced_share(source_blob, planned) >= REPLACED_SHARE:
            continue
        ob = by_b.get(ids.get(key))
        if oa.block is None or not hasattr(oa.block, "unpacks"):
            continue
        if ob is None:
            topology = False
            continue
        ma = rcx_mod.car_mesh(source_blob, oa.block, a.endian)
        mb = rcx_mod.car_mesh(out_blob, ob.block, b.endian)
        if ma is None or mb is None:
            continue
        if [(t.a, t.b, t.c) for t in ma.triangles] != \
                [(t.a, t.b, t.c) for t in mb.triangles] or \
                len(ma.vertices) != len(mb.vertices):
            topology = False
        if list(ma.uvs or ()) != list(mb.uvs or ()):
            uvs = False
        if oa.kind in ("main", "flying"):
            da = [ps2mesh.morph_deltas(source_blob, bt, a.endian)
                  for bt in ps2mesh.batches(oa.block)]
            db = [ps2mesh.morph_deltas(out_blob, bt, b.endian)
                  for bt in ps2mesh.batches(ob.block)]
            if da != db:
                morph = False
        n = sum(1 for va, vb in zip(ma.vertices, mb.vertices)
                if worldedit._apart(va, vb))
        if n and not follows:
            moved.append({"object": "%s[%d]" % (oa.kind, oa.index),
                          "vertices": n})

    def tags(car):
        return [(t.index, tuple(t.position), tuple(t.direction))
                for t in (car.tags or ())]

    def tag_kinds(car):
        return [(t.index, tuple(t.direction)) for t in (car.tags or ())]

    def same(name):
        return repr(getattr(a, name, None)) == repr(getattr(b, name, None))

    def cage_structure(car):
        h = car.bounding_hull
        if not h:
            return None
        return (h["edges"], h["num_verts"], h["num_edges"], h["num_planes"],
                h["verts"][16 * h["num_verts"]:] if rcxhull.has_cage(car)
                else h["verts"],
                h["planes"][16 * h["num_planes"]:] if rcxhull.has_cage(car)
                else h["planes"])

    authored_tags = planned is not None and planned.tags is not None
    replaced = (planned is not None
                and replaced_share(source_blob, planned) >= REPLACED_SHARE)
    shadow_own = planned is not None and (
        rcxshadow.BODY_SHADOW in planned.tables
        or rcxshadow.BODY_SHADOW in planned.rebuilt)
    flying_kept = sorted(set(k[1] // 100 for k in ids if k[0] == "flying"))
    placed = dict(planned.placements) if planned is not None else {}
    unplanned = [i for i, s in enumerate(flying_kept) if s not in placed]
    placements = (same("main_matrix") and same("wheel_matrices")
                  and [a.flying_matrices[flying_kept[i]] for i in unplanned]
                  == [b.flying_matrices[i] for i in unplanned]
                  and all(m is None for m in
                          b.flying_matrices[len(flying_kept):]))
    # A planned slot (RC24): the source's matrix with the planned position,
    # and the cache equal to the matrix, as on every retail slot.
    as_planned = True
    for i, s in enumerate(flying_kept):
        if s not in placed:
            continue
        want = a.flying_matrices[s]
        want = None if want is None else tuple(want[:9]) + tuple(placed[s])
        got = b.flying_matrices[i]
        as_planned = as_planned and got is not None and want is not None \
            and tuple(got) == want \
            and b.flying_matrix_cache[i] == b.flying_matrices[i]
    as_planned = as_planned and set(placed) <= set(flying_kept)
    glass = (source_blob[GLASS_RANGE[0]:GLASS_RANGE[1]]
             == out_blob[GLASS_RANGE[0]:GLASS_RANGE[1]])
    glass_plan = planned.glass if planned is not None else None
    return {"objects": moved,
            "rebuilt": ["%s[%d]" % k for k in sorted(rebuilt)],
            "removed": ["%s[%d]" % k for k in sorted(removed)],
            # Re-derived by `rederive_bbox` only when the edit moved the
            # body's extent; reported, never a defect.
            "bbox_rederived": not same("bbox"),
            "size_changed": len(source_blob) != len(out_blob),
            "object_count_unchanged": (len(a.objects) - len(removed)
                                       == len(b.objects)),
            "topology_unchanged": topology,
            "uvs_unchanged": uvs,
            "damage_unchanged": morph,
            "tags_moved": tags(a) != tags(b),
            "tag_directions_unchanged": (authored_tags or replaced
                                         or tag_kinds(a) == tag_kinds(b)),
            "tags_follow_body": (authored_tags or replaced or rcxtags.follow(
                source_blob, out_blob, path, edit)[0] == out_blob),
            # Moved with the edit by `model.rcxhull`; reported, never a
            # defect. What must hold: the cage keeps its edges, counts and
            # unused slots, and its used slots are what the rule gives.
            "hull_moved": not same("bounding_hull"),
            "flying_boxes_moved": not same("flying_bboxes"),
            "hull_structure_unchanged": cage_structure(a) == cage_structure(b),
            "hull_follows_body": rcxhull.follow(
                source_blob, out_blob, path, edit)[0] == out_blob,
            "shadow_moved": (rcxshadow.shadow_positions(a)
                             != rcxshadow.shadow_positions(b)),
            "shadow_follows_body": (shadow_own or replaced or rcxshadow.follow(
                source_blob, out_blob, path, edit)[0] == out_blob),
            "radius_derived": not same("object_radius"),
            "radius_holds_body": not _beyond_radius(out_blob, path),
            "placements_unchanged": placements,
            "flying_placed": sorted(placed),
            "flying_placements_are_the_plan": as_planned,
            "skin_painted": _skin(source_blob, a) != _skin(out_blob, b),
            "skin_unchanged": (bool(planned is not None and planned.skin)
                               or _skin(source_blob, a) == _skin(out_blob, b)),
            "skin_is_the_plan": (planned is None or not planned.skin
                                 or planned.skin is True
                                 or _skin(out_blob, b) == _encoded(
                                     out_blob, path, planned.skin[0])),
            # Compared as bytes (RC24): two NaN words would compare equal
            # as decoded floats. Set by the plan, it must be the plan's.
            "glass_unchanged": glass or glass_plan is not None,
            "glass_is_the_plan": (glass_plan is None or out_blob[
                GLASS_RANGE[0]:GLASS_RANGE[1]] == struct.pack(
                    b.endian + "f", glass_plan)),
            "wheel_radii_unchanged": (same("wheel_radii") or (
                planned is not None and (("wheel", 0) in planned.tables
                                         or ("wheel", 0) in planned.rebuilt))),
            "header_unchanged": source_blob[:8] == out_blob[:8]}


def _encoded(blob, path, raster):
    site = vehicleskinb2.skin_site(blob, path)
    return vehicleskinb2.encode(raster, site)


def _skin(blob, car):
    """The skin's pixel and palette bytes (their offsets move with a
    relayout, so compare content)."""
    px = car.texture_width * car.texture_height * car.texture_depth // 8
    pal = (1 << car.texture_depth) * 4 if car.texture_depth in (4, 8) else 0
    return (blob[car.texture_pixels:car.texture_pixels + px],
            blob[car.texture_palette:car.texture_palette + pal])


def build(bundle, source, outdir, glass_opacity=None):
    """Write the edited car into `outdir`. Returns a summary dict.

    `glass_opacity` (RC24) sets the glass transparency in the same write
    (`plan`); the car project sets it on every write of either model
    whatever the caller passes (`tools.b2carproject`).

    1. the destination is refused before anything is read;
    2. the plan joins the record to the source and names every refusal;
    3. `vehiclegen` regenerates the reshaped objects, `model.rcxauthor`
       rebuilds and removes, and the container writer's verifier must pass
       (`vehiclegen.verify`);
    4. the semantic diff must show only what was planned moved, and every
       dependent must be what its rule gives;
    5. for a fixed-topology edit, no byte outside the allowed ranges moved;
    6. the bytes are written verify-then-commit and read back.

    A partial plan writes what is applicable and lists the rest in
    `refused`, the way `tools.vehicleimport` does with `force`; there is no
    silent drop because the summary names every one.
    """
    target = os.path.join(outdir, os.path.basename(source))
    why = atomicwrite.destination_refusal(source, target)
    if why:
        raise RcxReturnError(why)
    planned = plan(bundle, source, glass_opacity=glass_opacity)
    out = generate(planned)
    report, stats = vehiclegen.verify(planned.blob, out, source)
    if not report.ok:
        raise RcxReturnError(
            "the regenerated car failed its container verifier: %s" % report)
    diff = semantic_diff(planned.blob, out, source, planned)
    expected = set("%s[%d]" % k for k in planned.tables)
    got = set(o["object"] for o in diff["objects"])
    defects = [k for k, v in diff.items()
               if k not in REPORTED and v is not True]
    if got - expected or defects:
        raise RcxReturnError(
            "the regenerated car changed more than the edit: objects %s moved "
            "beyond %s; components %s changed. Nothing was written."
            % (sorted(got - expected), sorted(expected), defects))
    short = [o["object"] for o in diff["objects"]
             if o["vertices"] < planned.moved.get(
                 tuple([o["object"].split("[")[0],
                        int(o["object"].split("[")[1].rstrip("]"))]), 0)]
    if short:
        # RC21 verifier round 2, N5: fewer vertices moved than were planned.
        raise RcxReturnError(
            "%s moved fewer vertices than the edit asked for. Nothing was "
            "written." % ", ".join(sorted(short)))
    if expected - got:
        # RC21 verifier D5: a planned object whose output did not move is a
        # silent no-op, and the summary must never call it applied.
        raise RcxReturnError(
            "%s was planned and did not move in the regenerated car. Nothing "
            "was written." % ", ".join(sorted(expected - got)))
    if not (planned.rebuilt or planned.removed):
        stray = outside_changes(planned.blob, out, set(planned.tables), source,
                                glass=planned.glass is not None,
                                slots=sorted(planned.placements))
        if planned.skin is not None:
            site = vehicleskinb2.skin_site(planned.blob, source)
            stray = [s for s in stray if not (isinstance(s, int) and (
                site.pixels <= s < site.pixels + site.pixel_bytes
                or site.palette <= s < site.palette
                + vehicleskinb2.CLUT_BYTES))]
        if planned.tags is not None:
            stray = [s for s in stray if not (
                isinstance(s, int) and rcx_mod.OFF_TAGS <= s
                < rcx_mod.OFF_TAGS_CLASSES + rcx_mod.TAG_CLASS_BYTES)]
        if stray:
            raise RcxReturnError(
                "the regenerated car changed bytes outside the reshaped "
                "meshes' positions, the bounding box, the collision cage, the "
                "shadow and the tag points (first at %s). Nothing was "
                "written." % ", ".join(str(s) for s in stray[:4]))
    far = _beyond_radius(out, source)
    if far:
        raise RcxReturnError(
            "the edited body reaches %.3f from the car's origin, beyond its "
            "bounding sphere (mrObjectRadius), and the sphere was not "
            "re-derived. Nothing was written." % far)
    tag_problems = rcxtags.check(out, source)
    if tag_problems:
        raise RcxReturnError(
            "the tag points do not sit on the new body: %s. Nothing was "
            "written." % "; ".join(tag_problems[:4]))
    codec = codec_base.get_codec("rcx")
    errors = [i for i in codec.validate(
        codec.parse(out, codec_base.Context(source=source))).issues
        if getattr(i, "severity", "") == "ERROR"]
    if errors:
        raise RcxReturnError(
            "the regenerated car fails the codec's own validation (%s). "
            "Nothing was written." % ", ".join(
                sorted(set(str(getattr(i, "code", i)) for i in errors))))
    try:
        atomicwrite.write_bytes(target, out, verify=True)
    except atomicwrite.VerificationFailed as exc:
        raise RcxReturnError(
            "%s was not written: the scratch file does not hold the bytes "
            "that were generated (%s)." % (target, exc))
    ok, answer = atomicwrite.read_back(target, out)
    if not ok:
        raise RcxReturnError("%s was committed and does not hold what was "
                             "written to it: %s Do not use it." % (target, answer))
    sibling = os.path.splitext(os.path.basename(source))[0] + (
        ".RCF" if source.lower().endswith(".rcx") else ".RCX")
    return {"wrote": target,
            "bytes": len(out),
            "source_bytes": len(planned.blob),
            "identical": out == planned.blob,
            "target_sha256": answer,
            "applied": sorted(expected),
            "rebuilt": sorted("%s[%d]" % k for k in planned.rebuilt),
            "removed": sorted("%s[%d]" % k for k in planned.removed),
            # Built by the write itself, not taken from Blender (RC24):
            # listed beside `rebuilt` so the report names every object
            # whose chain is new.
            "derived": (["%s[%d]" % rcxshadow.BODY_SHADOW]
                        if (planned.reports.get("shadow") or {}).get(
                            "derived") else []),
            "tags_authored": planned.tags is not None,
            "skin_painted": planned.skin is not None,
            "skin": None if planned.skin is None else planned.skin[1],
            # RC24: the glass transparency written (None: the source's
            # stays) and each flying slot written as a placement.
            "glass_opacity": planned.glass,
            "flying_placements": placement_rows(planned.placements),
            "vertices_moved": stats["moved"],
            "max_shift": stats["max_shift"],
            "refused": list(planned.refused),
            "checked": planned.checked,
            "reports": planned.reports,
            "semantic": diff,
            "not_written": (
                "%s, this car's other model, is a different mesh and is "
                "unchanged; the car project keeps its shadow and tag points "
                "equal to this model's" % sibling)}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m srcsdk.tools.rcxreturn",
                                 description=__doc__.split("\n")[1])
    ap.add_argument("bundle")
    ap.add_argument("source")
    ap.add_argument("--out", help="destination folder (never the source's)")
    ap.add_argument("--plan", action="store_true",
                    help="say what would be written and write nothing")
    ap.add_argument("--glass", type=float, default=None,
                    help="glass transparency to write, above 0 and at most 1")
    args = ap.parse_args(argv)
    try:
        if args.plan or not args.out:
            print(json.dumps(plan(args.bundle, args.source,
                                  glass_opacity=args.glass).as_dict(),
                             indent=1))
            return 0
        print(json.dumps(build(args.bundle, args.source, args.out,
                               glass_opacity=args.glass), indent=1,
                         default=str))
        return 0
    except (RcxReturnError, OSError) as exc:
        print("refused: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
